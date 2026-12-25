"""Repository layout and path translation for trued."""

from __future__ import annotations

import pwd
from dataclasses import dataclass
from pathlib import Path

from trued import __app_name__
from trued.common.errors import PathError, RepoError
from trued.common.paths import normalize_path


@dataclass(frozen=True)
class RepoLayout:
  root: Path
  user: str
  user_home: Path

  def __post_init__(self) -> None:
    try:
      root = normalize_path(self.root)
      home = normalize_path(self.user_home)
    except PathError as exc:
      raise RepoError(str(exc)) from exc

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
    raw = Path(repo_path)
    try:
      p = normalize_path(
        raw,
        allowed_roots=self.managed if raw.is_absolute() else None,
        require_relative=not raw.is_absolute(),
      )
    except PathError as exc:
      raise RepoError(str(exc)) from exc

    rel = p.relative_to(self.root) if p.is_absolute() else p

    match rel.parts:
      case ("files", *rest):
        return Path("/", *rest)
      case ("home", *rest):
        return self.user_home.joinpath(*rest)
      case _:
        allowed = ", ".join(f"{d.name}/" for d in self.managed)
        raise RepoError(f"Path must be inside {allowed}: {repo_path}")

  def to_repo_path(self, system_path: str | Path) -> Path:
    """Convert an absolute system path to its equivalent absolute path in the repo."""
    try:
      p = normalize_path(system_path)
    except PathError as exc:
      raise RepoError(str(exc)) from exc

    try:
      return self.home_dir / p.relative_to(self.user_home)
    except ValueError:
      return self.files_dir / p.relative_to("/")
