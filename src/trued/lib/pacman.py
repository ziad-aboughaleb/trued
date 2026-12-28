"""Restore pacman-owned files from package archives."""

from __future__ import annotations

import glob
import os
import tarfile

import pyalpm
import zstandard

from trued.lib.errors import CommandError
from trued.lib.runner import run

_PACMAN_ROOT = "/"
_PACMAN_DB = "/var/lib/pacman"
_PACMAN_CACHE = "/var/cache/pacman/pkg"


def _find_owner(path: str) -> tuple[str, str]:
  """Find the pacman package name and version owning path."""
  rel_path = path.lstrip("/")
  handle = pyalpm.Handle(_PACMAN_ROOT, _PACMAN_DB)
  localdb = handle.get_localdb()

  for pkg in localdb.pkgcache:
    if any(name == rel_path for name, _size, _mode in pkg.files):
      return pkg.name, pkg.version

  raise CommandError(f"Restore failed: no pacman package owns {path}.")


def _find_cached_pkg(pkg_name: str, pkg_ver: str) -> str | None:
  pattern = os.path.join(_PACMAN_CACHE, f"{pkg_name}-{pkg_ver}-*.pkg.tar.*")
  matches = [p for p in glob.glob(pattern) if not p.endswith(".sig")]
  return matches[0] if matches else None


def _extract_member(archive: str, rel_path: str) -> None:
  if archive.endswith(".zst"):
    with open(archive, "rb") as raw:
      dctx = zstandard.ZstdDecompressor()
      with dctx.stream_reader(raw) as reader, tarfile.open(fileobj=reader, mode="r|") as tf:
        for member in tf:
          if member.name == rel_path:
            tf.extract(member, path=_PACMAN_ROOT)
            return
  else:
    with tarfile.open(archive, mode="r:*") as tf:
      try:
        tf.extract(rel_path, path=_PACMAN_ROOT)
        return
      except KeyError:
        pass

  raise CommandError(f"Restore failed: {rel_path} not found in {archive}.")


def restore_from_pacman(path: str, *, dry_run: bool = False) -> str:
  """Restore path from its owning pacman package archive."""
  rel_path = path.lstrip("/")
  pkg_name, pkg_ver = _find_owner(path)

  if dry_run:
    return pkg_name

  archive = _find_cached_pkg(pkg_name, pkg_ver)
  if archive is None:
    run(["pacman", "-Sw", "--noconfirm", pkg_name], capture=True)
    archive = _find_cached_pkg(pkg_name, pkg_ver)
    if archive is None:
      raise CommandError(f"Restore failed: cached archive missing for {pkg_name}-{pkg_ver}.")

  _extract_member(archive, rel_path)
  return pkg_name
