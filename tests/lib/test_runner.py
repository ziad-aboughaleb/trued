"""Adversarial tests for trued.lib.runner."""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
import time
from pathlib import Path

import pytest

from trued.lib import runner
from trued.lib.errors import CommandError


class TestRun:
  @pytest.mark.parametrize("bad_cmd", [[], [""]])
  def test_empty_command_raises_command_error(self, bad_cmd: list[str]) -> None:
    with pytest.raises(CommandError, match="empty command"):
      runner.run(bad_cmd)

  def test_dry_run_returns_zero_without_executing(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
      subprocess,
      "run",
      lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must not invoke subprocess.run")),
    )
    res = runner.run(["nonexistent-binary", "--flag"], dry_run=True, user="alice")
    assert res.returncode == 0
    assert res.stdout == ""
    assert res.stderr == ""

  def test_real_execution_capture_and_check_modes(self, tmp_path: Path) -> None:
    res = runner.run([sys.executable, "-c", "print('hello')"], capture=True)
    assert res.returncode == 0
    assert res.stdout.strip() == "hello"

    # check=False returns non-zero without raising
    res_fail = runner.run([sys.executable, "-c", "import sys; sys.exit(7)"], check=False)
    assert res_fail.returncode == 7

    # check=True with capture=True includes stderr/stdout detail
    with pytest.raises(CommandError, match="boom detail"):
      runner.run([sys.executable, "-c", "import sys; print('boom detail', file=sys.stderr); sys.exit(3)"], capture=True)

    # check=True with capture=False still raises with exit code
    with pytest.raises(CommandError, match="exit 4"):
      runner.run([sys.executable, "-c", "import sys; sys.exit(4)"], capture=False)

  def test_not_found_permission_denied_and_timeout(self, tmp_path: Path) -> None:
    with pytest.raises(CommandError, match="Command not found"):
      runner.run(["definitely_not_a_real_command_xyz_123"])

    non_exec = tmp_path / "noexec.sh"
    non_exec.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    non_exec.chmod(0o644)
    with pytest.raises(CommandError, match="Permission denied"):
      runner.run([str(non_exec)])

    with pytest.raises(CommandError, match="timed out"):
      runner.run([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.05)

  def test_user_privilege_drop_unknown_and_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pwd, "getpwnam", lambda name: (_ for _ in ()).throw(KeyError(name)))
    with pytest.raises(CommandError, match="does not exist"):
      runner.run(["true"], user="nobody_xyz")

    fake_pw = pwd.struct_passwd(("alice", "x", 1000, 1001, "", "/home/alice", "/bin/bash"))
    monkeypatch.setattr(pwd, "getpwnam", lambda name: fake_pw)
    monkeypatch.setattr(os, "getgrouplist", lambda user, gid: [1001, 998])

    captured_kwargs: dict[str, object] = {}

    def _fake_sub_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      captured_kwargs.update(kwargs)
      return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _fake_sub_run)
    runner.run(["id"], user="alice", env={"HOME": "/root", "CUSTOM": "1"})

    assert captured_kwargs["user"] == 1000
    assert captured_kwargs["group"] == 1001
    assert captured_kwargs["extra_groups"] == [1001, 998]
    env = captured_kwargs["env"]
    assert isinstance(env, dict)
    assert env["HOME"] == "/home/alice"
    assert env["USER"] == "alice"
    assert env["LOGNAME"] == "alice"
    assert env["CUSTOM"] == "1"


class TestRunMany:
  def test_empty_and_invalid_max_workers(self) -> None:
    assert runner.run_many([]) == []
    for bad in (0, -1):
      with pytest.raises(CommandError, match="max_workers"):
        runner.run_many([lambda: 1], max_workers=bad)

  def test_preserves_input_order_even_when_completion_order_differs(self) -> None:
    def _slow() -> str:
      time.sleep(0.04)
      return "first"

    def _fast() -> str:
      return "second"

    assert runner.run_many([_slow, _fast], max_workers=2) == ["first", "second"]

  def test_propagates_task_exception(self) -> None:
    def _boom() -> int:
      raise RuntimeError("task failed")

    with pytest.raises(RuntimeError, match="task failed"):
      runner.run_many([lambda: 1, _boom, lambda: 3], max_workers=2)
