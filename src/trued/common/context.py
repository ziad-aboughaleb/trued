"""Singleton CLI execution context shared across common helpers and commands."""

from __future__ import annotations

from typing import Self


class Context:
  _instance: Self | None = None
  dry_run: bool
  verbose: bool

  def __new__(cls) -> Self:
    if cls._instance is None:
      cls._instance = super().__new__(cls)
      cls._instance.dry_run = False
      cls._instance.verbose = False
    return cls._instance

  def configure(self, *, dry_run: bool = False, verbose: bool = False) -> None:
    self.dry_run = dry_run
    self.verbose = verbose

  def reset(self) -> None:
    """Reset flags to defaults (useful for tests)."""
    self.dry_run = False
    self.verbose = False


ctx = Context()
