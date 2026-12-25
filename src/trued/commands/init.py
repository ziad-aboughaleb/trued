"""Init command: create new repository with required structure."""

from __future__ import annotations

import os
from pathlib import Path

import click

from trued.common import layout, ui
from trued.common.errors import RepoError
from trued.core import state


def _chown_to_sudo_user(path: Path) -> None:
  sudo_uid = os.environ.get("SUDO_UID")
  sudo_gid = os.environ.get("SUDO_GID")
  if os.geteuid() != 0 or not sudo_uid or not sudo_gid:
    return
  os.chown(path, int(sudo_uid), int(sudo_gid))


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.argument(
  "path",
  cls=ui.StyledArgument,
  type=click.Path(path_type=Path, file_okay=False),
  help="Directory where the repository will be created.",
)
@click.pass_context
def init_cmd(click_ctx: click.Context, dry_run: bool, path: Path) -> None:
  """Initialize a new trued repository at PATH."""
  effective_dry_run: bool = bool(dry_run or (click_ctx.obj or {}).get("dry_run", False))
  repo_layout = layout.RepoLayout(root=path)
  root = repo_layout.root
  required = (repo_layout.files_dir, repo_layout.home_dir, repo_layout.modules_dir)

  already_valid = False
  if root.exists():
    if not root.is_dir():
      raise RepoError(f"Path is not a directory: {root}")
    missing = repo_layout.missing()
    if not missing:
      already_valid = True
    else:
      matched = len(required) - len(missing)
      if matched < 2 and any(root.iterdir()):
        raise RepoError(f"Directory is not empty: {root}")

  if already_valid:
    if effective_dry_run:
      ui.step("save", str(state.STATE_FILE), dry_run=True)
    else:
      state.save_state(repo_layout)
      ui.ok(f"Adopted existing repository at {root}")
    return

  for directory in required:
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
    ui.step("save", str(state.STATE_FILE), dry_run=True)
  else:
    state.save_state(repo_layout)
    ui.ok(f"Initialized repository at {root}")
