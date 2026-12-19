from __future__ import annotations

from pathlib import Path

import pytest

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.core.modules import load_module, load_modules


@pytest.fixture(autouse=True)
def _reset_layout() -> None:
  RepoLayout.reset()


def _write_module(modules_dir: Path, name: str, source: str) -> Path:
  modules_dir.mkdir(parents=True, exist_ok=True)
  path = modules_dir / name
  path.write_text(source, encoding="utf-8")
  return path


def test_load_modules_missing_dir(tmp_path: Path) -> None:
  RepoLayout(tmp_path / "repo")
  with pytest.raises(RepoError, match="Missing modules directory"):
    load_modules()


def test_load_modules_empty_dir(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  (repo / "modules").mkdir(parents=True)
  RepoLayout(repo)
  with pytest.raises(RepoError, match="Modules directory is empty"):
    load_modules()


def test_load_modules_skips_underscore_files(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  _write_module(repo / "modules", "_helpers.py", "PACKAGES = ['ignored']\n")
  _write_module(
    repo / "modules",
    "base.py",
    "PACKAGES = ['base', 'linux-zen', 'systemd', 'grub']\n",
  )
  RepoLayout(repo)

  modset = load_modules()
  assert [m.name for m in modset.modules] == ["base"]
  assert "ignored" not in modset.packages


def test_load_modules_missing_protected_category(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  _write_module(repo / "modules", "base.py", "PACKAGES = ['base', 'systemd']\n")
  RepoLayout(repo)

  with pytest.raises(RepoError, match="kernel"):
    load_modules()

  # Passes when disabled
  assert load_modules(check_protected=False).packages == frozenset({"base", "systemd"})


def test_load_modules_aggregates_and_merges_change_hooks(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  _write_module(
    repo / "modules",
    "a.py",
    """
PACKAGES = ["base", "linux", "systemd", "grub", "git"]
SYSTEMD_UNITS = ["sshd.service"]
SYSTEMD_USER_UNITS = ["pipewire.service"]

def hook_a(): pass
def post_a(): pass

CHANGE_HOOKS = {"/etc/fstab": hook_a}
POST_HOOKS = [post_a]
""",
  )
  _write_module(
    repo / "modules",
    "b.py",
    """
PACKAGES = ["git", "neovim"]

def hook_b(): pass
def post_b(): pass

CHANGE_HOOKS = {"/etc/fstab": hook_b, "/etc/hosts": hook_b}
POST_HOOKS = [post_b]
""",
  )
  RepoLayout(repo)

  modset = load_modules()
  assert modset.packages == frozenset({"base", "linux", "systemd", "grub", "git", "neovim"})
  assert modset.units == frozenset({"sshd.service"})
  assert modset.user_units == frozenset({"pipewire.service"})
  assert len(modset.change_hooks["/etc/fstab"]) == 2
  assert len(modset.change_hooks["/etc/hosts"]) == 1
  assert len(modset.post_hooks) == 2


def test_load_module_invalid_attrs(tmp_path: Path) -> None:
  p1 = _write_module(tmp_path, "bad_pkgs.py", "PACKAGES = 'not-a-list'\n")
  with pytest.raises(RepoError, match="Invalid PACKAGES"):
    load_module(p1)

  p2 = _write_module(tmp_path, "bad_change.py", "CHANGE_HOOKS = [lambda: None]\n")
  with pytest.raises(RepoError, match="Invalid CHANGE_HOOKS"):
    load_module(p2)

  p3 = _write_module(tmp_path, "bad_post.py", "POST_HOOKS = ['not-callable']\n")
  with pytest.raises(RepoError, match="Invalid POST_HOOKS"):
    load_module(p3)

  p4 = _write_module(tmp_path, "broken.py", "raise RuntimeError('boom')\n")
  with pytest.raises(RepoError, match="boom"):
    load_module(p4)
