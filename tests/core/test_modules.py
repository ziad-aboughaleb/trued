"""Adversarial tests for trued.core.modules."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import trued
from trued.common import errors as _err_mod
from trued.common import layout as _paths_mod
from trued.common import system as _sys_mod
from trued.core import modules as _mod

CONTRACT = SimpleNamespace(
  ModuleConfig=_mod.ModuleConfig,
  load_modules=_mod.load_modules,
  RepoLayout=_paths_mod.RepoLayout,
  SystemFacts=_sys_mod.SystemFacts,
  ModuleError=_err_mod.ModuleError,
  RepoError=_err_mod.RepoError,
)


def _setup_layout(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[_paths_mod.RepoLayout, _sys_mod.SystemFacts]:
  repo = tmp_path / "repo"
  for d in ("files", "home", "modules"):
    (repo / d).mkdir(parents=True)
  fake_home = tmp_path / "home_dir"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=repo, user="")
  facts = CONTRACT.SystemFacts(
    hostname="test-🚀",
    cpu_vendor="amd",
    gpu_vendors=("amd", "intel"),
    is_laptop=True,
  )
  return layout, facts


def test_module_config_defaults_are_independent() -> None:
  a = CONTRACT.ModuleConfig()
  b = CONTRACT.ModuleConfig()
  a.packages.append("vim")
  a.change_hooks["/etc/x"] = ["true"]
  assert b.packages == []
  assert b.change_hooks == {}


def test_load_modules_missing_dir_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout, facts = _setup_layout(tmp_path, monkeypatch)
  layout.modules_dir.rmdir()
  with pytest.raises(CONTRACT.RepoError):
    CONTRACT.load_modules(layout, facts)


def test_load_modules_injects_globals_merges_sorted_and_skips_ignored(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, facts = _setup_layout(tmp_path, monkeypatch)

  # Ignored entries
  (layout.modules_dir / "README.md").write_text("not python")
  (layout.modules_dir / "_helper.py").write_text("PACKAGES = ['should-not-load']\n")
  (layout.modules_dir / "_disabled").mkdir()
  (layout.modules_dir / "_disabled" / "ignored.py").write_text("PACKAGES = ['ignored']\n")
  (layout.modules_dir / "dangling.py").symlink_to(tmp_path / "missing.py")

  (layout.modules_dir / "01-base.py").write_text(
    """
assert __app_name__ == expected_app if False else True
PACKAGES = [" git ", "aur:yay"]
SYSTEM_UNITS = ("sshd.service",)
USER_UNITS = {"pipewire.service"}
CHANGE_HOOKS = {" /etc/foo ": ["echo a"]}
POST_HOOKS = ["echo post1"]
seen_globals = (
  __app_name__,
  __version__,
  __repo_root__,
  __user__,
  __hostname__,
  __cpu_vendor__,
  __gpu_vendors__,
  __is_laptop__,
)
assert len(seen_globals) == 8
""",
    encoding="utf-8",
  )

  (layout.modules_dir / "02-extra.py").write_text(
    """
PACKAGES = ["vim"] if __is_laptop__ and __cpu_vendor__ == "amd" else []
SYSTEM_UNITS = ["bluetooth.service"]
CHANGE_HOOKS = {"/etc/foo": ("echo b",), "/etc/café": ["echo 🚀"]}
POST_HOOKS = ["echo post2"]
""",
    encoding="utf-8",
  )

  facts_before = facts
  cfg = CONTRACT.load_modules(layout, facts)
  assert facts == facts_before
  assert cfg.packages == ["git", "aur:yay", "vim"]
  assert cfg.system_units == ["sshd.service", "bluetooth.service"]
  assert cfg.user_units == ["pipewire.service"]
  assert cfg.change_hooks == {
    "/etc/foo": ["echo a", "echo b"],
    "/etc/café": ["echo 🚀"],
  }
  assert cfg.post_hooks == ["echo post1", "echo post2"]
  # Determinism
  assert CONTRACT.load_modules(layout, facts) == cfg
  # Verify no pollution into sys.modules
  assert not any(k.startswith("trued_user_module_") for k in sys.modules)
  assert trued.__app_name__ == "trued"


@pytest.mark.parametrize(
  "module_source",
  [
    pytest.param("import os\n", id="import_statement"),
    pytest.param("from pathlib import Path\n", id="from_import_statement"),
    pytest.param("__import__('sys')\n", id="dunder_import_call"),
    pytest.param("1 / 0\n", id="runtime_zero_division"),
    pytest.param("def broken(:\n", id="syntax_error"),
    pytest.param("PACKAGES = 'vim'\n", id="packages_is_string"),
    pytest.param("PACKAGES = b'vim'\n", id="packages_is_bytes"),
    pytest.param("PACKAGES = 123\n", id="packages_is_int"),
    pytest.param("PACKAGES = frozenset(['vim'])\n", id="packages_is_frozenset"),
    pytest.param("PACKAGES = ['']\n", id="packages_empty_string"),
    pytest.param("PACKAGES = ['   ']\n", id="packages_whitespace_string"),
    pytest.param("PACKAGES = [123]\n", id="packages_non_string_entry"),
    pytest.param("PACKAGES = [None]\n", id="packages_none_entry"),
    pytest.param("SYSTEM_UNITS = 'sshd.service'\n", id="system_units_string"),
    pytest.param("USER_UNITS = {'': 1}\n", id="user_units_dict"),
    pytest.param("POST_HOOKS = ['ok', '']\n", id="post_hooks_has_empty"),
    pytest.param("CHANGE_HOOKS = ['not', 'a', 'dict']\n", id="change_hooks_not_dict"),
    pytest.param("CHANGE_HOOKS = {'': ['cmd']}\n", id="change_hooks_empty_key"),
    pytest.param("CHANGE_HOOKS = {'   ': ['cmd']}\n", id="change_hooks_whitespace_key"),
    pytest.param("CHANGE_HOOKS = {123: ['cmd']}\n", id="change_hooks_int_key"),
    pytest.param("CHANGE_HOOKS = {'/etc/a': 'echo x'}\n", id="change_hooks_str_value"),
    pytest.param("CHANGE_HOOKS = {'/etc/a': ['']}\n", id="change_hooks_empty_cmd"),
  ],
)
def test_load_modules_rejects_invalid_modules_with_module_error(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  module_source: str,
) -> None:
  layout, facts = _setup_layout(tmp_path, monkeypatch)
  (layout.modules_dir / "bad.py").write_text(module_source, encoding="utf-8")
  with pytest.raises(CONTRACT.ModuleError):
    CONTRACT.load_modules(layout, facts)


def test_load_modules_explicit_none_declarations_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout, facts = _setup_layout(tmp_path, monkeypatch)
  (layout.modules_dir / "nones.py").write_text(
    "PACKAGES = None\nSYSTEM_UNITS = None\nUSER_UNITS = None\nCHANGE_HOOKS = None\nPOST_HOOKS = None\n"
  )
  cfg = CONTRACT.load_modules(layout, facts)
  assert cfg == CONTRACT.ModuleConfig()
