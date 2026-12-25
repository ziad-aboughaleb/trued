"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class RepoError(TruedError):
  """Repository is uninitialized, missing required dirs, or pointer is broken."""


class ModuleError(TruedError):
  """User module failed to load, execute, or export valid data."""


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class StateError(TruedError):
  """Failure reading or writing /var/lib/trued."""


class CleanupError(TruedError):
  """Raised when filesystem cleanup fails or is invoked unsafely."""


class PrivilegeError(TruedError):
  """Command requires root privileges."""


class ManifestError(TruedError):
  """Manifest file failed to parse or validate."""
