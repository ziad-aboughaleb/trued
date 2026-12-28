"""Save command: sync non-frozen managed files from the system into the repo."""

from __future__ import annotations

import os

import click

from trued.common import fs, manifest, state, ui
from trued.common.layout import RepoLayout


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.pass_context
def save_cmd(click_ctx: click.Context, dry_run: bool) -> None:
  """Sync non-frozen managed files from the system into the repository."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_manifest: manifest.Manifest = obj["manifest"]
  frozen = set(repo_manifest.freeze)

  saved = 0
  for managed_dir in repo_layout.managed:
    for repo_path in sorted(fs.get_system_tree(managed_dir)):
      if os.path.isdir(repo_path) and not os.path.islink(repo_path):
        continue

      rel_path = os.path.relpath(repo_path, repo_layout.root)
      if rel_path in frozen:
        ui.step("skip", f"{rel_path} (frozen)", dry_run=effective_dry_run)
        continue

      sys_path = repo_layout.to_system_path(rel_path)
      if not os.path.lexists(sys_path):
        ui.warn(f"Missing on system, skipping: {sys_path}")
        continue
      if not os.path.exists(sys_path):
        ui.warn(f"Broken symlink on system, skipping: {sys_path}")
        continue
      if fs.files_equal(sys_path, repo_path):
        continue

      ui.step("save", f"{sys_path} -> {repo_path}", dry_run=effective_dry_run)
      saved += 1

      if not effective_dry_run:
        fs.copy(sys_path, repo_path, preserve_symlinks=False)
        fs.set_metadata(repo_path, owner=repo_layout.user, group=repo_layout.user)

  if effective_dry_run:
    ui.info(f"Dry run complete - would save {saved} file(s).")
    return

  state.sync_state(repo_layout)
  ui.ok(f"Saved {saved} file(s).")
