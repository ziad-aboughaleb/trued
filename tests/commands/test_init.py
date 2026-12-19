"""Tests for trued.commands.init."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.cli import cli
from trued.common import paths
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
  monkeypatch.setattr(paths, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["init", str(repo_root)])

  assert result.exit_code == 0
  assert (repo_root / "files").is_dir()
  assert (repo_root / "modules").is_dir()
  assert not (repo_root / "home").exists()
  mock_save.assert_called_once_with(repo_root.resolve())


def test_init_with_home_creates_home_dir(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "my-repo"
  monkeypatch.setattr(paths, "save_repo_path", MagicMock())

  result = CliRunner().invoke(cli, ["init", "--with-home", str(repo_root)])

  assert result.exit_code == 0
  assert (repo_root / "files").is_dir()
  assert (repo_root / "modules").is_dir()
  assert (repo_root / "home").is_dir()


def test_init_dry_run_makes_no_changes(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  repo_root = tmp_path / "my-repo"
  mock_save = MagicMock()
  monkeypatch.setattr(paths, "save_repo_path", mock_save)

  result = CliRunner().invoke(cli, ["--dry-run", "init", str(repo_root)])

  assert result.exit_code == 0
  assert not repo_root.exists()
  mock_save.assert_not_called()
