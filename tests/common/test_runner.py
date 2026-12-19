"""Tests for trued.common.runner."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock

import pytest

from trued.common import runner, ui
from trued.common.context import ctx
from trued.common.errors import CommandError


@pytest.fixture(autouse=True)
def _reset_ctx() -> None:
  ctx.reset()


def test_run_executes_command(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["echo", "hi"], 0, stdout="hi\n", stderr=""))
  monkeypatch.setattr(subprocess, "run", mock_run)

  result = runner.run(["echo", "hi"], capture=True)
  assert result.returncode == 0
  assert result.stdout == "hi\n"
  mock_run.assert_called_once_with(
    ["echo", "hi"],
    cwd=None,
    env=None,
    text=True,
    capture_output=True,
    check=False,
  )


def test_run_sudo_prepends_when_non_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 1000)
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["sudo", "ls"], 0))
  monkeypatch.setattr(subprocess, "run", mock_run)

  runner.run(["ls"], sudo=True)
  assert mock_run.call_args.args[0] == ["sudo", "ls"]


def test_run_sudo_skipped_when_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 0)
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["ls"], 0))
  monkeypatch.setattr(subprocess, "run", mock_run)

  runner.run(["ls"], sudo=True)
  assert mock_run.call_args.args[0] == ["ls"]


def test_run_dry_run_skips_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_run = MagicMock()
  mock_step = MagicMock()
  monkeypatch.setattr(subprocess, "run", mock_run)
  monkeypatch.setattr(ui, "step", mock_step)

  ctx.configure(dry_run=True)
  result = runner.run(["systemctl", "enable", "docker"])

  assert result.returncode == 0
  mock_run.assert_not_called()
  mock_step.assert_called_once_with("run", "systemctl enable docker", dry_run=True)


def test_run_dry_run_explicit_override(monkeypatch: pytest.MonkeyPatch) -> None:
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["ls"], 0))
  monkeypatch.setattr(subprocess, "run", mock_run)

  ctx.configure(dry_run=True)
  runner.run(["ls"], dry_run=False)
  mock_run.assert_called_once()


def test_run_missing_command_raises_command_error(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(subprocess, "run", MagicMock(side_effect=FileNotFoundError))

  with pytest.raises(CommandError, match="Command not found: nonexistent"):
    runner.run(["nonexistent"])


def test_run_nonzero_exit_raises_with_capture_detail(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(
    subprocess,
    "run",
    MagicMock(return_value=subprocess.CompletedProcess(["false"], 1, stdout="", stderr="boom")),
  )

  with pytest.raises(CommandError, match="boom"):
    runner.run(["false"], capture=True)


def test_run_nonzero_exit_ignored_when_check_false(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(
    subprocess,
    "run",
    MagicMock(return_value=subprocess.CompletedProcess(["false"], 1)),
  )

  result = runner.run(["false"], check=False)
  assert result.returncode == 1
