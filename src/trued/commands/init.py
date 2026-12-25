"""Init command: create new repository with required structure."""

from __future__ import annotations

from pathlib import Path

import click

from trued.common import fs, layout, ui
from trued.common.errors import FileError, RepoError
from trued.core import state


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
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  user: str = obj["user"]

  repo_layout = layout.RepoLayout.from_user(root=path, user=user)
  root = repo_layout.root

  already_valid = False
  if fs.exists(root):
    if not root.is_dir():
      raise RepoError(f"Path is not a directory: {root}")
    missing = repo_layout.missing
    if not missing:
      already_valid = True
    else:
      matched = len(repo_layout.required) - len(missing)
      if matched < 2 and any(root.iterdir()):
        raise RepoError(f"Directory is not empty: {root}")

  if already_valid:
    if effective_dry_run:
      ui.step("save", str(state.STATE_FILE), dry_run=True)
    else:
      state.save_state(repo_layout)
      ui.ok(f"Adopted existing repository at {root}")
    return

  for directory in repo_layout.required:
    ui.step("mkdir", str(directory), dry_run=effective_dry_run)
    if not effective_dry_run:
      try:
        directory.mkdir(parents=True, exist_ok=True)
        fs.set_metadata(directory, owner=user, group=user)
      except (OSError, FileError) as exc:
        raise RepoError(f"Failed to create directory {directory}: {exc}") from exc

  if not effective_dry_run:
    try:
      fs.set_metadata(root, owner=user, group=user)
    except FileError as exc:
      raise RepoError(f"Failed to set ownership on {root}: {exc}") from exc

  if effective_dry_run:
    ui.step("save", str(state.STATE_FILE), dry_run=True)
  else:
    state.save_state(repo_layout)
    ui.ok(f"Initialized repository at {root}")
