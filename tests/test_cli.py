"""Adversarial tests for trued.cli."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued import __app_name__, __version__
from trued import cli as _mod
from trued.common import errors as _err_mod
from trued.core import state as _state_mod

CONTRACT = SimpleNamespace(
  cli=_mod.cli,
  main=_mod.main,
  TruedError=_err_mod.TruedError,
  PrivilegeError=_err_mod.PrivilegeError,
  RepoError=_err_mod.RepoError,
)


@pytest.fixture
def isolated_cli_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
  state_dir = tmp_path / "var_lib_trued"
  state_file = state_dir / "state.json"
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setattr(_state_mod, "STATE_DIR", state_dir)
  monkeypatch.setattr(_state_mod, "STATE_FILE", state_file)
  monkeypatch.setenv("HOME", str(fake_home))
  monkeypatch.delenv("SUDO_UID", raising=False)
  monkeypatch.delenv("SUDO_GID", raising=False)

  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache: list[object] = []

  class FakeHandle:
    def __init__(self, _root: str, _dbpath: str) -> None:
      pass

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)
  return state_dir, state_file, fake_home


def test_version_and_help_succeed_without_root(
  isolated_cli_state: tuple[Path, Path, Path],
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  runner = CliRunner()

  res_ver = runner.invoke(CONTRACT.cli, ["--version"])
  assert res_ver.exit_code == 0
  assert __app_name__ in res_ver.output
  assert __version__ in res_ver.output

  res_help = runner.invoke(CONTRACT.cli, ["-h"])
  assert res_help.exit_code == 0
  for cmd_name in ("init", "cleanup", "save", "pull", "apply"):
    assert cmd_name in res_help.output


@pytest.mark.parametrize("subcmd", ["init", "cleanup", "save", "pull", "apply"])
def test_subcommands_require_root_privilege(
  isolated_cli_state: tuple[Path, Path, Path],
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
  subcmd: str,
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  args = [subcmd, str(tmp_path / "arg")] if subcmd in ("init", "pull") else [subcmd]
  res = CliRunner().invoke(CONTRACT.cli, args)
  assert res.exit_code != 0
  assert isinstance(res.exception, CONTRACT.PrivilegeError)


def test_root_missing_or_corrupt_or_incomplete_repo_raises_repo_error(
  isolated_cli_state: tuple[Path, Path, Path],
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
) -> None:
  state_dir, state_file, _ = isolated_cli_state
  monkeypatch.setattr(os, "geteuid", lambda: 0)
  runner = CliRunner()

  # 1. Missing state file
  res_missing = runner.invoke(CONTRACT.cli, ["cleanup", "--dry-run"])
  assert isinstance(res_missing.exception, CONTRACT.RepoError)

  # 2. Corrupt JSON in state file
  state_dir.mkdir(parents=True)
  state_file.write_text("{corrupt")
  res_corrupt = runner.invoke(CONTRACT.cli, ["cleanup", "--dry-run"])
  assert isinstance(res_corrupt.exception, CONTRACT.RepoError)

  # 3. Valid JSON pointing to incomplete repo
  incomplete = tmp_path / "incomplete"
  incomplete.mkdir()
  state_file.write_text(json.dumps({"repo_path": str(incomplete)}))
  res_incomplete = runner.invoke(CONTRACT.cli, ["cleanup", "--dry-run"])
  assert isinstance(res_incomplete.exception, CONTRACT.RepoError)


def test_init_and_cleanup_end_to_end_syncs_state(
  isolated_cli_state: tuple[Path, Path, Path],
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
) -> None:
  _, state_file, _ = isolated_cli_state
  monkeypatch.setattr(os, "geteuid", lambda: 0)
  repo = tmp_path / "my_repo"
  runner = CliRunner()

  res_init = runner.invoke(CONTRACT.cli, ["init", str(repo)])
  assert res_init.exit_code == 0
  assert state_file.is_file()

  # Add a tracked file under repo/files/tmp/... and verify cleanup syncs it via cli callbacks
  tracked = tmp_path / "tracked.conf"
  tracked.write_text("ok")
  repo_tracked = repo / "files" / tracked.relative_to("/")
  repo_tracked.parent.mkdir(parents=True)
  repo_tracked.write_text("ok")

  res_clean = runner.invoke(CONTRACT.cli, ["cleanup", "--dry-run"])
  assert res_clean.exit_code == 0
  saved = json.loads(state_file.read_text())
  assert str(tracked) in saved["files"]


def test_main_handles_trued_error_unexpected_exception_and_clean_exit(
  monkeypatch: pytest.MonkeyPatch,
  capsys: pytest.CaptureFixture[str],
) -> None:
  import sys

  monkeypatch.setattr(sys, "argv", ["trued", "cleanup"])
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  with pytest.raises(SystemExit) as exc_trued:
    CONTRACT.main()
  assert exc_trued.value.code == 1
  assert capsys.readouterr().err.strip()

  def broken_geteuid() -> int:
    raise RuntimeError("boom")

  monkeypatch.setattr(os, "geteuid", broken_geteuid)
  with pytest.raises(SystemExit) as exc_runtime:
    CONTRACT.main()
  assert exc_runtime.value.code == 1
  assert "RuntimeError: boom" in capsys.readouterr().err

  monkeypatch.setattr(sys, "argv", ["trued", "--help"])
  with pytest.raises(SystemExit) as exc_ok:
    CONTRACT.main()
  assert exc_ok.value.code == 0
