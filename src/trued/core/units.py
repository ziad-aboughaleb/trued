"""Systemd unit management helpers for system and user units."""

from __future__ import annotations

from trued.common import runner, ui
from trued.common.errors import CommandError


def _base_cmd(user: str | None = None) -> list[str]:
  if user:
    return ["systemctl", "--user", "-M", f"{user}@"]
  return ["systemctl"]


def _run_lines(cmd: list[str]) -> set[str]:
  """Run a command and return non-empty stripped stdout lines, or empty set on failure."""
  try:
    result = runner.run(cmd, capture=True, check=False)
  except CommandError:
    return set()
  if result.returncode != 0:
    return set()
  return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def list_enabled(user: str | None = None) -> set[str]:
  """Return enabled systemd unit names for system or target user."""
  cmd = [*_base_cmd(user), "list-unit-files", "--state=enabled", "--no-legend", "--plain"]
  return {line.split()[0] for line in _run_lines(cmd)}


def diff(declared: list[str] | set[str], user: str | None = None) -> tuple[list[str], list[str]]:
  """Return sorted (to_enable, to_disable) compared against currently enabled units."""
  enabled = list_enabled(user)
  wanted = set(declared)
  return sorted(wanted - enabled), sorted(enabled - wanted)


def enable(
  units: list[str] | set[str],
  *,
  user: str | None = None,
  now: bool = False,
  dry_run: bool = False,
) -> None:
  """Enable missing units for system or target user."""
  to_enable = sorted(set(units) - list_enabled(user))
  if not to_enable:
    scope = f"user ({user})" if user else "system"
    ui.info(f"All declared {scope} units are already enabled.")
    return

  flags = ["enable", "--now"] if now else ["enable"]
  cmd = [*_base_cmd(user), *flags, *to_enable]
  if dry_run:
    ui.step("enable", f"{' '.join(to_enable)}", dry_run=True)
  else:
    ui.step("enable", f"{len(to_enable)} unit(s)")
    runner.run(cmd, check=True)


def disable(
  units: list[str] | set[str],
  *,
  user: str | None = None,
  now: bool = False,
  dry_run: bool = False,
) -> None:
  """Disable units for system or target user."""
  to_disable = sorted(set(units) & list_enabled(user))
  if not to_disable:
    return

  flags = ["disable", "--now"] if now else ["disable"]
  cmd = [*_base_cmd(user), *flags, *to_disable]
  if dry_run:
    ui.step("disable", f"{' '.join(to_disable)}", dry_run=True)
  else:
    ui.step("disable", f"{len(to_disable)} unit(s)")
    runner.run(cmd, check=True)
