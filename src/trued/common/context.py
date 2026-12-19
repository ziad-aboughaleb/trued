"""Singleton CLI execution context shared across common helpers and commands."""

from __future__ import annotations

import os
from typing import Self


def _default_user() -> str:
  if (sudo_user := os.environ.get("SUDO_USER")) and sudo_user != "root":
    return sudo_user
  return os.environ.get("USER", "")


class Context:
  _instance: Self | None = None
  dry_run: bool
  user: str

  def __new__(cls) -> Self:
    if cls._instance is None:
      cls._instance = super().__new__(cls)
      cls._instance.dry_run = False
      cls._instance.user = _default_user()
    return cls._instance

  def configure(self, *, dry_run: bool = False, user: str | None = None) -> None:
    self.dry_run = dry_run
    self.user = user or _default_user()

  def reset(self) -> None:
    """Reset flags to defaults (useful for tests)."""
    self.dry_run = False
    self.user = _default_user()


ctx = Context()
