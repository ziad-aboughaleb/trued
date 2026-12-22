"""Repository and system path definitions."""

from __future__ import annotations

import os
import pwd
import re
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from trued.common.errors import RepoError

_PREFIX_RE = re.compile(r"^(?P<prefixes>(?:(?:ns|[0-7]{3,4})\.)*)(?P<sep>--\.)?(?P<name>.+)$")
_LITERAL_SEP = "--."
DEFAULT_FILE_MODE = 0o644
DEFAULT_DIR_MODE = 0o755


@dataclass(frozen=True, slots=True)
class PathMeta:
  """Metadata extracted from custom repo filename prefixes."""

  mode: int | None = None
  no_sync: bool = False


def _parse_name(filename: str) -> tuple[str, PathMeta]:
  """Strip leading `ns.` and octal mode prefixes, returning (clean_name, PathMeta)."""
  if not (match := _PREFIX_RE.match(filename)):
    return filename, PathMeta()

  prefixes = match.group("prefixes")
  sep = match.group("sep")
  if not prefixes and not sep:
    return filename, PathMeta()

  mode: int | None = None
  no_sync = False
  if prefixes:
    for token in prefixes.rstrip(".").split("."):
      if token == "ns":
        no_sync = True
      else:
        mode = int(token, 8)
  return match.group("name"), PathMeta(mode=mode, no_sync=no_sync)


def _needs_literal_sep(name: str) -> bool:
  if name.startswith(_LITERAL_SEP):
    return True
  match = _PREFIX_RE.match(name)
  return bool(match and match.group("prefixes"))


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


def _default_user() -> str:
  return os.environ.get("SUDO_USER") or os.environ.get("USER", "")


def _target_home(user: str) -> Path:
  if not user:
    return Path.home()
  try:
    return Path(pwd.getpwnam(user).pw_dir)
  except KeyError as exc:
    raise RepoError(f"Unknown user: {user}") from exc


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

  def missing(self) -> list[Path]:
    return [p for p in (self.files_dir, self.home_dir, self.modules_dir) if not p.is_dir()]

  def validate_repo(self) -> Self:
    if missing := self.missing():
      raise RepoError(f"Missing: {', '.join(map(str, missing))}")
    return self

  def repo_to_system(self, repo_path: Path) -> tuple[Path, PathMeta]:
    """Map repo/files/... or repo/home/... to (system_target, PathMeta)."""
    rel = repo_path
    if repo_path.is_absolute():
      if not repo_path.is_relative_to(self.root):
        raise RepoError(f"Path not inside {self.root}: {repo_path}")
      rel = repo_path.relative_to(self.root)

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
    """Map an absolute system or home path to its mirror inside the repo."""
    if not system_path.is_relative_to("/") or ".." in system_path.parts:
      raise RepoError(f"Invalid system path: {system_path}")
    if system_path in (Path("/"), self.home_path):
      raise RepoError(f"Cannot map bare root or home directory: {system_path}")

    sep = _LITERAL_SEP if _needs_literal_sep(system_path.name) else ""
    repo_name = f"{_format_mode_prefix(system_path)}{sep}{system_path.name}"
    if system_path.is_relative_to(self.home_path):
      return self.home_dir / system_path.relative_to(self.home_path).with_name(repo_name)
    return self.files_dir / system_path.relative_to("/").with_name(repo_name)


def fast_scan(
  root: str | os.PathLike[str] = "/",
  ignore_exact: set[str] | None = None,
  ignore_patterns: Sequence[str] | None = None,
) -> Iterator[Path]:
  """Fast recursive scan with O(1) exact skips and optional regex pruning."""
  exact = ignore_exact or set()
  ignore_re = re.compile("|".join(f"(?:{p})" for p in ignore_patterns)) if ignore_patterns else None

  def _scan(path: str) -> Iterator[Path]:
    try:
      with os.scandir(path) as it:
        for entry in it:
          p = entry.path
          if p in exact or (ignore_re and ignore_re.search(p)):
            continue
          if entry.is_file(follow_symlinks=False) or entry.is_symlink():
            yield Path(p)
          elif entry.is_dir(follow_symlinks=False):
            yield from _scan(p)
    except (PermissionError, FileNotFoundError, NotADirectoryError):
      pass

  yield from _scan(os.fspath(root))
