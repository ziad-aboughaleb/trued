"""Subprocess runner with dry-run, sudo, and error handling."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from trued.common import ui
from trued.common.context import ctx
from trued.common.errors import CommandError


def run(
  cmd: Sequence[str],
  *,
  sudo: bool = False,
  dry_run: bool | None = None,
  capture: bool = False,
  check: bool = True,
  cwd: Path | None = None,
  env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
  """Execute a command with optional sudo, dry-run logging, and error wrapping."""
  effective_dry_run = ctx.dry_run if dry_run is None else dry_run
  full_cmd = list(cmd)
  if sudo and os.geteuid() != 0:
    full_cmd.insert(0, "sudo")

  if effective_dry_run:
    ui.step("run", " ".join(full_cmd), dry_run=True)
    return subprocess.CompletedProcess(full_cmd, 0, stdout="", stderr="")

  try:
    result = subprocess.run(
      full_cmd,
      cwd=cwd,
      env=env,
      text=True,
      capture_output=capture,
      check=False,
    )
  except FileNotFoundError as exc:
    raise CommandError(f"Command not found: {full_cmd[0]}") from exc

  if check and result.returncode != 0:
    detail = (result.stderr or result.stdout or "").strip() if capture else ""
    msg = f"Command failed ({result.returncode}): {' '.join(full_cmd)}"
    if detail:
      msg = f"{msg}\n{detail}"
    raise CommandError(msg)

  return result
