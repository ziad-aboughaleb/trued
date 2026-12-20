"""Repository and system path definitions."""

from __future__ import annotations

import os
import pwd
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from trued.common.errors import RepoError


def _target_home(user: str) -> Path:
  """Return target user's home directory."""
  if not user:
    return Path.home()
  try:
    return Path(pwd.getpwnam(user).pw_dir)
  except KeyError as exc:
    raise RepoError(f"Unknown user: {user}") from exc


def _default_user() -> str:
  return os.environ.get("SUDO_USER") or os.environ.get("USER", "")


@dataclass(frozen=True)
class RepoLayout:
  """Immutable representation of the resolved trued repository layout."""

  root: Path
  user: str = field(default_factory=_default_user)
  home_path: Path = field(init=False)

  def __post_init__(self) -> None:
    object.__setattr__(self, "root", self.root.expanduser().resolve())
    object.__setattr__(self, "home_path", _target_home(self.user))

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

  def validate_repo(self) -> Self:
    """Raise RepoError if repo is missing required entries."""
    if missing := self.missing():
      raise RepoError(f"Missing: {', '.join(str(p) for p in missing)}")
    return self

  def repo_to_system(self, repo_path: Path) -> Path:
    """Map repo/files/... or repo/home/... (absolute or relative to root) to its system target."""
    if repo_path.is_absolute():
      try:
        rel = repo_path.relative_to(self.root)
      except ValueError as exc:
        raise RepoError(f"Path not inside {self.files_dir} or {self.home_dir}: {repo_path}") from exc
    else:
      rel = repo_path

    if len(rel.parts) < 2 or ".." in rel.parts:
      raise RepoError(f"Invalid repo path: {repo_path}")

    prefix, tail = rel.parts[0], Path(*rel.parts[1:])
    if prefix == "files":
      return Path("/") / tail
    if prefix == "home":
      return self.home_path / tail
    raise RepoError(f"Path not inside {self.files_dir} or {self.home_dir}: {repo_path}")

  def system_to_repo(self, system_path: Path) -> Path:
    """Map an absolute system or home path to its mirror inside the repo."""
    if not system_path.is_absolute() or ".." in system_path.parts:
      raise RepoError(f"Invalid system path: {system_path}")
    if system_path in (Path("/"), self.home_path):
      raise RepoError(f"Cannot map bare root or home directory: {system_path}")
    try:
      return self.home_dir / system_path.relative_to(self.home_path)
    except ValueError:
      return self.files_dir / system_path.relative_to("/")
