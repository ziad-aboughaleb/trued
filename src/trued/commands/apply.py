"""Apply command: enforce modules, copy system files, symlink home files, and run hooks."""

from __future__ import annotations

import filecmp
import os
import pwd
import shutil
from pathlib import Path

import click

from trued.commands.cleanup import cleanup_cmd
from trued.common import layout, system, ui
from trued.core import hooks, modules, packages, units


def _user_ids(user: str) -> tuple[int, int]:
  """Return (uid, gid) for target user."""
  pw = pwd.getpwnam(user)
  return pw.pw_uid, pw.pw_gid


def _differs(target: Path, repo_path: Path) -> bool:
  """Return True if target is missing, a symlink mismatch, or differs in content."""
  if not (target.exists() or target.is_symlink()):
    return True
  if target.is_symlink() or repo_path.is_symlink():
    if target.is_symlink() != repo_path.is_symlink():
      return True
    return target.readlink() != repo_path.readlink()
  return not filecmp.cmp(target, repo_path, shallow=False)


def _copy_system_file(
  repo_path: Path,
  target: Path,
  meta: layout.PathMeta,
  *,
  dry_run: bool,
) -> None:
  """Copy a repo/files/ entry to disk with root:root ownership and requested mode."""
  mode = meta.mode if meta.mode is not None else layout.DEFAULT_FILE_MODE
  if dry_run:
    ui.step("copy", f"{target} ({mode:03o}, root:root)", dry_run=True)
    return

  target.parent.mkdir(parents=True, exist_ok=True)
  if repo_path.is_symlink():
    if target.exists() or target.is_symlink():
      target.unlink()
    target.symlink_to(repo_path.readlink())
    os.lchown(target, 0, 0)
  else:
    if target.is_symlink():
      target.unlink()
    shutil.copy2(repo_path, target)
    os.chown(target, 0, 0)
    os.chmod(target, mode)
  ui.step("copy", f"{target} ({mode:03o}, root:root)")


def _copy_home_file(
  repo_path: Path,
  target: Path,
  meta: layout.PathMeta,
  uid: int,
  gid: int,
  *,
  dry_run: bool,
) -> None:
  """Copy a repo/home/ entry to target (replacing any symlink) with user ownership."""
  if dry_run:
    ui.step("copy", f"{target} (no-sync)", dry_run=True)
    return

  target.parent.mkdir(parents=True, exist_ok=True)
  if not target.parent.is_symlink():
    os.chown(target.parent, uid, gid)

  if target.is_symlink():
    target.unlink()

  if repo_path.is_symlink():
    if target.exists():
      target.unlink()
    target.symlink_to(repo_path.readlink())
    os.lchown(target, uid, gid)
  else:
    shutil.copy2(repo_path, target)
    os.chown(target, uid, gid)
    if meta.mode is not None:
      os.chmod(target, meta.mode)
  ui.step("copy", f"{target} (no-sync)")


def _symlink_home_file(
  repo_path: Path,
  target: Path,
  meta: layout.PathMeta,
  uid: int,
  gid: int,
  *,
  dry_run: bool,
) -> None:
  """Symlink a repo/home/ entry to target with user ownership and optional mode."""
  if dry_run:
    ui.step("link", f"{target} -> {repo_path}", dry_run=True)
    return

  target.parent.mkdir(parents=True, exist_ok=True)
  if not target.parent.is_symlink():
    os.chown(target.parent, uid, gid)

  if target.exists() or target.is_symlink():
    target.unlink()
  target.symlink_to(repo_path)
  os.lchown(target, uid, gid)

  if meta.mode is not None and not repo_path.is_symlink():
    os.chmod(repo_path, meta.mode)
  ui.step("link", f"{target} -> {repo_path}")


