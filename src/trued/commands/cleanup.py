"""Clean up drifted files on the system."""

from __future__ import annotations

import os

import click

from trued.lib import drift, fs, manifest, state, ui
from trued.lib.layout import RepoLayout
from trued.lib.pacman import restore_from_pacman


@click.command()
@click.option("--dry-run", "-d", is_flag=True, help="Preview changes without applying.")
@click.option("--yes", "-y", is_flag=True, help="Apply all changes without prompting.")
@click.pass_context
def cleanup_cmd(click_ctx: click.Context, dry_run: bool, yes: bool) -> None:
  """Remove drifted files and restore pacman-owned paths."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_state: state.RepoState = obj["state"]
  repo_manifest: manifest.Manifest = obj["manifest"]

  def _confirm(prompt: str) -> bool:
    return yes or ui.confirm(prompt)

  user_patterns = repo_manifest.ignore
  pacman_managed = drift.get_pacman_managed()
  live_drift = set(drift.get_drift(repo_layout, user_patterns, include_home=False))

  to_restore: set[str] = set()
  to_warn: set[str] = set()
  to_delete: set[str] = set(live_drift)

  if repo_state.drift:
    state_check_drift = set(drift.get_drift(repo_layout, user_patterns, include_home=True))
    for path in repo_state.drift:
      if path in pacman_managed:
        to_restore.add(path)
      elif path in state_check_drift:
        to_delete.add(path)
      else:
        to_warn.add(path)

  # Never delete paths queued for restore or warning
  to_delete -= to_restore | to_warn

  if not to_restore and not to_warn and not to_delete:
    ui.ok("No drift found.")
    return

  if to_restore:
    ui.heading("Restore from pacman")
    for path in sorted(to_restore):
      ui.step("restore", path, dry_run=effective_dry_run)

  if to_warn:
    ui.heading("Unmanaged paths (remove manually)")
    for path in sorted(to_warn):
      ui.warn(path)

  sorted_delete = sorted(to_delete, key=lambda p: (p.count("/"), p), reverse=True)
  if sorted_delete:
    ui.heading("Delete drift")
    for path in sorted_delete:
      ui.step("delete", path, dry_run=effective_dry_run)

  if effective_dry_run:
    ui.info("Dry run complete; no changes applied.")
    return

  if not to_restore and not sorted_delete:
    ui.ok("No paths to restore or delete.")
    return

  if not _confirm(f"Restore {len(to_restore)} and delete {len(sorted_delete)} path(s)?"):
    ui.info("Aborted.")
    return

  restored_count = 0
  if to_restore and _confirm(f"Restore {len(to_restore)} pacman-owned path(s)?"):
    for path in sorted(to_restore):
      restore_from_pacman(path)
      restored_count += 1

  protected = {"/", repo_layout.root, repo_layout.user_home}
  deleted: set[str] = set()

  if sorted_delete and _confirm(f"Delete {len(sorted_delete)} drift path(s)?"):
    for path in sorted_delete:
      if path in deleted:
        continue
      if os.path.isdir(path) and not os.path.islink(path):
        try:
          if os.listdir(path):
            continue
        except OSError:
          continue
      fs.delete(path)
      deleted.add(path)
      parent = os.path.dirname(path)
      while parent and parent not in protected and parent not in deleted:
        if parent not in to_delete:
          break
        try:
          if os.listdir(parent):
            break
        except OSError:
          break
        ui.step("rmdir", parent)
        fs.delete(parent)
        deleted.add(parent)
        parent = os.path.dirname(parent)

  if not restored_count and not deleted:
    ui.info("Aborted.")
    return

  state.sync_state(repo_layout)
  ui.ok(f"Restored {restored_count}, warned {len(to_warn)}, deleted {len(deleted)} path(s).")
