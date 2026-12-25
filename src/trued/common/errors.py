"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class FileError(TruedError):
  """Filesystem operation failed (inspect, copy, metadata, or delete)."""


class ManifestError(TruedError):
  """Raised when loading or validating trued.toml fails."""


class ModuleError(TruedError):
  """Raised when loading or executing user modules fails."""


class PathError(TruedError):
  """Path failed validation, normalization, traversal, or protection checks."""


class PrivilegeError(TruedError):
  """Command requires root privileges."""


class RepoError(TruedError):
  """Repository is uninitialized, missing required dirs, or pointer is broken."""


class StateError(TruedError):
  """Failure reading or writing /var/lib/trued."""
