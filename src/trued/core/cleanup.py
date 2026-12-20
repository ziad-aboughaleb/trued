"""Scan the filesystem and remove undeclared files and broken symlinks."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from trued.common import ui
from trued.common.errors import CleanupError
from trued.core import ignores


@dataclass(frozen=True)
class CleanupReport:
  """Summary of paths targeted (or removed) during cleanup."""

  removed_files: tuple[Path, ...]
  removed_symlinks: tuple[Path, ...]
  errors: tuple[tuple[Path, str], ...]


def _is_broken_symlink(path: Path) -> bool:
  """Return True only when *path* is a symlink whose target does not exist."""
  if not path.is_symlink():
    return False
  try:
    os.stat(path)
    return False
  except (FileNotFoundError, NotADirectoryError):
    return True
  except OSError:
    # PermissionError / ELOOP: don't treat unreadable symlinks as broken
    return False


def _remove_entry(
  entry: Path,
  target_list: list[Path],
  errors: list[tuple[Path, str]],
  *,
  dry_run: bool,
) -> None:
  if dry_run:
    ui.step("remove", str(entry), dry_run=True)
    target_list.append(entry)
    return

  try:
    entry.unlink()
    target_list.append(entry)
  except OSError as exc:
    errors.append((entry, str(exc)))


def cleanup_filesystem(
  ignore_patterns: set[re.Pattern[str]],
  *,
  root: Path = Path("/"),
  home_root: Path = Path("/home"),
  dry_run: bool = False,
) -> CleanupReport:
  """Remove undeclared files and broken symlinks system-wide (broken symlinks only in home_root)."""
  if not ignore_patterns:
    raise CleanupError("ignore_patterns cannot be empty; refusing to clean filesystem.")

  removed_files: list[Path] = []
  removed_symlinks: list[Path] = []
  errors: list[tuple[Path, str]] = []

  def on_walk_error(exc: OSError) -> None:
    path = Path(exc.filename) if exc.filename else root
    errors.append((path, str(exc)))

  for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False, onerror=on_walk_error):
    current_dir = Path(dirpath)
    in_home = current_dir == home_root or home_root in current_dir.parents

    keep_dirs: list[str] = []
    for name in dirnames:
      entry = current_dir / name
      if entry == home_root:
        keep_dirs.append(name)
        continue
      if ignores.is_ignored(entry, ignore_patterns) and not in_home:
        continue
      if entry.is_symlink():
        if _is_broken_symlink(entry):
          _remove_entry(entry, removed_symlinks, errors, dry_run=dry_run)
        continue
      if os.path.ismount(entry):
        continue
      keep_dirs.append(name)
    dirnames[:] = keep_dirs

    for name in filenames:
      entry = current_dir / name
      is_broken = _is_broken_symlink(entry)
      if in_home and not is_broken:
        continue
      if not is_broken and ignores.is_ignored(entry, ignore_patterns):
        continue
      if is_broken and ignores.is_ignored(entry, ignore_patterns) and not in_home:
        continue
      target = removed_symlinks if is_broken else removed_files
      _remove_entry(entry, target, errors, dry_run=dry_run)

  return CleanupReport(
    removed_files=tuple(removed_files),
    removed_symlinks=tuple(removed_symlinks),
    errors=tuple(errors),
  )
