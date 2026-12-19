"""Tests for trued.core.modules."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.core.modules import ModuleSet, list_module_paths, load_module


def _make_repo(root: Path) -> RepoLayout:
  (root / "files").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  return RepoLayout(root=root)


def test_load_module_parses_and_deduplicates(tmp_path: Path) -> None:
  def reload_fn() -> None:
    pass

  mod_file = tmp_path / "desktop.py"
  mod = load_module(
    mod_file,
    {
      "PACKAGES": ["neovim", "neovim", "sway"],
      "SYSTEMD_UNITS": ["NetworkManager.service", "NetworkManager.service"],
      "SYSTEMD_USER_UNITS": ["pipewire.service"],
      "CHANGE_HOOKS": {"/etc/sway/config": reload_fn},
      "POST_HOOKS": [reload_fn],
    },
  )

  assert mod.name == "desktop"
  assert mod.path == mod_file
  assert mod.packages == ("neovim", "sway")
  assert mod.units == ("NetworkManager.service",)
  assert mod.user_units == ("pipewire.service",)
  assert mod.change_hooks["/etc/sway/config"] is reload_fn
  assert mod.post_hooks == (reload_fn,)


def test_load_module_defaults_when_attrs_missing(tmp_path: Path) -> None:
  mod = load_module(tmp_path / "empty.py", {})
  assert mod.packages == ()
  assert mod.units == ()
  assert mod.user_units == ()
  assert dict(mod.change_hooks) == {}
  assert mod.post_hooks == ()


@pytest.mark.parametrize(
  ("namespace", "match"),
  [
    ({"PACKAGES": "not-a-list"}, "Invalid PACKAGES"),
    ({"PACKAGES": [123]}, "Invalid PACKAGES"),
    ({"SYSTEMD_UNITS": {"a": "b"}}, "Invalid SYSTEMD_UNITS"),
    ({"POST_HOOKS": ["not-callable"]}, "Invalid POST_HOOKS"),
    ({"CHANGE_HOOKS": {"/etc/a": "not-callable"}}, "Invalid CHANGE_HOOKS"),
    ({"CHANGE_HOOKS": {1: lambda: None}}, "Invalid CHANGE_HOOKS"),
  ],
)
def test_load_module_rejects_invalid_types(tmp_path: Path, namespace: dict[str, object], match: str) -> None:
  with pytest.raises(RepoError, match=match):
    load_module(tmp_path / "bad.py", namespace)


def test_module_set_aggregates(tmp_path: Path) -> None:
  def h1() -> None:
    pass

  def h2() -> None:
    pass

  m1 = load_module(
    tmp_path / "01-base.py",
    {
      "PACKAGES": ["base", "linux"],
      "SYSTEMD_UNITS": ["sshd.service"],
      "CHANGE_HOOKS": {"/etc/ssh/sshd_config": h1},
      "POST_HOOKS": [h1],
    },
  )
  m2 = load_module(
    tmp_path / "02-extra.py",
    {
      "PACKAGES": ["linux", "git"],
      "SYSTEMD_USER_UNITS": ["ssh-agent.service"],
      "CHANGE_HOOKS": {"/etc/ssh/sshd_config": h2},
      "POST_HOOKS": [h2],
    },
  )

  mset = ModuleSet((m1, m2))
  assert mset.packages == frozenset({"base", "linux", "git"})
  assert mset.units == frozenset({"sshd.service"})
  assert mset.user_units == frozenset({"ssh-agent.service"})
  assert mset.change_hooks["/etc/ssh/sshd_config"] == (h1, h2)
  assert mset.post_hooks == (h1, h2)


def test_list_module_paths_sorted_and_skips_underscore(tmp_path: Path) -> None:
  layout = _make_repo(tmp_path / "repo")
  (layout.modules_dir / "_ignored.py").write_text("", encoding="utf-8")
  (layout.modules_dir / "02-extra.py").write_text("", encoding="utf-8")
  (layout.modules_dir / "01-base.py").write_text("", encoding="utf-8")
  (layout.modules_dir / "README.md").write_text("", encoding="utf-8")

  assert list_module_paths(layout) == [
    layout.modules_dir / "01-base.py",
    layout.modules_dir / "02-extra.py",
  ]


def test_list_module_paths_missing_dir_raises(tmp_path: Path) -> None:
  layout = RepoLayout(root=tmp_path / "missing")
  with pytest.raises(RepoError, match="Missing modules directory"):
    list_module_paths(layout)


def test_list_module_paths_empty_dir_raises(tmp_path: Path) -> None:
  layout = _make_repo(tmp_path / "repo")
  with pytest.raises(RepoError, match="empty"):
    list_module_paths(layout)
