"""Ignore patterns for critical system layout."""

from __future__ import annotations

import pyalpm

from trued.common.errors import TruedError


# Fixed critical paths that trued must never manage, overwrite, or delete.
def get_ignore_patterns() -> tuple[str, ...]:
  """Returns a fixed tuple of critical path regex patterns."""
  return (
    # Root-level hidden entries (e.g., /.snapshots)
    r"^/\.[^/]+(/|$)",
    # Critical root-level directories (except /etc and /usr/local)
    r"^/(home|var|bin|sbin|lib|lib64|boot|dev|proc|sys|run|tmp|root|opt|srv|mnt|media)(/|$)",
    r"^/usr/(?!local(?:/|$)).*",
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


def get_pacman_managed(
  root: str = "/",
  dbpath: str = "/var/lib/pacman",
) -> set[str]:
  """Return a set of all file paths managed by pacman via pyalpm (excluding directories)."""
  try:
    handle = pyalpm.Handle(root, dbpath)
    localdb = handle.get_localdb()
    return {"/" + path for pkg in localdb.pkgcache for path, _size, _mode in pkg.files if not path.endswith("/")}
  except pyalpm.error as exc:
    raise TruedError(f"Failed to read pacman database at {dbpath}: {exc}") from exc
