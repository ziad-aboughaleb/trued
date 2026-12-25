"""Generalized filesystem helpers for files, symlinks, and directories."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import stat
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from trued.common.errors import TruedError

DEFAULT_FILE_MODE = 0o644
DEFAULT_DIR_MODE = 0o755
EntryKind = Literal["file", "dir", "symlink"]


@dataclass(frozen=True, slots=True)
class PathInfo:
  """Snapshot of a file, directory, or symlink."""

  path: Path
  name: str
  kind: EntryKind
  mode: int | None
  content: bytes | None = None
  sha256: str | None = None
  link_target: Path | None = None


def _get_mode(path: Path) -> int | None:
  try:
    st = path.lstat()
    return None if stat.S_ISLNK(st.st_mode) else stat.S_IMODE(st.st_mode)
  except OSError:
    return None


def _resolve_mode(requested: int | None, fallback: int | None, default: int) -> int:
  if requested is not None:
    return requested
  return fallback if fallback is not None else default


def _ensure_dir(path: Path, mode: int) -> None:
  try:
    path.mkdir(parents=True, exist_ok=True)
    if not path.is_symlink():
      os.chmod(path, mode)
  except OSError as exc:
    raise TruedError(f"Failed to create directory {path}: {exc}") from exc


def _atomic_file(dst: Path, mode: int, write_fn) -> None:
  tmp_path: Path | None = None
  try:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp", delete=False) as tmp:
      tmp_path = Path(tmp.name)
    write_fn(tmp_path)
    with tmp_path.open("rb") as fh:
      os.fsync(fh.fileno())
    os.chmod(tmp_path, mode)
    os.replace(tmp_path, dst)
  except OSError as exc:
    if tmp_path is not None:
      tmp_path.unlink(missing_ok=True)
    raise TruedError(f"Failed to write {dst}: {exc}") from exc


def _prune_empty_parents(path: Path, *, stop_at: Path | None = None) -> None:
  boundary = stop_at.resolve() if stop_at is not None else None
  parent = path.parent
  while parent != parent.parent:
    if boundary is not None and parent.resolve() == boundary:
      break
    try:
      parent.rmdir()
    except OSError:
      break
    parent = parent.parent


def exists(path: Path | str) -> bool:
  """Return True if *path* exists on disk or is a symlink (including broken ones)."""
  p = Path(path)
  return p.exists() or p.is_symlink()


def chown_to_sudo_user(path: Path, *, recursive: bool = False) -> None:
  """Change ownership of *path* (and optionally its contents) to SUDO_USER when running as root."""
  sudo_uid, sudo_gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
  if os.geteuid() != 0 or not sudo_uid or not sudo_gid:
    return
  uid, gid = int(sudo_uid), int(sudo_gid)
  os.chown(path, uid, gid, follow_symlinks=False)
  if recursive and path.is_dir() and not path.is_symlink():
    for entry in fast_scan(path):
      os.chown(entry, uid, gid, follow_symlinks=False)


def hash_file(path: Path, *, chunk_size: int = 65536) -> str | None:
  """Compute SHA-256 digest of a regular file without loading it entirely into memory."""
  try:
    if not stat.S_ISREG(path.lstat().st_mode):
      return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
      while chunk := fh.read(chunk_size):
        digest.update(chunk)
    return digest.hexdigest()
  except OSError as exc:
    if isinstance(exc, FileNotFoundError):
      return None
    raise TruedError(f"Failed to hash {path}: {exc}") from exc


def read(path: Path) -> PathInfo:
  """Inspect *path* (file, dir, or symlink) and return its metadata, content, and SHA-256 hash."""
  try:
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode):
      return PathInfo(path, path.name, "symlink", None, link_target=Path(os.readlink(path)))
    if stat.S_ISDIR(st.st_mode):
      return PathInfo(path, path.name, "dir", stat.S_IMODE(st.st_mode))
    if not stat.S_ISREG(st.st_mode):
      raise TruedError(f"Unsupported special file: {path}")
    content = path.read_bytes()
    return PathInfo(path, path.name, "file", stat.S_IMODE(st.st_mode), content, hashlib.sha256(content).hexdigest())
  except OSError as exc:
    raise TruedError(f"Failed to read {path}: {exc}") from exc


def write(
  path: Path,
  content: PathInfo | str | bytes | None = None,
  *,
  mode: int | None = None,
  encoding: str = "utf-8",
) -> None:
  """Write a PathInfo (file, dir, or symlink) or raw content to *path* atomically."""
  if isinstance(content, PathInfo):
    if content.kind == "symlink":
      if content.link_target is None:
        raise TruedError(f"Symlink PathInfo missing link_target for {path}")
      create_symlink(content.link_target, path)
      return
    if content.kind == "dir":
      _ensure_dir(path, _resolve_mode(mode, content.mode, DEFAULT_DIR_MODE))
      return
    data = content.content if content.content is not None else b""
    target_mode = _resolve_mode(mode, content.mode, DEFAULT_FILE_MODE)
  elif content is None:
    _ensure_dir(path, _resolve_mode(mode, _get_mode(path), DEFAULT_DIR_MODE))
    return
  else:
    data = content
    target_mode = _resolve_mode(mode, _get_mode(path), DEFAULT_FILE_MODE)

  raw = data if isinstance(data, bytes) else data.encode(encoding)
  _atomic_file(path, target_mode, lambda tmp: tmp.write_bytes(raw))


def copy(src: Path, dst: Path, *, mode: int | None = None) -> None:
  """Copy a file, symlink, or directory tree from *src* to *dst*, applying *mode* if given."""
  if not exists(src):
    raise TruedError(f"Source does not exist: {src}")
  if src.is_symlink():
    create_symlink(Path(os.readlink(src)), dst)
    return
  if src.is_dir():
    if dst.resolve().is_relative_to(src.resolve()):
      raise TruedError(f"Cannot copy directory {src} into itself: {dst}")
    _ensure_dir(dst, _resolve_mode(mode, _get_mode(src), DEFAULT_DIR_MODE))
    try:
      for entry in src.iterdir():
        copy(entry, dst / entry.name, mode=mode)
    except OSError as exc:
      raise TruedError(f"Failed to copy directory {src} to {dst}: {exc}") from exc
    return

  _atomic_file(
    dst,
    _resolve_mode(mode, _get_mode(src), DEFAULT_FILE_MODE),
    lambda tmp: shutil.copy2(src, tmp),
  )


def delete(path: Path, *, stop_at: Path | None = None) -> None:
  """Delete a file, symlink, or directory tree at *path* and prune empty parents up to *stop_at*."""
  try:
    if path.is_symlink() or path.is_file():
      path.unlink()
    elif path.is_dir():
      shutil.rmtree(path)
  except OSError as exc:
    raise TruedError(f"Failed to delete {path}: {exc}") from exc
  _prune_empty_parents(path, stop_at=stop_at)


def create_symlink(target: Path, link_path: Path) -> None:
  """Atomically create or replace a symlink at *link_path* pointing to *target*."""
  tmp_link = link_path.parent / f".{link_path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
  try:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_link.unlink(missing_ok=True)
    os.symlink(target, tmp_link)
    os.replace(tmp_link, link_path)
  except OSError as exc:
    tmp_link.unlink(missing_ok=True)
    raise TruedError(f"Failed to symlink {link_path} -> {target}: {exc}") from exc


def paths_equal(a: Path, b: Path) -> bool:
  """Return True if *a* and *b* have the same type and content (or link target)."""
  if not exists(a) or not exists(b):
    return False
  if a.is_symlink() or b.is_symlink():
    return a.is_symlink() and b.is_symlink() and os.readlink(a) == os.readlink(b)
  if a.is_dir() or b.is_dir():
    return a.is_dir() and b.is_dir()
  try:
    if a.lstat().st_size != b.lstat().st_size:
      return False
  except OSError:
    return False
  return hash_file(a) == hash_file(b)


def fast_scan(
  root: str | os.PathLike[str] = "/",
  ignore_exact: set[str] | None = None,
  ignore_patterns: Sequence[str] | None = None,
  *,
  include_dirs: bool = False,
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
            if include_dirs:
              yield Path(p)
            yield from _scan(p)
    except (PermissionError, FileNotFoundError, NotADirectoryError):
      pass

  yield from _scan(os.fspath(root))
