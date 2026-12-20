"""Init command: create new repository with required structure."""

from __future__ import annotations

import os
from pathlib import Path

import click

from trued.common import paths, state, ui
from trued.common.errors import RepoError


def _chown_to_sudo_user(path: Path) -> None:
  sudo_uid = os.environ.get("SUDO_UID")
  sudo_gid = os.environ.get("SUDO_GID")
  if os.geteuid() != 0 or not sudo_uid or not sudo_gid:
    return
  os.chown(path, int(sudo_uid), int(sudo_gid))


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.argument("path", type=click.Path(path_type=Path, file_okay=False))
@click.pass_context
def init_cmd(click_ctx: click.Context, dry_run: bool, path: Path) -> None:
  """Initialize a new trued repository at PATH."""
  effective_dry_run: bool = bool(dry_run or (click_ctx.obj or {}).get("dry_run", False))
  root = path.expanduser().resolve()
  layout = paths.RepoLayout(root=root)

  already_valid = False
  if root.exists():
    if not root.is_dir():
      raise RepoError(f"Path is not a directory: {root}")
    if layout.is_valid():
      already_valid = True
    else:
      matched = sum(1 for d in layout.required_paths if d.is_dir())
      if matched < 2 and any(root.iterdir()):
        raise RepoError(f"Directory is not empty: {root}")

  if already_valid:
    if effective_dry_run:
      ui.step("save", str(state.REPO_POINTER), dry_run=True)
    else:
      state.save_repo_path(root)
      ui.ok(f"Adopted existing repository at {root}")
    return

  for directory in layout.required_paths:
    ui.step("mkdir", str(directory), dry_run=effective_dry_run)
    if not effective_dry_run:
      try:
        directory.mkdir(parents=True, exist_ok=True)
        _chown_to_sudo_user(directory)
      except OSError as exc:
        raise RepoError(f"Failed to create directory {directory}: {exc}") from exc
  if not effective_dry_run:
    _chown_to_sudo_user(root)

  if effective_dry_run:
    ui.step("save", str(state.REPO_POINTER), dry_run=True)
  else:
    state.save_repo_path(root)
    ui.ok(f"Initialized repository at {root}")
