"""Adversarial pytest suite for trued.common.runner."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from trued.common import runner as runner_module
from trued.common import ui
from trued.common.errors import CommandError

# Single binding point for the subprocess contract under test.
RUN_CMD = runner_module.run


def _snapshot_env(env: dict[str, str] | None) -> dict[str, str] | None:
  return None if env is None else dict(env)


class _CommandSequence(Sequence[str]):
  """Custom Sequence[str] implementation (neither list nor tuple)."""

  def __init__(self, *items: str) -> None:
    self._items = items

  def __getitem__(self, index: int) -> str:
    return self._items[index]

  def __len__(self) -> int:
    return len(self._items)


@pytest.mark.parametrize(
  "bad_cmd",
  [
    [],
    (),
    _CommandSequence(),
    [""],
    ("", "--flag"),
    _CommandSequence("", "--flag"),
  ],
)
def test_empty_or_blank_command_rejected_before_execution(
  bad_cmd: Sequence[str], monkeypatch: pytest.MonkeyPatch
) -> None:
  run_mock = MagicMock()
  monkeypatch.setattr(subprocess, "run", run_mock)

  with pytest.raises(CommandError):
    RUN_CMD(bad_cmd)

  run_mock.assert_not_called()


def test_dry_run_logs_and_does_not_execute_or_mutate_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
  run_mock = MagicMock()
  step_mock = MagicMock()
  monkeypatch.setattr(subprocess, "run", run_mock)
  monkeypatch.setattr(ui, "step", step_mock)
  monkeypatch.setattr(os, "geteuid", lambda: 1000)

  raw_cmd = ("systemctl", "restart", "docker")
  env_in = {"FOO": "bar"}
  env_snap = _snapshot_env(env_in)

  proc = RUN_CMD(raw_cmd, sudo=True, dry_run=True, env=env_in)

  run_mock.assert_not_called()
  step_mock.assert_called_once()
  assert proc.returncode == 0
  assert proc.stdout == ""
  assert proc.stderr == ""
  assert proc.args == ["sudo", "--", "systemctl", "restart", "docker"]
  assert env_in == env_snap


def test_sudo_wrapping_respects_euid(monkeypatch: pytest.MonkeyPatch) -> None:
  seen_cmds: list[list[str]] = []

  def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    seen_cmds.append(list(cmd))
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", _fake_run)

  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  RUN_CMD(["apt-get", "update"], sudo=True)
  assert seen_cmds[-1] == ["sudo", "--", "apt-get", "update"]

  monkeypatch.setattr(os, "geteuid", lambda: 0)
  RUN_CMD(["apt-get", "update"], sudo=True)
  assert seen_cmds[-1] == ["apt-get", "update"]


def test_tuple_and_custom_sequence_inputs_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
  seen_cmds: list[list[str]] = []

  def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    seen_cmds.append(list(cmd))
    return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

  monkeypatch.setattr(subprocess, "run", _fake_run)

  tuple_proc = RUN_CMD(("echo", "hi"), capture=True)
  seq_proc = RUN_CMD(_CommandSequence("printf", "%s", "ok"), capture=True)

  assert tuple_proc.stdout == seq_proc.stdout == "ok"
  assert seen_cmds == [["echo", "hi"], ["printf", "%s", "ok"]]


def test_check_false_returns_nonzero_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(
    subprocess,
    "run",
    lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 42, stdout="out", stderr="err"),
  )

  proc = RUN_CMD(["false"], check=False, capture=True)
  assert proc.returncode == 42
  assert proc.stdout == "out"
  assert proc.stderr == "err"


def test_check_true_raises_command_error_with_captured_detail(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(
    subprocess,
    "run",
    lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 2, stdout="fallback-out", stderr="denied\n"),
  )

  with pytest.raises(CommandError) as exc_info:
    RUN_CMD(["cmd", "arg"], check=True, capture=True)

  msg = str(exc_info.value)
  assert "2" in msg
  assert "denied" in msg

  monkeypatch.setattr(
    subprocess,
    "run",
    lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="only-out", stderr=""),
  )
  with pytest.raises(CommandError) as exc_stdout:
    RUN_CMD(["cmd"], check=True, capture=True)
  assert "only-out" in str(exc_stdout.value)

  monkeypatch.setattr(
    subprocess,
    "run",
    lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="hidden", stderr="hidden"),
  )
  with pytest.raises(CommandError) as exc_uncaptured:
    RUN_CMD(["cmd"], check=True, capture=False)
  assert "hidden" not in str(exc_uncaptured.value)


@pytest.mark.parametrize(
  "os_exc",
  [
    FileNotFoundError("missing"),
    PermissionError("eacces"),
    subprocess.TimeoutExpired(cmd=["sleep", "10"], timeout=0.5),
    OSError("eio"),
  ],
)
def test_subprocess_failures_wrap_in_command_error(os_exc: BaseException, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(subprocess, "run", MagicMock(side_effect=os_exc))

  with pytest.raises(CommandError):
    RUN_CMD(["sleep", "10"], timeout=0.5)


def test_forwarding_cwd_env_and_timeout_and_idempotent_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  captured_kwargs: list[dict[str, object]] = []

  def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    captured_kwargs.append({"cmd": list(cmd), **kwargs})
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", _fake_run)
  workdir = tmp_path / "work"
  workdir.mkdir()
  env = {"PATH": "/usr/bin", "LANG": "C.UTF-8"}

  r1 = RUN_CMD(["pwd"], cwd=workdir, env=env, timeout=3.0, capture=True)
  r2 = RUN_CMD(["pwd"], cwd=workdir, env=env, timeout=3.0, capture=True)

  assert r1.returncode == r2.returncode == 0
  assert len(captured_kwargs) == 2
  for call in captured_kwargs:
    assert call["cwd"] == workdir
    assert call["env"] == env
    assert call["timeout"] == 3.0
    assert call["capture_output"] is True
    assert call["text"] is True
    assert call["check"] is False
