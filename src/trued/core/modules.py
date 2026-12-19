"""Python module loading and aggregation (imports disabled)."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout

_SAFE_BUILTINS: dict[str, Any] = {
  "bool": bool,
  "dict": dict,
  "enumerate": enumerate,
  "frozenset": frozenset,
  "int": int,
  "len": len,
  "list": list,
  "range": range,
  "set": set,
  "sorted": sorted,
  "str": str,
  "tuple": tuple,
  "zip": zip,
}

_FORBIDDEN_NAMES: frozenset[str] = frozenset({"__import__", "open", "exec", "eval", "compile"})

Hook = Callable[[], None]
ChangeHookMap = Mapping[str, Hook]


@dataclass(frozen=True, slots=True)
class Module:
  """A declarative module loaded from modules/*.py."""

  name: str
  path: Path
  packages: tuple[str, ...] = ()
  units: tuple[str, ...] = ()
  user_units: tuple[str, ...] = ()
  change_hooks: ChangeHookMap = field(default_factory=lambda: MappingProxyType({}))
  post_hooks: tuple[Hook, ...] = ()


@dataclass(frozen=True, slots=True)
class ModuleSet:
  """Aggregated declarations across all loaded modules."""

  modules: tuple[Module, ...] = field(default_factory=tuple)

  @property
  def packages(self) -> frozenset[str]:
    return frozenset(p for m in self.modules for p in m.packages)

  @property
  def units(self) -> frozenset[str]:
    return frozenset(u for m in self.modules for u in m.units)

  @property
  def user_units(self) -> frozenset[str]:
    return frozenset(u for m in self.modules for u in m.user_units)

  @property
  def change_hooks(self) -> dict[str, tuple[Hook, ...]]:
    merged: dict[str, list[Hook]] = {}
    for mod in self.modules:
      for file_path, hook in mod.change_hooks.items():
        merged.setdefault(file_path, []).append(hook)
    return {k: tuple(v) for k, v in merged.items()}

  @property
  def post_hooks(self) -> tuple[Hook, ...]:
    return tuple(h for m in self.modules for h in m.post_hooks)


def _str_tuple(raw: object, attr: str, path: Path) -> tuple[str, ...]:
  if raw is None:
    return ()
  if not isinstance(raw, (list, tuple, set, frozenset)) or not all(isinstance(v, str) for v in raw):
    raise RepoError(f"Invalid {attr} in {path}: expected a sequence of strings.")
  return tuple(dict.fromkeys(raw))


def _hook_tuple(raw: object, attr: str, path: Path) -> tuple[Hook, ...]:
  if raw is None:
    return ()
  if not isinstance(raw, (list, tuple)) or not all(callable(v) for v in raw):
    raise RepoError(f"Invalid {attr} in {path}: expected a list/tuple of callables.")
  return tuple(raw)


def _change_hook_map(raw: object, attr: str, path: Path) -> ChangeHookMap:
  if raw is None:
    return MappingProxyType({})
  if not isinstance(raw, Mapping) or not all(isinstance(k, str) and callable(v) for k, v in raw.items()):
    raise RepoError(f"Invalid {attr} in {path}: expected a dict mapping str -> callable.")
  return MappingProxyType(dict(raw))


def _check_no_imports(source: str, path: Path) -> ast.Module:
  try:
    tree = ast.parse(source, filename=str(path))
  except SyntaxError as exc:
    raise RepoError(f"Syntax error in {path}: {exc}") from exc

  for node in ast.walk(tree):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
      raise RepoError(f"Imports are not allowed in {path} (line {node.lineno}).")
    if isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
      raise RepoError(f"Forbidden builtin '{node.id}' in {path} (line {node.lineno}).")
  return tree


def load_module(path: Path) -> Module:
  try:
    source = path.read_text(encoding="utf-8")
  except OSError as exc:
    raise RepoError(f"Cannot read module {path}: {exc}") from exc

  tree = _check_no_imports(source, path)
  namespace: dict[str, Any] = {"__builtins__": _SAFE_BUILTINS}
  try:
    exec(compile(tree, filename=str(path), mode="exec"), namespace)
  except Exception as exc:
    raise RepoError(f"Failed to execute module {path}: {exc}") from exc

  return Module(
    name=path.stem,
    path=path,
    packages=_str_tuple(namespace.get("PACKAGES"), "PACKAGES", path),
    units=_str_tuple(namespace.get("SYSTEMD_UNITS"), "SYSTEMD_UNITS", path),
    user_units=_str_tuple(namespace.get("SYSTEMD_USER_UNITS"), "SYSTEMD_USER_UNITS", path),
    change_hooks=_change_hook_map(namespace.get("CHANGE_HOOKS"), "CHANGE_HOOKS", path),
    post_hooks=_hook_tuple(namespace.get("POST_HOOKS"), "POST_HOOKS", path),
  )


def load_modules(repo: RepoLayout | None = None) -> ModuleSet:
  layout = repo or RepoLayout()
  if not layout.modules_dir.is_dir():
    raise RepoError(f"Missing modules directory: {layout.modules_dir}")

  paths = sorted(p for p in layout.modules_dir.glob("*.py") if not p.name.startswith("_"))
  if not paths:
    raise RepoError(f"Modules directory is empty: {layout.modules_dir}")

  return ModuleSet(tuple(load_module(p) for p in paths))
