"""Apply managed files, packages, units, and hooks."""

from __future__ import annotations

import os

import click

from trued.commands.cleanup import cleanup_cmd
from trued.lib import fs, hooks, manifest, modules, packages, state, system, ui, units
from trued.lib.layout import RepoLayout


def _collect_managed_pairs(repo_layout: RepoLayout) -> list[tuple[str, str]]:
  """Collect (repo_path, sys_path) pairs for managed files and symlinks."""
  pairs: list[tuple[str, str]] = []
  for base in repo_layout.managed:
    if not os.path.isdir(base):
      continue
    for repo_path in sorted(fs.get_system_tree(base)):
      if os.path.isdir(repo_path) and not os.path.islink(repo_path):
        continue
      pairs.append((repo_path, repo_layout.to_system_path(repo_path)))
  return pairs


def _diff_files(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
  """Filter pairs to missing, symlinked, or modified targets."""
  to_sync: list[tuple[str, str]] = []
  for repo_path, sys_path in pairs:
    if not os.path.lexists(sys_path) or os.path.islink(sys_path):
      to_sync.append((repo_path, sys_path))
      continue
    if not fs.equal(repo_path, sys_path):
      to_sync.append((repo_path, sys_path))
  return to_sync


@click.command()
@click.option("--dry-run", "-d", is_flag=True, help="Preview changes without applying.")
@click.option("--now", "-n", is_flag=True, help="Start or stop system units immediately.")
@click.option("--force", "-f", is_flag=True, help="Sync all files, units, and hooks even if unchanged.")
@click.option("--yes", "-y", is_flag=True, help="Apply all changes without prompting.")
@click.pass_context
def apply_cmd(click_ctx: click.Context, dry_run: bool, now: bool, force: bool, yes: bool) -> None:
  """Apply managed files, packages, units, hooks, and clean up drift."""
  obj = click_ctx.obj or {}
  effective_dry_run = bool(dry_run or obj.get("dry_run", False))
  repo_layout: RepoLayout = obj["layout"]
  repo_manifest: manifest.Manifest = obj["manifest"]

  def _confirm(prompt: str) -> bool:
    return yes or ui.confirm(prompt)

  facts = system.detect_facts()
  mod_cfg = modules.load_modules(repo_layout, facts)

  all_pairs = _collect_managed_pairs(repo_layout)
  if force:
    file_pairs = all_pairs
    pending_change_hooks = list(dict.fromkeys(cmd for cmds in mod_cfg.change_hooks.values() for cmd in cmds))
  else:
    file_pairs = _diff_files(all_pairs)
    pending_change_hooks = hooks.collect_change_hooks(mod_cfg.change_hooks, repo_layout)

  missing_native, missing_aur = packages.list_missing(mod_cfg.packages)
  extra_pkgs = packages.list_extra(mod_cfg.packages)

  sys_enable, sys_disable = units.diff(mod_cfg.system_units, scope="system")
  usr_enable, usr_disable = units.diff(mod_cfg.user_units, scope="user")
  if force:
    sys_enable = list(dict.fromkeys(mod_cfg.system_units))
    usr_enable = list(dict.fromkeys(mod_cfg.user_units))

  has_changes = any(
    (
      file_pairs,
      missing_native,
      missing_aur,
      extra_pkgs,
      sys_enable,
      sys_disable,
      usr_enable,
      usr_disable,
      pending_change_hooks,
      mod_cfg.post_hooks,
    )
  )
  if not has_changes:
    ui.ok("System is up to date.")
    return

  if file_pairs:
    ui.heading("Sync files")
    for _, sys_path in file_pairs:
      ui.step("copy", sys_path, dry_run=effective_dry_run)

  if missing_native or missing_aur:
    ui.heading("Install packages")
    for pkg in (*missing_native, *(f"aur:{p}" for p in missing_aur)):
      ui.step("install", pkg, dry_run=effective_dry_run)

  if extra_pkgs:
    ui.heading("Remove extra packages")
    for pkg in extra_pkgs:
      ui.step("remove", pkg, dry_run=effective_dry_run)

  if sys_enable or usr_enable:
    ui.heading("Enable units")
    for u in sys_enable:
      ui.step("enable", f"{u} (system)", dry_run=effective_dry_run)
    for u in usr_enable:
      ui.step("enable", f"{u} (user)", dry_run=effective_dry_run)

  if sys_disable or usr_disable:
    ui.heading("Disable units")
    for u in sys_disable:
      ui.step("disable", f"{u} (system)", dry_run=effective_dry_run)
    for u in usr_disable:
      ui.step("disable", f"{u} (user)", dry_run=effective_dry_run)

  if pending_change_hooks:
    ui.heading("Change hooks")
    for cmd in pending_change_hooks:
      ui.step("hook", cmd, dry_run=effective_dry_run)

  if mod_cfg.post_hooks:
    ui.heading("Post hooks")
    for cmd in mod_cfg.post_hooks:
      ui.step("post", cmd, dry_run=effective_dry_run)

  if effective_dry_run:
    ui.info("Dry run complete; no changes applied.")
    return

  synced_count = 0
  files_synced = False
  if file_pairs:
    prompt = (
      f"Sync {len(file_pairs)} file(s) and run {len(pending_change_hooks)} change hook(s)?"
      if pending_change_hooks
      else f"Sync {len(file_pairs)} file(s)?"
    )
    if _confirm(prompt):
      for repo_path, sys_path in file_pairs:
        if os.path.islink(sys_path):
          os.unlink(sys_path)
        fs.copy(repo_path, sys_path)
        rel = os.path.relpath(repo_path, repo_layout.root)
        if rel in repo_manifest.modes:
          fs.set_metadata(sys_path, mode=int(repo_manifest.modes[rel], 8))
        if sys_path.startswith(repo_layout.user_home + os.sep):
          fs.set_metadata(sys_path, owner=repo_layout.user, group=repo_layout.user)
        else:
          fs.set_metadata(sys_path, owner="root", group="root")
        synced_count += 1
      files_synced = True

  if (missing_native or missing_aur) and _confirm(f"Install {len(missing_native) + len(missing_aur)} package(s)?"):
    packages.install(mod_cfg.packages, user=repo_layout.user, dry_run=False)

  if extra_pkgs and _confirm(f"Remove {len(extra_pkgs)} extra package(s)?"):
    packages.remove(extra_pkgs, dry_run=False)

  if sys_enable and _confirm(f"Enable {len(sys_enable)} system unit(s)?"):
    units.enable(sys_enable, scope="system", now=now, dry_run=False)
  if usr_enable and _confirm(f"Enable {len(usr_enable)} user unit(s)?"):
    units.enable(usr_enable, scope="user", now=False, dry_run=False)

  if sys_disable and _confirm(f"Disable {len(sys_disable)} system unit(s)?"):
    units.disable(sys_disable, scope="system", now=now, dry_run=False)
  if usr_disable and _confirm(f"Disable {len(usr_disable)} user unit(s)?"):
    units.disable(usr_disable, scope="user", now=False, dry_run=False)

  if pending_change_hooks and (
    files_synced or (not file_pairs and _confirm(f"Run {len(pending_change_hooks)} change hook(s)?"))
  ):
    for cmd, err in hooks.run_hooks(pending_change_hooks, dry_run=False):
      ui.error(f"Change hook failed ({cmd}): {err}")

  if mod_cfg.post_hooks and _confirm(f"Run {len(mod_cfg.post_hooks)} post hook(s)?"):
    for cmd, err in hooks.run_hooks(mod_cfg.post_hooks, dry_run=False):
      ui.error(f"Post hook failed ({cmd}): {err}")

  obj["state"] = state.sync_state(repo_layout)
  click_ctx.obj = obj

  ui.ok("Applied changes.")
  click_ctx.invoke(cleanup_cmd, dry_run=effective_dry_run, yes=yes)
