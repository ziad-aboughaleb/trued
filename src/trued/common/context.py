"""Singleton CLI execution context shared across common helpers and commands."""

from __future__ import annotations

from typing import Self


class Context:
  _instance: Self | None = None
  dry_run: bool

  def __new__(cls) -> Self:
    if cls._instance is None:
      cls._instance = super().__new__(cls)
      cls._instance.dry_run = False
    return cls._instance

  def configure(self, *, dry_run: bool = False) -> None:
    self.dry_run = dry_run

  def reset(self) -> None:
    """Reset flags to defaults (useful for tests)."""
    self.dry_run = False


ctx = Context()
