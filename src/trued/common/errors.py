"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class RepoError(TruedError):
  """Repository is uninitialized, missing required dirs, or pointer is broken."""


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class StateError(TruedError):
  """Failure reading or writing /var/lib/trued."""
