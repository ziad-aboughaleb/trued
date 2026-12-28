"""Define exception types for trued."""

from __future__ import annotations


class TruedError(Exception):
  """Represent the base error for all trued failures."""

  exit_code: int = 1


class ConfigError(TruedError):
  """Represent an invalid layout, manifest, or user module."""


class PathError(TruedError):
  """Represent a path validation or safety check failure."""


class CommandError(TruedError):
  """Represent an external command execution failure."""


class SystemIOError(TruedError):
  """Represent a filesystem, state, or privilege failure."""
