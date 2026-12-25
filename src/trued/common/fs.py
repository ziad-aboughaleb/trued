"""Filesystem helpers for files, symlinks, and directories."""

from __future__ import annotations

import grp
import hashlib
import os
import pwd
import shutil
import stat
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from trued.common.errors import FileError, PathError
from trued.common.ignores import make_ignore_matcher
from trued.common.paths import normalize_path

PathKind = Literal["file", "dir", "symlink"]


@dataclass(frozen=True)
class PathInfo:
  path: Path
  kind: PathKind
  mode: int
  size: int
  sha256: str | None = None
  target: Path | None = None


def hash_file(path: Path, *, chunk_size: int = 65536) -> str | None:
  """Return SHA-256 hex digest for a regular file without following symlinks, or None."""
  target = normalize_path(path)
  try:
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
      if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        return None
      digest = hashlib.sha256()
      for chunk in iter(lambda: file.read(chunk_size), b""):
        digest.update(chunk)
      return digest.hexdigest()
  except OSError:
    return None


def read(path: Path) -> PathInfo:
  """Return metadata for a file, dir, or symlink without following symlinks."""
  target = normalize_path(path)
  try:
    file_stat = os.lstat(target)
  except OSError as exc:
    raise FileError(f"Cannot inspect {target}: {exc}") from exc

  mode = stat.S_IMODE(file_stat.st_mode)
  if stat.S_ISLNK(file_stat.st_mode):
    return PathInfo(
      path=target,
      kind="symlink",
      mode=mode,
      size=file_stat.st_size,
      target=Path(os.readlink(target)),
    )
  if stat.S_ISDIR(file_stat.st_mode):
    return PathInfo(path=target, kind="dir", mode=mode, size=file_stat.st_size)
  if stat.S_ISREG(file_stat.st_mode):
    return PathInfo(
      path=target,
      kind="file",
      mode=mode,
      size=file_stat.st_size,
      sha256=hash_file(target),
    )
  raise FileError(f"Unsupported file type at {target}")


def read_text(path: Path) -> str:
  """Read UTF-8 text from a regular file without following symlinks."""
  target = normalize_path(path)
  try:
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), "r", encoding="utf-8") as file:
      if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        raise FileError(f"Not a regular file: {target}")
      return file.read()
  except (OSError, UnicodeDecodeError) as exc:
    raise FileError(f"Failed to read {target}: {exc}") from exc


def write_text(path: Path, content: str, *, mode: int = 0o644) -> None:
  """Atomically write UTF-8 text to *path* using a temp file and os.replace."""
  target = normalize_path(path)
  tmp_path: Path | None = None
  try:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
      mode="w",
      encoding="utf-8",
      dir=target.parent,
      prefix=f".{target.stem}.",
      suffix=".tmp",
      delete=False,
    ) as tmp:
      tmp_path = Path(tmp.name)
      tmp.write(content)
    os.chmod(tmp_path, mode)
    os.replace(tmp_path, target)
  except OSError as exc:
    if tmp_path is not None:
      tmp_path.unlink(missing_ok=True)
    raise FileError(f"Failed to write {target}: {exc}") from exc


