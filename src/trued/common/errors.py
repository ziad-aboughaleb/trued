"""Custom exception hierarchy for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Base error for all trued failures."""

  exit_code: int = 1


class ConfigError(TruedError):
  """Invalid repository layout, trued.toml manifest, or user module."""


class PathError(TruedError):
  """Path failed validation, normalization, traversal, or protection checks."""


class CommandError(TruedError):
  """External command failed (pacman, AUR helper, systemctl, etc.)."""


class SystemIOError(TruedError):
  """Filesystem, state (/var/lib/trued), or privilege failure."""
