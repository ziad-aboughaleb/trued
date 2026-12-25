"""Generalized filesystem helpers for files, symlinks, and directories."""

from __future__ import annotations

import glob
import grp
import hashlib
import os
import pwd
import re
import shutil
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from trued.common.errors import TruedError

PathKind = Literal["file", "dir", "symlink"]


@dataclass(frozen=True)
class PathInfo:
  path: Path
  kind: PathKind
  mode: int
  size: int
  sha256: str | None = None
  target: str | None = None


def hash_file(path: Path, *, chunk_size: int = 65536) -> str | None:
  """Compute SHA-256 digest of a regular file without following symlinks."""
  try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
      st = os.fstat(fd)
      if not stat.S_ISREG(st.st_mode):
        return None
      h = hashlib.sha256()
      with os.fdopen(fd, "rb", closefd=False) as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
          h.update(chunk)
      return h.hexdigest()
    finally:
      os.close(fd)
  except OSError:
    return None


def read(path: Path) -> PathInfo:
  """Inspect *path* (file, dir, or symlink) without following symlinks."""
  try:
    st = os.lstat(path)
  except OSError as exc:
    raise TruedError(f"Cannot inspect {path}: {exc}") from exc

  mode = stat.S_IMODE(st.st_mode)
  if stat.S_ISLNK(st.st_mode):
    return PathInfo(path=path, kind="symlink", mode=mode, size=st.st_size, target=os.readlink(path))
  if stat.S_ISDIR(st.st_mode):
    return PathInfo(path=path, kind="dir", mode=mode, size=st.st_size)
  if stat.S_ISREG(st.st_mode):
    return PathInfo(path=path, kind="file", mode=mode, size=st.st_size, sha256=hash_file(path))
  raise TruedError(f"Unsupported file type at {path}")


def _copy_file_nofollow(src: Path, dst: Path, *, chunk_size: int = 65536) -> None:
  """Copy a regular file's bytes without following symlinks on src or dst."""
  src_fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
  try:
    # Unlink an existing symlink at dst so O_NOFOLLOW won't fail or follow it
    if dst.is_symlink():
      dst.unlink()
    dst_fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
      with os.fdopen(src_fd, "rb", closefd=False) as sf, os.fdopen(dst_fd, "wb", closefd=False) as df:
        for chunk in iter(lambda: sf.read(chunk_size), b""):
          df.write(chunk)
    finally:
      os.close(dst_fd)
  finally:
    os.close(src_fd)


def copy(src: Path, dst: Path) -> None:
  """Copy a file, symlink, or directory tree from *src* to *dst* without following symlinks or altering modes."""
  try:
    st = os.lstat(src)
  except OSError as exc:
    raise TruedError(f"Source does not exist: {src}") from exc

  dst.parent.mkdir(parents=True, exist_ok=True)

  if stat.S_ISLNK(st.st_mode):
    if dst.exists() or dst.is_symlink():
      dst.unlink()
    os.symlink(os.readlink(src), dst)
  elif stat.S_ISDIR(st.st_mode):
    shutil.copytree(
      src,
      dst,
      symlinks=True,
      copy_function=_copy_file_nofollow,
      dirs_exist_ok=True,
    )
  elif stat.S_ISREG(st.st_mode):
    try:
      _copy_file_nofollow(src, dst)
    except OSError as exc:
      raise TruedError(f"Failed to copy {src} to {dst}: {exc}") from exc
  else:
    raise TruedError(f"Unsupported source type: {src}")


def set_metadata(
  path: Path,
  *,
  owner: str | int | None = None,
  group: str | int | None = None,
  mode: int | None = None,
) -> None:
  """Set owner, group, and/or mode on *path* (no-op for fields left as None)."""
  try:
    uid = pwd.getpwnam(owner).pw_uid if isinstance(owner, str) else (-1 if owner is None else owner)
    gid = grp.getgrnam(group).gr_gid if isinstance(group, str) else (-1 if group is None else group)
    if uid != -1 or gid != -1:
      os.chown(path, uid, gid, follow_symlinks=False)
    if mode is not None and not path.is_symlink():
      os.chmod(path, mode)
  except (KeyError, OSError) as exc:
    raise TruedError(f"Failed to set metadata on {path}: {exc}") from exc


def delete(path: Path, *, stop_at: Path = Path("/")) -> None:
  """Delete a file, symlink, or directory tree at *path* and prune empty parents up to *stop_at*."""
  if not path.is_absolute():
    raise TruedError(f"Refusing to delete non-absolute path as root: {path}")
  if not stop_at.is_absolute():
    raise TruedError(f"stop_at must be absolute: {stop_at}")
  if path == stop_at or not path.is_relative_to(stop_at):
    raise TruedError(f"Refusing to delete {path}: not strictly inside {stop_at}")

  if path.is_symlink() or path.is_file():
    path.unlink(missing_ok=True)
  elif path.is_dir():
    shutil.rmtree(path)
  else:
    return

  parent = path.parent
  while parent != stop_at and parent != parent.parent:
    try:
      parent.rmdir()
    except OSError:
      break
    parent = parent.parent


def diff(a: Path, b: Path) -> bool:
  """Return True if *a* and *b* have the same content (or link target)."""
  try:
    sa, sb = os.lstat(a), os.lstat(b)
  except OSError:
    return False

  if stat.S_IFMT(sa.st_mode) != stat.S_IFMT(sb.st_mode):
    return False
  if stat.S_ISLNK(sa.st_mode):
    return os.readlink(a) == os.readlink(b)
  if stat.S_ISREG(sa.st_mode):
    if sa.st_size != sb.st_size:
      return False
    return hash_file(a) == hash_file(b)
  return stat.S_ISDIR(sa.st_mode)


def scan(
  root: str | os.PathLike[str] = "/",
  ignore_exact: set[str] | None = None,
  ignore_patterns: Sequence[str] | None = None,
  *,
  include_dirs: bool = False,
) -> Iterator[Path]:
  """Fast scan with exact/regex pruning, glob roots, and hidden files included."""
  exact = {p.rstrip("/") or "/" for p in ignore_exact} if ignore_exact else set()
  ignore_re = re.compile("|".join(f"(?:{p})" for p in ignore_patterns)) if ignore_patterns else None

  def _ignored(p: str) -> bool:
    return p in exact or bool(ignore_re and ignore_re.search(p))

  def _scan(path: str) -> Iterator[Path]:
    try:
      with os.scandir(path) as it:
        for entry in it:
          p = entry.path
          if _ignored(p):
            continue
          if entry.is_file(follow_symlinks=False) or entry.is_symlink():
            yield Path(p)
          elif entry.is_dir(follow_symlinks=False):
            if include_dirs:
              yield Path(p)
            yield from _scan(p)
    except (PermissionError, FileNotFoundError, NotADirectoryError):
      pass

  root_str = os.fspath(root)
  if glob.has_magic(root_str):
    base = root_str.split("**", 1)[0].rstrip("/") or "/"
    for match in glob.iglob(root_str, recursive=True, include_hidden=True):
      norm = match.rstrip("/") or "/"
      if norm == base or _ignored(norm):
        continue
      p = Path(norm)
      if p.is_symlink() or p.is_file() or (include_dirs and p.is_dir()):
        yield p
  else:
    yield from _scan(root_str)
