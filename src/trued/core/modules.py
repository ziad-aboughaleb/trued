"""Load and execute user modules from layout.modules_dir."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import trued
from trued.common import paths
from trued.common.errors import ModuleError, RepoError
from trued.common.system import SystemFacts

EXPORTED_KEYS: tuple[str, ...] = (
  "PACKAGES",
  "SYSTEM_UNITS",
  "USER_UNITS",
  "CHANGE_HOOKS",
  "POST_HOOKS",
)


def _build_globals(layout: paths.RepoLayout, facts: SystemFacts) -> dict[str, Any]:
  return {
    "__app_name__": trued.__app_name__,
    "__version__": trued.__version__,
    "__repo_root__": layout.root,
    "__user__": layout.user,
    "__hostname__": facts.hostname,
    "__cpu_vendor__": facts.cpu_vendor,
    "__gpu_vendors__": facts.gpu_vendors,
    "__is_laptop__": facts.is_laptop,
  }


def _execute_module(path: Path, injected: dict[str, Any]) -> Any:
  """Load a single module file with injected globals already present."""
  spec = importlib.util.spec_from_file_location(f"trued_user_module_{path.stem}", path)
  if spec is None or spec.loader is None:
    raise ModuleError(f"Cannot load module: {path}")

  module = importlib.util.module_from_spec(spec)
  module.__dict__.update(injected)
  try:
    spec.loader.exec_module(module)
  except Exception as exc:
    raise ModuleError(f"Failed executing module {path.name}: {exc}") from exc
  return module


def load_modules(layout: paths.RepoLayout, facts: SystemFacts) -> dict[str, list[Any]]:
  """Execute all modules in modules_dir and return combined configuration dicts."""
  modules_dir = layout.modules_dir
  if not modules_dir.is_dir():
    raise RepoError(f"Missing modules directory: {modules_dir}")

  combined: dict[str, list[Any]] = {key: [] for key in EXPORTED_KEYS}
  injected = _build_globals(layout, facts)

  for module_path in sorted(modules_dir.glob("*.py")):
    if module_path.name.startswith("_"):
      continue

    module = _execute_module(module_path, injected)
    for key in EXPORTED_KEYS:
      value = getattr(module, key, None)
      if value is None:
        continue
      if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set)):
        raise ModuleError(f"Module {module_path.name}: {key} must be a list, tuple, or set")
      combined[key].extend(value)

  return combined
