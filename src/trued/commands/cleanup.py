"""Cleanup command: restore pacman-owned files, warn on unmanaged, and delete drift."""

from __future__ import annotations

import os

import click

from trued.common import drift, fs, manifest, state, ui
from trued.common.layout import RepoLayout
from trued.common.pacman import restore_from_pacman


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.pass_context
def cleanup_cmd(click_ctx: click.Context, dry_run: bool) -> None:
  """Remove stale files and restore pacman-owned ones."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_state: state.RepoState = obj["state"]
  repo_manifest: manifest.Manifest = obj["manifest"]

  user_patterns = repo_manifest.ignore
  pacman_managed = drift.get_pacman_managed()
  live_drift = set(drift.get_drift(repo_layout, user_patterns, include_home=False))

  to_restore: list[str] = []
  to_warn: list[str] = []
  to_delete: set[str] = set(live_drift)

  if repo_state.drift:
    state_check_drift = set(drift.get_drift(repo_layout, user_patterns, include_home=True))
    for path in sorted(repo_state.drift):
      if path in pacman_managed:
        to_restore.append(path)
      elif path in state_check_drift:
        to_delete.add(path)
      else:
        to_warn.append(path)

  if not to_restore and not to_warn and not to_delete:
    ui.ok("No drift to clean up.")
    return

  if to_restore:
    ui.heading("Restore from pacman")
    for path in to_restore:
      ui.step("restore", path, dry_run=effective_dry_run)

  if to_warn:
    ui.heading("Unmanaged (skipped)")
    for path in to_warn:
      ui.warn(path)

  sorted_delete = sorted(to_delete, key=lambda p: (p.count("/"), p), reverse=True)
  if sorted_delete:
    ui.heading("Delete drift")
    for path in sorted_delete:
      ui.step("delete", path, dry_run=effective_dry_run)

  if effective_dry_run:
    ui.info("Dry run complete — no changes applied.")
    return

  if not to_restore and not sorted_delete:
    ui.ok("Nothing to restore or delete.")
    return

  if not ui.confirm(f"Proceed with restoring {len(to_restore)} and deleting {len(sorted_delete)} path(s)?"):
    ui.info("Aborted.")
    return

  for path in to_restore:
    restore_from_pacman(path)

  protected = {"/", repo_layout.root, repo_layout.user_home}
  deleted_count = 0

  for path in sorted_delete:
    fs.delete(path)
    deleted_count += 1
    parent = os.path.dirname(path)
    while parent and parent not in protected:
      if parent not in to_delete:
        break
      try:
        if os.listdir(parent):
          break
      except OSError:
        break
      ui.step("rmdir", parent)
      fs.delete(parent)
      deleted_count += 1
      parent = os.path.dirname(parent)

  state.sync_state(repo_layout, exclude=user_patterns)
  ui.ok(f"Restored {len(to_restore)}, warned {len(to_warn)}, deleted {deleted_count}.")
