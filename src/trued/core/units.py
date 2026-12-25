"""Systemd unit management helpers for system and global /etc/systemd/user units."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from trued.common import runner, ui
from trued.common.errors import CommandError

Scope = Literal["system", "user"]


def _base_cmd(scope: Scope = "system") -> list[str]:
  if scope == "user":
    return ["systemctl", "--global"]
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


def list_enabled(scope: Scope = "system") -> set[str]:
  """Return enabled systemd unit names for system or global /etc/systemd/user units."""
  cmd = [*_base_cmd(scope), "list-unit-files", "--state=enabled", "--no-legend", "--plain"]
  return {line.split()[0] for line in _run_lines(cmd)}


def diff(declared: Iterable[str], scope: Scope = "system") -> tuple[list[str], list[str]]:
  """Return sorted (to_enable, to_disable) compared against currently enabled units."""
  enabled = list_enabled(scope)
  wanted = set(declared)
  return sorted(wanted - enabled), sorted(enabled - wanted)


def enable(
  units: Iterable[str],
  *,
  scope: Scope = "system",
  now: bool = False,
  dry_run: bool = False,
) -> None:
  """Enable missing units for system or global /etc/systemd/user scope."""
  to_enable = sorted(set(units) - list_enabled(scope))
  if not to_enable:
    ui.info(f"All declared {scope} units are already enabled.")
    return

  flags = ["enable", "--now"] if (now and scope == "system") else ["enable"]
  cmd = [*_base_cmd(scope), *flags, *to_enable]
  if dry_run:
    ui.step("enable", " ".join(to_enable), dry_run=True)
  else:
    ui.step("enable", f"{len(to_enable)} unit(s)")
    runner.run(cmd, check=True)


def disable(
  units: Iterable[str],
  *,
  scope: Scope = "system",
  now: bool = False,
  dry_run: bool = False,
) -> None:
  """Disable units for system or global /etc/systemd/user scope."""
  to_disable = sorted(set(units) & list_enabled(scope))
  if not to_disable:
    return

  flags = ["disable", "--now"] if (now and scope == "system") else ["disable"]
  cmd = [*_base_cmd(scope), *flags, *to_disable]
  if dry_run:
    ui.step("disable", " ".join(to_disable), dry_run=True)
  else:
    ui.step("disable", f"{len(to_disable)} unit(s)")
    runner.run(cmd, check=True)
