"""Collect and run file-change and post-apply hooks."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

from trued.lib import fs, runner
from trued.lib.errors import CommandError, ConfigError, PathError
from trued.lib.layout import RepoLayout
from trued.lib.paths import normalize_path


def _dedupe(commands: Iterable[str]) -> list[str]:
  """Deduplicate non-empty hook commands while preserving order."""
  return list(dict.fromkeys(cmd.strip() for cmd in commands if cmd.strip()))


def _resolve_pair(target: str, repo_layout: RepoLayout) -> tuple[str, str]:
  """Resolve a hook target key to (repo_path, sys_path)."""
  raw = target.strip()
  try:
    cleaned = normalize_path(raw, require_relative=not os.path.isabs(raw))
  except PathError as exc:
    raise ConfigError(str(exc)) from exc
  if os.path.isabs(cleaned):
    if cleaned == repo_layout.root or cleaned.startswith(repo_layout.root + os.sep):
      return cleaned, repo_layout.to_system_path(cleaned)
    return repo_layout.to_repo_path(cleaned), cleaned
  abs_repo = os.path.join(repo_layout.root, cleaned)
  return abs_repo, repo_layout.to_system_path(cleaned)


def _files_differ(repo_path: str, sys_path: str) -> bool:
  """Check whether sys_path differs from repo_path or is missing."""
  if not os.path.lexists(repo_path):
    return False
  if os.path.isdir(repo_path) and not os.path.islink(repo_path):
    return any(
      not (os.path.isdir(r) and not os.path.islink(r))
      and _files_differ(r, os.path.join(sys_path, os.path.relpath(r, repo_path)))
      for r in fs.get_system_tree(repo_path)
    )
  if not os.path.lexists(sys_path):
    return True
  if os.path.islink(sys_path) or os.path.islink(repo_path):
    if os.path.islink(sys_path) != os.path.islink(repo_path):
      return True
    return os.readlink(sys_path) != os.readlink(repo_path)
  return not fs.equal(sys_path, repo_path)


def collect_change_hooks(
  change_hooks: Mapping[str, list[str]],
  repo_layout: RepoLayout,
) -> list[str]:
  """Collect deduplicated change hooks for modified or missing files."""
  to_run: list[str] = []
  for target, cmds in change_hooks.items():
    repo_path, sys_path = _resolve_pair(target, repo_layout)
    if _files_differ(repo_path, sys_path):
      to_run.extend(cmds)
  return _dedupe(to_run)


def run_hooks(commands: Iterable[str], *, dry_run: bool = False) -> list[tuple[str, str]]:
  """Run shell hooks sequentially and return (command, error) failures."""
  failures: list[tuple[str, str]] = []
  for cmd in commands:
    try:
      runner.run(["sh", "-c", cmd], dry_run=dry_run)
    except CommandError as exc:
      failures.append((cmd, str(exc)))
  return failures
