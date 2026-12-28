"""Run subprocesses with dry-run support and privilege dropping."""

from __future__ import annotations

import os
import pwd
import shlex
import subprocess
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, TypeVar, cast

from trued.lib import ui
from trued.lib.errors import CommandError

T = TypeVar("T")
_LOG_LOCK = threading.Lock()


def _build_env(
  base_env: Mapping[str, str] | None,
  pw: pwd.struct_passwd | None,
) -> dict[str, str] | None:
  """Build child environment with updated identity vars when dropping privileges."""
  if pw is None:
    return dict(base_env) if base_env is not None else None

  env = dict(base_env if base_env is not None else os.environ)
  env["HOME"] = pw.pw_dir
  env["USER"] = pw.pw_name
  env["LOGNAME"] = pw.pw_name
  return env


def run(
  cmd: Sequence[str],
  *,
  dry_run: bool = False,
  capture: bool = False,
  check: bool = True,
  cwd: str | None = None,
  env: Mapping[str, str] | None = None,
  timeout: float | None = None,
  user: str | None = None,
) -> subprocess.CompletedProcess[str]:
  """Run a subprocess with optional dry-run, user drop, and timeout."""
  if not cmd or not cmd[0]:
    raise CommandError("Command failed: empty command.")

  full_cmd = list(cmd)
  if dry_run:
    prefix = f"(as {user}) " if user else ""
    with _LOG_LOCK:
      ui.step("run", f"{prefix}{shlex.join(full_cmd)}", dry_run=True)
    return subprocess.CompletedProcess(full_cmd, 0, stdout="", stderr="")

  pw: pwd.struct_passwd | None = None
  drop_kwargs: dict[str, Any] = {}
  if user is not None:
    try:
      pw = pwd.getpwnam(user)
    except KeyError as exc:
      raise CommandError(f"Command failed: user {user!r} does not exist.") from exc
    drop_kwargs = {
      "user": pw.pw_uid,
      "group": pw.pw_gid,
      "extra_groups": os.getgrouplist(pw.pw_name, pw.pw_gid),
    }

  try:
    result = subprocess.run(
      full_cmd,
      cwd=cwd,
      env=_build_env(env, pw),
      text=True,
      capture_output=capture,
      timeout=timeout,
      check=False,
      **drop_kwargs,
    )
  except FileNotFoundError as exc:
    raise CommandError(f"Command not found: {full_cmd[0]}.") from exc
  except PermissionError as exc:
    raise CommandError(f"Permission denied: {full_cmd[0]}.") from exc
  except subprocess.TimeoutExpired as exc:
    raise CommandError(f"Command timed out after {timeout}s: {shlex.join(full_cmd)}.") from exc
  except OSError as exc:
    raise CommandError(f"Failed to run {full_cmd[0]}: {exc}") from exc

  if check and result.returncode != 0:
    msg = f"Command failed (exit {result.returncode}): {shlex.join(full_cmd)}."
    if capture and (detail := (result.stderr or result.stdout or "").strip()):
      msg = f"{msg}\n{detail}"
    raise CommandError(msg)

  return result


def run_many(
  tasks: Sequence[Callable[[], T]],
  *,
  max_workers: int | None = None,
) -> list[T]:
  """Run zero-arg callables concurrently in input order."""
  if not tasks:
    return []
  if max_workers is not None and max_workers < 1:
    raise CommandError(f"Invalid max_workers: expected >= 1, got {max_workers}.")

  results: list[T | None] = [None] * len(tasks)
  with ThreadPoolExecutor(max_workers=max_workers) as pool:
    future_to_idx = {pool.submit(task): i for i, task in enumerate(tasks)}
    for future in as_completed(future_to_idx):
      idx = future_to_idx[future]
      try:
        results[idx] = future.result()
      except Exception:
        for f in future_to_idx:
          f.cancel()
        raise

  return cast(list[T], results)
