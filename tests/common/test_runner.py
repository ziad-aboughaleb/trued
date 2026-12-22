"""Adversarial tests for trued.common.runner."""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.common import runner as _mod

CONTRACT = SimpleNamespace(
  run=_mod.run,
  CommandError=_err_mod.CommandError,
)


@pytest.mark.parametrize(
  "empty_cmd",
  [
    pytest.param([], id="empty_list"),
    pytest.param((), id="empty_tuple"),
    pytest.param([""], id="empty_program"),
    pytest.param(["", "arg"], id="empty_program_with_arg"),
  ],
)
def test_empty_command_raises_command_error_even_on_dry_run(empty_cmd: list[str] | tuple[str, ...]) -> None:
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run(empty_cmd)
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run(empty_cmd, dry_run=True)


def test_dry_run_skips_execution_and_returns_zero(capsys: pytest.CaptureFixture[str]) -> None:
  cmd = ["definitely_missing_binary_trued_xyz", "--flag", "a b"]
  cmd_snapshot = list(cmd)
  res = CONTRACT.run(cmd, dry_run=True, check=True)
  assert cmd == cmd_snapshot  # input isolation
  assert res.returncode == 0
  assert res.stdout == ""
  assert res.stderr == ""
  assert "definitely_missing_binary_trued_xyz" in capsys.readouterr().out


def test_real_subprocess_capture_cwd_and_env(tmp_path: Path) -> None:
  env_arg = {"TRUED_TEST_VAR": "café🚀"}
  env_snapshot = dict(env_arg)
  res = CONTRACT.run(
    [
      sys.executable,
      "-c",
      "import os, pathlib; print(os.environ['TRUED_TEST_VAR']); print(pathlib.Path.cwd())",
    ],
    capture=True,
    cwd=tmp_path,
    env=env_arg,
  )
  assert env_arg == env_snapshot
  lines = res.stdout.strip().splitlines()
  assert lines[0] == "café🚀"
  assert Path(lines[1]) == tmp_path


def test_nonzero_exit_check_true_vs_false() -> None:
  fail_cmd = [sys.executable, "-c", "import sys; sys.stderr.write('bad\\n'); sys.exit(7)"]

  res = CONTRACT.run(fail_cmd, capture=True, check=False)
  assert res.returncode == 7
  assert "bad" in res.stderr

  with pytest.raises(CONTRACT.CommandError) as exc_info:
    CONTRACT.run(fail_cmd, capture=True, check=True)
  assert "bad" in str(exc_info.value)

  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run([sys.executable, "-c", "import sys; sys.exit(3)"], capture=False, check=True)


def test_missing_binary_raises_command_error() -> None:
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run(["nonexistent_executable_trued_99999"])


def test_permission_denied_raises_command_error(tmp_path: Path) -> None:
  script = tmp_path / "noexec.sh"
  script.write_text("#!/bin/sh\necho hi\n")
  script.chmod(0o644)
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run([str(script)])


def test_timeout_expired_raises_command_error() -> None:
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run([sys.executable, "-c", "import time; time.sleep(1)"], timeout=0.05)


@pytest.mark.parametrize(
  "exc_factory",
  [
    pytest.param(lambda: OSError("io failure"), id="os_error"),
    pytest.param(lambda: PermissionError("denied"), id="permission_error"),
    pytest.param(lambda: FileNotFoundError("gone"), id="file_not_found"),
    pytest.param(lambda: subprocess.TimeoutExpired(["x"], 1.0), id="timeout_expired"),
  ],
)
def test_os_boundaries_wrapped_as_command_error(
  monkeypatch: pytest.MonkeyPatch,
  exc_factory: object,
) -> None:
  def fake_run(*_args: object, **_kwargs: object) -> object:
    raise exc_factory()  # type: ignore[operator]

  monkeypatch.setattr(subprocess, "run", fake_run)
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run(["echo", "hi"])


def test_negative_timeout_raises_command_error() -> None:
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run([sys.executable, "-c", "pass"], timeout=-1.0)


@pytest.mark.parametrize(
  "bad_cmd",
  [
    pytest.param(None, id="none_cmd"),
    pytest.param(0, id="int_zero"),
    pytest.param(-1, id="negative_one"),
    pytest.param(sys.maxsize, id="sys_maxsize"),
    pytest.param(float("inf"), id="inf"),
    pytest.param(float("nan"), id="nan"),
    pytest.param((x for x in ["echo"]), id="single_pass_generator"),
  ],
)
def test_wrong_cmd_types_rejected(bad_cmd: object) -> None:
  with pytest.raises((CONTRACT.CommandError, TypeError)):
    CONTRACT.run(bad_cmd)  # type: ignore[arg-type]
  if isinstance(bad_cmd, float) and math.isnan(bad_cmd):
    assert math.isnan(bad_cmd)
