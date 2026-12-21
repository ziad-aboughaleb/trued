"""Adversarial pytest suite for trued.common.paths."""

from __future__ import annotations

import os
import pwd
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import paths as paths_module
from trued.common.errors import RepoError

# Single contract binding (update here if module/class identifiers change)
LAYOUT_CLS = paths_module.RepoLayout
META_CLS = paths_module.PathMeta


def _stub_passwd(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, str]) -> None:
  def _getpwnam(username: str) -> SimpleNamespace:
    if username not in mapping:
      raise KeyError(username)
    return SimpleNamespace(pw_dir=mapping[username])

  monkeypatch.setattr(pwd, "getpwnam", _getpwnam)


def test_layout_resolution_and_user_lookup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home_alice = tmp_path / "homes" / "alice"
  home_alice.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home_alice)})

  repo = tmp_path / "repo"
  layout = LAYOUT_CLS(root=repo, user="alice")

  assert layout.root == repo.resolve()
  assert layout.user == "alice"
  assert layout.home_path == home_alice
  assert layout.files_dir == layout.root / "files"
  assert layout.home_dir == layout.root / "home"
  assert layout.modules_dir == layout.root / "modules"
  assert layout.required_paths == (layout.files_dir, layout.home_dir, layout.modules_dir)
  assert layout.is_valid() is False
  assert set(layout.missing()) == set(layout.required_paths)

  with pytest.raises(RepoError):
    layout.validate_repo()


def test_layout_immutability_and_default_user_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home_sudo = tmp_path / "homes" / "sudoer"
  home_user = tmp_path / "homes" / "regular"
  home_sudo.mkdir(parents=True)
  home_user.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"sudoer": str(home_sudo), "regular": str(home_user)})

  monkeypatch.setenv("SUDO_USER", "sudoer")
  monkeypatch.setenv("USER", "regular")
  layout = LAYOUT_CLS(root=tmp_path / "r1")
  assert layout.user == "sudoer"
  assert layout.home_path == home_sudo

  monkeypatch.delenv("SUDO_USER", raising=False)
  layout_fallback = LAYOUT_CLS(root=tmp_path / "r2")
  assert layout_fallback.user == "regular"
  assert layout_fallback.home_path == home_user

  monkeypatch.delenv("USER", raising=False)
  monkeypatch.setattr(Path, "home", lambda: tmp_path / "fallback_home")
  layout_empty = LAYOUT_CLS(root=tmp_path / "r3", user="")
  assert layout_empty.home_path == tmp_path / "fallback_home"

  with pytest.raises(AttributeError):
    layout.root = tmp_path / "other"  # type: ignore[misc]


def test_unknown_user_and_validation_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _stub_passwd(monkeypatch, {})
  with pytest.raises(RepoError):
    LAYOUT_CLS(root=tmp_path / "repo", user="ghost")

  home = tmp_path / "home"
  home.mkdir()
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")
  for p in layout.required_paths:
    p.mkdir(parents=True)

  assert layout.missing() == []
  assert layout.is_valid() is True
  assert layout.validate_repo() is layout


@pytest.mark.parametrize(
  ("repo_input", "expected_sys", "expected_meta"),
  [
    ("files/etc/nginx.conf", Path("/etc/nginx.conf"), META_CLS()),
    ("files/boot/755.limine.conf", Path("/boot/limine.conf"), META_CLS(mode=0o755)),
    ("files/etc/sudoers.d/440.wheel", Path("/etc/sudoers.d/wheel"), META_CLS(mode=0o440)),
    ("files/etc/0640.secret.conf", Path("/etc/secret.conf"), META_CLS(mode=0o640)),
    ("files/etc/ns.local.conf", Path("/etc/local.conf"), META_CLS(no_sync=True)),
    ("files/etc/ns.0600.key", Path("/etc/key"), META_CLS(mode=0o600, no_sync=True)),
    ("files/etc/0600.ns.key", Path("/etc/key"), META_CLS(mode=0o600, no_sync=True)),
    ("home/.bashrc", None, META_CLS()),
    ("home/.config/nvim/init.lua", None, META_CLS()),
    ("home/ns..bashrc", None, META_CLS(no_sync=True)),
    ("home/700.ns..ssh/config", None, META_CLS()),  # prefix only stripped from leaf filename
  ],
)
def test_repo_to_system_relative_and_absolute(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  repo_input: str,
  expected_sys: Path | None,
  expected_meta: paths_module.PathMeta,
) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")
  rel = Path(repo_input)
  if expected_sys is None:
    tail = Path(*rel.parts[1:])
    clean_name = tail.name.removeprefix("ns.")
    expected = home / tail.with_name(clean_name)
  else:
    expected = expected_sys

  assert layout.repo_to_system(rel) == (expected, expected_meta)
  assert layout.repo_to_system(layout.root / rel) == (expected, expected_meta)


