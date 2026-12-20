"""Subprocess runner with explicit dry-run, sudo, and error handling."""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from trued.common import ui
from trued.common.errors import CommandError


def run(
  cmd: Sequence[str],
  *,
  sudo: bool = False,
  dry_run: bool = False,
  capture: bool = False,
  check: bool = True,
  cwd: Path | None = None,
  env: Mapping[str, str] | None = None,
  timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
  """Execute a command with optional sudo, dry-run logging, and error wrapping."""
  if not cmd or not cmd[0]:
    raise CommandError("Cannot execute an empty command")

  full_cmd = list(cmd)
  if sudo and os.geteuid() != 0:
    full_cmd = ["sudo", "--", *full_cmd]

  if dry_run:
    ui.step("run", shlex.join(full_cmd), dry_run=True)
    return subprocess.CompletedProcess(full_cmd, 0, stdout="", stderr="")

  try:
    result = subprocess.run(
      full_cmd,
      cwd=cwd,
      env=env,
      text=True,
      capture_output=capture,
      timeout=timeout,
      check=False,
    )
  except FileNotFoundError as exc:
    raise CommandError(f"Command not found: {full_cmd[0]}") from exc
  except PermissionError as exc:
    raise CommandError(f"Permission denied: {full_cmd[0]}") from exc
  except subprocess.TimeoutExpired as exc:
    raise CommandError(f"Command timed out after {timeout}s: {shlex.join(full_cmd)}") from exc
  except OSError as exc:
    raise CommandError(f"Failed to run {full_cmd[0]}: {exc}") from exc

  if check and result.returncode != 0:
    detail = (result.stderr or result.stdout or "").strip() if capture else ""
    msg = f"Command failed ({result.returncode}): {shlex.join(full_cmd)}"
    if detail:
      msg = f"{msg}\n{detail}"
    raise CommandError(msg)

  return result
