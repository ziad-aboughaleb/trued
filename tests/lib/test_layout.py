"""Adversarial tests for trued.lib.layout."""

from __future__ import annotations

import pwd
import string
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout

_SAFE_SEGMENT = st.text(
  alphabet=string.ascii_letters + string.digits + "_-.",
  min_size=1,
  max_size=10,
).filter(lambda s: s not in {".", ".."})


class TestRepoLayoutInitAndValidation:
  def test_normalizes_root_and_user_home(self) -> None:
    layout = RepoLayout(root="/tmp//repo/", user="alice", user_home="/home//alice/")
    assert layout.root == "/tmp/repo"
    assert layout.user_home == "/home/alice"
    assert layout.files_dir == "/tmp/repo/files"
    assert layout.home_dir == "/tmp/repo/home"
    assert layout.modules_dir == "/tmp/repo/modules"
    assert layout.manifest == "/tmp/repo/trued.toml"
    assert layout.managed == ("/tmp/repo/files", "/tmp/repo/home")
    assert layout.required == ("/tmp/repo/files", "/tmp/repo/home", "/tmp/repo/modules")

  @pytest.mark.parametrize(
    ("root", "user_home"),
    [
      pytest.param("relative/repo", "/home/alice", id="relative_root"),
      pytest.param("/tmp/repo", "relative/home", id="relative_home"),
      pytest.param("/tmp/../repo", "/home/alice", id="traversal_root"),
      pytest.param("/tmp/repo", "/home/\x00alice", id="null_byte_home"),
    ],
  )
  def test_invalid_paths_raise_config_error(self, root: str, user_home: str) -> None:
    with pytest.raises(ConfigError):
      RepoLayout(root=root, user="alice", user_home=user_home)

  def test_from_user_resolves_home_and_rejects_unknown_user(self, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pw = pwd.struct_passwd(("alice", "x", 1000, 1000, "", "/home/alice/", "/bin/bash"))
    monkeypatch.setattr(
      pwd, "getpwnam", lambda name: fake_pw if name == "alice" else (_ for _ in ()).throw(KeyError(name))
    )

    layout = RepoLayout.from_user(root="/srv/repo", user="alice")
    assert layout.user_home == "/home/alice"

    with pytest.raises(ConfigError, match="does not exist"):
      RepoLayout.from_user(root="/srv/repo", user="ghost")

  def test_validate_and_missing_check(self, tmp_path: Path) -> None:
    missing_root = RepoLayout(root=str(tmp_path / "absent"), user="alice", user_home="/home/alice")
    with pytest.raises(ConfigError, match="does not exist"):
      missing_root.validate()

    partial_root = tmp_path / "partial"
    (partial_root / "files").mkdir(parents=True)
    # Create 'home' as a regular file instead of directory
    (partial_root / "home").write_text("not a dir", encoding="utf-8")

    partial = RepoLayout(root=str(partial_root), user="alice", user_home="/home/alice")
    assert partial.missing == (str(partial_root / "home"), str(partial_root / "modules"))
    with pytest.raises(ConfigError, match="home, modules"):
      partial.validate()

    (partial_root / "home").unlink()
    (partial_root / "home").mkdir()
    (partial_root / "modules").mkdir()
    assert partial.missing == ()
    partial.validate()


class TestRepoLayoutPathTranslation:
  def test_to_system_path_relative_and_absolute(self, fake_repo: RepoLayout) -> None:
    assert fake_repo.to_system_path("files/etc/pacman.conf") == "/etc/pacman.conf"
    assert fake_repo.to_system_path(f"{fake_repo.files_dir}/etc/pacman.conf") == "/etc/pacman.conf"
    assert fake_repo.to_system_path("home/.config/nvim/init.lua") == f"{fake_repo.user_home}/.config/nvim/init.lua"
    assert fake_repo.to_system_path(f"{fake_repo.home_dir}/.bashrc") == f"{fake_repo.user_home}/.bashrc"
    assert fake_repo.to_system_path("files") == "/"
    assert fake_repo.to_system_path("home") == fake_repo.user_home

  @pytest.mark.parametrize(
    "bad_repo_path",
    [
      pytest.param("modules/base.py", id="unmanaged_dir"),
      pytest.param("files/../home/.bashrc", id="traversal"),
      pytest.param("files/\x00foo", id="null_byte"),
      pytest.param("", id="empty"),
      pytest.param("/etc/passwd", id="outside_repo_root"),
      pytest.param("files2/etc/hosts", id="sibling_prefix"),
    ],
  )
  def test_to_system_path_rejects_invalid_paths(self, fake_repo: RepoLayout, bad_repo_path: str) -> None:
    with pytest.raises(ConfigError):
      fake_repo.to_system_path(bad_repo_path)

  def test_to_repo_path_boundary_between_user_home_and_sibling(self, fake_repo: RepoLayout) -> None:
    # Sibling home /home/alice_other must NOT map to home_dir!
    sibling_home = f"{fake_repo.user_home}_other/.bashrc"
    assert fake_repo.to_repo_path(sibling_home) == f"{fake_repo.files_dir}{sibling_home}"
    assert fake_repo.to_repo_path(fake_repo.user_home) == fake_repo.home_dir
    assert fake_repo.to_repo_path("/") == fake_repo.files_dir

  @pytest.mark.parametrize("bad_sys_path", ["relative/etc/hosts", "/etc/../passwd", "/etc/\x00a"])
  def test_to_repo_path_rejects_invalid_system_paths(self, fake_repo: RepoLayout, bad_sys_path: str) -> None:
    with pytest.raises(ConfigError):
      fake_repo.to_repo_path(bad_sys_path)

  @given(st.lists(_SAFE_SEGMENT, min_size=1, max_size=4))
  @settings(max_examples=40)
  def test_round_trip_system_and_repo_paths(self, segments: list[str]) -> None:
    layout = RepoLayout(root="/srv/trued-repo", user="alice", user_home="/home/alice")
    sys_path = "/" + "/".join(segments)
    repo_path = layout.to_repo_path(sys_path)
    assert layout.to_system_path(repo_path) == sys_path
