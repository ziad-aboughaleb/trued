"""Init command: create new repository with required structure."""

from __future__ import annotations

from pathlib import Path

import click

from trued.common import paths, state, ui
from trued.common.context import ctx
from trued.common.errors import RepoError


@click.command()
@click.argument("path", type=click.Path(path_type=Path, file_okay=False))
def init(path: Path) -> None:
  """Initialize a new trued repository at PATH."""
  root = path.expanduser().resolve()
  layout = paths.RepoLayout(root=root)

  if root.exists():
    if layout.is_valid():
      raise RepoError(f"Repository already initialized at {root}")
    if any(root.iterdir()):
      raise RepoError(f"Directory is not empty: {root}")

  for directory in layout.required_paths:
    ui.step("mkdir", str(directory))
    if not ctx.dry_run:
      directory.mkdir(parents=True, exist_ok=True)

  if not ctx.dry_run:
    state.save_repo_path(root)
    ui.ok(f"Initialized repository at {root}")
  else:
    ui.step("save", str(state.REPO_POINTER))
