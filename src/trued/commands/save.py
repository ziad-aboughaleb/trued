"""Sync managed files from system to repo."""

from __future__ import annotations

import os
import stat

import click

from trued.lib import fs, manifest, modules, packages, state, system, ui, units
from trued.lib.layout import RepoLayout


def _format_unsorted_module(
  extra_pkgs: list[str],
  extra_sys_units: list[str],
  extra_usr_units: list[str],
) -> str:
  """Render a 99-unsorted.py module for unmanaged packages and units."""
  lines = [
    '"""Declare unmanaged packages and units captured by `trued save --unsorted`."""',
    "",
  ]
  if extra_pkgs:
    lines.append("PACKAGES = [")
    for pkg in extra_pkgs:
      lines.append(f'  "{pkg}",')
    lines.append("]")
    lines.append("")
  if extra_sys_units:
    lines.append("SYSTEM_UNITS = [")
    for u in extra_sys_units:
      lines.append(f'  "{u}",')
    lines.append("]")
    lines.append("")
  if extra_usr_units:
    lines.append("USER_UNITS = [")
    for u in extra_usr_units:
      lines.append(f'  "{u}",')
    lines.append("]")
    lines.append("")
  return "\n".join(lines)


@click.command()
@click.option("--dry-run", "-d", is_flag=True, help="Preview changes without applying.")
@click.option("--mode", "-m", "record_mode", is_flag=True, help="Record system file modes in manifest.")
@click.option(
  "--unsorted",
  "-u",
  is_flag=True,
  help="Save unmanaged packages and units to modules/99-unsorted.py.",
)
@click.pass_context
def save_cmd(click_ctx: click.Context, dry_run: bool, record_mode: bool, unsorted: bool) -> None:
  """Sync managed files from system to repo."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_manifest: manifest.Manifest = obj["manifest"]
  frozen = set(repo_manifest.freeze)

  saved = 0
  for managed_dir in repo_layout.managed:
    for repo_path in sorted(fs.get_system_tree(managed_dir)):
      if os.path.isdir(repo_path) and not os.path.islink(repo_path):
        continue

      rel_path = os.path.relpath(repo_path, repo_layout.root)
      sys_path = repo_layout.to_system_path(rel_path)

      if not os.path.lexists(sys_path):
        ui.warn(f"Skipped missing system path: {sys_path}.")
        continue
      if not os.path.exists(sys_path):
        ui.warn(f"Skipped broken symlink: {sys_path}.")
        continue

      if rel_path not in frozen and not fs.equal(sys_path, repo_path):
        ui.step("save", f"{sys_path} -> {repo_path}", dry_run=effective_dry_run)
        saved += 1

        if not effective_dry_run:
          fs.copy(sys_path, repo_path, preserve_symlinks=False)
          fs.set_metadata(repo_path, owner=repo_layout.user, group=repo_layout.user)

      sys_mode = f"{stat.S_IMODE(os.stat(sys_path).st_mode):04o}"
      manifest_mode = repo_manifest.modes.get(rel_path)

      if record_mode:
        if (manifest_mode is not None and manifest_mode != sys_mode) or (
          manifest_mode is None and sys_mode not in ("0644", "0755")
        ):
          should_record = True
        else:
          should_record = False

        if should_record:
          ui.step("mode", f'{rel_path} = "{sys_mode}"', dry_run=effective_dry_run)
          if not effective_dry_run:
            manifest.update_manifest(repo_layout, mode_entry=(rel_path, sys_mode))
      elif manifest_mode is not None and manifest_mode != sys_mode:
        ui.warn(f"Mode mismatch on {sys_path}: system {sys_mode}, manifest {manifest_mode}. Pass -m/--mode to update.")
      elif manifest_mode is None and sys_mode not in ("0644", "0755"):
        ui.warn(f"Non-default mode {sys_mode} on {sys_path}; add {rel_path} to [modes] or pass -m/--mode.")

  facts = system.detect_facts()
  mod_cfg = modules.load_modules(repo_layout, facts)
  extra_pkgs = packages.list_extra(mod_cfg.packages)
  _, extra_sys_units = units.diff(mod_cfg.system_units, scope="system")
  _, extra_usr_units = units.diff(mod_cfg.user_units, scope="user")

  if extra_pkgs or extra_sys_units or extra_usr_units:
    if unsorted:
      unsorted_path = os.path.join(repo_layout.modules_dir, "99-unsorted.py")
      content = _format_unsorted_module(extra_pkgs, extra_sys_units, extra_usr_units)
      ui.heading("Unsorted")
      for pkg in extra_pkgs:
        ui.step("pkg", pkg, dry_run=effective_dry_run)
      for u in extra_sys_units:
        ui.step("unit", f"{u} (system)", dry_run=effective_dry_run)
      for u in extra_usr_units:
        ui.step("unit", f"{u} (user)", dry_run=effective_dry_run)
      if not effective_dry_run:
        fs.write_text(unsorted_path, content)
        fs.set_metadata(unsorted_path, owner=repo_layout.user, group=repo_layout.user)
        ui.step("write", unsorted_path)
    else:
      total_units = len(extra_sys_units) + len(extra_usr_units)
      ui.warn(f"Found {len(extra_pkgs)} unmanaged package(s) and {total_units} unit(s); pass -u/--unsorted to save.")
  elif unsorted:
    ui.info("No unmanaged packages or units found.")

  if effective_dry_run:
    ui.info(f"Dry run complete; would save {saved} file(s).")
    return

  state.sync_state(repo_layout)
  ui.ok(f"Saved {saved} file(s).")
