"""Save command: capture system drift (packages, units, files) into the repo."""

from __future__ import annotations

import ast
import filecmp
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import click

from trued.common import ignores, layout, system, ui
from trued.core import modules, packages, units


def _read_existing_unsorted(target: Path) -> tuple[set[str], set[str], set[str]]:
  """Return existing (PACKAGES, SYSTEM_UNITS, USER_UNITS) from 99-unsorted.py."""
  if not target.is_file():
    return set(), set(), set()
  tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
  data: dict[str, set[str]] = {
    "PACKAGES": set(),
    "SYSTEM_UNITS": set(),
    "USER_UNITS": set(),
  }
  for node in tree.body:
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in data:
      if node.value is not None:
        data[node.target.id] = set(ast.literal_eval(node.value))
    elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
      name = node.targets[0].id
      if name in data:
        data[name] = set(ast.literal_eval(node.value))
  return data["PACKAGES"], data["SYSTEM_UNITS"], data["USER_UNITS"]


def _collect_repo_managed(layout: layout.RepoLayout) -> dict[Path, tuple[Path, layout.PathMeta]]:
  """Map absolute system paths to (repo_path, PathMeta) for files tracked in repo/files/."""
  managed: dict[Path, tuple[Path, layout.PathMeta]] = {}
  for repo_path in layout.fast_scan(layout.files_dir):
    sys_path, meta = layout.repo_to_system(repo_path)
    if sys_path in managed and managed[sys_path][1].no_sync and not meta.no_sync:
      continue
    managed[sys_path] = (repo_path, meta)
  return managed


def _collect_unsorted_nosync(layout: layout.RepoLayout) -> set[str]:
  """Return system paths whose counterpart in repo/unsorted/ has an `ns.` prefix."""
  unsorted_dir = layout.root / "unsorted"
  if not unsorted_dir.is_dir():
    return set()
  skipped: set[str] = set()
  for entry in layout.fast_scan(unsorted_dir):
    rel = entry.relative_to(unsorted_dir)
    sys_path, meta = layout.repo_to_system(Path("files") / rel)
    if meta.no_sync:
      skipped.add(str(sys_path))
  return skipped


def _files_differ(sys_path: Path, repo_path: Path) -> bool:
  """Return True if sys_path and repo_path differ in content or symlink target."""
  if sys_path.is_symlink() or repo_path.is_symlink():
    if sys_path.is_symlink() != repo_path.is_symlink():
      return True
    return sys_path.readlink() != repo_path.readlink()
  return not filecmp.cmp(sys_path, repo_path, shallow=False)


def _format_list(name: str, items: list[str]) -> str:
  if not items:
    return f"{name}: list[str] = []\n"
  body = ",\n".join(f"  {json.dumps(item, ensure_ascii=False)}" for item in items)
  return f"{name}: list[str] = [\n{body},\n]\n"


def _write_unsorted_module(
  target: Path,
  packages_list: list[str],
  system_units: list[str],
  user_units: list[str],
  *,
  dry_run: bool,
) -> None:
  if dry_run:
    ui.step("write", str(target), dry_run=True)
    for pkg in packages_list:
      ui.info(f"package: {pkg}")
    for unit in system_units:
      ui.info(f"system unit: {unit}")
    for unit in user_units:
      ui.info(f"user unit: {unit}")
    return

  content = "\n".join(
    [
      '"""Auto-generated drift items from `trued save`."""',
      "",
      _format_list("PACKAGES", packages_list),
      _format_list("SYSTEM_UNITS", system_units),
      _format_list("USER_UNITS", user_units),
    ]
  )
  target.parent.mkdir(parents=True, exist_ok=True)
  target.write_text(content, encoding="utf-8")


