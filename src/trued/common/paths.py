"""Pure path normalization and validation helpers."""

from __future__ import annotations

import os
from collections.abc import Sequence

from trued.common.errors import PathError


def normalize_path(
  path: str,
  *,
  allowed_roots: Sequence[str] | None = None,
  require_relative: bool = False,
) -> str:
  """Normalize and validate a path without resolving symlinks or allowing traversal."""
  if "\x00" in path:
    raise PathError(f"Path contains null byte: {path!r}")
  if ".." in path.split(os.sep):
    raise PathError(f"Path traversal is not allowed: {path}")

  normalized = os.path.normpath(path)
  if require_relative == os.path.isabs(normalized):
    expected = "relative" if require_relative else "absolute"
    raise PathError(f"Path must be {expected}: {path}")

  if allowed_roots is not None:
    roots = [os.path.normpath(root) for root in allowed_roots]
    if any(not os.path.isabs(root) for root in roots):
      raise PathError("All entries in allowed_roots must be absolute paths.")
    is_allowed = (
      any(os.path.commonpath((root, os.path.join(root, normalized))) == root for root in roots)
      if require_relative
      else any(os.path.commonpath((root, normalized)) == root for root in roots)
    )
    if not is_allowed:
      raise PathError(f"Path {normalized} is outside allowed roots: {roots}")

  return normalized
