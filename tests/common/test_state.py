"""Tests for trued.common.state."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common import state
from trued.common.errors import RepoError, StateError


@pytest.fixture(autouse=True)
def patch_state_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
  state_dir = tmp_path / "state"
  pointer = state_dir / "repo_path"
  monkeypatch.setattr(state, "STATE_DIR", state_dir)
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  return state_dir, pointer


# --- save_repo_path ---


def test_save_creates_state_dir_and_writes_resolved_path(patch_state_paths: tuple[Path, Path], tmp_path: Path) -> None:
  state_dir, pointer = patch_state_paths
  real = tmp_path / "real_repo"
  real.mkdir()
  link = tmp_path / "link_repo"
  link.symlink_to(real)

  saved = state.save_repo_path(link)
  assert state_dir.is_dir()
  assert saved == real.resolve()
  assert pointer.read_text(encoding="utf-8") == str(real.resolve())


def test_save_overwrites_existing_pointer(patch_state_paths: tuple[Path, Path], tmp_path: Path) -> None:
  _, pointer = patch_state_paths
  first = tmp_path / "first"
  second = tmp_path / "second"

  state.save_repo_path(first)
  state.save_repo_path(second)
  assert pointer.read_text(encoding="utf-8") == str(second.resolve())


def test_save_wraps_oserror_as_state_error(
  monkeypatch: pytest.MonkeyPatch, patch_state_paths: tuple[Path, Path], tmp_path: Path
) -> None:
  _, pointer = patch_state_paths
  # Replace pointer with a directory so write_text raises OSError/IsADirectoryError
  pointer.mkdir(parents=True)
  with pytest.raises(StateError, match="Failed to write repo pointer"):
    state.save_repo_path(tmp_path / "repo")


# --- load_repo_path ---


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
  repo = tmp_path / "my_repo"
  saved = state.save_repo_path(repo)
  assert state.load_repo_path() == saved == repo.resolve()


def test_load_strips_whitespace_and_newlines(patch_state_paths: tuple[Path, Path]) -> None:
  state_dir, pointer = patch_state_paths
  state_dir.mkdir(parents=True)
  pointer.write_text("  /home/ziad/dotfiles\n\t ", encoding="utf-8")
  assert state.load_repo_path() == Path("/home/ziad/dotfiles")


def test_load_missing_pointer_raises_repo_error() -> None:
  with pytest.raises(RepoError, match="not initialized"):
    state.load_repo_path()


def test_load_pointer_is_directory_raises_repo_error(
  patch_state_paths: tuple[Path, Path],
) -> None:
  _, pointer = patch_state_paths
  pointer.mkdir(parents=True)
  with pytest.raises(RepoError, match="not initialized"):
    state.load_repo_path()


@pytest.mark.parametrize("content", ["", "   ", "\n\t\n"])
def test_load_empty_or_whitespace_pointer_raises_repo_error(patch_state_paths: tuple[Path, Path], content: str) -> None:
  state_dir, pointer = patch_state_paths
  state_dir.mkdir(parents=True)
  pointer.write_text(content, encoding="utf-8")
  with pytest.raises(RepoError, match="empty"):
    state.load_repo_path()


def test_load_wraps_oserror_as_state_error(
  monkeypatch: pytest.MonkeyPatch, patch_state_paths: tuple[Path, Path]
) -> None:
  state_dir, pointer = patch_state_paths
  state_dir.mkdir(parents=True)
  pointer.write_text("/some/repo", encoding="utf-8")

  def fail_read(*args: object, **kwargs: object) -> str:
    raise PermissionError("denied")

  monkeypatch.setattr(Path, "read_text", fail_read)
  with pytest.raises(StateError, match="Failed to read repo pointer"):
    state.load_repo_path()
