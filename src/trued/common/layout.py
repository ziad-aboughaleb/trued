"""Repository layout and path translation for trued."""

from __future__ import annotations

import posixpath
import pwd
from dataclasses import dataclass
from pathlib import Path

from trued import __app_name__
from trued.common.errors import RepoError


def _norm_path(raw: str | Path, label: str = "Path") -> Path:
  s = str(raw)
  if not s or "\x00" in s:
    raise RepoError(f"Invalid {label.lower()}: {raw!r}")
  if s.startswith("//"):
    s = "/" + s.lstrip("/")
  return Path(posixpath.normpath(s))


@dataclass(frozen=True)
class RepoLayout:
  root: Path
  user: str
  user_home: Path

  def __post_init__(self) -> None:
    root = _norm_path(self.root, "Repository root")
    home = _norm_path(self.user_home, "User home")
    if not root.is_absolute():
      raise RepoError(f"Repository root must be an absolute path: {self.root!r}")
    if not home.is_absolute():
      raise RepoError(f"User home must be an absolute path: {self.user_home!r}")

    object.__setattr__(self, "root", root)
    object.__setattr__(self, "user_home", home)

  @classmethod
  def from_user(cls, root: str | Path, user: str) -> RepoLayout:
    """Create a RepoLayout by resolving the user's home directory from pwd."""
    try:
      home = pwd.getpwnam(user).pw_dir
    except KeyError as exc:
      raise RepoError(f"User does not exist: {user!r}") from exc
    return cls(root=Path(root), user=user, user_home=Path(home))

  @property
  def files_dir(self) -> Path:
    return self.root / "files"

  @property
  def home_dir(self) -> Path:
    return self.root / "home"

  @property
  def modules_dir(self) -> Path:
    return self.root / "modules"

  @property
  def manifest(self) -> Path:
    return self.root / f"{__app_name__}.toml"

  @property
  def managed(self) -> tuple[Path, ...]:
    """Return directories whose contents are synced to the system."""
    return (self.files_dir, self.home_dir)

  @property
  def required(self) -> tuple[Path, ...]:
    """Return paths required for a valid repository (manifest is optional)."""
    return (self.files_dir, self.home_dir, self.modules_dir)

  @property
  def missing(self) -> tuple[Path, ...]:
    """Return any required directories that are missing or not directories."""
    return tuple(p for p in self.required if not p.is_dir())

  def validate(self) -> None:
    """Validate that the repository root and required directories exist."""
    if not self.root.is_dir():
      raise RepoError(f"Repository root does not exist: {self.root}")

    missing = self.missing
    if missing:
      names = ", ".join(p.name for p in missing)
      raise RepoError(f"Repository is missing required directories: {names}")

  def to_system_path(self, repo_path: str | Path) -> Path:
    """Convert a repo path (relative or absolute) to its equivalent system path."""
    p = _norm_path(repo_path)
    if p.is_absolute():
      try:
        rel = p.relative_to(self.root)
      except ValueError as exc:
        raise RepoError(f"Path is outside repository root: {repo_path}") from exc
    else:
      rel = p

    match rel.parts:
      case ("files", *rest):
        return Path("/", *rest)
      case ("home", *rest):
        return self.user_home.joinpath(*rest)
      case _:
        allowed = ", ".join(f"{n}/" for n in self.managed)
        raise RepoError(f"Path must be inside {allowed}: {repo_path}")

  def to_repo_path(self, system_path: str | Path) -> Path:
    """Convert an absolute system path to its equivalent absolute path in the repo."""
    p = _norm_path(system_path, "System path")
    if not p.is_absolute():
      raise RepoError(f"System path must be absolute: {system_path}")

    try:
      return self.home_dir / p.relative_to(self.user_home)
    except ValueError:
      return self.files_dir / p.relative_to("/")
