"""CLI entrypoint for trued."""

from __future__ import annotations

import sys

import click

from trued import __app_name__, __version__
from trued.commands.init import init
from trued.common import ui
from trued.common.errors import TruedError


@click.group(cls=ui.StyledGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name=__app_name__)
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.pass_context
def cli(click_ctx: click.Context, dry_run: bool) -> None:
  """Minimal, strict, drift-aware declarative system and dotfile manager."""
  click_ctx.ensure_object(dict)
  click_ctx.obj["dry_run"] = dry_run


# Register subcommands:
cli.add_command(init)


def main() -> None:
  """Run the CLI with centralized TruedError handling."""
  try:
    cli(standalone_mode=True)
  except TruedError as exc:
    ui.error(str(exc))
    sys.exit(1)


if __name__ == "__main__":
  main()
