"""Provide filesystem helpers for files, symlinks, and directories."""

from __future__ import annotations

import grp
import os
import pwd
import shutil
import stat
import tempfile
from collections.abc import Sequence

from trued.lib.errors import PathError, SystemIOError
from trued.lib.paths import normalize_path


def get_system_tree(root: str = "/", exclude: Sequence[str] = ()) -> set[str]:
  root = root.rstrip("/") or "/"
  excluded = {os.path.expanduser(p).rstrip("/") or "/" for p in exclude}
  if root in excluded:
    return set()
  paths: set[str] = set()
  stack: list[str] = [root]

  while stack:
    current = stack.pop()
    try:
      with os.scandir(current) as it:
        for entry in it:
          if entry.path in excluded:
            continue
          paths.add(entry.path)
          if entry.is_dir(follow_symlinks=False):
            stack.append(entry.path)
    except OSError:
      continue

  return paths


def read_text(path: str) -> str:
  """Read UTF-8 text from a regular file without following symlinks."""
  target = normalize_path(path)
  try:
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), "r", encoding="utf-8", newline="") as file:
      if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        raise SystemIOError(f"Read failed: {target} is not a regular file.")
      return file.read()
  except (OSError, UnicodeDecodeError) as exc:
    raise SystemIOError(f"Failed to read {target}: {exc}") from exc


def write_text(path: str, content: str, *, mode: int = 0o644) -> None:
  """Atomically write UTF-8 text to path via a temp file."""
  target = normalize_path(path)
  parent = os.path.dirname(target)
  tmp_path: str | None = None
  try:
    os.makedirs(parent, exist_ok=True)
    with tempfile.NamedTemporaryFile(
      mode="w",
      encoding="utf-8",
      newline="",
      dir=parent,
      prefix=f".{os.path.basename(target)}.",
      suffix=".tmp",
      delete=False,
    ) as tmp:
      tmp_path = tmp.name
      tmp.write(content)
    os.chmod(tmp_path, mode)
    os.replace(tmp_path, target)
  except (OSError, UnicodeError) as exc:
    if tmp_path is not None and os.path.lexists(tmp_path):
      os.unlink(tmp_path)
    raise SystemIOError(f"Failed to write {target}: {exc}") from exc


def copy(
  src: str,
  dst: str,
  *,
  chunk_size: int = 65536,
  preserve_symlinks: bool = True,
) -> None:
  """Copy a file, symlink, or directory tree."""
  src_path = normalize_path(src)
  dst_path = normalize_path(dst)
  open_flags = os.O_RDONLY | (os.O_NOFOLLOW if preserve_symlinks else 0)

  def _copy_file(src_file_path: str, dst_file_path: str) -> None:
    if os.path.exists(dst_file_path) and os.path.samefile(src_file_path, dst_file_path):
      return
    parent = os.path.dirname(dst_file_path)
    tmp_path: str | None = None
    try:
      with os.fdopen(os.open(src_file_path, open_flags), "rb") as src_file:
        src_mode = stat.S_IMODE(os.fstat(src_file.fileno()).st_mode)
        with tempfile.NamedTemporaryFile(
          mode="wb",
          dir=parent,
          prefix=f".{os.path.basename(dst_file_path)}.",
          suffix=".tmp",
          delete=False,
        ) as tmp:
          tmp_path = tmp.name
          for chunk in iter(lambda: src_file.read(chunk_size), b""):
            tmp.write(chunk)
          os.fchmod(tmp.fileno(), src_mode)
      os.replace(tmp_path, dst_file_path)
    except OSError:
      if tmp_path is not None and os.path.lexists(tmp_path):
        os.unlink(tmp_path)
      raise

  try:
    src_stat = os.lstat(src_path) if preserve_symlinks else os.stat(src_path)
  except OSError as exc:
    raise SystemIOError(f"Copy failed: source {src_path} does not exist.") from exc

  try:
    if os.path.lexists(dst_path) and os.path.samestat(src_stat, os.lstat(dst_path)):
      return
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    if stat.S_ISLNK(src_stat.st_mode):
      if os.path.lexists(dst_path):
        os.unlink(dst_path)
      os.symlink(os.readlink(src_path), dst_path)
    elif stat.S_ISDIR(src_stat.st_mode):
      shutil.copytree(
        src_path,
        dst_path,
        symlinks=preserve_symlinks,
        copy_function=_copy_file,
        dirs_exist_ok=True,
      )
    elif stat.S_ISREG(src_stat.st_mode):
      _copy_file(src_path, dst_path)
    else:
      raise SystemIOError(f"Copy failed: unsupported file type at {src_path}.")
  except (OSError, shutil.Error) as exc:
    raise SystemIOError(f"Failed to copy {src_path} to {dst_path}: {exc}") from exc


def set_metadata(
  path: str,
  *,
  owner: str | int | None = None,
  group: str | int | None = None,
  mode: int | None = None,
  recursive: bool = False,
) -> None:
  """Set owner, group, and mode on path (optionally recursively)."""
  target = normalize_path(path)
  try:
    uid = pwd.getpwnam(owner).pw_uid if isinstance(owner, str) else (-1 if owner is None else owner)
    gid = grp.getgrnam(group).gr_gid if isinstance(group, str) else (-1 if group is None else group)

    def _apply(p: str) -> None:
      if uid != -1 or gid != -1:
        os.chown(p, uid, gid, follow_symlinks=False)
      if mode is not None and not os.path.islink(p):
        os.chmod(p, mode)

    _apply(target)
    if recursive and os.path.isdir(target) and not os.path.islink(target):
      for root, dirs, files in os.walk(target, followlinks=False):
        for name in dirs:
          _apply(os.path.join(root, name))
        for name in files:
          _apply(os.path.join(root, name))
  except (KeyError, OSError) as exc:
    raise SystemIOError(f"Failed to set metadata on {target}: {exc}") from exc


def equal(path_a: str, path_b: str, *, chunk_size: int = 65536) -> bool:
  """Check whether two regular files have identical content."""
  a = normalize_path(path_a)
  b = normalize_path(path_b)
  try:
    st_a = os.stat(a)
    st_b = os.stat(b)
    if not (stat.S_ISREG(st_a.st_mode) and stat.S_ISREG(st_b.st_mode)):
      return False
    if os.path.samestat(st_a, st_b):
      return True
    if st_a.st_size != st_b.st_size:
      return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
      while True:
        chunk_a = fa.read(chunk_size)
        chunk_b = fb.read(chunk_size)
        if chunk_a != chunk_b:
          return False
        if not chunk_a:
          return True
  except OSError:
    return False


def delete(path: str) -> None:
  """Delete a file, symlink, or directory tree."""
  target = normalize_path(path)
  if target == os.path.dirname(target):
    raise PathError(f"Delete failed: cannot delete root path {target}.")

  try:
    if os.path.islink(target) or os.path.isfile(target):
      os.unlink(target)
    elif os.path.isdir(target):
      shutil.rmtree(target)
  except OSError as exc:
    raise SystemIOError(f"Failed to delete {target}: {exc}") from exc
