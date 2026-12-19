from __future__ import annotations

from pathlib import Path

import pytest

from trued.common import paths
from trued.common.errors import RepoError
from trued.common.paths import RepoLayout, find_repo, save_repo_path


@pytest.fixture(autouse=True)
def _reset_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  RepoLayout.reset()
  state_dir = tmp_path / "state"
  monkeypatch.setattr(paths, "STATE_DIR", state_dir)
  monkeypatch.setattr(paths, "REPO_POINTER", state_dir / "repo_path")


def _make_repo(root: Path) -> Path:
  (root / "files").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  return root


def test_singleton_requires_initial_root() -> None:
  with pytest.raises(RepoError, match="not been initialized"):
    RepoLayout()


def test_singleton_returns_same_instance(tmp_path: Path) -> None:
  a = RepoLayout(tmp_path / "repo_a")
  b = RepoLayout()
  assert a is b
  assert b.root == (tmp_path / "repo_a").resolve()


def test_singleton_updates_root(tmp_path: Path) -> None:
  a = RepoLayout(tmp_path / "repo_a")
  b = RepoLayout(tmp_path / "repo_b")
  assert a is b
  assert a.root == (tmp_path / "repo_b").resolve()


def test_mapping_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "fake_home"
  home.mkdir()
  monkeypatch.setattr(Path, "home", lambda: home)

  repo = RepoLayout(_make_repo(tmp_path / "repo"))
  assert repo.repo_to_system(repo.files_dir / "etc/hosts") == Path("/etc/hosts")
  assert repo.repo_to_system(repo.home_dir / ".bashrc") == home / ".bashrc"
  assert repo.system_to_repo(Path("/etc/hosts")) == repo.files_dir / "etc/hosts"
  assert repo.system_to_repo(home / ".bashrc") == repo.home_dir / ".bashrc"

  with pytest.raises(RepoError):
    repo.repo_to_system(tmp_path / "outside")


def test_save_and_find_repo(tmp_path: Path) -> None:
  root = _make_repo(tmp_path / "repo")
  saved = save_repo_path(root)
  assert saved.root == root.resolve()
  assert paths.REPO_POINTER.read_text(encoding="utf-8").strip() == str(root.resolve())

  RepoLayout.reset()
  found = find_repo()
  assert found.root == root.resolve()


def test_find_repo_uninitialized() -> None:
  with pytest.raises(RepoError, match="not initialized"):
    find_repo()


def test_invalid_repo_reports_missing(tmp_path: Path) -> None:
  bad = tmp_path / "bad_repo"
  bad.mkdir()
