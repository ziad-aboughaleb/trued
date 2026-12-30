"""Adversarial tests for trued.cli."""

from __future__ import annotations

import os
import pwd
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from trued import cli as cli_mod
from trued.lib import state
from trued.lib.errors import ConfigError


class TestCliRootAndUserResolution:
  def test_help_and_version_succeed_without_root(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    runner = CliRunner()

    monkeypatch.setattr(sys, "argv", ["trued", "--help"])
    res_help = runner.invoke(cli_mod.cli, ["--help"])
    assert res_help.exit_code == 0
    assert "Commands" in res_help.output

    monkeypatch.setattr(sys, "argv", ["trued", "-v"])
    res_ver = runner.invoke(cli_mod.cli, ["-v"])
    assert res_ver.exit_code == 0
    assert "trued" in res_ver.output

  def test_non_root_rejected_for_subcommands(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(sys, "argv", ["trued", "init", "/tmp/repo"])
    runner = CliRunner()
    res = runner.invoke(cli_mod.cli, ["init", "/tmp/repo"], catch_exceptions=True)
    assert isinstance(res.exception, ConfigError)
    assert "requires root" in str(res.exception)

  def test_sys_argv_dash_v_must_not_bypass_root_check_for_subcommand(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    # Adversarial: running under `pytest -v` puts `-v` in sys.argv[1:]
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(sys, "argv", ["pytest", "-v"])
    runner = CliRunner()
    res = runner.invoke(cli_mod.cli, ["init", str(tmp_path / "repo")], catch_exceptions=True)
    assert isinstance(res.exception, ConfigError)
    assert "requires root" in str(res.exception)

  def test_root_without_sudo_user_or_flag_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.delenv("SUDO_USER", raising=False)
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: pwd.struct_passwd(("root", "x", 0, 0, "", "/root", "/bin/bash")))
    monkeypatch.setattr(sys, "argv", ["trued", "init", "/tmp/repo"])

    runner = CliRunner()
    res = runner.invoke(cli_mod.cli, ["init", "/tmp/repo"], catch_exceptions=True)
    assert isinstance(res.exception, ConfigError)
    assert "Cannot resolve non-root user" in str(res.exception)

  def test_unknown_flag_user_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam", lambda name: (_ for _ in ()).throw(KeyError(name)))
    monkeypatch.setattr(sys, "argv", ["trued", "-u", "ghost", "init", "/tmp/repo"])

    runner = CliRunner()
    res = runner.invoke(cli_mod.cli, ["-u", "ghost", "init", "/tmp/repo"], catch_exceptions=True)
    assert isinstance(res.exception, ConfigError)
    assert "does not exist" in str(res.exception)

  def test_manifest_default_user_precedence_and_uninitialized_state_error(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_USER", "alice")
    monkeypatch.setattr(sys, "argv", ["trued", "save", "--dry-run"])

    runner = CliRunner()
    res_uninit = runner.invoke(cli_mod.cli, ["save", "--dry-run"], catch_exceptions=True)
    assert isinstance(res_uninit.exception, ConfigError)
    assert "no state found" in str(res_uninit.exception)

    monkeypatch.setenv("SUDO_USER", "root")

    # Now create a valid repo with default_user = "alice" in manifest and point state at it
    repo = tmp_path / "repo"
    (repo / "files").mkdir(parents=True)
    (repo / "home").mkdir(parents=True)
    (repo / "modules").mkdir(parents=True)
    (repo / "trued.toml").write_text('[config]\ndefault_user = "alice"\n', encoding="utf-8")
    (tmp_path / "home" / "alice").mkdir(parents=True)
    Path(state.STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
    Path(state.STATE_FILE).write_text(f'{{"repo_path": "{repo}"}}', encoding="utf-8")

    # SUDO_USER is root, but manifest default_user = "alice" resolves cleanly and runs pull --dry-run
    target = tmp_path / "sysfile.txt"
    target.write_text("hi", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["trued", "pull", "--dry-run", str(target)])
    res = runner.invoke(cli_mod.cli, ["pull", "--dry-run", str(target)], catch_exceptions=False)
    assert res.exit_code == 0
    assert "pull" in res.output

  def test_incomplete_repo_layout_raises_config_error(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_USER", "alice")
    repo = tmp_path / "broken_repo"
    (repo / "files").mkdir(parents=True)
    Path(state.STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
    Path(state.STATE_FILE).write_text(f'{{"repo_path": "{repo}"}}', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["trued", "save"])

    runner = CliRunner()
    res = runner.invoke(cli_mod.cli, ["save"], catch_exceptions=True)
    assert isinstance(res.exception, ConfigError)
    assert "incomplete layout" in str(res.exception)


class TestMainEntrypoint:
  def test_main_handles_trued_error_and_unexpected_exception(
    self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
  ) -> None:
    def _raise_trued(*a: object, **kw: object) -> None:
      raise ConfigError("bad config")

    monkeypatch.setattr(cli_mod, "cli", _raise_trued)
    with pytest.raises(SystemExit) as exc_info:
      cli_mod.main()
    assert exc_info.value.code == 1
    assert "bad config" in capsys.readouterr().err

    def _raise_unexpected(*a: object, **kw: object) -> None:
      raise RuntimeError("kaboom")

    monkeypatch.setattr(cli_mod, "cli", _raise_unexpected)
    with pytest.raises(SystemExit) as exc_info2:
      cli_mod.main()
    assert exc_info2.value.code == 1
    assert "RuntimeError: kaboom" in capsys.readouterr().err
