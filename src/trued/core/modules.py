"""Load and execute user modules from layout.modules_dir."""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass, field
from typing import Any

import trued
from trued.common import fs, layout
from trued.common.errors import ConfigError
from trued.common.system import SystemFacts


@dataclass(frozen=True, slots=True)
class Context:
  app_name: str
  version: str
  repo_root: str
  user: str
  hostname: str
  cpu_vendor: str
  gpu_vendors: tuple[str, ...]
  is_laptop: bool


@dataclass(slots=True)
class ModuleConfig:
  """Aggregated declarations loaded from all user modules."""

  packages: list[str] = field(default_factory=list)
  system_units: list[str] = field(default_factory=list)
  user_units: list[str] = field(default_factory=list)
  change_hooks: dict[str, list[str]] = field(default_factory=dict)
  post_hooks: list[str] = field(default_factory=list)


def _execute_module(path: str, rel: str) -> Any:
  stem, _ = os.path.splitext(rel)
  mod_name = "trued_user_module_" + stem.replace(os.sep, "_")
  spec = importlib.util.spec_from_file_location(mod_name, path)
  if spec is None or spec.loader is None:
    raise ConfigError(f"Cannot load module: {rel}")

  module = importlib.util.module_from_spec(spec)
  try:
    spec.loader.exec_module(module)
  except ConfigError:
    raise
  except Exception as exc:
    raise ConfigError(f"Failed executing module {rel}: {exc}") from exc
  return module


def _str_list(rel: str, key: str, value: Any) -> list[str]:
  if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set)):
    raise ConfigError(f"Module {rel}: {key} must be a list, tuple, or set")
  items = [s.strip() for s in value if isinstance(s, str) and s.strip()]
  if len(items) != len(value):
    raise ConfigError(f"Module {rel}: {key} entries must be non-empty strings")
  return items


def load_modules(repo_layout: layout.RepoLayout, facts: SystemFacts) -> ModuleConfig:
  modules_dir = repo_layout.modules_dir
  if not os.path.isdir(modules_dir):
    raise ConfigError(f"Missing modules directory: {modules_dir}")

  ctx = Context(
    app_name=trued.__app_name__,
    version=trued.__version__,
    repo_root=repo_layout.root,
    user=repo_layout.user,
    hostname=facts.hostname,
    cpu_vendor=facts.cpu_vendor,
    gpu_vendors=facts.gpu_vendors,
    is_laptop=facts.is_laptop,
  )

  config = ModuleConfig()
  for module_path in sorted(fs.get_system_tree(modules_dir)):
    rel = os.path.relpath(module_path, modules_dir)
    if (
      not module_path.endswith(".py")
      or any(p.startswith("_") for p in rel.split(os.sep))
      or not os.path.isfile(module_path)
    ):
      continue

    mod = _execute_module(module_path, rel)
    if callable(fn := getattr(mod, "configure", None)):
      fn(ctx)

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
        raise ConfigError(f"Module {rel}: CHANGE_HOOKS must be a dict of path -> hooks")
      for path, hooks in v.items():
        if not isinstance(path, str) or not path.strip():
          raise ConfigError(f"Module {rel}: CHANGE_HOOKS keys must be non-empty strings")
        config.change_hooks.setdefault(path.strip(), []).extend(_str_list(rel, f"CHANGE_HOOKS[{path!r}]", hooks))

  return config
