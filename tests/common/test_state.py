"""Adversarial pytest suite for trued.common.state."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from trued.common import state as state_module
from trued.common.errors import RepoError, StateError

# Single contract binding (update here if module/callable identifiers change)
SAVE_REPO_PATH = state_module.save_repo_path
LOAD_REPO_PATH = state_module.load_repo_path
LOAD_MANAGED_FILES = state_module.load_managed_files
SYNC_MANAGED_FILES = state_module.sync_managed_files


@dataclass(frozen=True)
class FakeLayout:
  root: Path
  files_dir: Path
  system_root: Path
  home_path: Path
  home_dir: Path | None = None

  def repo_to_system(self, entry: Path) -> tuple[Path, Path]:
    rel = entry.relative_to(self.files_dir)
    return self.system_root / rel, rel


def _bind_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
  state_dir = tmp_path / "var" / "lib" / "trued"
  state_file = state_dir / "state.json"
  monkeypatch.setattr(state_module, "STATE_DIR", state_dir)
  monkeypatch.setattr(state_module, "STATE_FILE", state_file)
  return state_dir, state_file


def _make_layout(tmp_path: Path, *, with_home_dir: bool = True) -> FakeLayout:
  repo = tmp_path / "repo"
  files_dir = repo / "files"
  files_dir.mkdir(parents=True)
  system_root = tmp_path / "sysroot"
  system_root.mkdir(parents=True)
  home_path = tmp_path / "home" / "user"
  home_path.mkdir(parents=True)
  home_dir: Path | None = None
  if with_home_dir:
    home_dir = repo / "home"
    home_dir.mkdir(parents=True)
  return FakeLayout(repo, files_dir, system_root, home_path, home_dir)


def test_save_and_load_roundtrip_and_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "my-repo"
  repo.mkdir()

  saved_once = SAVE_REPO_PATH(repo)
  saved_twice = SAVE_REPO_PATH(repo)

  assert state_dir.is_dir()
  assert state_file.is_file()
  assert saved_once == saved_twice == repo.resolve()
  assert LOAD_REPO_PATH() == repo.resolve()
  assert json.loads(state_file.read_text(encoding="utf-8")) == {
    "repo_path": str(repo.resolve()),
    "files": [],
    "home": [],
  }


def test_save_expands_user_and_resolves_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_paths(monkeypatch, tmp_path)
  real_repo = tmp_path / "real"
  real_repo.mkdir()
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  (fake_home / "dotfiles").symlink_to(real_repo)

  assert SAVE_REPO_PATH(Path("~/dotfiles")) == real_repo.resolve()
  assert LOAD_REPO_PATH() == real_repo.resolve()


def test_load_strips_whitespace_and_preserves_existing_managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "repo"
  repo.mkdir()

  SAVE_REPO_PATH(repo)
  state_module.STATE_FILE.write_text(
    json.dumps(
      {
        "repo_path": f"  {repo.resolve()} \n\r\t",
        "files": ["/etc/a.conf"],
        "home": ["/home/user/.bashrc"],
      }
    ),
    encoding="utf-8",
  )

  assert LOAD_REPO_PATH() == repo.resolve()
  SAVE_REPO_PATH(repo)
  assert LOAD_MANAGED_FILES() == {"files": {"/etc/a.conf"}, "home": {"/home/user/.bashrc"}}


def test_load_missing_or_empty_or_directory_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _state_dir, state_file = _bind_paths(monkeypatch, tmp_path)

  # Missing state file
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  # Empty / whitespace-only / wrong-type repo_path values
  state_file.parent.mkdir(parents=True, exist_ok=True)
  for bad in ("", "   ", "\n\t\r\n", None, 123, ["a"]):
    state_file.write_text(json.dumps({"repo_path": bad}), encoding="utf-8")
    with pytest.raises(RepoError):
      LOAD_REPO_PATH()

  # state_file is a directory rather than a regular file
  state_file.unlink()
  state_file.mkdir()
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()


@pytest.mark.parametrize("raw", ["", "{", "not json", "[]", '"str"', "null"])
def test_load_corrupt_or_non_dict_json_raises_state_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
  _state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  state_file.parent.mkdir(parents=True, exist_ok=True)
  state_file.write_text(raw, encoding="utf-8")
  with pytest.raises(StateError):
    LOAD_REPO_PATH()


def test_save_and_load_os_errors_wrap_in_state_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  repo = tmp_path / "repo"
  repo.mkdir()

  with monkeypatch.context() as mp:
    mp.setattr(Path, "mkdir", MagicMock(side_effect=PermissionError("no mkdir")))
    with pytest.raises(StateError):
      SAVE_REPO_PATH(repo)

  state_file.parent.mkdir(parents=True, exist_ok=True)
  state_file.write_text(json.dumps({"repo_path": str(repo)}), encoding="utf-8")

  with monkeypatch.context() as mp:
    mp.setattr(Path, "write_text", MagicMock(side_effect=OSError("disk full")))
    with pytest.raises(StateError):
      SAVE_REPO_PATH(repo)

  with monkeypatch.context() as mp:
    mp.setattr(Path, "read_text", MagicMock(side_effect=OSError("io error")))
    with pytest.raises(StateError):
      LOAD_REPO_PATH()


def test_symlinked_state_file_reads_and_writes_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  state_dir.mkdir(parents=True)
  backing = tmp_path / "backing-state.json"
  backing.write_text("{}", encoding="utf-8")
  state_file.symlink_to(backing)

  repo = tmp_path / "repo"
  repo.mkdir()

  assert SAVE_REPO_PATH(repo) == repo.resolve()
  assert state_file.is_symlink()
  assert json.loads(backing.read_text(encoding="utf-8"))["repo_path"] == str(repo.resolve())
  assert LOAD_REPO_PATH() == repo.resolve()


def test_dangling_looped_or_directory_symlink_state_file_raises_repo_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  _state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  state_file.parent.mkdir(parents=True, exist_ok=True)

  state_file.symlink_to(tmp_path / "missing-target")
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  state_file.unlink()
  state_file.symlink_to(state_file)
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()

  state_file.unlink()
  target_dir = tmp_path / "state-dir"
  target_dir.mkdir()
  state_file.symlink_to(target_dir)
  with pytest.raises(RepoError):
    LOAD_REPO_PATH()


def test_symlinked_state_dir_writes_into_real_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  real_state_dir = tmp_path / "real-state"
  real_state_dir.mkdir()
  state_link = tmp_path / "state-link"
  state_link.symlink_to(real_state_dir)
  state_file = state_link / "state.json"
  monkeypatch.setattr(state_module, "STATE_DIR", state_link)
  monkeypatch.setattr(state_module, "STATE_FILE", state_file)

  repo = tmp_path / "repo"
  repo.mkdir()

  assert SAVE_REPO_PATH(repo) == repo.resolve()
  assert (real_state_dir / "state.json").is_file()
  assert LOAD_REPO_PATH() == repo.resolve()


def test_load_managed_files_filters_non_strings_and_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  assert LOAD_MANAGED_FILES() == {"files": set(), "home": set()}

  state_file.parent.mkdir(parents=True, exist_ok=True)
  state_file.write_text(
    json.dumps({"files": ["/etc/a", 123, None, "/etc/a"], "home": "not-a-list"}),
    encoding="utf-8",
  )
  assert LOAD_MANAGED_FILES() == {"files": {"/etc/a"}, "home": set()}


def test_sync_managed_files_tracks_retains_on_disk_and_prunes_state_dir(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  state_dir, state_file = _bind_paths(monkeypatch, tmp_path)
  layout = _make_layout(tmp_path)

  sys_file = layout.files_dir / "etc" / "app.conf"
  sys_file.parent.mkdir(parents=True)
  sys_file.write_text("ok", encoding="utf-8")

  assert layout.home_dir is not None
  home_file = layout.home_dir / ".config" / "rc"
  home_file.parent.mkdir(parents=True)
  home_file.write_text("k=1", encoding="utf-8")

  stale_on_disk = layout.system_root / "kept.conf"
  stale_on_disk.write_text("alive", encoding="utf-8")
  stale_gone = layout.system_root / "gone.conf"
  dangling_home = layout.home_path / ".dangling"
  dangling_home.symlink_to("/nonexistent")

  SAVE_REPO_PATH(layout.root)
  data = json.loads(state_file.read_text(encoding="utf-8"))
  data["files"] = [stale_on_disk.as_posix(), stale_gone.as_posix()]
  data["home"] = [dangling_home.as_posix()]
  state_file.write_text(json.dumps(data), encoding="utf-8")

  # Unexpected entries inside STATE_DIR
  (state_dir / "repo_path").write_text("legacy", encoding="utf-8")
  junk_dir = state_dir / "junk" / "nested"
  junk_dir.mkdir(parents=True)
  (junk_dir / "x").write_text("x", encoding="utf-8")
  (state_dir / "bad_link").symlink_to("/nonexistent")

  result = SYNC_MANAGED_FILES(layout)
  assert result["files"] == {(layout.system_root / "etc" / "app.conf").as_posix(), stale_on_disk.as_posix()}
  assert result["home"] == {(layout.home_path / ".config" / "rc").as_posix(), dangling_home.as_posix()}
  assert list(state_dir.iterdir()) == [state_file]


def test_sync_managed_files_raises_when_files_dir_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_paths(monkeypatch, tmp_path)
  layout = FakeLayout(
    root=tmp_path / "repo",
    files_dir=tmp_path / "repo" / "missing",
    system_root=tmp_path / "sysroot",
    home_path=tmp_path / "home" / "user",
  )
  with pytest.raises(RepoError):
    SYNC_MANAGED_FILES(layout)
