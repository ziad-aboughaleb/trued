"""Adversarial tests for trued.lib.drift."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest

from trued.lib import drift
from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout


class TestGetSystemManaged:
  def test_matches_exact_and_children_only_on_boundaries(self) -> None:
    tree = {
      "/proc",
      "/proc/1/status",
      "/etc/passwd",
      "/etc/passwd.bak",
      "/etc/systemd/system/foo.service",
      "/etc/systemd/custom/multi-user.target.wants/bar.service",
      "/boot/initramfs-linux.img",
      "/boot/vmlinuz-linux",
      "/etc/custom-unmanaged.conf",
      "/usr/share/icons/Adwaita/icon-theme.cache",
    }
    managed = drift.get_system_managed(tree)
    assert "/proc" in managed
    assert "/proc/1/status" in managed
    assert "/etc/passwd" in managed
    assert "/etc/systemd/system/foo.service" in managed
    assert "/etc/systemd/custom/multi-user.target.wants/bar.service" in managed
    assert "/boot/initramfs-linux.img" in managed
    assert "/boot/vmlinuz-linux" in managed
    assert "/usr/share/icons/Adwaita/icon-theme.cache" in managed
    # Prefix collision and unmanaged file must NOT be marked system-managed
    assert "/etc/passwd.bak" not in managed
    assert "/etc/custom-unmanaged.conf" not in managed

  def test_empty_tree_returns_empty_set(self) -> None:
    assert drift.get_system_managed(set()) == set()


class TestGetPacmanManaged:
  def test_normalizes_paths_with_leading_slash_and_strips_trailing_slash(self, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pkgs = [
      SimpleNamespace(files=[("etc/", 0, 0), ("etc/pacman.conf", 100, 0)]),
      SimpleNamespace(files=[("usr/bin/bash", 200, 0)]),
    ]
    fake_handle = SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=fake_pkgs))
    monkeypatch.setattr(pyalpm, "Handle", lambda root, dbpath: fake_handle)

    assert drift.get_pacman_managed() == {"/etc", "/etc/pacman.conf", "/usr/bin/bash"}

  def test_pyalpm_error_raises_config_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(root: str, dbpath: str) -> object:
      raise pyalpm.error("cannot open db")

    monkeypatch.setattr(pyalpm, "Handle", _boom)
    with pytest.raises(ConfigError, match="Failed to read pacman database"):
      drift.get_pacman_managed(dbpath="/nonexistent/pacman")


class TestGetRepoAndUserManaged:
  def test_get_repo_managed_includes_repo_and_system_paths(self, fake_repo: RepoLayout) -> None:
    repo_file = f"{fake_repo.files_dir}/etc/my.conf"
    home_file = f"{fake_repo.home_dir}/.bashrc"
    result = drift.get_repo_managed({repo_file, home_file}, fake_repo)
    assert result == {
      repo_file,
      "/etc/my.conf",
      home_file,
      f"{fake_repo.user_home}/.bashrc",
    }

  def test_get_user_managed_handles_empty_whitespace_and_root_patterns(self) -> None:
    tree = {"/", "/boot", "/boot/extra.img", "/etc/foo.bak", "/etc/keep"}
    assert drift.get_user_managed(tree, []) == set()
    assert drift.get_user_managed(tree, ["/boot/", " *.bak "]) == {"/boot", "/etc/foo.bak"}
    assert drift.get_user_managed(tree, ["/"]) == {"/"}


class TestGetDrift:
  def test_computes_and_sorts_drift_excluding_managed_paths(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    # Build a synthetic filesystem root in tmp_path and point get_system_tree("/", ...) at it
    fake_sys = tmp_path / "sysroot"
    repo_root = fake_sys / "srv" / "repo"
    user_home = fake_sys / "home" / "alice"
    (repo_root / "files" / "etc").mkdir(parents=True)
    (repo_root / "home").mkdir(parents=True)
    (repo_root / "modules").mkdir(parents=True)
    (repo_root / "files" / "etc" / "managed.conf").write_text("m", encoding="utf-8")
    (repo_root / "home" / ".bashrc").write_text("b", encoding="utf-8")
    user_home.mkdir(parents=True)
    (user_home / ".bashrc").write_text("b", encoding="utf-8")
    (user_home / ".extra").write_text("x", encoding="utf-8")

    (fake_sys / "etc" / "deep").mkdir(parents=True)
    (fake_sys / "etc" / "managed.conf").write_text("m", encoding="utf-8")
    (fake_sys / "etc" / "pacman.conf").write_text("p", encoding="utf-8")
    (fake_sys / "etc" / "ignored.bak").write_text("i", encoding="utf-8")
    (fake_sys / "etc" / "drift.conf").write_text("d", encoding="utf-8")
    (fake_sys / "etc" / "deep" / "z.conf").write_text("z", encoding="utf-8")
    (fake_sys / "etc" / "deep" / "a.conf").write_text("a", encoding="utf-8")

    repo_layout = RepoLayout(root=str(repo_root), user="alice", user_home=str(user_home))

    # Map fake_sys paths to virtual "/" paths when get_system_tree is called with root="/"
    real_get_tree = drift.get_system_tree

    def _boundary_tree(root: str = "/", exclude: tuple[str, ...] = ()) -> set[str]:
      if root != "/":
        return real_get_tree(root, exclude)
      # Translate virtual exclusions into fake_sys exclusions
      mapped_exclude = [
        str(fake_sys / ex.lstrip("/")) if ex != repo_layout.root else repo_layout.root for ex in exclude
      ]
      raw = real_get_tree(str(fake_sys), mapped_exclude)
      return {"/" + str(Path(p).relative_to(fake_sys)) for p in raw}

    # Adjust repo_layout system-path conversion for this test by using real root-relative paths
    fake_pkgs = [SimpleNamespace(files=[("etc/pacman.conf", 1, 0), ("etc/", 0, 0), ("etc/deep/", 0, 0)])]
    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda root, dbpath: SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=fake_pkgs)),
    )
    monkeypatch.setattr(drift, "get_system_tree", _boundary_tree)
    # Wait: _boundary_tree remaps "/" -> fake_sys; ensure "/srv" isn't left behind as drift
    # by testing deepest-first reverse lexicographical order on remaining drift paths.
    result = drift.get_drift(repo_layout, user_patterns=["*.bak"], include_home=False)
    assert result[:3] == ("/etc/deep/z.conf", "/etc/deep/a.conf", "/etc/drift.conf")
    assert "/etc/managed.conf" not in result
    assert "/etc/pacman.conf" not in result
    assert "/etc/ignored.bak" not in result
