"""CLI entrypoint for trued."""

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
  """Resolve target user: --user flag > manifest default_user > SUDO_USER."""
  candidate = flag_user or manifest_user or os.environ.get("SUDO_USER") or pwd.getpwuid(os.geteuid()).pw_name
  if not isinstance(candidate, str) or not candidate or candidate == "root":
    raise ConfigError("Could not determine non-root target user. Pass -u/--user <name>.")
  try:
    pwd.getpwnam(candidate)
  except KeyError as exc:
    raise ConfigError(f"Target user does not exist: {candidate}") from exc
  return candidate


def _require_repo(user: str) -> tuple[layout.RepoLayout, state.RepoState]:
  """Load state, validate repo layout, and sync declared files."""
  try:
    repo_state = state.load_state()
  except ConfigError as exc:
    ui.warn("No initialized repository found (or state file is unreadable).")
    ui.info(f"Run: {__app_name__} init <path>")
    raise ConfigError(str(exc)) from exc

  repo_layout = layout.RepoLayout.from_user(root=repo_state.repo_path, user=user)
  if repo_layout.missing:
    ui.warn(f"Repository at {repo_state.repo_path} is missing or incomplete.")
    ui.info(f"Run: {__app_name__} init {repo_state.repo_path}")
    raise ConfigError(f"Invalid repository: {repo_state.repo_path}")

  state.sync_state(repo_layout)
  return repo_layout, state.load_state()


@click.group(cls=ui.StyledGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-v", "--version", prog_name=__app_name__)
@click.option(
  "-u",
  "--user",
  "flag_user",
  default=None,
  help="Target non-root user (overrides manifest and SUDO_USER).",
)
@click.pass_context
def cli(click_ctx: click.Context, flag_user: str | None) -> None:
  """Minimal, strict, drift-aware declarative system and dotfile manager."""
  click_ctx.ensure_object(dict)
  if click_ctx.invoked_subcommand is None:
    return
  if any(flag in sys.argv[1:] for flag in ("-h", "--help", "-v", "--version")):
    return
  if os.geteuid() != 0:
    raise ConfigError(f"{__app_name__} requires root privileges. Run with sudo.")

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
  """Run the CLI with centralized error handling."""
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
