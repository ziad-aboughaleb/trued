"""Hook runner for file change hooks and post-apply hooks."""

from __future__ import annotations

import filecmp
from pathlib import Path

from trued.common import layout, runner, ui


def _dedupe(commands: list[str]) -> list[str]:
  """Preserve order while removing duplicate hook commands."""
  return list(dict.fromkeys(cmd.strip() for cmd in commands if cmd.strip()))


def _files_differ(sys_path: Path, repo_path: Path) -> bool:
  """Return True if sys_path and repo_path differ in content or symlink target."""
  if sys_path.is_symlink() or repo_path.is_symlink():
    if sys_path.is_symlink() != repo_path.is_symlink():
      return True
    return sys_path.readlink() != repo_path.readlink()
  return not filecmp.cmp(sys_path, repo_path, shallow=False)


def detect_changed(layout: layout.RepoLayout) -> set[Path]:
  """Return system paths where the file on disk differs from the repo copy (or is missing)."""
  changed: set[Path] = set()
  for base in (layout.files_dir, layout.home_dir):
    if not base.is_dir():
      continue
    for repo_path in layout.fast_scan(base):
      sys_path, meta = layout.repo_to_system(repo_path)
      if meta.no_sync:
        continue
      if base == layout.home_dir and sys_path.is_symlink() and sys_path.readlink() == repo_path:
        continue
      if not (sys_path.exists() or sys_path.is_symlink()) or _files_differ(sys_path, repo_path):
        changed.add(sys_path)
  return changed


def _run_hook(cmd: str, label: str, *, dry_run: bool) -> None:
  if dry_run:
    ui.step(label, cmd, dry_run=True)
    return
  ui.step(label, cmd)
  runner.run(["sh", "-c", cmd], check=True)


def run_change_hooks(
  change_hooks: dict[str, list[str]],
  changed_paths: list[Path] | set[Path],
  *,
  dry_run: bool = False,
) -> None:
  """Run hooks registered for any path in changed_paths (deduplicated, order preserved)."""
  changed = {str(p) for p in changed_paths}
  to_run: list[str] = []
  for target, cmds in change_hooks.items():
    if target in changed:
      to_run.extend(cmds)

  for cmd in _dedupe(to_run):
    _run_hook(cmd, "change-hook", dry_run=dry_run)


def run_post_hooks(post_hooks: list[str], *, dry_run: bool = False) -> None:
  """Run post-apply hooks once each in declaration order."""
  for cmd in _dedupe(post_hooks):
    _run_hook(cmd, "post-hook", dry_run=dry_run)
