"""Package management helpers for Arch Linux (pacman + clean-chroot AUR builds)."""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from trued.common import runner, ui
from trued.common.errors import CommandError

CHROOT_DIR = Path("/var/lib/archbuild/trued-chroot")
AUR_URL = "https://aur.archlinux.org/{pkg}.git"
_AUR_PKG_RE = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9@._+-]*$")


def _run_lines(cmd: list[str]) -> set[str]:
  """Run a command and return non-empty stripped stdout lines, or empty set on failure."""
  try:
    result = runner.run(cmd, capture=True, check=False)
  except CommandError:
    return set()
  if result.returncode != 0:
    return set()
  return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def split_packages(packages: list[str] | set[str]) -> tuple[list[str], list[str]]:
  """Split declared packages into sorted (native, aur) lists without the `aur:` prefix."""
  native: set[str] = set()
  aur: set[str] = set()
  for pkg in packages:
    if pkg.startswith("aur:"):
      aur.add(pkg.removeprefix("aur:"))
    else:
      native.add(pkg)
  return sorted(native), sorted(aur)


def list_installed() -> set[str]:
  """Return explicitly installed packages, prefixing foreign (AUR) ones with `aur:`."""
  native = _run_lines(["pacman", "-Qqen"])
  foreign = {f"aur:{pkg}" for pkg in _run_lines(["pacman", "-Qqem"])}
  return native | foreign


def list_missing(declared: list[str] | set[str]) -> tuple[list[str], list[str]]:
  """Return sorted (missing_native, missing_aur) compared against currently installed packages."""
  installed = list_installed()
  return split_packages(set(declared) - installed)


def _ensure_chroot(chroot_dir: Path, *, dry_run: bool) -> None:
  """Create or update the clean build chroot (`root` subvolume inside chroot_dir)."""
  root_copy = chroot_dir / "root"
  if root_copy.is_dir():
    cmd = ["arch-nspawn", str(root_copy), "pacman", "-Syu", "--noconfirm"]
    label = f"update chroot {root_copy}"
  else:
    if not dry_run:
      chroot_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["mkarchroot", str(root_copy), "base-devel"]
    label = f"create chroot {root_copy}"

  if dry_run:
    ui.step("chroot", label, dry_run=True)
  else:
    ui.step("chroot", label)
    runner.run(cmd, check=True)


def _build_and_install_aur(
  pkg: str,
  chroot_dir: Path,
  *,
  user: str | None,
  dry_run: bool,
) -> None:
  """Clone an AUR package, build it with makechrootpkg, and install the artifact via pacman -U."""
  if dry_run:
    ui.step("build", f"{pkg} in {chroot_dir}", dry_run=True)
    return

  with tempfile.TemporaryDirectory(prefix=f"trued-aur-{pkg}-") as tmp:
    build_dir = Path(tmp) / pkg
    ui.step("clone", f"{pkg}")
    runner.run(["git", "clone", "--depth=1", AUR_URL.format(pkg=pkg), str(build_dir)], check=True)

    # makechrootpkg expects the build directory to be writable by a non-root user
    if user:
      shutil.chown(tmp, user=user)
      for p in [build_dir, *build_dir.rglob("*")]:
        shutil.chown(p, user=user)

    ui.step("build", f"{pkg} (chroot)")
    runner.run(
      ["makechrootpkg", "-c", "-r", str(chroot_dir), "--", "--noconfirm"],
      cwd=build_dir,
      check=True,
    )

    artifacts = [p for p in build_dir.glob("*.pkg.tar.*") if not p.name.endswith(".sig")]
    if not artifacts:
      raise CommandError(f"No built package archive found for AUR package '{pkg}'")

    ui.step("install", f"pacman -U {' '.join(p.name for p in artifacts)}")
    runner.run(["pacman", "-U", "--needed", "--noconfirm", *(str(p) for p in artifacts)], check=True)


def install(
  packages: list[str] | set[str],
  *,
  chroot_dir: Path = CHROOT_DIR,
  user: str | None = None,
  dry_run: bool = False,
) -> None:
  """Install missing native packages via pacman and AUR packages via clean chroot."""
  missing_native, missing_aur = list_missing(packages)

  if not missing_native and not missing_aur:
    ui.info("All declared packages are already installed.")
    return

  if missing_native:
    cmd = ["pacman", "-S", "--needed", "--noconfirm", *missing_native]
    if dry_run:
      ui.step("install", f"pacman ({len(missing_native)}): {' '.join(missing_native)}", dry_run=True)
    else:
      ui.step("install", f"pacman ({len(missing_native)} package(s))")
      runner.run(cmd, check=True)

  for pkg in missing_aur:
    if not _AUR_PKG_RE.fullmatch(pkg) or ".." in pkg:
      raise CommandError(f"Invalid AUR package name: {pkg!r}")

  if missing_aur:
    _ensure_chroot(chroot_dir, dry_run=dry_run)
    for pkg in missing_aur:
      _build_and_install_aur(pkg, chroot_dir, user=user, dry_run=dry_run)


def list_extra(declared: list[str] | set[str]) -> list[str]:
  """Return sorted package names (without `aur:` prefix) installed explicitly but not declared."""
  extra = list_installed() - set(declared)
  return sorted(pkg.removeprefix("aur:") for pkg in extra)


def remove(
  packages: list[str] | set[str],
  *,
  dry_run: bool = False,
) -> None:
  """Remove undeclared explicitly installed packages via pacman -Rns."""
  targets = sorted({pkg.removeprefix("aur:") for pkg in packages if pkg.strip()})
  if not targets:
    return

  cmd = ["pacman", "-Rns", "--noconfirm", *targets]
  if dry_run:
    ui.step("remove", f"pacman ({len(targets)}): {' '.join(targets)}", dry_run=True)
  else:
    ui.step("remove", f"pacman ({len(targets)} package(s))")
    runner.run(cmd, check=True)
