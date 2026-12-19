"""Sandboxed module execution and host-fact injection."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from trued.common.context import ctx
from trued.common.errors import RepoError
from trued.common.paths import RepoLayout, _target_home
from trued.core.hardware import Hardware
from trued.core.modules import Module, ModuleSet, list_module_paths, load_module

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

_FORBIDDEN_NAMES: frozenset[str] = frozenset(
  {
    "__import__",
    "open",
    "exec",
    "eval",
    "compile",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
    "input",
  }
)


def build_globals() -> dict[str, Any]:
  """Build the read-only host globals injected into every module."""
  hw = Hardware().info
  return {
    "USER": ctx.user,
    "HOME": str(_target_home()),
    "HOSTNAME": hw.hostname,
    "ARCH": hw.arch,
    "CPU_VENDOR": hw.cpu_vendor,
    "GPUS": hw.gpus,
    "IS_LAPTOP": hw.is_laptop,
  }


def _check_ast(source: str, path: Path) -> ast.Module:
  try:
    tree = ast.parse(source, filename=str(path))
  except SyntaxError as exc:
    raise RepoError(f"Syntax error in {path}: {exc}") from exc

  for node in ast.walk(tree):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
      raise RepoError(f"Imports are not allowed in {path} (line {node.lineno}).")
    if isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
      raise RepoError(f"Forbidden builtin '{node.id}' in {path} (line {node.lineno}).")
    if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
      raise RepoError(f"Forbidden dunder attribute '{node.attr}' in {path} (line {node.lineno}).")
  return tree


def exec_module(path: Path, *, extra_globals: Mapping[str, Any] | None = None) -> Module:
  """Validate, execute, and parse a single module file."""
  try:
    source = path.read_text(encoding="utf-8")
  except OSError as exc:
    raise RepoError(f"Cannot read module {path}: {exc}") from exc

  tree = _check_ast(source, path)
  namespace: dict[str, Any] = {"__builtins__": _SAFE_BUILTINS}
  namespace.update(build_globals() if extra_globals is None else extra_globals)

  try:
    exec(compile(tree, filename=str(path), mode="exec"), namespace)
  except Exception as exc:
    raise RepoError(f"Failed to execute module {path}: {exc}") from exc

  return load_module(path, namespace)


def load_all_modules(
  layout: RepoLayout,
  *,
  extra_globals: Mapping[str, Any] | None = None,
) -> ModuleSet:
  """Discover, execute, and aggregate all modules in layout.modules_dir."""
  paths = list_module_paths(layout)
  injected = build_globals() if extra_globals is None else extra_globals
  return ModuleSet(tuple(exec_module(p, extra_globals=injected) for p in paths))
