from __future__ import annotations

import os
import pwd
import sys
from pathlib import Path

import click

from trued import __app_name__, __version__
from trued.commands.init import init_cmd
from trued.common import fs, layout, manifest, ui
from trued.common.errors import PrivilegeError, RepoError, StateError, TruedError
from trued.core import state


def _resolve_user(flag_user: str | None, repo_root: Path | None = None) -> str:
  """Resolve target user: --user flag > manifest default > SUDO_USER."""
  if flag_user:
    candidate = flag_user
  else:
    manifest_user = None
    if repo_root is not None:
      try:
        manifest_path = repo_root / f"{__app_name__}.toml"
        manifest_user = manifest.load_manifest(manifest_path).config.default_user
      except TruedError:
        manifest_user = None
    candidate = manifest_user or os.environ.get("SUDO_USER") or pwd.getpwuid(os.geteuid()).pw_name

  if not candidate or candidate == "root":
    raise PrivilegeError("Could not determine non-root target user. Pass -u/--user <name>.")
  try:
    pwd.getpwnam(candidate)
  except KeyError as exc:
    raise PrivilegeError(f"Target user does not exist: {candidate}") from exc
  return candidate


def _require_repo(user: str) -> tuple[layout.RepoLayout, state.RepoState]:
  """Verify state.json exists, loads, points to a valid repo, and syncs managed files."""
  if not fs.exists(state.STATE_FILE):
    ui.warn("No repository initialized yet.")
    ui.info("Run: trued init <path>")
    raise RepoError(f"State file not found: {state.STATE_FILE}")

  try:
    repo_state = state.load_state()
  except StateError as exc:
    ui.warn("Repository state file is invalid or unreadable.")
    ui.info("Run: trued init <path>")
    raise RepoError(str(exc)) from exc

  repo_layout = layout.RepoLayout.from_user(root=repo_state.repo_path, user=user)
  if repo_layout.missing:
    ui.warn(f"Repository at {repo_state.repo_path} is missing or incomplete.")
    ui.info(f"Run: trued init {repo_state.repo_path}")
    raise RepoError(f"Invalid repository: {repo_state.repo_path}")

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
    raise PrivilegeError("trued requires root privileges. Run with sudo.")

  if click_ctx.invoked_subcommand == "init":
    user = _resolve_user(flag_user)
    repo_layout, repo_state = None, None
  else:
    repo_root = None
    if fs.exists(state.STATE_FILE):
      try:
        repo_root = state.load_state().repo_path
      except StateError:
        repo_root = None
    user = _resolve_user(flag_user, repo_root)
    repo_layout, repo_state = _require_repo(user)

  click_ctx.obj["layout"] = repo_layout
  click_ctx.obj["state"] = repo_state
  click_ctx.obj["user"] = user


cli.add_command(init_cmd, name="init")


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
