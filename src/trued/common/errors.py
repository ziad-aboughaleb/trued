"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class PrivilegeError(TruedError):
  """Command requires root privileges."""


class RepoError(TruedError):
  """Repository is uninitialized, missing required dirs, or pointer is broken."""


class StateError(TruedError):
  """Failure reading or writing /var/lib/trued."""


class ConfigError(TruedError):
  """Manifest or user module failed to load, parse, or validate."""


class PathError(TruedError):
  """Path failed validation, normalization, traversal, or protection checks."""


class FileError(TruedError):
  """Filesystem operation failed (inspect, copy, metadata, or delete)."""


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class ManifestError(TruedError):
  """Raised when loading or validating trued.toml fails."""
