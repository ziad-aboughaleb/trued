"""Tests for trued.core.modules."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.core.modules import load_module, load_modules


@pytest.fixture(autouse=True)
def reset_singleton() -> None:
  RepoLayout.reset()


def _make_repo(root: Path) -> RepoLayout:
  (root / "files").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  return RepoLayout(root=root)


def test_load_module_dynamic_and_hooks(tmp_path: Path) -> None:
  mod_file = tmp_path / "desktop.py"
  mod_file.write_text(
    """
ENABLE_WAYLAND = True
PACKAGES = ["neovim", "neovim"] + (["sway"] if ENABLE_WAYLAND else [])
SYSTEMD_UNITS = ["NetworkManager.service"]
SYSTEMD_USER_UNITS = ["pipewire.service"]

def reload_fn():
  pass

CHANGE_HOOKS = {"/etc/sway/config": reload_fn}
POST_HOOKS = [reload_fn]
""",
    encoding="utf-8",
  )

  mod = load_module(mod_file)
  assert mod.name == "desktop"
  assert mod.packages == ("neovim", "sway")  # deduplicated
  assert mod.units == ("NetworkManager.service",)
  assert mod.user_units == ("pipewire.service",)
  assert "/etc/sway/config" in mod.change_hooks
  assert len(mod.post_hooks) == 1


@pytest.mark.parametrize(
  "bad_code",
  [
    "import os\n",
    "from pathlib import Path\n",
    "x = __import__('os')\n",
    "open('/etc/passwd')\n",
    "eval('1+1')\n",
    "exec('pass')\n",
    "compile('1', '', 'eval')\n",
  ],
)
def test_load_module_blocks_imports_and_forbidden_builtins(tmp_path: Path, bad_code: str) -> None:
  mod_file = tmp_path / "bad.py"
  mod_file.write_text(bad_code, encoding="utf-8")
  with pytest.raises(RepoError):
    load_module(mod_file)


def test_load_module_rejects_invalid_types(tmp_path: Path) -> None:
  mod_file = tmp_path / "bad_types.py"
  mod_file.write_text("PACKAGES = 'not-a-list'\n", encoding="utf-8")
  with pytest.raises(RepoError, match="Invalid PACKAGES"):
    load_module(mod_file)


def test_load_modules_aggregates_and_skips_underscore(tmp_path: Path) -> None:
  layout = _make_repo(tmp_path / "repo")
  (layout.modules_dir / "_ignored.py").write_text("PACKAGES = ['should-skip']\n", encoding="utf-8")
  (layout.modules_dir / "01-base.py").write_text(
    "PACKAGES = ['base', 'linux']\n"
    "SYSTEMD_UNITS = ['sshd.service']\n"
    "def h1(): pass\n"
    "CHANGE_HOOKS = {'/etc/ssh/sshd_config': h1}\n"
    "POST_HOOKS = [h1]\n",
    encoding="utf-8",
  )
  (layout.modules_dir / "02-extra.py").write_text(
    "PACKAGES = ['linux', 'git']\n"
    "SYSTEMD_USER_UNITS = ['ssh-agent.service']\n"
    "def h2(): pass\n"
    "CHANGE_HOOKS = {'/etc/ssh/sshd_config': h2}\n"
    "POST_HOOKS = [h2]\n",
    encoding="utf-8",
  )

  mset = load_modules(layout)
  assert mset.packages == frozenset({"base", "linux", "git"})
  assert mset.units == frozenset({"sshd.service"})
  assert mset.user_units == frozenset({"ssh-agent.service"})
  assert len(mset.change_hooks["/etc/ssh/sshd_config"]) == 2
  assert len(mset.post_hooks) == 2


def test_load_modules_empty_raises(tmp_path: Path) -> None:
  layout = _make_repo(tmp_path / "repo")
  with pytest.raises(RepoError, match="empty"):
    load_modules(layout)
