"""Manifest loading and validation for trued."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any

from trued.common.errors import ConfigError, PathError
from trued.common.layout import RepoLayout
from trued.common.paths import normalize_path

_IGNORE_ROOTS = ("/etc", "/usr/local")
_MODE_RE = re.compile(r"[0-7]{3,4}")
_VALID_MODES = frozenset(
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
  freeze: tuple[str, ...] = ()
  ignore: tuple[str, ...] = ()
  modes: dict[str, str] = field(default_factory=dict)


def _require_table(data: dict[str, Any], section: str) -> dict[str, Any]:
  table = data.get(section, {})
  if not isinstance(table, dict):
    raise ConfigError(f"'{section}' must be a TOML table, got {type(table).__name__}")
  return table


def _validate_repo_path(raw_path: Any, allowed_roots: tuple[str, ...]) -> str:
  """Validate a relative path inside one of *allowed_roots* (e.g. 'files', 'home')."""
  if not isinstance(raw_path, str) or not raw_path:
    raise ConfigError(f"Invalid path: {raw_path!r}")
  if any(c in raw_path for c in "*?[]"):
    raise ConfigError(f"Glob patterns are not allowed: {raw_path!r}")

  try:
    path = normalize_path(raw_path, require_relative=True)
  except PathError as exc:
    raise ConfigError(str(exc)) from exc

  parts = path.split(os.sep)
  if not parts or parts[0] not in allowed_roots:
    raise ConfigError(f"Path must be relative inside {allowed_roots}: {raw_path!r}")
  return path


def _validate_ignore_glob(raw_glob: Any) -> str:
  """Validate an absolute ignore glob pattern under _IGNORE_ROOTS."""
  if not isinstance(raw_glob, str) or not raw_glob or "\x00" in raw_glob:
    raise ConfigError(f"Invalid ignore glob: {raw_glob!r}")
  if ".." in raw_glob.split("/"):
    raise ConfigError(f"Path traversal is not allowed in ignore glob: {raw_glob!r}")
  if not raw_glob.startswith("/") or not any(
    raw_glob == root or raw_glob.startswith(f"{root}/") for root in _IGNORE_ROOTS
  ):
    raise ConfigError(f"Ignore glob must be absolute inside {_IGNORE_ROOTS}: {raw_glob!r}")
  return raw_glob.rstrip("/") or "/"


def _extract_freeze(data: dict[str, Any], allowed_roots: tuple[str, ...]) -> tuple[str, ...]:
  raw_paths = _require_table(data, "freeze").get("paths", [])
  if not isinstance(raw_paths, list):
    raise ConfigError(f"'freeze.paths' must be a list of strings, got {type(raw_paths).__name__}")

  paths: dict[str, None] = {}
  for raw_path in raw_paths:
    path = _validate_repo_path(raw_path, allowed_roots)
    if path in paths:
      raise ConfigError(f"Duplicate path in 'freeze.paths': {path}")
    paths[path] = None
  return tuple(paths)


def _extract_ignore(data: dict[str, Any]) -> tuple[str, ...]:
  raw_globs = _require_table(data, "ignore").get("paths", [])
  if not isinstance(raw_globs, list):
    raise ConfigError(f"'ignore.paths' must be a list of strings, got {type(raw_globs).__name__}")

  globs: dict[str, None] = {}
  for raw_glob in raw_globs:
    glob = _validate_ignore_glob(raw_glob)
    if glob in globs:
      raise ConfigError(f"Duplicate glob in 'ignore.paths': {glob}")
    globs[glob] = None
  return tuple(globs)


def _extract_modes(data: dict[str, Any], allowed_roots: tuple[str, ...]) -> dict[str, str]:
  modes: dict[str, str] = {}
  for raw_path, raw_mode in _require_table(data, "modes").items():
    path = _validate_repo_path(raw_path, allowed_roots)
    if path in modes:
      raise ConfigError(f"Duplicate path in 'modes': {path}")
    if not isinstance(raw_mode, str) or not _MODE_RE.fullmatch(raw_mode):
      raise ConfigError(f"'modes.{raw_path}' must be a 3- or 4-digit octal string, got {raw_mode!r}")
    if (mode := raw_mode.zfill(4)) not in _VALID_MODES:
      raise ConfigError(f"'modes.{raw_path}' has disallowed mode {mode!r}")
    modes[path] = mode
  return modes


def parse_manifest(content: str, allowed_roots: tuple[str, ...]) -> Manifest:
  """Parse and validate raw TOML manifest content."""
  try:
    data = tomllib.loads(content)
  except tomllib.TOMLDecodeError as exc:
    raise ConfigError(f"Failed to parse manifest TOML: {exc}") from exc

  return Manifest(
    config=_require_table(data, "config"),
    freeze=_extract_freeze(data, allowed_roots),
    ignore=_extract_ignore(data),
    modes=_extract_modes(data, allowed_roots),
  )


def load_manifest(repo_layout: RepoLayout) -> Manifest:
  """Read and parse the manifest file for a repository layout."""
  try:
    with open(repo_layout.manifest, encoding="utf-8") as f:
      content = f.read()
  except OSError as exc:
    raise ConfigError(f"Failed to read manifest {repo_layout.manifest}: {exc}") from exc

  return parse_manifest(content, tuple(os.path.basename(d) for d in repo_layout.managed))
