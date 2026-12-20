"""Tests for trued.common.runner."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from trued.common import runner
from trued.common.errors import CommandError

# --- Input validation ---


@pytest.mark.parametrize("bad_cmd", [[], (), [""]])
def test_run_rejects_empty_command(bad_cmd: list[str] | tuple[str, ...]) -> None:
  with pytest.raises(CommandError, match="empty command"):
    runner.run(bad_cmd)


# --- Basic execution ---


def test_run_executes_command_with_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["echo", "hi"], 0, stdout="", stderr=""))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  res = runner.run(["echo", "hi"], cwd=tmp_path, env={"A": "1"}, timeout=5.0)
  assert res.returncode == 0
  mock_sub.assert_called_once_with(
    ["echo", "hi"],
    cwd=tmp_path,
    env={"A": "1"},
    text=True,
    capture_output=False,
    timeout=5.0,
    check=False,
  )


def test_run_captures_output(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["echo", "hi"], 0, stdout="hi\n", stderr=""))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  res = runner.run(["echo", "hi"], capture=True)
  assert res.stdout == "hi\n"
  assert mock_sub.call_args.kwargs["capture_output"] is True


# --- sudo handling ---


def test_run_sudo_prepends_when_non_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(runner.os, "geteuid", lambda: 1000)
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess([], 0, "", ""))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  runner.run(["systemctl", "restart", "sshd"], sudo=True)
  assert mock_sub.call_args.args[0] == ["sudo", "--", "systemctl", "restart", "sshd"]


def test_run_sudo_skipped_when_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(runner.os, "geteuid", lambda: 0)
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess([], 0, "", ""))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  runner.run(["systemctl", "restart", "sshd"], sudo=True)
  assert mock_sub.call_args.args[0] == ["systemctl", "restart", "sshd"]


# --- dry_run ---


def test_run_dry_run_skips_subprocess_and_logs(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(runner.os, "geteuid", lambda: 1000)
  mock_sub = MagicMock()
  mock_step = MagicMock()
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)
  monkeypatch.setattr(runner.ui, "step", mock_step)

  res = runner.run(["rm", "-rf", "/tmp/x y"], sudo=True, dry_run=True)
  mock_sub.assert_not_called()
  assert res.returncode == 0
  assert res.stdout == ""
  assert res.stderr == ""
  assert res.args == ["sudo", "--", "rm", "-rf", "/tmp/x y"]
  mock_step.assert_called_once_with("run", "sudo -- rm -rf '/tmp/x y'", dry_run=True)


# --- Non-zero exit handling ---


def test_run_nonzero_with_stderr_detail(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["false"], 2, stdout="out", stderr="  boom\n"))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  with pytest.raises(CommandError, match=r"Command failed \(2\): false\nboom"):
    runner.run(["false"], capture=True)


def test_run_nonzero_falls_back_to_stdout_when_stderr_empty(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["bad"], 1, stdout="  stdout err \n", stderr=""))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  with pytest.raises(CommandError, match=r"Command failed \(1\): bad\nstdout err"):
    runner.run(["bad"], capture=True)


def test_run_nonzero_without_capture_has_no_detail(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["bad"], 3, stdout="x", stderr="y"))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  with pytest.raises(CommandError) as exc_info:
    runner.run(["bad"], capture=False)
  assert str(exc_info.value) == "Command failed (3): bad"


def test_run_nonzero_ignored_when_check_false(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["bad"], 4, stdout="", stderr="err"))
  monkeypatch.setattr(runner.subprocess, "run", mock_sub)

  res = runner.run(["bad"], check=False, capture=True)
  assert res.returncode == 4
  assert res.stderr == "err"


# --- OS / subprocess exceptions ---


@pytest.mark.parametrize(
  ("exc", "expected_msg"),
  [
    (FileNotFoundError("no such file"), "Command not found: missing-bin"),
    (PermissionError("denied"), "Permission denied: missing-bin"),
    (subprocess.TimeoutExpired(["missing-bin"], 1.5), "Command timed out after 1.5s: missing-bin"),
    (OSError("exec format error"), "Failed to run missing-bin: exec format error"),
  ],
)
def test_run_wraps_subprocess_exceptions(monkeypatch: pytest.MonkeyPatch, exc: Exception, expected_msg: str) -> None:
  def fail(*args: object, **kwargs: object) -> None:
    raise exc

  monkeypatch.setattr(runner.subprocess, "run", fail)
  with pytest.raises(CommandError, match=expected_msg):
    runner.run(["missing-bin"], timeout=1.5)
