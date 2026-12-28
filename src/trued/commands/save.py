"""Save command: sync non-frozen managed files from the system into the repo."""

from __future__ import annotations

import os
import stat

import click

from trued.common import fs, manifest, state, ui
from trued.common.layout import RepoLayout


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.option("-m", "--mode", "record_mode", is_flag=True, help="Record system file modes in manifest [modes].")
@click.pass_context
def save_cmd(click_ctx: click.Context, dry_run: bool, record_mode: bool) -> None:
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
      sys_path = repo_layout.to_system_path(rel_path)

      if not os.path.lexists(sys_path):
        ui.warn(f"Missing on system, skipping: {sys_path}")
        continue
      if not os.path.exists(sys_path):
        ui.warn(f"Broken symlink on system, skipping: {sys_path}")
        continue

      if rel_path not in frozen and not fs.files_equal(sys_path, repo_path):
        ui.step("save", f"{sys_path} -> {repo_path}", dry_run=effective_dry_run)
        saved += 1

        if not effective_dry_run:
          fs.copy(sys_path, repo_path, preserve_symlinks=False)
          fs.set_metadata(repo_path, owner=repo_layout.user, group=repo_layout.user)

      sys_mode = f"{stat.S_IMODE(os.stat(sys_path).st_mode):04o}"
      manifest_mode = repo_manifest.modes.get(rel_path)

      if record_mode:
        if (manifest_mode is not None and manifest_mode != sys_mode) or (
          manifest_mode is None and sys_mode not in ("0644", "0755")
        ):
          should_record = True
        else:
          should_record = False

        if should_record:
          ui.step("mode", f'{rel_path} = "{sys_mode}"', dry_run=effective_dry_run)
          if not effective_dry_run:
            manifest.update_manifest(repo_layout, mode_entry=(rel_path, sys_mode))
      elif manifest_mode is not None and manifest_mode != sys_mode:
        ui.warn(
          f"Mode mismatch on {sys_path}: system is {sys_mode}, manifest has {manifest_mode}. "
          f"Re-run with -m/--mode to update."
        )
      elif manifest_mode is None and sys_mode not in ("0644", "0755"):
        ui.warn(
          f"Non-default mode on {sys_path} ({sys_mode}). "
          f'Consider adding "{rel_path}" = "{sys_mode}" under [modes] (or pass -m/--mode).'
        )

  if effective_dry_run:
    ui.info(f"Dry run complete - would save {saved} file(s).")
    return

  state.sync_state(repo_layout)
  ui.ok(f"Saved {saved} file(s).")
