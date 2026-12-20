"""CLI command to remove undeclared files and broken symlinks."""

from __future__ import annotations

import click

from trued.common import ui
from trued.core import cleanup, ignores


@click.command()
@click.pass_context
def cleanup_cmd(ctx: click.Context) -> None:
  """Remove undeclared files and broken symlinks."""
  obj = ctx.obj or {}
  layout = obj["layout"]
  dry_run: bool = obj.get("dry_run", False)

  ignore_patterns = ignores.build_ignore_patterns(layout)
  report = cleanup.cleanup_filesystem(
    ignore_patterns,
    home_root=layout.home_path,
    dry_run=dry_run,
  )

  prefix = "Would remove" if dry_run else "Removed"
  ui.info(f"{prefix}: {len(report.removed_files)} file(s), {len(report.removed_symlinks)} broken symlink(s).")

  for path, err in report.errors:
    ui.warn(f"Failed to remove {path}: {err}")
