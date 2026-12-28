"""Evaluates filesystem drift by traversing directory trees."""

import os
import re
from collections.abc import Sequence
from fnmatch import translate

import pyalpm

from trued.common.errors import ConfigError
from trued.common.fs import get_system_tree
from trued.common.layout import RepoLayout

RUNTIME_DIRS = (
  "/root",
  "/proc",
  "/sys",
  "/dev",
  "/run",
  "/tmp",
  "/var",
  "/mnt",
  "/srv",
  "/media",
  "/.snapshots",
)


def get_system_managed(system_tree: set[str]) -> set[str]:
  patterns = (
    # Pseudo-filesystems, runtime, user data & mounts
    *RUNTIME_DIRS,
    # Bootloader & kernel (deleting breaks boot)
    "/efi",
    "/boot/efi",
    "/boot/EFI",
    "/boot/grub",
    "/boot/loader",
    "/boot/syslinux",
    "/boot/initramfs*",
    "/boot/vmlinuz*",
    "/boot/booster*.img",
    "/etc/mkinitcpio.d",
    "/usr/lib/modules/*/modules.*",
    "/usr/lib/modules/*/updates",
    # Core identity, auth & mount config (deleting breaks login/boot)
    "/etc/passwd",
    "/etc/shadow",
    "/etc/group",
    "/etc/gshadow",
    "/etc/subuid",
    "/etc/subgid",
    "/etc/fstab",
    "/etc/crypttab",
    "/etc/mtab",
    "/etc/hostname",
    "/etc/resolv.conf",
    "/etc/machine-id",
    "/etc/localtime",
    "/etc/locale.conf",
    "/etc/vconsole.conf",
    "/etc/os-release",
    # Systemd, pacman, TLS & networking (deleting breaks services/updates/net)
    "/etc/pacman.d/gnupg",
    "/etc/ca-certificates",
    "/etc/ssl/certs",
    "/etc/credstore",
    "/etc/credstore.encrypted",
    "/etc/NetworkManager/system-connections",
    "/etc/systemd/system",
    "/etc/systemd/user",
    "/etc/systemd/**/*.wants",
    "/etc/ssh/ssh_host*",
    # Core binary/hook databases (deleting breaks linking/udev/locales)
    "/etc/ld.so.cache",
    "/usr/lib/locale/locale-archive",
    "/usr/lib/udev/hwdb.bin",
  )

  regexes: list[str] = []
  for pattern in patterns:
    regexes.append(translate(pattern))
    regexes.append(translate(pattern + "/*"))

  compiled_regex = re.compile("|".join(regexes))

  paths = {path for path in system_tree if compiled_regex.match(path)}
  return paths


def get_pacman_managed(root: str = "/", dbpath: str = "/var/lib/pacman") -> set[str]:
  try:
    localdb = pyalpm.Handle(root, dbpath).get_localdb()
    paths = {"/" + path.rstrip("/") for pkg in localdb.pkgcache for path, _size, _mode in pkg.files}
    return paths
  except pyalpm.error as exc:
    raise ConfigError(f"Failed to read pacman database at {dbpath}: {exc}") from exc


def get_repo_managed(repo_tree: set[str], repo_layout: RepoLayout) -> set[str]:
  paths: set[str] = set()
  for path in repo_tree:
    paths.add(path)
    paths.add(repo_layout.to_system_path(path))
  return paths


def get_user_managed(system_tree: set[str], user_patterns: Sequence[str]) -> set[str]:
  if not user_patterns:
    return set()

  regexes: list[str] = []
  for pattern in user_patterns:
    pattern = os.path.expanduser(pattern.strip().rstrip("/"))
    regexes.append(translate(pattern))
    regexes.append(translate(pattern + "/*"))

  compiled_regex = re.compile("|".join(regexes))

  paths = {path for path in system_tree if compiled_regex.match(path)}
  return paths


def get_drift(
  repo_layout: RepoLayout,
  user_patterns: Sequence[str],
  include_home: bool = False,
) -> tuple[str, ...]:
  exclude = [*RUNTIME_DIRS, repo_layout.root]
  if not include_home:
    exclude.append("/home")

  system_tree = get_system_tree(root="/", exclude=exclude)
  repo_tree = get_system_tree(root=repo_layout.files_dir)
  if include_home:
    repo_tree |= get_system_tree(root=repo_layout.home_dir)

  paths = (
    system_tree
    - get_pacman_managed()
    - get_system_managed(system_tree)
    - get_repo_managed(repo_tree, repo_layout)
    - get_user_managed(system_tree, user_patterns)
  )

  return tuple(
    sorted(
      paths,
      key=lambda p: (p.count("/"), p),
      reverse=True,
    )
  )
