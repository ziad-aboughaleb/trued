"""Adversarial tests for trued.lib.modules."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from trued.lib import modules
from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout
from trued.lib.system import SystemFacts


def _facts() -> SystemFacts:
  return SystemFacts(
    hostname="archbox",
    machine_id="abc123",
    cpu_vendor="amd",
    gpu_vendors=("amd",),
    is_laptop=True,
  )


class TestLoadModules:
  def test_missing_modules_dir_returns_empty_config(self, tmp_path: Path) -> None:
    layout = RepoLayout(root=str(tmp_path / "repo"), user="alice", user_home=str(tmp_path / "home/alice"))
    assert modules.load_modules(layout, _facts()) == modules.ModuleConfig()

  def test_executes_sorted_py_files_skips_underscores_and_passes_frozen_context(self, fake_repo: RepoLayout) -> None:
    mod_dir = Path(fake_repo.modules_dir)
    (mod_dir / "_ignored.py").write_text("PACKAGES = ['should-not-load']\n", encoding="utf-8")
    (mod_dir / "_subdir").mkdir()
    (mod_dir / "_subdir" / "ignored2.py").write_text("PACKAGES = ['should-not-load-2']\n", encoding="utf-8")
    (mod_dir / "notes.txt").write_text("PACKAGES = ['not-python']\n", encoding="utf-8")

    (mod_dir / "01-base.py").write_text(
      """
def configure(ctx):
  assert ctx.hostname == "archbox"
  assert ctx.cpu_vendor == "amd"
  assert ctx.gpu_vendors == ("amd",)
  assert ctx.is_laptop is True
  assert ctx.user == "alice"
  try:
    ctx.hostname = "mutated"
    raise AssertionError("Context must be frozen")
  except Exception:
    pass

PACKAGES = (" git ", "vim")
SYSTEM_UNITS = ["NetworkManager.service"]
CHANGE_HOOKS = {"/etc/foo": [" systemctl reload foo "]}
POST_HOOKS = ["echo first"]
""",
      encoding="utf-8",
    )
    (mod_dir / "02-desktop.py").write_text(
      """
configure = "not callable"
PACKAGES = ["kitty"]
USER_UNITS = ["pipewire.service"]
CHANGE_HOOKS = {"/etc/foo": ["echo second"]}
POST_HOOKS = ["echo second"]
""",
      encoding="utf-8",
    )

    prev_bytecode = sys.dont_write_bytecode
    cfg = modules.load_modules(fake_repo, _facts())
    assert sys.dont_write_bytecode == prev_bytecode
    assert cfg.packages == ["git", "vim", "kitty"]
    assert cfg.system_units == ["NetworkManager.service"]
    assert cfg.user_units == ["pipewire.service"]
    assert cfg.change_hooks == {"/etc/foo": ["systemctl reload foo", "echo second"]}
    assert cfg.post_hooks == ["echo first", "echo second"]

  @pytest.mark.parametrize(
    "source_code",
    [
      pytest.param('PACKAGES = "git"\n', id="str_instead_of_list"),
      pytest.param('PACKAGES = b"git"\n', id="bytes_instead_of_list"),
      pytest.param("PACKAGES = 123\n", id="int_instead_of_list"),
      pytest.param('PACKAGES = ["git", ""]\n', id="empty_entry"),
      pytest.param('PACKAGES = ["git", "   "]\n', id="whitespace_entry"),
      pytest.param("PACKAGES = [123]\n", id="non_str_entry"),
      pytest.param('CHANGE_HOOKS = ["not-a-dict"]\n', id="change_hooks_not_dict"),
      pytest.param('CHANGE_HOOKS = {"": ["echo"]}\n', id="change_hooks_empty_key"),
      pytest.param("CHANGE_HOOKS = {123: ['echo']}\n", id="change_hooks_non_str_key"),
      pytest.param('CHANGE_HOOKS = {"/etc/a": "echo"}\n', id="change_hooks_str_val"),
      pytest.param("raise RuntimeError('boom')\n", id="runtime_error_in_module"),
      pytest.param("def broken(:\n", id="syntax_error_in_module"),
    ],
  )
  def test_invalid_module_raises_config_error(self, fake_repo: RepoLayout, source_code: str) -> None:
    (Path(fake_repo.modules_dir) / "bad.py").write_text(source_code, encoding="utf-8")
    with pytest.raises(ConfigError):
      modules.load_modules(fake_repo, _facts())

  def test_context_is_frozen_dataclass(self) -> None:
    ctx = modules.Context(
      app_name="trued",
      version="0.1.0",
      repo_root="/repo",
      user="alice",
      hostname="h",
      cpu_vendor="intel",
      gpu_vendors=(),
      is_laptop=False,
    )
    assert dataclasses.is_dataclass(ctx)
    with pytest.raises(dataclasses.FrozenInstanceError):
      ctx.user = "bob"  # type: ignore[misc]
