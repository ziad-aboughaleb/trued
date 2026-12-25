"""Manifest loading and validation for trued."""

from __future__ import annotations

import posixpath
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trued.common.errors import ManifestError
from trued.common.layout import RepoLayout

_TOP_LEVEL_KEYS = frozenset({"config", "no_sync", "keep", "mode"})
_PATH_SECTION_KEYS = frozenset({"paths"})
_MODE_RE = re.compile(r"[0-7]{3,4}")
_VALID_MODES: frozenset[str] = frozenset(
  {
    "0400",
    "0440",
    "0444",
    "0600",
    "0640",
    "0644",
    "0660",
    "0664",
    "0666",
    "0700",
    "0750",
    "0755",
    "0770",
    "0775",
    "0777",
    "1777",
  }
)


@dataclass(frozen=True)
class Manifest:
  config: dict[str, Any] = field(default_factory=dict)
  no_sync: tuple[Path, ...] = ()
  keep: tuple[Path, ...] = ()
  mode: dict[Path, str] = field(default_factory=dict)


def _check_keys(table: dict[str, Any], allowed: frozenset[str], context: str) -> None:
  unknown = set(table) - allowed
  if unknown:
    raise ManifestError(f"Unknown keys in {context}: {', '.join(sorted(unknown))}")


def _require_table(data: dict[str, Any], section: str) -> dict[str, Any]:
  table = data.get(section, {})
  if not isinstance(table, dict):
    raise ManifestError(f"'{section}' must be a TOML table, got {type(table).__name__}")
  return table


def _validate_rel_path(raw: Any, allowed_roots: tuple[str, ...]) -> Path:
  if not isinstance(raw, str) or not raw or "\x00" in raw:
    raise ManifestError(f"Invalid path: {raw!r}")
  if raw.startswith("//"):
    raw = "/" + raw.lstrip("/")

  path = Path(posixpath.normpath(raw))
  if path.is_absolute():
    raise ManifestError(f"Path must be relative to repo root: {raw!r}")
  if next(iter(path.parts), None) not in allowed_roots:
    raise ManifestError(f"Path must stay inside one of {allowed_roots}: {raw!r}")
  return path


def _normalize_mode(raw: Any, key: str) -> str:
  if not isinstance(raw, str) or not _MODE_RE.fullmatch(raw):
    raise ManifestError(f"'mode.{key}' must be a 3- or 4-digit octal string (e.g. '0644'), got {raw!r}")

  normalized = raw.zfill(4)
  if normalized not in _VALID_MODES:
    raise ManifestError(
      f"'mode.{key}' has disallowed mode {normalized!r}; expected one of: {', '.join(sorted(_VALID_MODES))}"
    )
  return normalized


def _extract_paths(data: dict[str, Any], section: str, allowed_roots: tuple[str, ...]) -> tuple[Path, ...]:
  table = _require_table(data, section)
  _check_keys(table, _PATH_SECTION_KEYS, f"'{section}'")

  raw_paths = table.get("paths", [])
  if not isinstance(raw_paths, list):
    raise ManifestError(f"'{section}.paths' must be a list of strings, got {type(raw_paths).__name__}")

  seen: set[Path] = set()
  result: list[Path] = []
  for p in raw_paths:
    norm = _validate_rel_path(p, allowed_roots)
    if norm in seen:
      raise ManifestError(f"Duplicate path in '{section}.paths': {norm}")
    seen.add(norm)
    result.append(norm)
  return tuple(result)


def _extract_modes(data: dict[str, Any], allowed_roots: tuple[str, ...]) -> dict[Path, str]:
  mode_table = _require_table(data, "mode")
  modes: dict[Path, str] = {}
  for raw_path, raw_mode in mode_table.items():
    norm = _validate_rel_path(raw_path, allowed_roots)
    if norm in modes:
      raise ManifestError(f"Duplicate path in 'mode' after normalization: {norm}")
    modes[norm] = _normalize_mode(raw_mode, raw_path)
  return modes


def parse_manifest(content: str, allowed_roots: tuple[str, ...]) -> Manifest:
  """Parse and validate raw TOML manifest content."""
  try:
    data = tomllib.loads(content)
  except tomllib.TOMLDecodeError as exc:
    raise ManifestError(f"Failed to parse manifest TOML: {exc}") from exc

  _check_keys(data, _TOP_LEVEL_KEYS, "manifest root")

  return Manifest(
    config=_require_table(data, "config"),
    no_sync=_extract_paths(data, "no_sync", allowed_roots),
    keep=_extract_paths(data, "keep", allowed_roots),
    mode=_extract_modes(data, allowed_roots),
  )


def load_manifest(repo_layout: RepoLayout) -> Manifest:
  """Read and parse the manifest file for a repository layout."""
  try:
    content = repo_layout.manifest.read_text(encoding="utf-8")
  except OSError as exc:
    raise ManifestError(f"Failed to read manifest {repo_layout.manifest}: {exc}") from exc

  return parse_manifest(content, tuple(d.name for d in repo_layout.managed))
