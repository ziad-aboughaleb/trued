"""Tests for trued.commands.init."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.cli import cli
from trued.common import state
from trued.common.context import ctx


@pytest.fixture(autouse=True)
def _reset_ctx() -> None:
  ctx.reset()


def test_init_creates_required_dirs_and_saves_pointer(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "my-repo"
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["init", str(repo_root)])

  assert result.exit_code == 0
  assert (repo_root / "files").is_dir()
  assert (repo_root / "modules").is_dir()
  assert (repo_root / "home").is_dir()
  mock_save.assert_called_once_with(repo_root.resolve())


def test_init_dry_run_makes_no_changes(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "my-repo"
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["--dry-run", "init", str(repo_root)])

  assert result.exit_code == 0
  assert not repo_root.exists()
  mock_save.assert_not_called()


def test_init_rejects_non_empty_dir(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "not-empty"
  repo_root.mkdir()
  (repo_root / "random.txt").write_text("hi")
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["init", str(repo_root)])

  assert result.exit_code == 1
  assert "not empty" in str(result.exception)
  mock_save.assert_not_called()


def test_init_rejects_existing_valid_repo(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "existing-repo"
  for name in ("files", "modules", "home"):
    (repo_root / name).mkdir(parents=True)
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["init", str(repo_root)])

  assert result.exit_code == 1
  assert "already initialized" in str(result.exception)
  mock_save.assert_not_called()
