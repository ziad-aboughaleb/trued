"""Initialize a new trued repository."""

from __future__ import annotations

from pathlib import Path

import click

from trued.common import paths, ui
from trued.common.context import ctx


@click.command()
@click.argument("path", type=click.Path(path_type=Path, file_okay=False))
def init(path: Path) -> None:
  """Initialize a new trued repository at PATH."""
  root = path.expanduser().resolve()
  layout = paths.RepoLayout(root=root)

  for directory in layout.required_paths:
    ui.step("mkdir", str(directory))
    if not ctx.dry_run:
      directory.mkdir(parents=True, exist_ok=True)

  if not ctx.dry_run:
    paths.save_repo_path(root)
    ui.ok(f"Initialized repository at {root}")
  else:
    ui.step("save", str(paths.REPO_POINTER))
