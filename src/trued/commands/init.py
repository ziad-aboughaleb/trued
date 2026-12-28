"""Init command: create new repository with required structure."""

from __future__ import annotations

import os

import click

from trued.lib import fs, layout, manifest, state, ui
from trued.lib.errors import ConfigError, SystemIOError


@click.command()
@click.option("--dry-run", "-d", is_flag=True, help="Preview changes without applying.")
@click.argument(
  "path",
  cls=ui.StyledArgument,
  type=click.Path(path_type=str, file_okay=False, resolve_path=True),
  help="Directory where the repository will be created.",
)
@click.pass_context
def init_cmd(click_ctx: click.Context, dry_run: bool, path: str) -> None:
  """Initialize a new trued repository at PATH."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  user: str = obj["user"]

  repo_layout = layout.RepoLayout.from_user(root=path, user=user)
  root = repo_layout.root

  already_valid = False
  if os.path.lexists(root):
    if not os.path.isdir(root):
      raise ConfigError(f"Path is not a directory: {root}")
    missing = repo_layout.missing
    if not missing and os.path.lexists(repo_layout.manifest):
      already_valid = True
    else:
      matched = len(repo_layout.required) - len(missing)
      if matched < 2 and os.listdir(root):
        raise ConfigError(f"Directory is not empty: {root}")

  if already_valid:
    if effective_dry_run:
      ui.step("save", state.STATE_FILE, dry_run=True)
    else:
      state.save_state(repo_layout)
      ui.ok(f"Adopted existing repository at {root}")
    return

  for directory in repo_layout.required:
    ui.step("mkdir", directory, dry_run=effective_dry_run)
    if not effective_dry_run:
      try:
        os.makedirs(directory, exist_ok=True)
        fs.set_metadata(directory, owner=user, group=user)
      except (OSError, SystemIOError) as exc:
        raise ConfigError(f"Failed to create directory {directory}: {exc}") from exc

  if not os.path.lexists(repo_layout.manifest):
    ui.step("write", repo_layout.manifest, dry_run=effective_dry_run)
    if not effective_dry_run:
      manifest.create_default_manifest(repo_layout)

  if not effective_dry_run:
    try:
      fs.set_metadata(root, owner=user, group=user)
    except SystemIOError as exc:
      raise ConfigError(f"Failed to set ownership on {root}: {exc}") from exc

  if effective_dry_run:
    ui.step("save", state.STATE_FILE, dry_run=True)
  else:
    state.save_state(repo_layout)
    ui.ok(f"Initialized repository at {root}")
