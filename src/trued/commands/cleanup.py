"""CLI command to remove undeclared files and broken symlinks."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import click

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
  ignore_rules: ignores.IgnoreRules,
  *,
  root: Path = Path("/"),
  home_root: Path = Path("/home"),
  dry_run: bool = False,
) -> CleanupReport:
  """Remove undeclared files and broken symlinks system-wide (broken symlinks only in home_root)."""
  if not ignore_rules.patterns and not ignore_rules.exact:
    raise CleanupError("ignore_rules cannot be empty; refusing to clean filesystem.")

  removed_files: list[Path] = []
  removed_symlinks: list[Path] = []
  errors: list[tuple[Path, str]] = []

  for entry in ignores.iter_unignored_files(ignore_rules, root, include_symlinks=True):
    if entry == home_root or home_root in entry.parents:
      continue
    if entry.is_symlink():
      if _is_broken_symlink(entry):
        _remove_entry(entry, removed_symlinks, errors, dry_run=dry_run)
      continue
    _remove_entry(entry, removed_files, errors, dry_run=dry_run)

  def on_walk_error(exc: OSError) -> None:
    path = Path(exc.filename) if exc.filename else home_root
    errors.append((path, str(exc)))

  if home_root.is_dir():
    for dirpath, dirnames, filenames in os.walk(home_root, topdown=True, followlinks=False, onerror=on_walk_error):
      current_dir = Path(dirpath)
      keep_dirs: list[str] = []
      for name in dirnames:
        entry = current_dir / name
        if ignores.is_ignored(entry, ignore_rules):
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
        if ignores.is_ignored(entry, ignore_rules):
          continue
        if _is_broken_symlink(entry):
          _remove_entry(entry, removed_symlinks, errors, dry_run=dry_run)

  return CleanupReport(
    removed_files=tuple(removed_files),
    removed_symlinks=tuple(removed_symlinks),
    errors=tuple(errors),
  )


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.pass_context
def cleanup_cmd(ctx: click.Context, dry_run: bool) -> None:
  """Remove undeclared files and broken symlinks."""
  obj = ctx.obj or {}
  layout = obj["layout"]
  effective_dry_run: bool = bool(dry_run or obj.get("dry_run", False))

  ignore_rules = ignores.build_ignore_patterns(layout)
  report = cleanup_filesystem(
    ignore_rules,
    home_root=layout.home_path,
    dry_run=effective_dry_run,
  )

  prefix = "Would remove" if effective_dry_run else "Removed"
  ui.info(f"{prefix}: {len(report.removed_files)} file(s), {len(report.removed_symlinks)} broken symlink(s).")

  for path, err in report.errors:
    ui.warn(f"Failed to remove {path}: {err}")
