"""Ignore patterns and matchers for critical system layout."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path

import pyalpm

from trued.common.errors import RepoError


# Fixed critical paths that trued must never manage, overwrite, or delete.
@lru_cache(maxsize=1)
def get_ignore_regex() -> re.Pattern[str]:
  """Return a compiled regex of critical path ignore patterns."""
  patterns = (
    # Critical root-level directories (except /etc and /usr/local)
    r"^/(?!(?:etc|usr)(?:/|$))[^/]+",
    r"^/usr/(?!local(?:/|$))[^/]+",
    # Package management, GPG keyring, mirrorlists, and TLS certificates
    r"^/etc/(pacman\.conf|ca-certificates)(/|$)",
    r"^/etc/pacman\.d/gnupg(/|$)",
    r"^/etc/pacman\.d/mirrorlist$",
    r"^/etc/pacman\.d/.*mirrorlist-backup$",
    # Identity, accounts, and privilege escalation
    r"^/etc/((passwd|shadow|group|gshadow|subuid|subgid)-?|\.pwd\.lock|sudo\.conf|sudoers(\.d)?|doas\.conf)(/|$)",
    # Auth, crypto, and security subsystems (including PAM)
    r"^/etc/(ssh|ssl|pki|security|pam\.d|polkit-1)(/|$)",
    # Storage, networking identity, and dynamic linker
    r"^/etc/(crypttab|fstab|mtab|nsswitch\.conf|hosts(\.(allow|deny))?|hostname|resolv\.conf|machine-id|ld\.so\.(cache|conf|conf\.d|preload))(/|$)",
    # Boot, kernel, and hardware
    r"^/etc/(mkinitcpio\.conf|udev|dbus-1|adjtime)(/|$)",
    r"^/etc/mkinitcpio\.d/.*\.preset$",
    r"^/etc/X11/xorg\.conf\.d/00-keyboard\.conf$",
    # Systemd units, networking, and stamp files
    r"^/etc/systemd/(system|user|network|resolved\.conf)(/|$)",
    r"^/etc/\.updated$",
    # Login environment and OS metadata
    r"^/etc/(profile|localtime|os-release)(/|$)",
    # System-generated network configs
    r"^/etc/NetworkManager/system-connections(/|$)",
    # Pacman merge/backup files
    r"\.(pacnew|pacsave)$",
  )
  return re.compile("|".join(f"(?:{p})" for p in patterns))


def get_pacman_managed(
  root: str = "/",
  dbpath: str = "/var/lib/pacman",
) -> set[Path]:
  """Return a set of all file and directory paths managed by pacman via pyalpm."""
  try:
    handle = pyalpm.Handle(root, dbpath)
    localdb = handle.get_localdb()
    return {Path("/" + path.rstrip("/")) for pkg in localdb.pkgcache for path, _size, _mode in pkg.files}
  except pyalpm.error as exc:
    raise RepoError(f"Failed to read pacman database at {dbpath}: {exc}") from exc


def make_ignore_matcher(
  globs: Sequence[str] | None = None,
) -> Callable[[Path], bool]:
  """Build an ignore matcher combining hardcoded system rules with optional *globs*."""
  exact_paths = get_pacman_managed()
  regex = get_ignore_regex()
  glob_patterns = tuple(globs) if globs else ()

  def is_ignored(path: Path) -> bool:
    if path in exact_paths:
      return True
    raw = str(path)
    if regex.search(raw):
      return True
    return any(fnmatch.fnmatchcase(raw, g) or raw.startswith(g.rstrip("/") + "/") for g in glob_patterns)

  return is_ignored