@click.command("save")
@click.option("--dry-run", is_flag=True, help="List what would be written without modifying the repo.")
@click.pass_context
def save_cmd(ctx: click.Context, dry_run: bool) -> None:
  """Capture unmanaged and out-of-sync declared items into the repo."""
  layout: layout.RepoLayout = ctx.obj["layout"]
  facts = system.detect_facts()
  loaded: modules.ModuleConfig = modules.load_modules(layout, facts)

  with ThreadPoolExecutor(max_workers=4) as pool:
    fut_pacman = pool.submit(ignores.get_pacman_managed)
    fut_repo = pool.submit(_collect_repo_managed, layout)
    fut_pkgs = pool.submit(packages.list_installed)
    fut_sys_units = pool.submit(units.list_enabled)
    fut_user_units = pool.submit(units.list_enabled, layout.user or None)

    repo_managed = fut_repo.result()
    ignore_exact = (
      fut_pacman.result()
      | {str(p) for p in repo_managed}
      | _collect_unsorted_nosync(layout)
      | {str(layout.home_path), str(layout.root)}
    )
    drift_pkgs = sorted(fut_pkgs.result() - set(loaded.packages))
    drift_sys_units = sorted(fut_sys_units.result() - set(loaded.system_units))
    drift_user_units = sorted(fut_user_units.result() - set(loaded.user_units))

  unsorted_mod = layout.modules_dir / "99-unsorted.py"
  if drift_pkgs or drift_sys_units or drift_user_units:
    existing_pkgs, existing_sys, existing_user = _read_existing_unsorted(unsorted_mod)
    _write_unsorted_module(
      unsorted_mod,
      sorted(existing_pkgs | set(drift_pkgs)),
      sorted(existing_sys | set(drift_sys_units)),
      sorted(existing_user | set(drift_user_units)),
      dry_run=dry_run,
    )

  saved_files: list[Path] = []
  updated_files: list[Path] = []
  errors: list[tuple[Path, str]] = []

  # 1. Update declared files that are out of sync (skipping `ns.` prefixed files)
  for sys_path, (repo_path, meta) in sorted(repo_managed.items()):
    if meta.no_sync or not (sys_path.exists() or sys_path.is_symlink()):
      continue
    try:
      if not _files_differ(sys_path, repo_path):
        continue
      if dry_run:
        ui.step("update", str(repo_path), dry_run=True)
        updated_files.append(repo_path)
        continue
      if sys_path.is_symlink():
        if repo_path.exists() or repo_path.is_symlink():
          repo_path.unlink()
        repo_path.symlink_to(sys_path.readlink())
      else:
        if repo_path.is_symlink():
          repo_path.unlink()
        shutil.copy2(sys_path, repo_path)
      ui.step("update", str(repo_path))
      updated_files.append(repo_path)
    except OSError as exc:
      errors.append((sys_path, str(exc)))

  # 2. Save untracked drift files into repo/unsorted/
  unsorted_dir = layout.root / "unsorted"
  ignore_patterns = ignores.get_ignore_patterns()
  for entry in layout.fast_scan("/", ignore_exact=ignore_exact, ignore_patterns=ignore_patterns):
    if entry.is_symlink():
      continue
    repo_dest = layout.system_to_repo(entry)
    if not repo_dest.is_relative_to(layout.files_dir):
      continue
    rel = repo_dest.relative_to(layout.files_dir)
    dest = unsorted_dir / rel

    if dry_run:
      ui.step("save", str(dest), dry_run=True)
      saved_files.append(dest)
      continue

    try:
      dest.parent.mkdir(parents=True, exist_ok=True)
      shutil.copy2(entry, dest)
      saved_files.append(dest)
    except OSError as exc:
      errors.append((entry, str(exc)))

  verb = "Would save" if dry_run else "Saved"
  ui.info(
    f"{verb}: {len(drift_pkgs)} package(s), "
    f"{len(drift_sys_units)} system unit(s), "
    f"{len(drift_user_units)} user unit(s), "
    f"{len(updated_files)} updated file(s), "
    f"{len(saved_files)} new file(s)."
  )
  for path, msg in errors:
    ui.warn(f"Failed to save {path}: {msg}")
