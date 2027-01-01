"""Pull a system file into the repository."""

from __future__ import annotations

import os
import stat

import click

from trued.lib import fs, manifest, state, ui
from trued.lib.errors import PathError
from trued.lib.layout import RepoLayout


@click.command()
@click.option("--dry-run", "-d", is_flag=True, help="Preview changes without applying.")
@click.argument("path")
@click.option("--freeze", "-f", is_flag=True, help="Add path to manifest freeze list.")
@click.option("--mode", "-m", "save_mode", is_flag=True, help="Record file mode in manifest.")
@click.pass_context
def pull_cmd(
  click_ctx: click.Context,
  dry_run: bool,
  path: str,
  freeze: bool,
  save_mode: bool,
) -> None:
  """Pull a file from the system into the repository."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_manifest: manifest.Manifest = obj["manifest"]

  src = os.path.abspath(path)
  if not os.path.lexists(src):
    raise PathError(f"Pull failed: {src} does not exist.")
  if not os.path.exists(src):
    raise PathError(f"Pull failed: {src} is a broken symlink.")

  dst = repo_layout.to_repo_path(src)
  rel_dst = os.path.relpath(dst, repo_layout.root)
  st = os.stat(src)
  mode_oct = oct(stat.S_IMODE(st.st_mode))[2:].zfill(4)
  default_mode = "0755" if stat.S_ISDIR(st.st_mode) else "0644"
  is_default = mode_oct == default_mode

  ui.step("pull", f"{src} -> {dst}", dry_run=effective_dry_run)
  if freeze:
    ui.step("freeze", rel_dst, dry_run=effective_dry_run)
  if save_mode:
    ui.step("mode", f"{rel_dst} = {mode_oct}", dry_run=effective_dry_run)
  elif not is_default and rel_dst not in repo_manifest.modes:
    ui.warn(f"Non-default mode {mode_oct} on {rel_dst}; add to [modes] or pass --mode.")

  if effective_dry_run:
    ui.info("Dry run complete; no changes applied.")
    return

  fs.copy(src, dst, preserve_symlinks=False)
  fs.set_metadata(dst, owner=repo_layout.user, group=repo_layout.user, recursive=True)

  parent = os.path.dirname(dst)
  while os.path.commonpath([parent, repo_layout.root]) == repo_layout.root and parent != repo_layout.root:
    fs.set_metadata(parent, owner=repo_layout.user, group=repo_layout.user)
    parent = os.path.dirname(parent)

  if freeze or save_mode:
    manifest.update_manifest(
      repo_layout,
      freeze_path=rel_dst if freeze else None,
      mode_entry=(rel_dst, mode_oct) if save_mode else None,
    )
    if freeze:
      ui.ok(f"Added {rel_dst} to freeze.")
    if save_mode:
      ui.ok(f"Saved mode {mode_oct} for {rel_dst}.")

  state.sync_state(repo_layout)
