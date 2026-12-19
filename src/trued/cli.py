"""CLI entrypoint for trued."""

from __future__ import annotations

import sys

import click

from trued import __app_name__, __version__
from trued.common import ui
from trued.common.context import ctx
from trued.common.errors import TruedError


@click.group(cls=ui.StyledGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(version=__version__, prog_name=__app_name__)
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose output.")
def cli(dry_run: bool, verbose: bool) -> None:
  """Minimal, strict, drift-aware declarative system and dotfile manager."""
  ctx.configure(dry_run=dry_run, verbose=verbose)


# Register subcommands:
# from trued.commands import init, apply, status
# cli.add_command(init.init)


def main() -> None:
  """Run the CLI with centralized TruedError handling."""
  try:
    cli(standalone_mode=True)
  except TruedError as exc:
    ui.error(str(exc))
    sys.exit(1)


if __name__ == "__main__":
  main()
