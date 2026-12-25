from __future__ import annotations

import os
import sys

import click

from trued import __app_name__, __version__
from trued.commands.apply import apply_cmd
from trued.commands.cleanup import cleanup_cmd
from trued.commands.init import init_cmd
from trued.commands.pull import pull_cmd
from trued.commands.save import save_cmd
from trued.common import layout, ui
from trued.common.errors import PrivilegeError, RepoError, StateError, TruedError
from trued.core import state


def _require_repo() -> layout.RepoLayout:
  """Verify the state file exists, loads, points to a valid repo, and syncs managed files."""
  if not state.STATE_FILE.exists():
    ui.warn("No repository initialized yet.")
    ui.info("Run: trued init <path>")
    raise RepoError(f"State file not found: {state.STATE_FILE}")
  try:
    root = state.load_repo_path()
  except StateError as exc:
    ui.warn("Repository state file is invalid or unreadable.")
    ui.info("Run: trued init <path>")
    raise RepoError(str(exc)) from exc
  layout = layout.RepoLayout(root=root)
  if layout.missing():
    ui.warn(f"Repository at {root} is missing or incomplete.")
    ui.info(f"Run: trued init {root}")
    raise RepoError(f"Invalid repository: {root}")
  state.sync_state(layout)
  return layout


@click.group(cls=ui.StyledGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name=__app_name__)
@click.pass_context
def cli(click_ctx: click.Context) -> None:
  """Minimal, strict, drift-aware declarative system and dotfile manager."""
  click_ctx.ensure_object(dict)
  if click_ctx.invoked_subcommand is None:
    return
  if os.geteuid() != 0:
    raise PrivilegeError("trued requires root privileges. Run with sudo.")
  if click_ctx.invoked_subcommand == "init":
    return
  click_ctx.obj["layout"] = _require_repo()


@cli.result_callback()
@click.pass_context
def _sync_after_command(click_ctx: click.Context, *_args: object, **_kwargs: object) -> None:
  repo_layout = (click_ctx.obj or {}).get("layout")
  if repo_layout is None and state.STATE_FILE.exists():
    try:
      candidate = layout.RepoLayout(root=state.load_state().repo_path)
      if not candidate.missing():
        repo_layout = candidate
    except (StateError, RepoError):
      return
  if repo_layout is not None:
    state.sync_state(repo_layout)


cli.add_command(init_cmd, name="init")
cli.add_command(cleanup_cmd, name="cleanup")
cli.add_command(save_cmd, name="save")
cli.add_command(pull_cmd, name="pull")
cli.add_command(apply_cmd, name="apply")


def main() -> None:
  """Run the CLI with centralized error handling."""
  try:
    cli(standalone_mode=True)
  except TruedError as exc:
    ui.error(str(exc))
    sys.exit(1)
  except Exception as exc:
    ui.trace(exc)
    sys.exit(1)


if __name__ == "__main__":
  main()