def copy(src: Path, dst: Path, *, chunk_size: int = 65536) -> None:
  """Copy a file, symlink, or directory tree without following symlinks."""
  src_path = normalize_path(src)
  dst_path = normalize_path(dst)

  def _copy_file(src_file_path: Path | str, dst_file_path: Path | str) -> None:
    dst_file_obj = Path(dst_file_path)
    with os.fdopen(os.open(src_file_path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src_file:
      if dst_file_obj.is_symlink():
        dst_file_obj.unlink()
      with os.fdopen(
        os.open(dst_file_obj, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600),
        "wb",
      ) as dst_file:
        for chunk in iter(lambda: src_file.read(chunk_size), b""):
          dst_file.write(chunk)

  try:
    src_stat = os.lstat(src_path)
  except OSError as exc:
    raise FileError(f"Source does not exist: {src_path}") from exc

  try:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if stat.S_ISLNK(src_stat.st_mode):
      if dst_path.exists() or dst_path.is_symlink():
        dst_path.unlink()
      os.symlink(os.readlink(src_path), dst_path)
    elif stat.S_ISDIR(src_stat.st_mode):
      shutil.copytree(
        src_path,
        dst_path,
        symlinks=True,
        copy_function=_copy_file,
        dirs_exist_ok=True,
      )
    elif stat.S_ISREG(src_stat.st_mode):
      _copy_file(src_path, dst_path)
    else:
      raise FileError(f"Unsupported source type: {src_path}")
  except (OSError, shutil.Error) as exc:
    raise FileError(f"Failed to copy {src_path} to {dst_path}: {exc}") from exc


def set_metadata(
  path: Path,
  *,
  owner: str | int | None = None,
  group: str | int | None = None,
  mode: int | None = None,
) -> None:
  """Set owner, group, and/or mode on *path*."""
  target = normalize_path(path)
  try:
    uid = pwd.getpwnam(owner).pw_uid if isinstance(owner, str) else (-1 if owner is None else owner)
    gid = grp.getgrnam(group).gr_gid if isinstance(group, str) else (-1 if group is None else group)
    if uid != -1 or gid != -1:
      os.chown(target, uid, gid, follow_symlinks=False)
    if mode is not None and not target.is_symlink():
      os.chmod(target, mode)
  except (KeyError, OSError) as exc:
    raise FileError(f"Failed to set metadata on {target}: {exc}") from exc


def delete(
  path: Path,
  *,
  globs: Sequence[str] | None = None,
) -> None:
  """Delete a file, symlink, or directory tree and prune empty parent dirs."""
  target = normalize_path(path)
  if target == target.parent:
    raise PathError(f"Refusing to delete root path: {target}")

  is_ignored = make_ignore_matcher(globs=globs)
  if is_ignored(target):
    raise PathError(f"Refusing to delete protected path: {target}")

  try:
    if target.is_symlink() or target.is_file():
      target.unlink(missing_ok=True)
    elif target.is_dir():
      shutil.rmtree(target)
    else:
      return
  except OSError as exc:
    raise FileError(f"Failed to delete {target}: {exc}") from exc

  parent = target.parent
  while parent != parent.parent:
    if is_ignored(parent):
      break
    try:
      parent.rmdir()
    except OSError:
      break
    parent = parent.parent


def diff(src: Path, dst: Path) -> bool:
  """Return True if *src* and *dst* have matching content or link targets."""
  src_path = normalize_path(src)
  dst_path = normalize_path(dst)
  try:
    src_stat, dst_stat = os.lstat(src_path), os.lstat(dst_path)
  except OSError:
    return False

  if stat.S_IFMT(src_stat.st_mode) != stat.S_IFMT(dst_stat.st_mode):
    return False
  if stat.S_ISLNK(src_stat.st_mode):
    return os.readlink(src_path) == os.readlink(dst_path)
  if stat.S_ISREG(src_stat.st_mode):
    return src_stat.st_size == dst_stat.st_size and hash_file(src_path) == hash_file(dst_path)
  return stat.S_ISDIR(src_stat.st_mode)


def exists(path: Path) -> bool:
  """Return True if *path* exists on disk (including broken symlinks)."""
  target = normalize_path(path)
  return target.exists() or target.is_symlink()


def scan(
  root: Path = Path("/"),
  *,
  globs: Sequence[str] | None = None,
  apply_ignores: bool = True,
  include_dirs: bool = True,
  max_depth: int | None = None,
) -> Iterator[Path]:
  """Post-order scan yielding paths not matched by system ignores or *globs*."""
  is_ignored = make_ignore_matcher(globs=globs) if apply_ignores else None

  def _scan(directory: Path, depth: int) -> Iterator[Path]:
    if max_depth is not None and depth > max_depth:
      return
    try:
      with os.scandir(directory) as entries:
        for entry in entries:
          entry_path = Path(entry.path)
          if is_ignored and is_ignored(entry_path):
            continue
          if entry.is_file(follow_symlinks=False) or entry.is_symlink():
            yield entry_path
          elif entry.is_dir(follow_symlinks=False):
            yield from _scan(entry_path, depth + 1)
            if include_dirs:
              yield entry_path
    except (PermissionError, FileNotFoundError, NotADirectoryError):
      pass

  yield from _scan(normalize_path(root), 0)
