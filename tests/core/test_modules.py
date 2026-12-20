"""Tests for trued.core.modules."""

from __future__ import annotations

from pathlib import Path

import pytest

import trued
from trued.common import paths
from trued.common.errors import RepoError
from trued.common.system import SystemFacts
from trued.core import modules


def _make_layout(tmp_path: Path, *, create_modules_dir: bool = True) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=tmp_path.resolve())
  if create_modules_dir:
    layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def _make_facts(
  *,
  user: str = "ziad",
  hostname: str = "workstation",
  cpu_vendor: str = "amd",
  gpu_vendors: tuple[str, ...] = ("intel", "nvidia"),
  is_laptop: bool = True,
) -> SystemFacts:
  return SystemFacts(
    user=user,
    hostname=hostname,
    cpu_vendor=cpu_vendor,
    gpu_vendors=gpu_vendors,
    is_laptop=is_laptop,
  )


# --- modules_dir guards & empty state ---


def test_load_raises_when_modules_dir_missing(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path, create_modules_dir=False)
  with pytest.raises(RepoError, match="Missing modules directory"):
    modules.load_modules(layout, _make_facts())


def test_load_raises_when_modules_dir_is_a_file(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path, create_modules_dir=False)
  layout.modules_dir.parent.mkdir(parents=True, exist_ok=True)
  layout.modules_dir.write_text("not a directory")
  with pytest.raises(RepoError, match="Missing modules directory"):
    modules.load_modules(layout, _make_facts())


def test_load_empty_modules_dir_returns_empty_lists_for_all_keys(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  result = modules.load_modules(layout, _make_facts())

  assert set(result.keys()) == set(modules.EXPORTED_KEYS)
  assert all(v == [] for v in result.values())


# --- Global injection before execution ---


def test_injected_globals_are_available_at_top_level(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  facts = _make_facts()

  (layout.modules_dir / "00_globals.py").write_text(
    "PACKAGES = [\n"
    "  __app_name__,\n"
    "  __version__,\n"
    "  __repo_root__,\n"
    "  __user__,\n"
    "  __hostname__,\n"
    "  __cpu_vendor__,\n"
    "  __gpu_vendors__,\n"
    "  __is_laptop__,\n"
    "]\n"
  )

  result = modules.load_modules(layout, facts)

  assert result["PACKAGES"] == [
    trued.__app_name__,
    trued.__version__,
    layout.root,
    "ziad",
    "workstation",
    "amd",
    ("intel", "nvidia"),
    True,
  ]


def test_injected_globals_drive_conditional_module_logic(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)

  (layout.modules_dir / "hardware.py").write_text(
    "PACKAGES = []\n"
    "if __is_laptop__:\n"
    "  PACKAGES.append('tlp')\n"
    "if 'nvidia' in __gpu_vendors__:\n"
    "  PACKAGES.append('nvidia-utils')\n"
    "if __cpu_vendor__ == 'amd':\n"
    "  PACKAGES.append('amd-ucode')\n"
  )

  laptop_nvidia = modules.load_modules(layout, _make_facts(is_laptop=True, gpu_vendors=("nvidia",), cpu_vendor="amd"))
  assert laptop_nvidia["PACKAGES"] == ["tlp", "nvidia-utils", "amd-ucode"]

  desktop_intel = modules.load_modules(layout, _make_facts(is_laptop=False, gpu_vendors=("intel",), cpu_vendor="intel"))
  assert desktop_intel["PACKAGES"] == []


# --- Discovery & filtering ---


def test_skips_underscore_files_non_py_and_subdirectories(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)

  (layout.modules_dir / "_helpers.py").write_text("PACKAGES = ['should-skip']\n")
  (layout.modules_dir / "__init__.py").write_text("PACKAGES = ['should-skip-init']\n")
  (layout.modules_dir / "notes.txt").write_text("PACKAGES = ['not-python']\n")

  nested = layout.modules_dir / "nested"
  nested.mkdir()
  (nested / "sub.py").write_text("PACKAGES = ['should-skip-nested']\n")

  (layout.modules_dir / "real.py").write_text("PACKAGES = ['ripgrep']\n")

  result = modules.load_modules(layout, _make_facts())
  assert result["PACKAGES"] == ["ripgrep"]


# --- Deterministic ordering & merging all 5 keys ---


def test_combines_all_five_keys_in_sorted_filename_order(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)

  (layout.modules_dir / "20_desktop.py").write_text(
    "PACKAGES = ['hyprland']\n"
    "SYSTEM_UNITS = ['greetd.service']\n"
    "USER_UNITS = ['waybar.service']\n"
    "CHANGE_HOOKS = ['hyprctl reload']\n"
    "POST_HOOKS = ['notify-send done']\n"
  )
  (layout.modules_dir / "10_base.py").write_text(
    "PACKAGES = ['git', 'neovim']\n"
    "SYSTEM_UNITS = ['sshd.service']\n"
    "USER_UNITS = ['pipewire.service']\n"
    "CHANGE_HOOKS = ['systemctl daemon-reload']\n"
    "POST_HOOKS = ['echo base']\n"
  )

  result = modules.load_modules(layout, _make_facts())

  assert result == {
    "PACKAGES": ["git", "neovim", "hyprland"],
    "SYSTEM_UNITS": ["sshd.service", "greetd.service"],
    "USER_UNITS": ["pipewire.service", "waybar.service"],
    "CHANGE_HOOKS": ["systemctl daemon-reload", "hyprctl reload"],
    "POST_HOOKS": ["echo base", "notify-send done"],
  }


def test_handles_modules_with_missing_or_empty_exports(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)

  (layout.modules_dir / "empty.py").write_text("# comment only\n")
  (layout.modules_dir / "partial.py").write_text("PACKAGES = ['fd']\nSYSTEM_UNITS = []\nUSER_UNITS = None\n")

  result = modules.load_modules(layout, _make_facts())

  assert result["PACKAGES"] == ["fd"]
  assert result["SYSTEM_UNITS"] == []
  assert result["USER_UNITS"] == []
  assert result["CHANGE_HOOKS"] == []
  assert result["POST_HOOKS"] == []


# --- Execution & loader errors ---


def test_module_spec_failure_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path)
  (layout.modules_dir / "broken.py").write_text("PACKAGES = ['x']\n")
  monkeypatch.setattr(modules.importlib.util, "spec_from_file_location", lambda *a, **kw: None)

  with pytest.raises(RepoError, match="Cannot load module"):
    modules.load_modules(layout, _make_facts())


def test_module_syntax_error_propagates(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  (layout.modules_dir / "syntax_err.py").write_text("PACKAGES = [\n")

  with pytest.raises(SyntaxError):
    modules.load_modules(layout, _make_facts())


def test_module_runtime_error_propagates(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  (layout.modules_dir / "boom.py").write_text("raise RuntimeError('kaboom')\n")

  with pytest.raises(RuntimeError, match="kaboom"):
    modules.load_modules(layout, _make_facts())
