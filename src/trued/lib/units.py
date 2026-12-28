"""Systemd unit management helpers for system and global /etc/systemd/user units."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from trued.lib import runner

Scope = Literal["system", "user"]


def _base_cmd(scope: Scope = "system") -> list[str]:
  return ["systemctl", "--global"] if scope == "user" else ["systemctl"]


def list_enabled(scope: Scope = "system") -> set[str]:
  """Return enabled systemd unit names for system or global /etc/systemd/user units."""
  cmd = [*_base_cmd(scope), "list-unit-files", "--state=enabled", "--no-legend", "--plain"]
  result = runner.run(cmd, capture=True, check=True)
  return {line.split()[0] for line in result.stdout.splitlines() if line.strip()}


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
    return

  flags = ["enable", "--now"] if (now and scope == "system") else ["enable"]
  runner.run([*_base_cmd(scope), *flags, *to_enable], dry_run=dry_run)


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
  runner.run([*_base_cmd(scope), *flags, *to_disable], dry_run=dry_run)
