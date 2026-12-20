"""Build compiled ignore patterns and iterate unignored system paths."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from trued.common import paths, runner
from trued.common.errors import CommandError, RepoError

# Fixed critical paths that trued must never manage, overwrite, or delete.
CRITICAL_PATTERNS: tuple[str, ...] = (
  # Root-level hidden entries (e.g., /.snapshots)
  r"^/\.[^/]+(/|$)",
  # Critical root-level directories (except /usr/local)
  r"^/(home|var|bin|sbin|lib|lib64|boot|dev|proc|sys|run|tmp|root|opt|srv|mnt|media)(/|$)",
  r"^/usr(?!/local(?:/|$))(/|$)",
  # Package management and TLS certificates
  r"^/etc/(pacman\.d|ca-certificates)(/|$)",
  # Identity, accounts, and privilege escalation
  r"^/etc/((passwd|shadow|group|gshadow|subuid|subgid)-?|\.pwd\.lock|sudo\.conf|sudoers(\.d)?|doas\.conf)(/|$)",
  # Auth, crypto, and security subsystems
  r"^/etc/(ssh|ssl|pki|security|pam\.d|polkit-1)(/|$)",
  # Storage, networking identity, and dynamic linker
  r"^/etc/(crypttab|fstab|mtab|nsswitch\.conf|hosts(\.(allow|deny))?|hostname|resolv\.conf|machine-id|ld\.so\.(cache|conf(\.d)?))(/|$)",
  # Boot, kernel, and hardware
  r"^/etc/(mkinitcpio\.(d|conf)|udev|dbus-1)(/|$)",
  # Systemd units
  r"^/etc/systemd/(system|user)(/|$)",
  # Locale, shell, and OS metadata
  r"^/etc/(locale\.gen|localtime|bash\.bashrc|profile|os-release)(/|$)",
  # System-generated desktop/network configs
  r"^/etc/(NetworkManager/system-connections|X11/xorg\.conf\.d|fonts/conf\.d)(/|$)",
)


@dataclass(frozen=True, slots=True)
class IgnoreRules:
  patterns: tuple[re.Pattern[str], ...]
  exact: frozenset[str]


def _pacman_managed_paths() -> set[str]:
  """Return exact file paths reported by `pacman -Qlq`."""
  try:
    result = runner.run(["pacman", "-Qlq"], capture=True, check=False)
  except CommandError:
    return set()

  if result.returncode != 0:
    return set()

  return {line for line in result.stdout.splitlines() if line and not line.endswith("/")}


def build_ignore_patterns(layout: paths.RepoLayout) -> IgnoreRules:
  """Build compiled regexes for critical paths and an exact-match set for pacman/repo files."""
  files_dir = layout.files_dir
  if not files_dir.is_dir():
    raise RepoError(f"Missing files directory: {files_dir}")

  exact: set[str] = _pacman_managed_paths()
  for entry in files_dir.rglob("*"):
    if entry.is_file() or entry.is_symlink():
      sys_path, _ = layout.repo_to_system(entry)
      exact.add(sys_path.as_posix())

  home_dir = layout.home_dir
  if home_dir.is_dir():
    for entry in home_dir.rglob("*"):
      if entry.is_file() or entry.is_symlink():
        rel = entry.relative_to(home_dir)
        exact.add((layout.home_path / rel).as_posix())

  return IgnoreRules(
    patterns=tuple(re.compile(p) for p in CRITICAL_PATTERNS),
    exact=frozenset(exact),
  )


def is_ignored(target: Path | str, rules: IgnoreRules) -> bool:
  """Return True if target path matches an exact ignored path or any critical regex."""
  normalized = target if isinstance(target, str) else target.as_posix()
  return normalized in rules.exact or any(p.search(normalized) for p in rules.patterns)


def iter_unignored_files(
  rules: IgnoreRules,
  root: Path | str = "/",
  *,
  include_symlinks: bool = True,
  state_managed: frozenset[str] | set[str] = frozenset(),
  home_root: Path | str = "/home",
) -> Iterator[Path]:
  """Lazily yield unignored leaf paths under `root`, plus stale state-tracked paths in home."""
  root_str = Path(root).as_posix()
  home_str = Path(home_root).as_posix()
  home_prefix = home_str if home_str.endswith("/") else f"{home_str}/"
  yielded: set[str] = set()

  if not is_ignored(root_str, rules):
    stack: list[str] = [root_str]
    while stack:
      current = stack.pop()
      try:
        with os.scandir(current) as entries:
          for entry in entries:
            try:
              if not include_symlinks and entry.is_symlink():
                continue
              is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
              continue

            if is_ignored(entry.path, rules):
              continue

            if is_dir:
              stack.append(entry.path)
            else:
              yielded.add(entry.path)
              yield Path(entry.path)
      except OSError:
        continue

  root_prefix = root_str if root_str.endswith("/") else f"{root_str}/"
  for raw in state_managed:
    if raw in yielded or raw in rules.exact:
      continue
    if raw != root_str and not raw.startswith(root_prefix):
      continue
    in_home = raw == home_str or raw.startswith(home_prefix)
    if is_ignored(raw, rules) and not in_home:
      continue
    path = Path(raw)
    if not include_symlinks and path.is_symlink():
      continue
    if path.exists() or path.is_symlink():
      yield path