@click.command("apply")
@click.option("--dry-run", is_flag=True, help="Show what would be applied without modifying the system.")
@click.option("-y", "--yes", is_flag=True, help="Skip confirmation prompt.")
@click.pass_context
def apply_cmd(ctx: click.Context, dry_run: bool, yes: bool) -> None:
  """Strictly apply all modules, sync system/home files, sync units, and clean drift."""
  layout: layout.RepoLayout = ctx.obj["layout"]
  facts = system.detect_facts()
  loaded: modules.ModuleConfig = modules.load_modules(layout, facts)
  changed = hooks.detect_changed(layout)

  # Compute package and unit deltas up front
  missing_native, missing_aur = packages.list_missing(loaded.packages)
  extra_pkgs = packages.list_extra(loaded.packages)

  sys_enable, sys_disable = units.diff(loaded.system_units)
  usr_enable, usr_disable = units.diff(loaded.user_units, user=layout.user or None)

  # Single confirmation gate before mutating anything
  if not dry_run and not yes:
    if missing_native or missing_aur or extra_pkgs or sys_enable or sys_disable or usr_enable or usr_disable:
      ui.info(f"Packages — install: {len(missing_native) + len(missing_aur)}, remove: {len(extra_pkgs)}")
      if extra_pkgs:
        ui.info(f"  remove: {', '.join(extra_pkgs)}")
      ui.info(f"Units    — enable: {len(sys_enable) + len(usr_enable)}, disable: {len(sys_disable) + len(usr_disable)}")
      if not ui.confirm("Proceed with strict apply (including package/unit changes and cleanup)?", default=False):
        ui.info("Aborted.")
        return

  # 1. Sync packages (install missing, remove undeclared explicit)
  packages.install(loaded.packages, user=layout.user or None, dry_run=dry_run)
  if extra_pkgs:
    packages.remove(extra_pkgs, dry_run=dry_run)

  # 2. Copy system files (repo/files/ -> /, owned by root:root)
  errors: list[tuple[Path, str]] = []
  for repo_path in sorted(layout.fast_scan(layout.files_dir)):
    sys_path, meta = layout.repo_to_system(repo_path)
    if meta.no_sync:
      if not _differs(sys_path, repo_path) and meta.mode is None:
        continue
    elif sys_path not in changed and meta.mode is None:
      continue
    try:
      _copy_system_file(repo_path, sys_path, meta, dry_run=dry_run)
    except OSError as exc:
      errors.append((sys_path, str(exc)))

  # 3. Symlink home files (repo/home/ -> ~, owned by target user); copy if no_sync
  uid, gid = _user_ids(layout.user) if layout.user else (0, 0)
  for repo_path in sorted(layout.fast_scan(layout.home_dir)):
    target, meta = layout.repo_to_system(repo_path)
    if meta.no_sync:
      if not _differs(target, repo_path) and meta.mode is None:
        continue
      try:
        _copy_home_file(repo_path, target, meta, uid, gid, dry_run=dry_run)
      except OSError as exc:
        errors.append((target, str(exc)))
      continue
    if target.is_symlink() and target.readlink() == repo_path and meta.mode is None:
      continue
    try:
      _symlink_home_file(repo_path, target, meta, uid, gid, dry_run=dry_run)
    except OSError as exc:
      errors.append((target, str(exc)))

  # 4. Sync systemd units (enable declared, disable undeclared)
  units.enable(loaded.system_units, dry_run=dry_run)
  units.disable(sys_disable, dry_run=dry_run)
  units.enable(loaded.user_units, user=layout.user or None, dry_run=dry_run)
  units.disable(usr_disable, user=layout.user or None, dry_run=dry_run)

  # 5. Run change hooks and post hooks
  hooks.run_change_hooks(loaded.change_hooks, changed, dry_run=dry_run)
  hooks.run_post_hooks(loaded.post_hooks, dry_run=dry_run)

  # 6. Cleanup orphaned/unmanaged state
  ctx.invoke(cleanup_cmd, dry_run=dry_run)

  for path, msg in errors:
    ui.warn(f"Failed to apply {path}: {msg}")
