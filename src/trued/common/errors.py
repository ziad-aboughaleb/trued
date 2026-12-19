"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class RepoError(TruedError):
  """Repository is uninitialized, missing required dirs, or pointer is broken."""


class ConfigError(TruedError):
  """Invalid trued.toml, module manifest, or malformed configuration."""


class ModuleError(TruedError):
  """Missing module dependency, duplicate definition, or circular import."""


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class PackageError(TruedError):
  """Package install/remove/query failure or unresolved conflict."""


class ServiceError(TruedError):
  """Systemd unit enable/disable/start/stop/reload failure."""


class HookError(TruedError):
  """Pre- or post-operation hook failed."""


class PermissionDeniedError(TruedError):
  """Insufficient privileges or sudo verification failed."""


class SafetyError(TruedError):
  """Operation blocked to protect critical OS paths or ignore-set entries."""


class DriftError(TruedError):
  """Unexpected system drift or conflict between repo and system state."""


class StateError(TruedError):
  """Failure reading or writing /var/lib/trued."""
