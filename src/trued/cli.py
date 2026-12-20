"""CLI entrypoint for trued."""

from __future__ import annotations

import os
import sys

import click

from trued import __app_name__, __version__
from trued.commands.cleanup import cleanup_cmd
from trued.commands.init import init_cmd
from trued.common import paths, state, ui
from trued.common.errors import PrivilegeError, RepoError, StateError, TruedError


def _require_repo() -> paths.RepoLayout:
  """Verify the state pointer file exists, loads, and points to a valid repo."""
  if not state.REPO_POINTER.exists():
    ui.warn("No repository initialized yet.")
    ui.info("Run: trued init <path>")
    raise RepoError(f"State file not found: {state.REPO_POINTER}")

  try:
    root = state.load_repo_path()
  except StateError as exc:
    ui.warn("Repository state file is invalid or unreadable.")
    ui.info("Run: trued init <path>")
    raise RepoError(str(exc)) from exc

  layout = paths.RepoLayout(root=root)
  if not layout.is_valid():
    ui.warn(f"Repository at {root} is missing or incomplete.")
    ui.info(f"Run: trued init {root}")
    raise RepoError(f"Invalid repository: {root}")

  return layout


@click.group(cls=ui.StyledGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name=__app_name__)
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.pass_context
def cli(click_ctx: click.Context, dry_run: bool) -> None:
  """Minimal, strict, drift-aware declarative system and dotfile manager."""
  click_ctx.ensure_object(dict)
  click_ctx.obj["dry_run"] = dry_run

  if click_ctx.invoked_subcommand is None:
    return

  if not dry_run and os.geteuid() != 0:
    raise PrivilegeError("trued requires root privileges. Run with sudo.")

  if click_ctx.invoked_subcommand == "init":
    return

  click_ctx.obj["layout"] = _require_repo()


cli.add_command(init_cmd, name="init")
cli.add_command(cleanup_cmd, name="cleanup")


def main() -> None:
  """Run the CLI with centralized TruedError handling."""
  try:
    cli(standalone_mode=True)
  except TruedError as exc:
    ui.error(str(exc))
    sys.exit(1)


if __name__ == "__main__":
  main()
