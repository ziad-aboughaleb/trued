"""Tests for trued.common.paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued import __app_name__
from trued.common import paths
from trued.common.errors import RepoError


@pytest.fixture
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
  state_dir = tmp_path / "state"
  pointer = state_dir / "repo_path"
  monkeypatch.setattr(paths, "STATE_DIR", state_dir)
  monkeypatch.setattr(paths, "REPO_POINTER", pointer)
  return state_dir, pointer


@pytest.fixture
def valid_repo(tmp_path: Path) -> Path:
  root = tmp_path / "repo"
  (root / "files").mkdir(parents=True)
  (root / "modules").mkdir()
  return root


def test_find_repo_uninitialized(isolated_state: tuple[Path, Path]) -> None:
  with pytest.raises(RepoError, match="not initialized"):
    paths.find_repo()


def test_save_repo_path_rejects_invalid(isolated_state: tuple[Path, Path], tmp_path: Path) -> None:
  with pytest.raises(RepoError, match=f"invalid {__app_name__} repository"):
    paths.save_repo_path(tmp_path / "empty")


def test_save_and_find_repo(isolated_state: tuple[Path, Path], valid_repo: Path) -> None:
  state_dir, pointer = isolated_state
  saved = paths.save_repo_path(valid_repo)
  loaded = paths.find_repo()

  assert saved == loaded
  assert loaded.root == valid_repo.resolve()
  assert (state_dir.stat().st_mode & 0o777) == 0o755
  assert (pointer.stat().st_mode & 0o777) == 0o644


def test_find_repo_explicit_invalid(tmp_path: Path) -> None:
  with pytest.raises(RepoError, match="missing"):
    paths.find_repo(tmp_path / "nope")


def test_repo_to_system(valid_repo: Path) -> None:
  repo = paths.find_repo(valid_repo)
  assert repo.repo_to_system(repo.files_dir / "etc/fstab") == Path("/etc/fstab")
  assert repo.repo_to_system(repo.home_dir / ".bashrc") == Path.home() / ".bashrc"


def test_repo_to_system_outside_repo(valid_repo: Path) -> None:
  repo = paths.find_repo(valid_repo)
  with pytest.raises(RepoError, match="not inside"):
    repo.repo_to_system(Path("/tmp/nope"))


def test_system_to_repo(valid_repo: Path) -> None:
  repo = paths.find_repo(valid_repo)
  assert repo.system_to_repo(Path("/etc/fstab")) == repo.files_dir / "etc/fstab"
  assert repo.system_to_repo(Path.home() / ".bashrc") == repo.home_dir / ".bashrc"
