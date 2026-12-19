"""Repository and system path definitions."""

from __future__ import annotations

import pwd
from pathlib import Path
from typing import Self

from trued import __app_name__
from trued.common.context import ctx
from trued.common.errors import RepoError


def _target_home() -> Path:
  """Return target user's home directory from ctx.user."""
  if ctx.user:
    try:
      return Path(pwd.getpwnam(ctx.user).pw_dir)
    except KeyError as exc:
      raise RepoError(f"Unknown user: {ctx.user}") from exc
  return Path.home()


class RepoLayout:
  """Singleton representing the resolved trued repository layout."""

  _instance: Self | None = None
  root: Path

  def __new__(cls, root: Path | None = None) -> Self:
    if cls._instance is None:
      if root is None:
        raise RepoError("RepoLayout has not been initialized with a root path")
      cls._instance = super().__new__(cls)
      cls._instance.root = root.expanduser().resolve()
    elif root is not None:
      cls._instance.root = root.expanduser().resolve()
    return cls._instance

  @classmethod
  def reset(cls) -> None:
    """Clear singleton instance (for tests)."""
    cls._instance = None

  @property
  def manifest(self) -> Path:
    return self.root / f"{__app_name__}.toml"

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
  def required_paths(self) -> tuple[Path, ...]:
    return (self.files_dir, self.home_dir, self.modules_dir)

  def missing(self) -> list[Path]:
    """Return required repo entries that do not exist."""
    return [p for p in self.required_paths if not p.is_dir()]

  def is_valid(self) -> bool:
    return not self.missing()

  def repo_to_system(self, repo_path: Path) -> Path:
    """Map repo/files/ or repo/home/ path to its system target."""
    try:
      rel = repo_path.relative_to(self.root)
    except ValueError as exc:
      raise RepoError(f"path not inside {self.files_dir} or {self.home_dir}: {repo_path}") from exc
    if rel.parts[0] == "files":
      return Path("/") / Path(*rel.parts[1:])
    if rel.parts[0] == "home":
      return _target_home() / Path(*rel.parts[1:])
    raise RepoError(f"path not inside {self.files_dir} or {self.home_dir}: {repo_path}")

  def system_to_repo(self, system_path: Path) -> Path:
    """Map system/home path to its mirror inside repo."""
    target_home = _target_home()
    try:
      return self.home_dir / system_path.relative_to(target_home)
    except ValueError:
      return self.files_dir / system_path.relative_to("/")


def validate_repo(repo: RepoLayout) -> RepoLayout:
  """Raise RepoError if repo is missing required entries."""
  if missing := repo.missing():
    raise RepoError(f"Missing: {', '.join(str(p) for p in missing)}")
  return repo
