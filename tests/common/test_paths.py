"""Tests for trued.common.paths."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from trued.common import paths
from trued.common.context import ctx
from trued.common.errors import RepoError
from trued.common.paths import RepoLayout, find_repo, save_repo_path


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
  RepoLayout.reset()
  ctx.reset()
  yield
  RepoLayout.reset()
  ctx.reset()


def _make_repo(root: Path, *, include_home: bool = True) -> Path:
  (root / "files").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  if include_home:
    (root / "home").mkdir(parents=True)
  return root


def test_singleton_requires_initial_root() -> None:
  with pytest.raises(RepoError, match="not been initialized"):
    RepoLayout()


def test_singleton_returns_same_instance_and_updates_root(tmp_path: Path) -> None:
  a = RepoLayout(root=tmp_path / "a")
  b = RepoLayout()
  assert a is b
  assert b.root == (tmp_path / "a").resolve()

  c = RepoLayout(root=tmp_path / "b")
  assert c is a
  assert a.root == (tmp_path / "b").resolve()


def test_is_valid_and_missing(tmp_path: Path) -> None:
  repo_root = _make_repo(tmp_path / "repo")
  layout = RepoLayout(root=repo_root)
  assert layout.is_valid()
  assert layout.missing() == []

  # Missing modules/ makes repo invalid
  (repo_root / "modules").rmdir()
  assert not layout.is_valid()
  assert layout.missing() == [repo_root / "modules"]


def test_target_home_prefers_ctx_user(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  fake_home = tmp_path / "alice"

  class FakePw:
    pw_dir = str(fake_home)

  monkeypatch.setenv("SUDO_USER", "ziad")
  ctx.configure(user="alice")
  monkeypatch.setattr(
    paths.pwd,
    "getpwnam",
    lambda user: FakePw() if user == "alice" else (_ for _ in ()).throw(KeyError(user)),
  )
  assert paths._target_home() == fake_home


def test_target_home_unknown_ctx_user_raises(monkeypatch: pytest.MonkeyPatch) -> None:
  ctx.configure(user="ghost")
  monkeypatch.setattr(paths.pwd, "getpwnam", lambda user: (_ for _ in ()).throw(KeyError(user)))
  with pytest.raises(RepoError, match="Unknown user: ghost"):
    paths._target_home()


def test_target_home_respects_sudo_user(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  fake_home = tmp_path / "ziad"

  class FakePw:
    pw_dir = str(fake_home)

  monkeypatch.setenv("SUDO_USER", "ziad")
  monkeypatch.setattr(paths.pwd, "getpwnam", lambda user: FakePw())
  assert paths._target_home() == fake_home


def test_repo_to_system_and_back(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  repo_root = _make_repo(tmp_path / "repo")
  fake_home = tmp_path / "home_user"
  fake_home.mkdir()
  monkeypatch.setattr(paths, "_target_home", lambda: fake_home)

  layout = RepoLayout(root=repo_root)

  # System files
  sys_file = layout.repo_to_system(repo_root / "files" / "etc" / "nginx.conf")
  assert sys_file == Path("/etc/nginx.conf")
  assert layout.system_to_repo(sys_file) == repo_root / "files" / "etc" / "nginx.conf"

  # Home dotfiles
  dotfile = layout.repo_to_system(repo_root / "home" / ".bashrc")
  assert dotfile == fake_home / ".bashrc"
  assert layout.system_to_repo(dotfile) == repo_root / "home" / ".bashrc"


def test_repo_to_system_does_not_follow_symlinks(tmp_path: Path) -> None:
  repo_root = _make_repo(tmp_path / "repo")
  outside = tmp_path / "outside.conf"
  outside.write_text("x", encoding="utf-8")

  link = repo_root / "files" / "etc" / "link.conf"
  link.parent.mkdir(parents=True)
  link.symlink_to(outside)

  layout = RepoLayout(root=repo_root)
  assert layout.repo_to_system(link) == Path("/etc/link.conf")


def test_repo_to_system_rejects_outside_path(tmp_path: Path) -> None:
  repo_root = _make_repo(tmp_path / "repo")
  layout = RepoLayout(root=repo_root)
  with pytest.raises(RepoError, match="not inside"):
    layout.repo_to_system(tmp_path / "other.txt")


def test_save_and_find_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  state_dir = tmp_path / "state"
  pointer = state_dir / "repo_path"
  monkeypatch.setattr(paths, "STATE_DIR", state_dir)
  monkeypatch.setattr(paths, "REPO_POINTER", pointer)

  repo_root = _make_repo(tmp_path / "repo")
  save_repo_path(repo_root)
  assert pointer.read_text(encoding="utf-8").strip() == str(repo_root.resolve())

  RepoLayout.reset()
  found = find_repo()
  assert found.root == repo_root.resolve()


def test_find_repo_raises_when_uninitialized(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  monkeypatch.setattr(paths, "REPO_POINTER", tmp_path / "missing_pointer")
  with pytest.raises(RepoError, match="not initialized"):
    find_repo()
