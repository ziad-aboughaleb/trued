"""Normalize and validate filesystem paths."""

from __future__ import annotations

import os
from collections.abc import Sequence

from trued.lib.errors import PathError


def normalize_path(
  path: str,
  *,
  allowed_roots: Sequence[str] | None = None,
  require_relative: bool = False,
) -> str:
  """Normalize and validate a path without resolving symlinks."""
  if "\x00" in path:
    raise PathError(f"Invalid path: null byte in {path!r}.")
  if ".." in path.split(os.sep):
    raise PathError(f"Invalid path: '..' traversal disallowed in {path}.")

  normalized = os.path.normpath(path)
  if require_relative == os.path.isabs(normalized):
    expected = "relative" if require_relative else "absolute"
    raise PathError(f"Invalid path: {path} must be {expected}.")

  if allowed_roots is not None:
    roots = [os.path.normpath(root) for root in allowed_roots]
    if any(not os.path.isabs(root) for root in roots):
      raise PathError("Invalid allowed_roots: all entries must be absolute.")
    is_allowed = (
      any(os.path.commonpath((root, os.path.join(root, normalized))) == root for root in roots)
      if require_relative
      else any(os.path.commonpath((root, normalized)) == root for root in roots)
    )
    if not is_allowed:
      raise PathError(f"Invalid path: {normalized} is outside {roots}.")

  return normalized
