"""Package management helpers for Arch Linux (pacman + clean-chroot AUR builds)."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Iterable

import pyalpm

from trued.lib import runner
from trued.lib.errors import CommandError

CHROOT_DIR = "/var/lib/archbuild/trued-chroot"
AUR_URL = "https://aur.archlinux.org/{pkg}.git"
_AUR_PKG_RE = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9@._+-]*$")
_AUR_TOOLS = {
  "git": "git",
  "mkarchroot": "devtools",
  "arch-nspawn": "devtools",
  "makechrootpkg": "devtools",
}


def split_packages(packages: Iterable[str]) -> tuple[list[str], list[str]]:
  """Split declared packages into sorted (native, aur) lists without the `aur:` prefix."""
  native: set[str] = set()
  aur: set[str] = set()
  for pkg in packages:
    if pkg.startswith("aur:"):
      aur.add(pkg.removeprefix("aur:"))
    else:
      native.add(pkg)
  return sorted(native), sorted(aur)


def _register_sync_dbs(handle: pyalpm.Handle, conf_path: str = "/etc/pacman.conf") -> None:
  """Register all configured sync repositories from pacman.conf."""
  try:
    with open(conf_path, encoding="utf-8") as f:
      for raw in f:
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
          name = line[1:-1].strip()
          if name and name != "options":
            handle.register_syncdb(name, 0)
  except OSError as exc:
    raise CommandError(f"Failed to read {conf_path}: {exc}") from exc


def list_installed(root: str = "/", dbpath: str = "/var/lib/pacman") -> set[str]:
  """Return explicitly installed packages, prefixing foreign (AUR) ones with `aur:`."""
  try:
    handle = pyalpm.Handle(root, dbpath)
    _register_sync_dbs(handle)
    localdb = handle.get_localdb()
    sync_pkgs = {pkg.name for db in handle.get_syncdbs() for pkg in db.pkgcache}
    return {
      pkg.name if pkg.name in sync_pkgs else f"aur:{pkg.name}"
      for pkg in localdb.pkgcache
      if pkg.reason == pyalpm.PKG_REASON_EXPLICIT
    }
  except pyalpm.error as exc:
    raise CommandError(f"Failed to read pacman database at {dbpath}: {exc}") from exc


def list_missing(declared: Iterable[str]) -> tuple[list[str], list[str]]:
  """Return sorted (missing_native, missing_aur) compared against currently installed packages."""
  return split_packages(set(declared) - list_installed())


def list_extra(declared: Iterable[str]) -> list[str]:
  """Return sorted package names (without `aur:` prefix) installed explicitly but not declared."""
  return sorted(pkg.removeprefix("aur:") for pkg in list_installed() - set(declared))


def _require_aur_tools() -> None:
  """Raise CommandError if optional AUR build tools are missing from PATH."""
  missing_pkgs = sorted({pkg for cmd, pkg in _AUR_TOOLS.items() if shutil.which(cmd) is None})
  if missing_pkgs:
    raise CommandError(
      f"Missing optional dependencies for AUR packages: {', '.join(missing_pkgs)}. "
      f"Install them with: sudo pacman -S {' '.join(missing_pkgs)}"
    )


def _ensure_chroot(chroot_dir: str, *, dry_run: bool) -> None:
  """Create or update the clean build chroot (`root` subvolume inside chroot_dir)."""
  root_copy = os.path.join(chroot_dir, "root")
  if os.path.isdir(root_copy):
    cmd = ["arch-nspawn", root_copy, "pacman", "-Syu", "--noconfirm"]
  else:
    if not dry_run:
      os.makedirs(chroot_dir, exist_ok=True)
    cmd = ["mkarchroot", root_copy, "base-devel"]
  runner.run(cmd, dry_run=dry_run)


def _chown_tree(path: str, user: str) -> None:
  shutil.chown(path, user=user)
  for root, dirs, files in os.walk(path):
    for name in (*dirs, *files):
      shutil.chown(os.path.join(root, name), user=user)


def _build_and_install_aur(
  pkg: str,
  chroot_dir: str,
  *,
  user: str | None,
  dry_run: bool,
) -> None:
  """Clone an AUR package, build it with makechrootpkg, and install via pacman -U."""
  if dry_run:
    return

  with tempfile.TemporaryDirectory(prefix=f"trued-aur-{pkg}-") as tmp:
    build_dir = os.path.join(tmp, pkg)
    runner.run(["git", "clone", "--depth=1", AUR_URL.format(pkg=pkg), build_dir])
    if user:
      _chown_tree(tmp, user)

    runner.run(
      ["makechrootpkg", "-c", "-r", chroot_dir, "--", "--noconfirm"],
      cwd=build_dir,
    )

    artifacts = [
      os.path.join(build_dir, name)
      for name in sorted(os.listdir(build_dir))
      if ".pkg.tar." in name and not name.endswith(".sig")
    ]
    if not artifacts:
      raise CommandError(f"No built package archive found for AUR package '{pkg}'")

    runner.run(["pacman", "-U", "--needed", "--noconfirm", *artifacts])


def install(
  packages: Iterable[str],
  *,
  chroot_dir: str = CHROOT_DIR,
  user: str | None = None,
  dry_run: bool = False,
) -> None:
  """Install missing native packages via pacman and AUR packages via clean chroot."""
  missing_native, missing_aur = list_missing(packages)
  if not missing_native and not missing_aur:
    return

  for pkg in missing_aur:
    if not _AUR_PKG_RE.fullmatch(pkg) or ".." in pkg:
      raise CommandError(f"Invalid AUR package name: {pkg!r}")

  if missing_native:
    runner.run(["pacman", "-S", "--needed", "--noconfirm", *missing_native], dry_run=dry_run)

  if missing_aur:
    _require_aur_tools()
    _ensure_chroot(chroot_dir, dry_run=dry_run)
    for pkg in missing_aur:
      _build_and_install_aur(pkg, chroot_dir, user=user, dry_run=dry_run)


def remove(packages: Iterable[str], *, dry_run: bool = False) -> None:
  """Remove undeclared explicitly installed packages via pacman -Rns."""
  targets = sorted({pkg.removeprefix("aur:") for pkg in packages if pkg.strip()})
  if targets:
    runner.run(["pacman", "-Rns", "--noconfirm", *targets], dry_run=dry_run)
