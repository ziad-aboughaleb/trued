"""Repository and system path definitions."""

from __future__ import annotations

import os
import pwd
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from trued.common.errors import RepoError

# Matches leading octal mode (3-4 digits) and/or "ns." prefixes in any order.
_PREFIX_RE = re.compile(r"^(?P<prefixes>(?:(?:ns|[0-7]{3,4})\.)+)(?P<name>.+)$")
_OCTAL_RE = re.compile(r"^[0-7]{3,4}$")

DEFAULT_FILE_MODE = 0o644
DEFAULT_DIR_MODE = 0o755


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


@dataclass(frozen=True, slots=True)
class PathMeta:
  """Metadata extracted from custom repo filename prefixes."""

  mode: int | None = None
  no_sync: bool = False


def _parse_name(filename: str) -> tuple[str, PathMeta]:
  """Strip leading `ns.` and octal mode prefixes, returning (clean_name, PathMeta)."""
  match = _PREFIX_RE.match(filename)
  if not match:
    return filename, PathMeta()

  mode: int | None = None
  no_sync = False

  for token in match.group("prefixes").rstrip(".").split("."):
    if token == "ns":
      no_sync = True
    elif _OCTAL_RE.match(token):
      mode = int(token, 8)

  return match.group("name"), PathMeta(mode=mode, no_sync=no_sync)


def _format_mode_prefix(system_path: Path) -> str:
  """Return '{octal}.' prefix if system_path has non-default permissions, else ''."""
  try:
    st = system_path.lstat()
  except OSError:
    return ""

  if stat.S_ISLNK(st.st_mode):
    return ""

  mode = stat.S_IMODE(st.st_mode)
  default = DEFAULT_DIR_MODE if stat.S_ISDIR(st.st_mode) else DEFAULT_FILE_MODE
  if mode == default:
    return ""

  return f"{mode:04o}." if mode > 0o777 else f"{mode:03o}."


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

  def repo_to_system(self, repo_path: Path) -> tuple[Path, PathMeta]:
    """Map repo/files/... or repo/home/... to (system_target, PathMeta)."""
    if repo_path.is_absolute():
      try:
        rel = repo_path.relative_to(self.root)
      except ValueError as exc:
        raise RepoError(f"Path not inside {self.files_dir} or {self.home_dir}: {repo_path}") from exc
    else:
      rel = repo_path

    if len(rel.parts) < 2 or ".." in rel.parts:
      raise RepoError(f"Invalid repo path: {repo_path}")

    prefix, *rest = rel.parts
    clean_name, meta = _parse_name(rest[-1])
    tail = Path(*rest[:-1], clean_name)

    if prefix == "files":
      return Path("/") / tail, meta
    if prefix == "home":
      return self.home_path / tail, meta
    raise RepoError(f"Path not inside {self.files_dir} or {self.home_dir}: {repo_path}")

  def system_to_repo(self, system_path: Path) -> Path:
    """Map an absolute system or home path to its mirror inside the repo, preserving non-default permissions."""
    if not system_path.is_absolute() or ".." in system_path.parts:
      raise RepoError(f"Invalid system path: {system_path}")
    if system_path in (Path("/"), self.home_path):
      raise RepoError(f"Cannot map bare root or home directory: {system_path}")

    prefix = _format_mode_prefix(system_path)
    repo_name = f"{prefix}{system_path.name}"

    try:
      rel = system_path.relative_to(self.home_path)
      return self.home_dir / rel.with_name(repo_name)
    except ValueError:
      rel = system_path.relative_to("/")
      return self.files_dir / rel.with_name(repo_name)
