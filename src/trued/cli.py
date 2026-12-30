"""Define the trued CLI entrypoint."""

from __future__ import annotations

import os
import pwd
import sys

import click

from trued import __app_name__, __version__
from trued.commands.apply import apply_cmd
from trued.commands.cleanup import cleanup_cmd
from trued.commands.init import init_cmd
from trued.commands.pull import pull_cmd
from trued.commands.save import save_cmd
from trued.lib import layout, manifest, state, ui
from trued.lib.errors import ConfigError, TruedError


def _resolve_user(flag_user: str | None, manifest_user: str | None = None) -> str:
  """Resolve target user from flag, manifest, or SUDO_USER."""
  candidate = flag_user or manifest_user or os.environ.get("SUDO_USER") or pwd.getpwuid(os.geteuid()).pw_name
  if not isinstance(candidate, str) or not candidate or candidate == "root":
    raise ConfigError("Cannot resolve non-root user: none specified. Pass -u/--user <name>.")
  try:
    pwd.getpwnam(candidate)
  except KeyError as exc:
    raise ConfigError(f"Invalid target user: {candidate} does not exist.") from exc
  return candidate


def _require_repo(user: str) -> tuple[layout.RepoLayout, state.RepoState]:
  """Load state, validate repo layout, and sync declared files."""
  try:
    repo_state = state.load_state()
  except ConfigError as exc:
    ui.warn("Repository not initialized or state unreadable.")
    ui.info(f"Run: {__app_name__} init <path>")
    raise ConfigError(str(exc)) from exc

  repo_layout = layout.RepoLayout.from_user(root=repo_state.repo_path, user=user)
  if repo_layout.missing:
    ui.warn(f"Missing or incomplete repository: {repo_state.repo_path}.")
    ui.info(f"Run: {__app_name__} init {repo_state.repo_path}")
    raise ConfigError(f"Invalid repository: incomplete layout at {repo_state.repo_path}.")

  state.sync_state(repo_layout)
  return repo_layout, state.load_state()


class _CliGroup(ui.StyledGroup):
  def invoke(self, ctx: click.Context) -> object:
    ctx.ensure_object(dict)["_help_requested"] = any(a in ctx.help_option_names for a in ctx.args)
    return super().invoke(ctx)


@click.group(cls=_CliGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name=__app_name__)
@click.option(
  "-u",
  "--user",
  "flag_user",
  default=None,
  help="Set target non-root user (overrides config).",
)
@click.pass_context
def cli(click_ctx: click.Context, flag_user: str | None) -> None:
  """Manage system files, packages, units, and dotfiles declaratively."""
  click_ctx.ensure_object(dict)
  if click_ctx.invoked_subcommand is None or click_ctx.obj.get("_help_requested"):
    return
  if os.geteuid() != 0:
    raise ConfigError(f"Permission denied: {__app_name__} requires root. Run with sudo.")

  if click_ctx.invoked_subcommand == "init":
    user = _resolve_user(flag_user)
    repo_layout, repo_state, repo_manifest = None, None, None
  else:
    try:
      repo_root = state.load_state().repo_path
      tmp_layout = layout.RepoLayout(root=repo_root, user="root", user_home="/root")
      repo_manifest = manifest.load_manifest(tmp_layout)
    except TruedError:
      repo_manifest = None
    manifest_user = repo_manifest.config.get("default_user") if repo_manifest else None
    user = _resolve_user(flag_user, manifest_user)
    repo_layout, repo_state = _require_repo(user)

  click_ctx.obj["layout"] = repo_layout
  click_ctx.obj["state"] = repo_state
  click_ctx.obj["manifest"] = repo_manifest
  click_ctx.obj["user"] = user


cli.add_command(apply_cmd, name="apply")
cli.add_command(cleanup_cmd, name="cleanup")
cli.add_command(init_cmd, name="init")
cli.add_command(pull_cmd, name="pull")
cli.add_command(save_cmd, name="save")


def main() -> None:
  """Run the CLI with error handling."""
  try:
    cli(standalone_mode=True)
  except TruedError as exc:
    ui.error(str(exc))
    sys.exit(exc.exit_code)
  except Exception as exc:
    ui.trace(exc)
    sys.exit(1)


if __name__ == "__main__":
  main()
