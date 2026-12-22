"""CLI command to remove undeclared files, broken symlinks, and drifted paths."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import click

from trued.common import ignores, paths, ui
from trued.common.errors import CleanupError
from trued.core import state


@dataclass(frozen=True, slots=True)
class CleanupReport:
  """Summary of paths targeted (or removed) during cleanup."""

  removed_files: tuple[Path, ...]
  removed_symlinks: tuple[Path, ...]
  removed_drifts: tuple[Path, ...]
  ignored_drifts: tuple[Path, ...]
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
  layout: paths.RepoLayout,
  *,
  root: Path = Path("/"),
  state_managed: set[str] | frozenset[str] = frozenset(),
  state_drift: set[str] | frozenset[str] = frozenset(),
  scan: bool = False,
  dry_run: bool = False,
) -> CleanupReport:
  """Remove undeclared files, broken symlinks, and drifted paths."""
  ignore_patterns = ignores.get_ignore_patterns()
  if not ignore_patterns:
    raise CleanupError("ignore_patterns cannot be empty; refusing to clean filesystem.")

  pacman_managed = ignores.get_pacman_managed()
  ignore_exact = set(pacman_managed) | set(state_managed)
  drift_ignore_patterns = [p.replace("home|", "") for p in ignore_patterns]
  ignore_re = re.compile("|".join(f"(?:{p})" for p in drift_ignore_patterns))

  removed_files: list[Path] = []
  removed_symlinks: list[Path] = []
  removed_drifts: list[Path] = []
  ignored_drifts: list[Path] = []
  errors: list[tuple[Path, str]] = []

  # 1. Handle drifted paths explicitly
  for raw_drift in sorted(state_drift):
    drift_path = Path(raw_drift)
    if not (drift_path.exists() or drift_path.is_symlink()):
      continue
    if raw_drift in ignore_exact or ignore_re.search(raw_drift):
      ignored_drifts.append(drift_path)
      continue
    _remove_entry(drift_path, removed_drifts, errors, dry_run=dry_run)

    # 2. Scan filesystem for undeclared files and broken symlinks (read-only)
    if scan:
      for entry in paths.fast_scan(
        root,
        ignore_exact=ignore_exact,
        ignore_patterns=ignore_patterns,
      ):
        if entry.is_symlink():
          if _is_broken_symlink(entry):
            ui.step("broken", str(entry), dry_run=True)
            removed_symlinks.append(entry)
          continue
        ui.step("undeclared", str(entry), dry_run=True)
        removed_files.append(entry)

  return CleanupReport(
    removed_files=tuple(removed_files),
    removed_symlinks=tuple(removed_symlinks),
    removed_drifts=tuple(removed_drifts),
    ignored_drifts=tuple(ignored_drifts),
    errors=tuple(errors),
  )


@click.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
@click.option("--scan", is_flag=True, help="Also scan the filesystem for undeclared files and broken symlinks.")
@click.pass_context
def cleanup_cmd(ctx: click.Context, dry_run: bool, scan: bool) -> None:
  """Remove undeclared files, broken symlinks, and drifted paths."""
  obj = ctx.obj or {}
  layout = obj["layout"]
  effective_dry_run: bool = bool(dry_run or obj.get("dry_run", False))

  managed = state.load_managed_files()
  state_managed = managed["files"] | managed["home"]
  state_drift = managed["drift"]

  report = cleanup_filesystem(
    layout,
    state_managed=state_managed,
    state_drift=state_drift,
    scan=scan,
    dry_run=effective_dry_run,
  )

  for path in report.ignored_drifts:
    ui.warn(f"Drifted path is protected/ignored — delete manually: {path}")

  prefix = "Would remove" if effective_dry_run else "Removed"
  ui.info(f"{prefix}: {len(report.removed_drifts)} drifted path(s).")
  if scan:
    ui.info(f"Found: {len(report.removed_files)} undeclared file(s), {len(report.removed_symlinks)} broken symlink(s).")

  for path, err in report.errors:
    ui.warn(f"Failed to remove {path}: {err}")
