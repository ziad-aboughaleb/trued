"""Built-in drift ignore patterns.

Patterns are matched with :mod:`fnmatch` against absolute paths; note that ``*``
also matches ``/``, so ``/etc/ssl/certs/*`` covers everything below that directory.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout

DRIFT_IGNORE_PATTERNS: tuple[str, ...] = (
  # Account databases and their backups (owned by useradd & co.).
  "/etc/passwd",
  "/etc/passwd-",
  "/etc/group",
  "/etc/group-",
  "/etc/shadow",
  "/etc/shadow-",
  "/etc/gshadow",
  "/etc/gshadow-",
  "/etc/subuid",
  "/etc/subuid-",
  "/etc/subgid",
  "/etc/subgid-",
  "/etc/.pwd.lock",
  # Machine-generated state.
  "/etc/machine-id",
  "/etc/adjtime",
  "/etc/ld.so.cache",
  "/etc/mtab",
  "/etc/resolv.conf",
  "/etc/.updated",
  "/etc/udev/hwdb.bin",
  "/etc/pacman.d/gnupg/*",
  "/etc/ca-certificates/extracted/*",
  "/etc/ssl/certs/*",
  "/etc/lvm/archive/*",
  "/etc/lvm/backup/*",
  # systemd enablement symlinks: tracked through declared units instead.
  "/etc/systemd/system/*.wants/*",
  "/etc/systemd/system/*.requires/*",
  "/etc/systemd/user/*.wants/*",
  "/etc/systemd/user/*.requires/*",
  # Secret-bearing paths: manage these explicitly through files/ if you must.
  "/etc/ssh/ssh_host_*",
  "/etc/ssl/private/*",
  "/etc/NetworkManager/system-connections/*",
  "/etc/wireguard/*",
  # /usr/local caches and tooling.
  "/usr/local/share/applications/mimeinfo.cache",
  "/usr/local/share/mime/*",
  "/usr/local/share/info/dir",
  "/usr/local/share/icons/*/icon-theme.cache",
  "/usr/local/lib/python*",
  "/usr/local/bin/trued",
  # Editor and VCS litter anywhere in scope.
  "*/__pycache__/*",
  "*.pyc",
  "*.swp",
  "*.swx",
  "*/.git/*",
)


class IgnoreSet:
  """Glob patterns plus the exact set of paths managed through files/."""

  def __init__(self, patterns: Iterable[str], managed: Iterable[str] = ()) -> None:
    self.patterns: tuple[str, ...] = tuple(dict.fromkeys(patterns))
    self.managed: frozenset[str] = frozenset(managed)
    self._regex: re.Pattern[str] | None = (
      re.compile("|".join(fnmatch.translate(p) for p in self.patterns)) if self.patterns else None
    )

  def matches(self, path: str) -> bool:
    """True if *path* matches a built-in or module-derived ignore pattern."""
    return self._regex is not None and self._regex.match(path) is not None

  def is_ignored(self, path: str) -> bool:
    """True if *path* is ignored by pattern or managed through files/."""
    return path in self.managed or self.matches(path)


def build_ignore_set(
  layout: RepoLayout,
  *,
  units: Iterable[str] = (),
  user_units: Iterable[str] = (),
) -> IgnoreSet:
  """Combine built-in patterns, layout.files_dir, and declared units."""
  files_dir = layout.files_dir
  if not files_dir.is_dir():
    raise RepoError(f"Missing files directory: {files_dir}")

  managed_files = [
    f"/{p.relative_to(files_dir).as_posix()}" for p in files_dir.rglob("*") if p.is_file() or p.is_symlink()
  ]
  if not managed_files:
    raise RepoError(f"Files directory is empty: {files_dir}")

  patterns = list(DRIFT_IGNORE_PATTERNS)
  for unit in units:
    patterns += [f"/etc/systemd/system/{unit}", f"/etc/systemd/system/*/{unit}"]
  for unit in user_units:
    patterns += [f"/etc/systemd/user/{unit}", f"/etc/systemd/user/*/{unit}"]
  return IgnoreSet(patterns, managed_files)
