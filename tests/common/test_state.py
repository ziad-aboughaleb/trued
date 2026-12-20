"""Adversarial pytest suite for trued.common.state."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from trued.common import state as state_module
from trued.common.errors import RepoError, StateError

# Single contract binding (update here if module/callable identifiers change)
SAVE_REPO_PATH = state_module.save_repo_path
LOAD_REPO_PATH = state_module.load_repo_path


def _bind_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
  state_dir = tmp_path / "var" / "lib" / "trued"
  pointer = state_dir / "repo_path"
  monkeypatch.setattr(state_module, "STATE_DIR", state_dir)
  monkeypatch.setattr(state_module, "REPO_POINTER", pointer)
  return state_dir, pointer


def test_save_and_load_roundtrip_and_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  state_dir, pointer = _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "my-repo"
  repo.mkdir()

  saved_once = SAVE_REPO_PATH(repo)
  saved_twice = SAVE_REPO_PATH(repo)

  assert state_dir.is_dir()
  assert pointer.is_file()
  assert saved_once == saved_twice == repo.resolve()
  assert LOAD_REPO_PATH() == repo.resolve()
  assert LOAD_REPO_PATH() == repo.resolve()


def test_save_expands_user_and_resolves_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_paths(monkeypatch, tmp_path)
  real_repo = tmp_path / "real"
  real_repo.mkdir()
  link_repo = tmp_path / "link"
  link_repo.symlink_to(real_repo)

  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  (fake_home / "dotfiles").symlink_to(real_repo)

  resolved = SAVE_REPO_PATH(Path("~/dotfiles"))
  assert resolved == real_repo.resolve()
  assert LOAD_REPO_PATH() == real_repo.resolve()


def test_load_strips_whitespace_and_preserves_path_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "repo"
  repo.mkdir()

  SAVE_REPO_PATH(repo)
  state_module.REPO_POINTER.write_text(f"  {repo.resolve()} \n\r\t", encoding="utf-8")

  assert LOAD_REPO_PATH() == repo.resolve()


def test_load_missing_or_empty_or_directory_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _state_dir, pointer = _bind_paths(monkeypatch, tmp_path)

  # Missing pointer
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  # Empty / whitespace-only pointer
  pointer.parent.mkdir(parents=True, exist_ok=True)
  for blank in ("", "   ", "\n\t\r\n"):
    pointer.write_text(blank, encoding="utf-8")
    with pytest.raises(RepoError):
      LOAD_REPO_PATH()

  # Pointer is a directory rather than a regular file
  pointer.unlink()
  pointer.mkdir()
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()


def test_save_and_load_os_errors_wrap_in_state_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _state_dir, pointer = _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "repo"
  repo.mkdir()

  with monkeypatch.context() as mp:
    mp.setattr(Path, "mkdir", MagicMock(side_effect=PermissionError("no mkdir")))
    with pytest.raises(StateError):
      SAVE_REPO_PATH(repo)

  # The mkdir patch is gone before fixture setup resumes.
  pointer.parent.mkdir(parents=True, exist_ok=True)
  pointer.write_text(str(repo), encoding="utf-8")

  with monkeypatch.context() as mp:
    mp.setattr(Path, "write_text", MagicMock(side_effect=OSError("disk full")))
    with pytest.raises(StateError):
      SAVE_REPO_PATH(repo)

  with monkeypatch.context() as mp:
    mp.setattr(Path, "read_text", MagicMock(side_effect=OSError("io error")))
    with pytest.raises(StateError):
      LOAD_REPO_PATH()


def test_symlinked_pointer_reads_and_writes_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  state_dir, pointer = _bind_paths(monkeypatch, tmp_path)
  state_dir.mkdir(parents=True)
  backing = tmp_path / "backing-pointer"
  backing.write_text("", encoding="utf-8")
  pointer.symlink_to(backing)

  repo = tmp_path / "repo"
  repo.mkdir()

  assert SAVE_REPO_PATH(repo) == repo.resolve()
  assert pointer.is_symlink()
  assert backing.read_text(encoding="utf-8") == str(repo.resolve())
  assert LOAD_REPO_PATH() == repo.resolve()


def test_dangling_looped_or_directory_symlink_pointer_raises_repo_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  _state_dir, pointer = _bind_paths(monkeypatch, tmp_path)
  pointer.parent.mkdir(parents=True, exist_ok=True)

  pointer.symlink_to(tmp_path / "missing-target")
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  pointer.unlink()
  pointer.symlink_to(pointer)
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  pointer.unlink()
  target_dir = tmp_path / "pointer-dir"
  target_dir.mkdir()
  pointer.symlink_to(target_dir)
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()


def test_symlinked_state_dir_writes_pointer_into_real_directory(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  real_state_dir = tmp_path / "real-state"
  real_state_dir.mkdir()
  state_link = tmp_path / "state-link"
  state_link.symlink_to(real_state_dir)
  pointer = state_link / "repo_path"
  monkeypatch.setattr(state_module, "STATE_DIR", state_link)
  monkeypatch.setattr(state_module, "REPO_POINTER", pointer)

  repo = tmp_path / "repo"
  repo.mkdir()

  assert SAVE_REPO_PATH(repo) == repo.resolve()
  assert (real_state_dir / "repo_path").is_file()
  assert LOAD_REPO_PATH() == repo.resolve()
