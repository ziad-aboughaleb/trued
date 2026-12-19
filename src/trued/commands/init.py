"""Initialize a new trued repository."""

from __future__ import annotations

from pathlib import Path

import click

from trued.common import paths, ui
from trued.common.context import ctx


@click.command()
@click.argument("path", type=click.Path(path_type=Path, file_okay=False))
@click.option("--with-home", is_flag=True, help="Also create the optional home/ dotfiles directory.")
def init(path: Path, with_home: bool) -> None:
  """Initialize a new trued repository at PATH."""
  root = path.expanduser().resolve()
  layout = paths.RepoLayout(root=root)

  to_create = [layout.files_dir, layout.modules_dir]
  if with_home:
    to_create.append(layout.home_dir)

  for directory in to_create:
    ui.step("mkdir", str(directory))
    if not ctx.dry_run:
      directory.mkdir(parents=True, exist_ok=True)

  if not ctx.dry_run:
    paths.save_repo_path(root)
    ui.ok(f"Initialized repository at {root}")
  else:
    ui.step("save", str(paths.REPO_POINTER))
