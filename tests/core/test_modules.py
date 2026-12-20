"""Adversarial pytest suite for trued.core.modules."""

from __future__ import annotations

import pwd
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

import trued
from trued.common import paths
from trued.common.errors import ModuleError, RepoError
from trued.core import modules as modules_module

# Contract bindings (update here if module/callable identifiers change)
LOAD_MODULES = modules_module.load_modules
EXPORTED_KEYS = modules_module.EXPORTED_KEYS


@dataclass(frozen=True)
class _FactsStub:
  hostname: str = "host-a"
  cpu_vendor: str = "amd"
  gpu_vendors: tuple[str, ...] = ("nvidia",)
  is_laptop: bool = False


def _make_layout(
  root: Path, monkeypatch: pytest.MonkeyPatch, *, create_modules_dir: bool = True
) -> paths.RepoLayout:
  resolved = root.resolve()
  monkeypatch.setattr(
    pwd,
    "getpwnam",
    lambda name: SimpleNamespace(pw_dir=str(resolved / "homes" / name)),
  )
  layout = paths.RepoLayout(root=resolved, user="alice")
  if create_modules_dir:
    layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def test_missing_or_non_directory_modules_dir_raises_repo_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch, create_modules_dir=False)
  with pytest.raises(RepoError):
    LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]

  file_path = tmp_path / "not_a_dir"
  file_path.write_text("x")
  bad_layout = paths.RepoLayout(root=file_path, user="alice")
  with pytest.raises(RepoError):
    LOAD_MODULES(bad_layout, _FactsStub())  # type: ignore[arg-type]


def test_empty_dir_and_underscore_files_are_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "_helper.py").write_text("PACKAGES = ['should-not-load']\nraise RuntimeError('boom')\n")
  (layout.modules_dir / "__init__.py").write_text("SYSTEM_UNITS = ['ignored']\n")
  (layout.modules_dir / "notes.txt").write_text("PACKAGES = ['ignored']\n")

  result = LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]

  assert set(result.keys()) == set(EXPORTED_KEYS)
  assert all(v == [] for v in result.values())


def test_globals_injection_and_deterministic_ordering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  facts = _FactsStub(hostname="zenbook", cpu_vendor="intel", gpu_vendors=("intel", "amd"), is_laptop=True)

  (layout.modules_dir / "20_second.py").write_text(
    "PACKAGES = [('order', 2)]\nPOST_HOOKS = [(__app_name__, __version__, __user__, __hostname__, __is_laptop__)]\n"
  )
  (layout.modules_dir / "10_first.py").write_text(
    "PACKAGES = [('order', 1), (__cpu_vendor__, tuple(__gpu_vendors__))]\nCHANGE_HOOKS = (str(__repo_root__),)\n"
  )

  first = LOAD_MODULES(layout, facts)  # type: ignore[arg-type]
  second = LOAD_MODULES(layout, facts)  # type: ignore[arg-type]

  assert first == second
  assert first["PACKAGES"] == [("order", 1), ("intel", ("intel", "amd")), ("order", 2)]
  assert first["CHANGE_HOOKS"] == [str(layout.root.resolve())]
  assert first["POST_HOOKS"] == [(trued.__app_name__, trued.__version__, "alice", "zenbook", True)]


def test_accepts_list_tuple_set_and_skips_none_or_unexported(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "mix.py").write_text(
    "PACKAGES = ['pkg-a']\n"
    "SYSTEM_UNITS = ('a.service', 'b.service')\n"
    "USER_UNITS = {'x.timer'}\n"
    "CHANGE_HOOKS = None\n"
    "POST_HOOKS = []\n"
    "UNEXPORTED_SECRET = ['leak']\n"
  )

  result = LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]

  assert result["PACKAGES"] == ["pkg-a"]
  assert result["SYSTEM_UNITS"] == ["a.service", "b.service"]
  assert result["USER_UNITS"] == ["x.timer"]
  assert result["CHANGE_HOOKS"] == []
  assert result["POST_HOOKS"] == []
  assert "UNEXPORTED_SECRET" not in result


@pytest.mark.parametrize(
  "payload",
  [
    "PACKAGES = 'vim'\n",
    "PACKAGES = b'vim'\n",
    "SYSTEM_UNITS = {'unit': 1}\n",
    "USER_UNITS = 42\n",
    "POST_HOOKS = {'k': 'v'}\n",
  ],
)
def test_invalid_exported_container_types_raise_module_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: str
) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "bad_type.py").write_text(payload)

  with pytest.raises(ModuleError):
    LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]


def test_syntax_and_runtime_errors_wrapped_in_module_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "broken.py").write_text("def nope(:\n")

  with pytest.raises(ModuleError):
    LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]

  (layout.modules_dir / "broken.py").write_text("raise ZeroDivisionError('boom')\n")
  with pytest.raises(ModuleError):
    LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]


def test_spec_loader_failure_raises_module_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "stub.py").write_text("PACKAGES = ['a']\n")

  with monkeypatch.context() as mp:
    mp.setattr(modules_module.importlib.util, "spec_from_file_location", lambda *_a, **_kw: None)
    with pytest.raises(ModuleError):
      LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]

  with monkeypatch.context() as mp:
    mp.setattr(
      modules_module.importlib.util,
      "spec_from_file_location",
      lambda *_a, **_kw: SimpleNamespace(loader=None),
    )
    with pytest.raises(ModuleError):
      LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]


def test_returned_lists_are_isolated_from_caller_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", monkeypatch)
  (layout.modules_dir / "mod.py").write_text("PACKAGES = ['git']\n")

  first = LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]
  first["PACKAGES"].append("mutated")

  second = LOAD_MODULES(layout, _FactsStub())  # type: ignore[arg-type]
  assert second["PACKAGES"] == ["git"]
