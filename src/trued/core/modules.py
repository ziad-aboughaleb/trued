"""Python module loading, aggregation, and safety checks."""

from __future__ import annotations

import fnmatch
import importlib.util
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout

MODULE_ATTRS: tuple[str, ...] = (
  "PACKAGES",
  "SYSTEMD_UNITS",
  "SYSTEMD_USER_UNITS",
  "CHANGE_HOOKS",
  "POST_HOOKS",
)

PROTECTED_PACKAGES: Mapping[str, frozenset[str]] = MappingProxyType(
  {
    "base": frozenset({"base"}),
    "kernel": frozenset({"linux*"}),
    "init": frozenset(
      {
        "systemd",
        "openrc",
        "runit",
        "s6",
        "s6-rc",
        "dinit",
        "sysvinit",
        "shepherd",
        "finit",
        "busybox",
      }
    ),
    "bootloader": frozenset(
      {
        "grub",
        "refind",
        "syslinux",
        "limine",
        "systemd-boot-manager",
        "efibootmgr",
        "lilo",
        "elilo",
        "clover",
        "opencore",
        "rEFIt",
        "uboot*",
        "coreboot*",
      }
    ),
  }
)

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
    """Map each watched file path to all hooks registered for it across modules."""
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


def _validate_protected_packages(packages: frozenset[str]) -> None:
  """Ensure every critical category in PROTECTED_PACKAGES has at least one match."""
  missing = [
    category
    for category, patterns in PROTECTED_PACKAGES.items()
    if not any(fnmatch.fnmatchcase(pkg, pat) for pkg in packages for pat in patterns)
  ]
  if missing:
    cats = ", ".join(missing)
    raise RepoError(f"Missing protected package category(ies): {cats}")


def load_module(path: Path) -> Module:
  """Import and validate a single Python module file."""
  spec = importlib.util.spec_from_file_location(f"trued_user_module_{path.stem}", path)
  if spec is None or spec.loader is None:
    raise RepoError(f"Cannot load module spec for {path}")

  mod = importlib.util.module_from_spec(spec)
  try:
    spec.loader.exec_module(mod)
  except Exception as exc:
    raise RepoError(f"Failed to execute module {path}: {exc}") from exc

  return Module(
    name=path.stem,
    path=path,
    packages=_str_tuple(getattr(mod, "PACKAGES", None), "PACKAGES", path),
    units=_str_tuple(getattr(mod, "SYSTEMD_UNITS", None), "SYSTEMD_UNITS", path),
    user_units=_str_tuple(getattr(mod, "SYSTEMD_USER_UNITS", None), "SYSTEMD_USER_UNITS", path),
    change_hooks=_change_hook_map(getattr(mod, "CHANGE_HOOKS", None), "CHANGE_HOOKS", path),
    post_hooks=_hook_tuple(getattr(mod, "POST_HOOKS", None), "POST_HOOKS", path),
  )


def load_modules(repo: RepoLayout | None = None, *, check_protected: bool = True) -> ModuleSet:
  """Load all *.py modules from modules/ (skipping _*.py helpers)."""
  layout = repo or RepoLayout()
  if not layout.modules_dir.is_dir():
    raise RepoError(f"Missing modules directory: {layout.modules_dir}")

  paths = sorted(p for p in layout.modules_dir.glob("*.py") if not p.name.startswith("_"))
  if not paths:
    raise RepoError(f"Modules directory is empty: {layout.modules_dir}")

  module_set = ModuleSet(tuple(load_module(p) for p in paths))
  if check_protected:
    _validate_protected_packages(module_set.packages)
  return module_set
