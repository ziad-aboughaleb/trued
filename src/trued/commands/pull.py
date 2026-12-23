"""Pull command: copy system or home files (and symlinks) into the trued repository."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import click

from trued.common import layout, ui
from trued.common.errors import RepoError


def _pull_entry(src: Path, layout: layout.RepoLayout, *, dry_run: bool, force: bool) -> bool:
  """Copy a single file or preserve a symlink from the system into the repo."""
  dest = layout.system_to_repo(src)
  exists = dest.exists() or dest.is_symlink()

  if exists and not force:
    ui.warn(f"Skipping existing entry (use --force to overwrite): {dest}")
    return False

  if src.is_symlink():
    link_target = src.readlink()
    if dry_run:
      ui.step("link", f"{src} -> {dest} ({link_target})", dry_run=True)
      return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    if exists:
      dest.unlink()
    dest.symlink_to(link_target)
    ui.step("link", f"{src} -> {dest} ({link_target})")
    return True

  if dry_run:
    ui.step("pull", f"{src} -> {dest}", dry_run=True)
    return True

  dest.parent.mkdir(parents=True, exist_ok=True)
  if dest.is_symlink():
    dest.unlink()
  shutil.copy2(src, dest)
  ui.step("pull", f"{src} -> {dest}")
  return True


@click.command("pull")
@click.argument("targets", nargs=-1, required=True, type=click.Path(path_type=Path))
@click.option("--dry-run", is_flag=True, help="Show what would be copied without modifying the repo.")
@click.option("-f", "--force", is_flag=True, help="Overwrite existing files or symlinks in the repo.")
@click.pass_context
def pull_cmd(ctx: click.Context, targets: tuple[Path, ...], dry_run: bool, force: bool) -> None:
  """Copy specified system or home paths into the repository using layout.system_to_repo()."""
  layout: layout.RepoLayout = ctx.obj["layout"]
  pulled = 0
  errors: list[tuple[Path, str]] = []

  for raw_target in targets:
    # Keep symlinks intact instead of resolving them to their target
    target = Path(os.path.abspath(raw_target.expanduser()))
    if not (target.exists() or target.is_symlink()):
      errors.append((target, "Path does not exist"))
      continue

    entries = list(layout.fast_scan(target)) if target.is_dir() and not target.is_symlink() else [target]

    for entry in entries:
      try:
        if _pull_entry(entry, layout, dry_run=dry_run, force=force):
          pulled += 1
      except (OSError, RepoError) as exc:
        errors.append((entry, str(exc)))

  verb = "Would pull" if dry_run else "Pulled"
  ui.info(f"{verb}: {pulled} item(s).")
  for path, msg in errors:
    ui.warn(f"Failed to pull {path}: {msg}")
