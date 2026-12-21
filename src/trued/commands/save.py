"""Save command: capture system drift (packages, units, files) into the repo."""

from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import click

from trued.common import ignores, paths, runner, system, ui
from trued.common.errors import CommandError
from trued.core import modules


def _run_lines(cmd: list[str]) -> set[str]:
  """Run a command and return non-empty stripped stdout lines, or empty set on failure."""
  try:
    result = runner.run(cmd, capture=True, check=False)
  except CommandError:
    return set()
  if result.returncode != 0:
    return set()
  return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _collect_packages() -> set[str]:
  """Return explicitly installed packages, prefixing foreign (AUR) ones with `aur:`."""
  native = _run_lines(["pacman", "-Qqen"])
  foreign = {f"aur:{pkg}" for pkg in _run_lines(["pacman", "-Qqem"])}
  return native | foreign


def _collect_units(user: str | None = None) -> set[str]:
  """Return enabled systemd unit names for system or target user."""
  if user:
    cmd = [
      "systemctl",
      "--user",
      "-M",
      f"{user}@",
      "list-unit-files",
      "--state=enabled",
      "--no-legend",
      "--plain",
    ]
  else:
    cmd = [
      "systemctl",
      "list-unit-files",
      "--state=enabled",
      "--no-legend",
      "--plain",
    ]
  return {line.split()[0] for line in _run_lines(cmd)}


def _collect_repo_managed(layout: paths.RepoLayout) -> set[str]:
  """Return absolute system paths already tracked in repo/files/ (strips mode/ns prefixes)."""
  return {str(layout.repo_to_system(p)[0]) for p in paths.fast_scan(layout.files_dir)}


def _format_list(name: str, items: list[str]) -> str:
  if not items:
    return f"{name}: list[str] = []\n"
  body = ",\n".join(f'  "{item}"' for item in items)
  return f"{name}: list[str] = [\n{body},\n]\n"


def _write_unsorted_module(
  target: Path,
  packages: list[str],
  system_units: list[str],
  user_units: list[str],
  *,
  dry_run: bool,
) -> None:
  if dry_run:
    ui.step("write", str(target), dry_run=True)
    for pkg in packages:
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
      _format_list("PACKAGES", packages),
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
  """Capture unmanaged packages, units, and files into repo/modules/99-unsorted.py and repo/unsorted/."""
  layout: paths.RepoLayout = ctx.obj["layout"]
  facts = system.detect_facts()
  loaded: modules.ModuleConfig = modules.load_modules(layout, facts)

  with ThreadPoolExecutor(max_workers=4) as pool:
    fut_pacman = pool.submit(ignores.get_pacman_managed)
    fut_repo = pool.submit(_collect_repo_managed, layout)
    fut_pkgs = pool.submit(_collect_packages)
    fut_sys_units = pool.submit(_collect_units)
    fut_user_units = pool.submit(_collect_units, layout.user or None)

    ignore_exact = fut_pacman.result() | fut_repo.result()
    drift_pkgs = sorted(fut_pkgs.result() - set(loaded.packages))
    drift_sys_units = sorted(fut_sys_units.result() - set(loaded.system_units))
    drift_user_units = sorted(fut_user_units.result() - set(loaded.user_units))

  unsorted_mod = layout.modules_dir / "99-unsorted.py"
  if drift_pkgs or drift_sys_units or drift_user_units:
    _write_unsorted_module(unsorted_mod, drift_pkgs, drift_sys_units, drift_user_units, dry_run=dry_run)

  unsorted_dir = layout.root / "unsorted"
  saved_files: list[Path] = []
  errors: list[tuple[Path, str]] = []

  ignore_patterns = ignores.get_ignore_patterns()
  for entry in paths.fast_scan("/", ignore_exact=ignore_exact, ignore_patterns=ignore_patterns):
    if entry.is_symlink():
      continue
    repo_dest = layout.system_to_repo(entry)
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
    f"{len(saved_files)} file(s)."
  )
  for path, msg in errors:
    ui.warn(f"Failed to save {path}: {msg}")
