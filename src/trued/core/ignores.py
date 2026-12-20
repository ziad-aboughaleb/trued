"""Build compiled ignore patterns for critical system paths and repo entries."""

from __future__ import annotations

import re
from pathlib import Path

from trued.common import paths
from trued.common.errors import RepoError

# Fixed critical paths that trued must never manage, overwrite, or delete.
CRITICAL_PATTERNS: tuple[str, ...] = (
  # Critical root-level directories (match the dir itself and anything beneath it, except /usr/local)
  r"^/(home|var|bin|sbin|lib|lib64|boot|dev|proc|sys|run|tmp|root|opt|srv|mnt|media)(/|$)",
  r"^/usr(?!/local(?:/|$))(/|$)",
  # Security-, identity-, and boot-critical files in /etc (deleting these breaks the system)
  (
    r"^/etc/("
    r"passwd|passwd-|shadow|shadow-|group|group-|gshadow|gshadow-|"
    r"subuid|subuid-|subgid|subgid-|\.pwd\.lock|"
    r"sudoers|sudoers\.d|doas\.conf|ssh|ssl|pki|security|pam\.d|"
    r"crypttab|fstab|mtab|nsswitch\.conf|hosts|hostname|resolv\.conf|"
    r"machine-id|ld\.so\.cache|ld\.so\.conf|ld\.so\.conf\.d|"
    r"shells|profile|environment|os-release|hosts\.allow|hosts\.deny"
    r")(/|$)"
  ),
  # Systemd units (managed separately by units.py / systemctl)
  r"^/etc/systemd/(system|user)(/|$)",
)


def build_ignore_patterns(layout: paths.RepoLayout) -> set[re.Pattern[str]]:
  """Return a deduplicated set of compiled regexes for critical paths and files_dir entries."""
  files_dir = layout.files_dir
  if not files_dir.is_dir():
    raise RepoError(f"Missing files directory: {files_dir}")

  raw_patterns: set[str] = set(CRITICAL_PATTERNS)

  for entry in files_dir.rglob("*"):
    if entry.is_file() or entry.is_symlink():
      sys_path = layout.repo_to_system(entry)
      raw_patterns.add(rf"^{re.escape(sys_path.as_posix())}$")

  return {re.compile(p) for p in raw_patterns}


def is_ignored(target: Path | str, patterns: set[re.Pattern[str]]) -> bool:
  """Return True if target path matches any compiled ignore pattern."""
  normalized = Path(target).as_posix()
  return any(pattern.search(normalized) for pattern in patterns)


if __name__ == "__main__":
  from trued.common import state

  def _expand_critical() -> list[str]:
    out: list[str] = []
    for pat in CRITICAL_PATTERNS:
      if match := re.fullmatch(r"\^/([^()]+/)?\(([^)]+)\)\(/\|\$\)", pat):
        prefix = match.group(1) or ""
        for item in match.group(2).split("|"):
          out.append(f"/{prefix}{item.replace(r'\.', '.')}")
      elif pat == r"^/usr(?!/local(?:/|$))(/|$)":
        out.append("/usr (except /usr/local)")
      else:
        out.append(pat)
    return sorted(out)

  try:
    layout = paths.RepoLayout(root=state.load_repo_path())
    managed = sorted(
      layout.repo_to_system(e).as_posix() for e in layout.files_dir.rglob("*") if e.is_file() or e.is_symlink()
    )
  except RepoError:
    managed = []

  print("# Critical patterns\n")
  for pattern in _expand_critical():
    # Strip anchors/guards for quick reading, or keep raw regex if preferred
    print(pattern)

  if managed:
    print("\n\n# Managed files")
    for path in managed:
      print(path)
