"""Load and execute user modules from layout.modules_dir."""

from __future__ import annotations

import builtins
import importlib.util
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import trued
from trued.common import layout
from trued.common.errors import ModuleError, RepoError
from trued.common.system import SystemFacts


@dataclass(slots=True)
class ModuleConfig:
  """Aggregated declarations loaded from all user modules."""

  packages: list[str] = field(default_factory=list)
  system_units: list[str] = field(default_factory=list)
  user_units: list[str] = field(default_factory=list)
  change_hooks: dict[str, list[str]] = field(default_factory=dict)
  post_hooks: list[str] = field(default_factory=list)


def _blocked_import(name: str, *args: Any, **kwargs: Any) -> Any:
  raise ModuleError(f"Imports are not allowed in modules (attempted to import '{name}')")


def _build_globals(layout: layout.RepoLayout, facts: SystemFacts) -> dict[str, Any]:
  safe_builtins = dict(vars(builtins))
  safe_builtins["__import__"] = _blocked_import
  return {
    "__builtins__": safe_builtins,
    "__app_name__": trued.__app_name__,
    "__version__": trued.__version__,
    "__repo_root__": layout.root,
    "__user__": layout.user,
    "__hostname__": facts.hostname,
    "__cpu_vendor__": facts.cpu_vendor,
    "__gpu_vendors__": facts.gpu_vendors,
    "__is_laptop__": facts.is_laptop,
  }


def _execute_module(path: Path, rel: Path, injected: dict[str, Any]) -> Any:
  mod_name = "trued_user_module_" + "_".join(rel.with_suffix("").parts)
  spec = importlib.util.spec_from_file_location(mod_name, path)
  if spec is None or spec.loader is None:
    raise ModuleError(f"Cannot load module: {rel}")

  module = importlib.util.module_from_spec(spec)
  module.__dict__.update(injected)
  try:
    spec.loader.exec_module(module)
  except ModuleError:
    raise
  except Exception as exc:
    raise ModuleError(f"Failed executing module {rel}: {exc}") from exc
  return module


def _str_list(rel: Path, key: str, value: Any) -> list[str]:
  if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set)):
    raise ModuleError(f"Module {rel}: {key} must be a list, tuple, or set")
  items = [s.strip() for s in value if isinstance(s, str) and s.strip()]
  if len(items) != len(value):
    raise ModuleError(f"Module {rel}: {key} entries must be non-empty strings")
  return items


def load_modules(layout: layout.RepoLayout, facts: SystemFacts) -> ModuleConfig:
  """Execute all modules in modules_dir and return a combined ModuleConfig."""
  modules_dir = layout.modules_dir
  if not modules_dir.is_dir():
    raise RepoError(f"Missing modules directory: {modules_dir}")

  config = ModuleConfig()
  injected = _build_globals(layout, facts)

  for module_path in sorted(layout.fast_scan(modules_dir)):
    rel = module_path.relative_to(modules_dir)
    if module_path.suffix != ".py" or any(p.startswith("_") for p in rel.parts) or not module_path.is_file():
      continue

    mod = _execute_module(module_path, rel, injected)

    if (v := getattr(mod, "PACKAGES", None)) is not None:
      config.packages.extend(_str_list(rel, "PACKAGES", v))
    if (v := getattr(mod, "SYSTEM_UNITS", None)) is not None:
      config.system_units.extend(_str_list(rel, "SYSTEM_UNITS", v))
    if (v := getattr(mod, "USER_UNITS", None)) is not None:
      config.user_units.extend(_str_list(rel, "USER_UNITS", v))
    if (v := getattr(mod, "POST_HOOKS", None)) is not None:
      config.post_hooks.extend(_str_list(rel, "POST_HOOKS", v))
    if (v := getattr(mod, "CHANGE_HOOKS", None)) is not None:
      if not isinstance(v, dict):
        raise ModuleError(f"Module {rel}: CHANGE_HOOKS must be a dict of path -> hooks")
      for path, hooks in v.items():
        if not isinstance(path, str) or not path.strip():
          raise ModuleError(f"Module {rel}: CHANGE_HOOKS keys must be non-empty strings")
        config.change_hooks.setdefault(path.strip(), []).extend(_str_list(rel, f"CHANGE_HOOKS[{path!r}]", hooks))

  return config
