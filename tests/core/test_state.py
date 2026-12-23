"""Adversarial tests for trued.core.state."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.common import layout as _paths_mod
from trued.core import state as _mod

CONTRACT = SimpleNamespace(
  save_repo_path=_mod.save_repo_path,
  load_repo_path=_mod.load_repo_path,
  load_managed_files=_mod.load_managed_files,
  sync_managed_files=_mod.sync_managed_files,
  RepoLayout=_paths_mod.RepoLayout,
  RepoError=_err_mod.RepoError,
  StateError=_err_mod.StateError,
)


@pytest.fixture
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
  state_dir = tmp_path / "var_lib_trued"
  state_file = state_dir / "state.json"
  monkeypatch.setattr(_mod, "STATE_DIR", state_dir)
  monkeypatch.setattr(_mod, "STATE_FILE", state_file)
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  return state_dir, state_file, fake_home


def _make_repo(tmp_path: Path, name: str = "repo") -> _paths_mod.RepoLayout:
  root = tmp_path / name
  for sub in ("files", "home", "modules"):
    (root / sub).mkdir(parents=True, exist_ok=True)
  return CONTRACT.RepoLayout(root=root, user="")


def test_load_without_state_file_defaults_and_raises(isolated_state: tuple[Path, Path, Path]) -> None:
  assert CONTRACT.load_managed_files() == {"files": set(), "home": set(), "drift": set()}
  with pytest.raises(CONTRACT.RepoError):
    CONTRACT.load_repo_path()


def test_save_and_load_repo_path_roundtrip_and_preserves_lists(
  isolated_state: tuple[Path, Path, Path],
  tmp_path: Path,
) -> None:
  _, state_file, _ = isolated_state
  repo = _make_repo(tmp_path)

  resolved = CONTRACT.save_repo_path(repo.root / "files" / "..")
  assert resolved == repo.root.resolve()
  assert CONTRACT.load_repo_path() == repo.root.resolve()

  # Populate files/drift, then re-save repo_path -> existing tracking preserved
  data = json.loads(state_file.read_text())
  data["files"] = ["/etc/foo"]
  data["drift"] = ["/etc/old"]
  state_file.write_text(json.dumps(data))

  CONTRACT.save_repo_path(repo.root)
  loaded = CONTRACT.load_managed_files()
  assert loaded == {"files": {"/etc/foo"}, "home": set(), "drift": {"/etc/old"}}


@pytest.mark.parametrize(
  "raw_content",
  [
    pytest.param("{not valid json", id="corrupt_json"),
    pytest.param("", id="empty_file"),
    pytest.param("[]", id="json_array"),
    pytest.param('"string"', id="json_string"),
    pytest.param("123", id="json_number"),
    pytest.param("null", id="json_null"),
  ],
)
def test_corrupt_or_wrong_schema_state_file_raises_state_error(
  isolated_state: tuple[Path, Path, Path],
  raw_content: str,
) -> None:
  state_dir, state_file, _ = isolated_state
  state_dir.mkdir(parents=True)
  state_file.write_text(raw_content, encoding="utf-8")

  with pytest.raises(CONTRACT.StateError):
    CONTRACT.load_repo_path()
  with pytest.raises(CONTRACT.StateError):
    CONTRACT.load_managed_files()


@pytest.mark.parametrize(
  "payload",
  [
    pytest.param({}, id="missing_repo_path"),
    pytest.param({"repo_path": ""}, id="empty_repo_path"),
    pytest.param({"repo_path": "   "}, id="whitespace_repo_path"),
    pytest.param({"repo_path": None}, id="none_repo_path"),
    pytest.param({"repo_path": 0}, id="int_repo_path"),
    pytest.param({"repo_path": ["/tmp"]}, id="list_repo_path"),
  ],
)
def test_load_repo_path_invalid_values_raise_repo_error(
  isolated_state: tuple[Path, Path, Path],
  payload: dict[str, object],
) -> None:
  state_dir, state_file, _ = isolated_state
  state_dir.mkdir(parents=True)
  state_file.write_text(json.dumps(payload), encoding="utf-8")
  with pytest.raises(CONTRACT.RepoError):
    CONTRACT.load_repo_path()


def test_load_managed_files_filters_non_strings_and_non_lists(isolated_state: tuple[Path, Path, Path]) -> None:
  state_dir, state_file, _ = isolated_state
  state_dir.mkdir(parents=True)
  state_file.write_text(json.dumps({"files": ["/a", 123, None], "home": "not-a-list", "drift": {"x": 1}}))
  assert CONTRACT.load_managed_files() == {"files": {"/a"}, "home": set(), "drift": set()}


def test_sync_managed_files_lifecycle_drift_and_pruning(
  isolated_state: tuple[Path, Path, Path],
  tmp_path: Path,
) -> None:
  state_dir, state_file, fake_home = isolated_state
  layout = _make_repo(tmp_path)
  CONTRACT.save_repo_path(layout.root)

  # Extra junk in state_dir must be pruned
  (state_dir / "stray.txt").write_text("junk")
  (state_dir / "stray_dir").mkdir()
  (state_dir / "stray_dir" / "nested").write_text("nested")

  disk_dir = tmp_path / "sys_target"
  disk_dir.mkdir()
  sys_a = disk_dir / "a.conf"
  sys_a.write_text("a")
  repo_a = layout.files_dir / sys_a.relative_to("/")
  repo_a.parent.mkdir(parents=True)
  repo_a.write_text("a")

  home_dot = fake_home / ".zshrc"
  home_dot.write_text("z")
  repo_dot = layout.home_dir / ".zshrc"
  repo_dot.write_text("z")

  # Broken symlink tracked on disk
  broken_sys = disk_dir / "dangling"
  broken_sys.symlink_to(tmp_path / "nowhere")
  repo_broken = layout.files_dir / broken_sys.relative_to("/")
  repo_broken.symlink_to(tmp_path / "nowhere")

  res1 = CONTRACT.sync_managed_files(layout)
  assert res1 == {
    "files": {sys_a.as_posix(), broken_sys.as_posix()},
    "home": {home_dot.as_posix()},
    "drift": set(),
  }
  assert not (state_dir / "stray.txt").exists()
  assert not (state_dir / "stray_dir").exists()
  assert state_file.is_file()

  # Idempotency invariant
  assert CONTRACT.sync_managed_files(layout) == res1

  # Remove sys_a and broken_sys from repo while still on disk -> both move to drift
  repo_a.unlink()
  repo_broken.unlink()
  res2 = CONTRACT.sync_managed_files(layout)
  assert res2 == {
    "files": set(),
    "home": {home_dot.as_posix()},
    "drift": {sys_a.as_posix(), broken_sys.as_posix()},
  }
  # Second sync preserves existing drift while on disk
  assert CONTRACT.sync_managed_files(layout) == res2

  # Conservation invariant: declared & drift are always disjoint
  assert (res2["files"] | res2["home"]).isdisjoint(res2["drift"])

  # Delete sys_a from disk -> disappears from drift; re-declare broken_sys -> moves back to files
  sys_a.unlink()
  repo_broken.symlink_to(tmp_path / "nowhere")
  res3 = CONTRACT.sync_managed_files(layout)
  assert res3 == {
    "files": {broken_sys.as_posix()},
    "home": {home_dot.as_posix()},
    "drift": set(),
  }


def test_sync_managed_files_missing_files_dir_raises(
  isolated_state: tuple[Path, Path, Path],
  tmp_path: Path,
) -> None:
  layout = _make_repo(tmp_path)
  layout.files_dir.rmdir()
  with pytest.raises(CONTRACT.RepoError):
    CONTRACT.sync_managed_files(layout)


@pytest.mark.parametrize("bad_root", [None, 0, -1, sys.maxsize])
def test_save_repo_path_wrong_type_raises(bad_root: object) -> None:
  with pytest.raises((TypeError, AttributeError)):
    CONTRACT.save_repo_path(bad_root)  # type: ignore[arg-type]
