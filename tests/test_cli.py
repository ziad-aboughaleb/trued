"""Tests for trued.cli."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner

from trued import __app_name__, __version__
from trued import cli as cli_mod
from trued.common import paths, state, ui
from trued.common.errors import RepoError, StateError, TruedError


@pytest.fixture(autouse=True)
def _as_root(monkeypatch: pytest.MonkeyPatch) -> None:
  """Default to root so existing tests exercise normal CLI behavior."""
  monkeypatch.setattr(os, "geteuid", lambda: 0)


def _make_valid_repo(root: Path) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=root.resolve())
  for d in layout.required_paths:
    d.mkdir(parents=True, exist_ok=True)
  return layout


def _add_dummy_command(monkeypatch: pytest.MonkeyPatch, name: str = "dummy") -> list[dict[str, object]]:
  """Temporarily attach a dummy subcommand to cli_mod.cli to test the repo guard."""
  captured: list[dict[str, object]] = []

  @click.command(name=name)
  @click.pass_context
  def dummy(ctx: click.Context) -> None:
    captured.append(dict(ctx.obj or {}))

  monkeypatch.setitem(cli_mod.cli.commands, name, dummy)
  return captured


# --- Help, version, and bare invocation ---


@pytest.mark.parametrize("args", [["--help"], ["-h"], ["--version"], ["-v"]])
def test_cli_meta_flags_work_without_root_or_state(
  args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing_pointer")
  res = CliRunner().invoke(cli_mod.cli, args)
  assert res.exit_code == 0
  if "v" in args[0]:
    assert __app_name__ in res.output
    assert __version__ in res.output
  else:
    assert "Usage:" in res.output


def test_cli_bare_invocation_succeeds_without_root_or_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing_pointer")
  res = CliRunner().invoke(cli_mod.cli, [])
  assert res.exit_code in {0, 2}


# --- Root privilege guard ---


def test_cli_rejects_non_root_for_init(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  with pytest.raises(TruedError, match="requires root privileges"):
    CliRunner().invoke(cli_mod.cli, ["init", "/tmp/some-repo"], catch_exceptions=False)

  mock_save.assert_not_called()


def test_cli_rejects_non_root_for_other_subcommands_before_repo_check(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing_pointer")
  mock_load = MagicMock()
  monkeypatch.setattr(state, "load_repo_path", mock_load)
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(TruedError, match="requires root privileges"):
    CliRunner().invoke(cli_mod.cli, ["dummy"], catch_exceptions=False)

  assert captured == []
  mock_load.assert_not_called()


def test_cli_allows_non_root_with_dry_run_for_init(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "does_not_exist")
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)
  target = tmp_path / "dry_repo"

  res = CliRunner().invoke(cli_mod.cli, ["--dry-run", "init", str(target)])

  assert res.exit_code == 0
  assert not target.exists()
  mock_save.assert_not_called()


def test_cli_allows_non_root_with_dry_run_for_other_subcommands(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  pointer = tmp_path / "repo_path"
  repo = _make_valid_repo(tmp_path / "repo")
  pointer.write_text(str(repo.root))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: repo.root)

  captured = _add_dummy_command(monkeypatch)
  res = CliRunner().invoke(cli_mod.cli, ["--dry-run", "dummy"])

  assert res.exit_code == 0
  assert captured == [{"dry_run": True, "layout": repo}]


def test_cli_non_root_dry_run_still_enforces_repo_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing")
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(RepoError, match="State file not found"):
    CliRunner().invoke(cli_mod.cli, ["--dry-run", "dummy"], catch_exceptions=False)

  assert captured == []


# --- --dry-run propagation ---


def test_cli_sets_dry_run_false_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer = tmp_path / "repo_path"
  repo = _make_valid_repo(tmp_path / "repo")
  pointer.write_text(str(repo.root))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: repo.root)

  captured = _add_dummy_command(monkeypatch)
  res = CliRunner().invoke(cli_mod.cli, ["dummy"])

  assert res.exit_code == 0
  assert captured == [{"dry_run": False, "layout": repo}]


def test_cli_sets_dry_run_true_and_passes_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer = tmp_path / "repo_path"
  repo = _make_valid_repo(tmp_path / "repo")
  pointer.write_text(str(repo.root))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: repo.root)

  captured = _add_dummy_command(monkeypatch)
  res = CliRunner().invoke(cli_mod.cli, ["--dry-run", "dummy"])

  assert res.exit_code == 0
  assert captured == [{"dry_run": True, "layout": repo}]


# --- init bypasses the repo guard ---


def test_cli_init_bypasses_missing_state_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "does_not_exist")
  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)
  target = tmp_path / "new_repo"

  res = CliRunner().invoke(cli_mod.cli, ["init", str(target)])

  assert res.exit_code == 0
  assert saved == [target.resolve()]


def test_cli_init_respects_dry_run_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "does_not_exist")
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)
  target = tmp_path / "dry_repo"

  res = CliRunner().invoke(cli_mod.cli, ["--dry-run", "init", str(target)])

  assert res.exit_code == 0
  assert not target.exists()
  mock_save.assert_not_called()


# --- _require_repo / state guard edge cases ---


def test_cli_guard_fails_when_state_file_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  missing = tmp_path / "missing_repo_path"
  monkeypatch.setattr(state, "REPO_POINTER", missing)
  mock_warn = MagicMock()
  mock_info = MagicMock()
  monkeypatch.setattr(ui, "warn", mock_warn)
  monkeypatch.setattr(ui, "info", mock_info)
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(RepoError, match="State file not found"):
    CliRunner().invoke(cli_mod.cli, ["dummy"], catch_exceptions=False)

  assert captured == []
  mock_warn.assert_called_once_with("No repository initialized yet.")
  mock_info.assert_called_once_with("Run: trued init <path>")


def test_cli_guard_fails_when_state_file_corrupt_or_unreadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer = tmp_path / "repo_path"
  pointer.write_text("garbage")
  monkeypatch.setattr(state, "REPO_POINTER", pointer)

  def fail_load() -> Path:
    raise StateError("corrupt state")

  monkeypatch.setattr(state, "load_repo_path", fail_load)
  mock_warn = MagicMock()
  mock_info = MagicMock()
  monkeypatch.setattr(ui, "warn", mock_warn)
  monkeypatch.setattr(ui, "info", mock_info)
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(RepoError, match="corrupt state"):
    CliRunner().invoke(cli_mod.cli, ["dummy"], catch_exceptions=False)

  assert captured == []
  mock_warn.assert_called_once_with("Repository state file is invalid or unreadable.")
  mock_info.assert_called_once_with("Run: trued init <path>")


def test_cli_guard_fails_when_repo_path_deleted_after_init(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer = tmp_path / "repo_path"
  gone = tmp_path / "deleted_repo"
  pointer.write_text(str(gone))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: gone)
  mock_warn = MagicMock()
  mock_info = MagicMock()
  monkeypatch.setattr(ui, "warn", mock_warn)
  monkeypatch.setattr(ui, "info", mock_info)
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(RepoError, match="Invalid repository"):
    CliRunner().invoke(cli_mod.cli, ["dummy"], catch_exceptions=False)

  assert captured == []
  mock_warn.assert_called_once_with(f"Repository at {gone} is missing or incomplete.")
  mock_info.assert_called_once_with(f"Run: trued init {gone}")


def test_cli_guard_fails_when_repo_layout_incomplete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer = tmp_path / "repo_path"
  repo = tmp_path / "partial_repo"
  repo.mkdir()
  pointer.write_text(str(repo))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: repo)
  captured = _add_dummy_command(monkeypatch)

  with pytest.raises(RepoError, match="Invalid repository"):
    CliRunner().invoke(cli_mod.cli, ["dummy"], catch_exceptions=False)

  assert captured == []


# --- main() centralized error handling ---


def test_main_catches_trued_error_and_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
  def fail_cli(*args: object, **kwargs: object) -> None:
    raise TruedError("something broke")

  mock_error = MagicMock()
  monkeypatch.setattr(cli_mod, "cli", fail_cli)
  monkeypatch.setattr(ui, "error", mock_error)

  with pytest.raises(SystemExit) as exc_info:
    cli_mod.main()

  assert exc_info.value.code == 1
  mock_error.assert_called_once_with("something broke")


def test_main_does_not_swallow_unexpected_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
  def boom(*args: object, **kwargs: object) -> None:
    raise RuntimeError("unexpected bug")

  monkeypatch.setattr(cli_mod, "cli", boom)

  with pytest.raises(RuntimeError, match="unexpected bug"):
    cli_mod.main()
