"""Tests for trued.common.paths (frozen RepoLayout dataclass)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import paths
from trued.common.errors import RepoError
from trued.common.paths import RepoLayout, _default_user, _target_home


def _fake_passwd(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, Path]) -> None:
  def fake_getpwnam(user: str) -> SimpleNamespace:
    if user not in mapping:
      raise KeyError(user)
    return SimpleNamespace(pw_dir=str(mapping[user]))

  monkeypatch.setattr(paths.pwd, "getpwnam", fake_getpwnam)


# --- _target_home & _default_user ---


def test_target_home_empty_user_returns_path_home() -> None:
  assert _target_home("") == Path.home()


def test_target_home_known_user(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  alice_home = tmp_path / "alice"
  _fake_passwd(monkeypatch, {"alice": alice_home})
  assert _target_home("alice") == alice_home


def test_target_home_unknown_user_raises(monkeypatch: pytest.MonkeyPatch) -> None:
  _fake_passwd(monkeypatch, {})
  with pytest.raises(RepoError, match="Unknown user: ghost"):
    _target_home("ghost")


@pytest.mark.parametrize(
  ("sudo_user", "env_user", "expected"),
  [
    ("alice", "root", "alice"),
    ("", "bob", "bob"),
    (None, "bob", "bob"),
    (None, None, ""),
  ],
)
def test_default_user_precedence(
  monkeypatch: pytest.MonkeyPatch,
  sudo_user: str | None,
  env_user: str | None,
  expected: str,
) -> None:
  if sudo_user is None:
    monkeypatch.delenv("SUDO_USER", raising=False)
  else:
    monkeypatch.setenv("SUDO_USER", sudo_user)
  if env_user is None:
    monkeypatch.delenv("USER", raising=False)
  else:
    monkeypatch.setenv("USER", env_user)
  assert _default_user() == expected


# --- Dataclass construction & immutability ---


def test_layout_is_frozen_and_immutable(tmp_path: Path) -> None:
  layout = RepoLayout(tmp_path, user="")
  with pytest.raises(FrozenInstanceError):
    layout.root = tmp_path / "other"  # type: ignore[misc]
  with pytest.raises(FrozenInstanceError):
    layout.user = "other"  # type: ignore[misc]
  with pytest.raises(FrozenInstanceError):
    layout.home_path = tmp_path / "other"  # type: ignore[misc]


def test_layout_uses_default_user_when_omitted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  alice_home = tmp_path / "alice"
  monkeypatch.setenv("SUDO_USER", "alice")
  _fake_passwd(monkeypatch, {"alice": alice_home})

  layout = RepoLayout(tmp_path)
  assert layout.user == "alice"
  assert layout.home_path == alice_home


def test_layout_explicit_empty_user_overrides_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  monkeypatch.setenv("SUDO_USER", "should_not_use")
  layout = RepoLayout(tmp_path, user="")
  assert layout.user == ""
  assert layout.home_path == Path.home()


def test_layout_unknown_user_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  _fake_passwd(monkeypatch, {})
  with pytest.raises(RepoError, match="Unknown user: nope"):
    RepoLayout(tmp_path, user="nope")


def test_layout_root_expands_user_and_resolves_symlinks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  real = tmp_path / "real_repo"
  real.mkdir()
  link = tmp_path / "link_repo"
  link.symlink_to(real)

  layout = RepoLayout(link, user="")
  assert layout.root == real.resolve()


def test_layout_multiple_instances_are_independent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  _fake_passwd(monkeypatch, {"alice": tmp_path / "alice", "bob": tmp_path / "bob"})
  a = RepoLayout(tmp_path / "r1", user="alice")
  b = RepoLayout(tmp_path / "r2", user="bob")

  assert a is not b
  assert a.root != b.root
  assert a.user == "alice"
  assert b.user == "bob"
  assert a.home_path == tmp_path / "alice"
  assert b.home_path == tmp_path / "bob"


# --- Properties & validation ---


def test_missing_is_valid_and_validate_repo(tmp_path: Path) -> None:
  layout = RepoLayout(tmp_path, user="")
  assert not layout.is_valid()
  assert set(layout.missing()) == set(layout.required_paths)
  with pytest.raises(RepoError, match="Missing:"):
    layout.validate_repo()

  # A regular file where a directory is expected must still count as missing
  layout.files_dir.write_text("not a dir")
  assert layout.files_dir in layout.missing()

  layout.files_dir.unlink()
  for p in layout.required_paths:
    p.mkdir()

  assert layout.is_valid()
  assert layout.missing() == []
  assert layout.validate_repo() is layout


# --- repo_to_system ---


@pytest.mark.parametrize(
  ("rel", "expected_kind"),
  [
    ("files/etc/nginx/nginx.conf", "sys"),
    ("files/etc/hosts", "sys"),
    ("home/.bashrc", "home"),
    ("home/.config/nvim/init.lua", "home"),
  ],
)
def test_repo_to_system_relative_and_absolute(
  monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rel: str, expected_kind: str
) -> None:
  home = tmp_path / "home_alice"
  _fake_passwd(monkeypatch, {"alice": home})
  layout = RepoLayout(tmp_path / "repo", user="alice")

  tail = Path(*Path(rel).parts[1:])
  expected = Path("/") / tail if expected_kind == "sys" else home / tail

  assert layout.repo_to_system(Path(rel)) == expected
  assert layout.repo_to_system(layout.root / rel) == expected


@pytest.mark.parametrize(
  "bad_path",
  [
    Path(""),
    Path("."),
    Path("files"),
    Path("home"),
    Path("modules/base.py"),
    Path("other/foo"),
    Path("files/../etc/passwd"),
    Path("home/a/../../etc/shadow"),
    Path("/completely/outside/files/etc/hosts"),
  ],
)
def test_repo_to_system_rejects_invalid_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_path: Path) -> None:
  _fake_passwd(monkeypatch, {"alice": tmp_path / "alice"})
  layout = RepoLayout(tmp_path / "repo", user="alice")
  with pytest.raises(RepoError):
    layout.repo_to_system(bad_path)


def test_repo_to_system_rejects_root_itself(tmp_path: Path) -> None:
  layout = RepoLayout(tmp_path / "repo", user="")
  with pytest.raises(RepoError):
    layout.repo_to_system(layout.root)


def test_repo_to_system_does_not_follow_symlinks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  _fake_passwd(monkeypatch, {"alice": tmp_path / "alice"})
  layout = RepoLayout(tmp_path / "repo", user="alice")
  (layout.files_dir / "etc").mkdir(parents=True)
  link = layout.files_dir / "etc" / "sym"
  link.symlink_to("/var/log/syslog")
  assert layout.repo_to_system(link) == Path("/etc/sym")


# --- system_to_repo ---


def test_system_to_repo_and_roundtrip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  home = tmp_path / "home_alice"
  _fake_passwd(monkeypatch, {"alice": home})
  layout = RepoLayout(tmp_path / "repo", user="alice")

  sys_file = Path("/etc/nginx/nginx.conf")
  home_file = home / ".config" / "starship.toml"

  assert layout.system_to_repo(sys_file) == layout.files_dir / "etc/nginx/nginx.conf"
  assert layout.system_to_repo(home_file) == layout.home_dir / ".config/starship.toml"
  assert layout.repo_to_system(layout.system_to_repo(sys_file)) == sys_file
  assert layout.repo_to_system(layout.system_to_repo(home_file)) == home_file


@pytest.mark.parametrize(
  "bad_path",
  [
    Path("/"),
    Path("etc/hosts"),
    Path("relative/path"),
    Path("/etc/../root/.ssh"),
    Path("/home/alice/../bob/.bashrc"),
  ],
)
def test_system_to_repo_rejects_invalid_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_path: Path) -> None:
  _fake_passwd(monkeypatch, {"alice": tmp_path / "alice"})
  layout = RepoLayout(tmp_path / "repo", user="alice")
  with pytest.raises(RepoError):
    layout.system_to_repo(bad_path)


def test_system_to_repo_rejects_bare_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  home = tmp_path / "alice"
  _fake_passwd(monkeypatch, {"alice": home})
  layout = RepoLayout(tmp_path / "repo", user="alice")
  with pytest.raises(RepoError):
    layout.system_to_repo(home)
