"""Repository layout and path translation for trued."""

from __future__ import annotations

import os
import pwd
from dataclasses import dataclass

from trued import __app_name__
from trued.common.errors import ConfigError, PathError
from trued.common.paths import normalize_path


@dataclass(frozen=True)
class RepoLayout:
  root: str
  user: str
  user_home: str

  def __post_init__(self) -> None:
    try:
      root = normalize_path(self.root)
      home = normalize_path(self.user_home)
    except PathError as exc:
      raise ConfigError(str(exc)) from exc

    object.__setattr__(self, "root", root)
    object.__setattr__(self, "user_home", home)

  @classmethod
  def from_user(cls, root: str, user: str) -> RepoLayout:
    """Create a RepoLayout by resolving the user's home directory from pwd."""
    try:
      home = pwd.getpwnam(user).pw_dir
    except KeyError as exc:
      raise ConfigError(f"User does not exist: {user!r}") from exc
    return cls(root=root, user=user, user_home=home)

  @property
  def files_dir(self) -> str:
    return os.path.join(self.root, "files")

  @property
  def home_dir(self) -> str:
    return os.path.join(self.root, "home")

  @property
  def modules_dir(self) -> str:
    return os.path.join(self.root, "modules")

  @property
  def manifest(self) -> str:
    return os.path.join(self.root, f"{__app_name__}.toml")

  @property
  def managed(self) -> tuple[str, ...]:
    """Return directories whose contents are synced to the system."""
    return (self.files_dir, self.home_dir)

  @property
  def required(self) -> tuple[str, ...]:
    """Return paths required for a valid repository (manifest is optional)."""
    return (self.files_dir, self.home_dir, self.modules_dir)

  @property
  def missing(self) -> tuple[str, ...]:
    """Return any required directories that are missing or not directories."""
    return tuple(p for p in self.required if not os.path.isdir(p))

  def validate(self) -> None:
    """Validate that the repository root and required directories exist."""
    if not os.path.isdir(self.root):
      raise ConfigError(f"Repository root does not exist: {self.root}")

    missing = self.missing
    if missing:
      names = ", ".join(os.path.basename(p) for p in missing)
      raise ConfigError(f"Repository is missing required directories: {names}")

  def to_system_path(self, repo_path: str) -> str:
    """Convert a repo path (relative or absolute) to its equivalent system path."""
    is_abs = os.path.isabs(repo_path)
    try:
      p = normalize_path(
        repo_path,
        allowed_roots=self.managed if is_abs else None,
        require_relative=not is_abs,
      )
    except PathError as exc:
      raise ConfigError(str(exc)) from exc

    rel = os.path.relpath(p, self.root) if is_abs else p
    parts = rel.split(os.sep)

    match parts:
      case ["files", *rest]:
        return os.path.join("/", *rest)
      case ["home", *rest]:
        return os.path.join(self.user_home, *rest)
      case _:
        allowed = ", ".join(f"{os.path.basename(d)}/" for d in self.managed)
        raise ConfigError(f"Path must be inside {allowed}: {repo_path}")

  def to_repo_path(self, system_path: str) -> str:
    """Convert an absolute system path to its equivalent absolute path in the repo."""
    try:
      p = normalize_path(system_path)
    except PathError as exc:
      raise ConfigError(str(exc)) from exc

    if os.path.commonpath((self.user_home, p)) == self.user_home:
      rel = os.path.relpath(p, self.user_home)
      return self.home_dir if rel == "." else os.path.join(self.home_dir, rel)

    rel = os.path.relpath(p, "/")
    return self.files_dir if rel == "." else os.path.join(self.files_dir, rel)