@pytest.mark.parametrize(
  "repo_input",
  [
    "files/etc/888.not-octal.conf",
    "files/etc/12.too-short.conf",
    "files/etc/12345.too-long.conf",
    "files/etc/nsx.not-prefix.conf",
  ],
)
def test_repo_to_system_leaves_non_matching_prefixes_intact(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo_input: str
) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")
  rel = Path(repo_input)
  expected = Path("/") / Path(*rel.parts[1:])

  assert layout.repo_to_system(rel) == (expected, META_CLS())


@pytest.mark.parametrize(
  "bad_path",
  [
    Path(".."),
    Path("../etc/passwd"),
    Path("files"),
    Path("home"),
    Path("modules/foo.py"),
    Path("other/etc/hosts"),
    Path("/outside/files/etc/hosts"),
    Path("/etc/passwd"),
  ],
)
def test_repo_to_system_rejects_invalid_and_traversal_paths(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_path: Path
) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")
  with pytest.raises(RepoError):
    layout.repo_to_system(bad_path)


def test_system_to_repo_and_roundtrip_invariants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")

  sys_etc = Path("/etc/ssh/sshd_config")
  repo_etc = layout.system_to_repo(sys_etc)
  assert repo_etc == layout.files_dir / "etc/ssh/sshd_config"
  assert layout.repo_to_system(repo_etc) == (sys_etc, META_CLS())

  sys_dot = home / ".zshrc"
  repo_dot = layout.system_to_repo(sys_dot)
  assert repo_dot == layout.home_dir / ".zshrc"
  assert layout.repo_to_system(repo_dot) == (sys_dot, META_CLS())


def test_system_to_repo_preserves_non_default_permissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")

  # Default file mode (0644) -> no prefix
  default_file = home / "default.conf"
  default_file.write_text("x")
  os.chmod(default_file, 0o644)
  assert layout.system_to_repo(default_file) == layout.home_dir / "default.conf"

  # Non-default file mode (0600) -> 3-digit prefix
  secret_file = home / "secret.key"
  secret_file.write_text("x")
  os.chmod(secret_file, 0o600)
  mapped_secret = layout.system_to_repo(secret_file)
  assert mapped_secret == layout.home_dir / "600.secret.key"
  assert layout.repo_to_system(mapped_secret) == (secret_file, META_CLS(mode=0o600))

  # Special permission bit (1755) -> 4-digit prefix
  sticky_dir = home / "sticky"
  sticky_dir.mkdir()
  os.chmod(sticky_dir, 0o1755)
  mapped_sticky = layout.system_to_repo(sticky_dir)
  assert mapped_sticky == layout.home_dir / "1755.sticky"
  assert layout.repo_to_system(mapped_sticky) == (sticky_dir, META_CLS(mode=0o1755))

  # Default dir mode (0755) -> no prefix
  normal_dir = home / "normal"
  normal_dir.mkdir()
  os.chmod(normal_dir, 0o755)
  assert layout.system_to_repo(normal_dir) == layout.home_dir / "normal"

  # Symlink to a restricted file -> no prefix (uses lstat)
  link = home / "link.key"
  link.symlink_to(secret_file)
  assert layout.system_to_repo(link) == layout.home_dir / "link.key"

  # Dangling symlink -> no prefix
  dangling = home / "dangling"
  dangling.symlink_to(home / "does-not-exist")
  assert layout.system_to_repo(dangling) == layout.home_dir / "dangling"


@pytest.mark.parametrize(
  "bad_sys",
  [
    Path("etc/hosts"),
    Path("/"),
    Path("/etc/../passwd"),
  ],
)
def test_system_to_repo_rejects_invalid_targets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_sys: Path) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  layout = LAYOUT_CLS(root=tmp_path / "repo", user="alice")
  with pytest.raises(RepoError):
    layout.system_to_repo(bad_sys)

  with pytest.raises(RepoError):
    layout.system_to_repo(home)


def test_symlink_root_resolution_and_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home" / "alice"
  home.mkdir(parents=True)
  _stub_passwd(monkeypatch, {"alice": str(home)})

  real_repo = tmp_path / "real_repo"
  real_repo.mkdir()
  link_repo = tmp_path / "link_repo"
  os.symlink(real_repo, link_repo)

  first = LAYOUT_CLS(root=link_repo, user="alice")
  second = LAYOUT_CLS(root=first.root, user="alice")

  assert first.root == real_repo.resolve()
  assert first == second
