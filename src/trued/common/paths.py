"""Pure path normalization and validation helpers."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from trued.common.errors import PathError


def normalize_path(
  path: str | os.PathLike[str],
  *,
  allowed_roots: Sequence[Path] | None = None,
  require_relative: bool = False,
) -> Path:
  """Normalize and validate a path without resolving symlinks or allowing traversal."""
  raw = os.fspath(path)
  if "\x00" in raw:
    raise PathError(f"Path contains null byte: {raw!r}")
  if ".." in Path(raw).parts:
    raise PathError(f"Path traversal is not allowed: {path}")

  normalized = Path(os.path.normpath(raw))
  if require_relative == normalized.is_absolute():
    expected = "relative" if require_relative else "absolute"
    raise PathError(f"Path must be {expected}: {path}")

  if allowed_roots is not None:
    roots = [Path(os.path.normpath(os.fspath(root))) for root in allowed_roots]
    if any(not root.is_absolute() for root in roots):
      raise PathError("All entries in allowed_roots must be absolute paths.")
    is_allowed = (
      any((root / normalized).is_relative_to(root) for root in roots)
      if require_relative
      else any(normalized.is_relative_to(root) for root in roots)
    )
    if not is_allowed:
      raise PathError(f"Path {normalized} is outside allowed roots: {roots}")

  return normalized
