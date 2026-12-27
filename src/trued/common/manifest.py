"""Manifest loading and validation for trued."""

from __future__ import annotations

import os
import re
import tomllib
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from trued.common.errors import ConfigError, PathError
from trued.common.layout import RepoLayout
from trued.common.paths import normalize_path

_MODE_RE = re.compile(r"[0-7]{3,4}")
_VALID_MODES = frozenset({
  "0400", "0440", "0444",
  "0600", "0640", "0644", "0660", "0664", "0666",
  "0700", "0750", "0755", "0770", "0775", "0777",
  "1777",
})


class _PathsSection(BaseModel):
  model_config = ConfigDict(frozen=True)
  paths: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
  model_config = ConfigDict(frozen=True)

  config: dict[str, Any] = Field(default_factory=dict)
  freeze: _PathsSection = Field(default_factory=_PathsSection)
  ignore: _PathsSection = Field(default_factory=_PathsSection)
  modes: dict[str, str] = Field(default_factory=dict)

  @field_validator("ignore")
  @classmethod
  def validate_ignore(cls, section: _PathsSection) -> _PathsSection:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in section.paths:
      if not raw or "\x00" in raw:
        raise ValueError(f"Invalid ignore glob: {raw!r}")
      if ".." in raw.split("/"):
        raise ValueError(f"Path traversal is not allowed in ignore glob: {raw!r}")
      if not raw.startswith("/"):
        raise ValueError(f"Ignore glob must be absolute: {raw!r}")
      glob = raw.rstrip("/") or "/"
      if glob in seen:
        raise ValueError(f"Duplicate glob in 'ignore.paths': {glob}")
      seen.add(glob)
      cleaned.append(glob)
    return _PathsSection(paths=cleaned)

  @field_validator("modes")
  @classmethod
  def validate_modes(cls, modes: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_path, raw_mode in modes.items():
      if not _MODE_RE.fullmatch(raw_mode):
        raise ValueError(f"'modes.{raw_path}' must be a 3- or 4-digit octal string, got {raw_mode!r}")
      mode = raw_mode.zfill(4)
      if mode not in _VALID_MODES:
        raise ValueError(f"'modes.{raw_path}' has disallowed mode {mode!r}")
      out[raw_path] = mode
    return out


def _validate_repo_path(raw_path: str, allowed_roots: tuple[str, ...]) -> str:
  if not raw_path or any(c in raw_path for c in "*?[]"):
    raise ConfigError(f"Invalid path: {raw_path!r}")
  try:
    path = normalize_path(raw_path, require_relative=True)
  except PathError as exc:
    raise ConfigError(str(exc)) from exc
  parts = path.split(os.sep)
  if not parts or parts[0] not in allowed_roots:
    raise ConfigError(f"Path must be relative inside {allowed_roots}: {raw_path!r}")
  return path


def parse_manifest(content: str, allowed_roots: tuple[str, ...]) -> Manifest:
  try:
    data = tomllib.loads(content)
    manifest = Manifest.model_validate(data)
  except (tomllib.TOMLDecodeError, ValidationError) as exc:
    raise ConfigError(f"Invalid manifest: {exc}") from exc

  freeze = [_validate_repo_path(p, allowed_roots) for p in manifest.freeze.paths]
  if len(freeze) != len(set(freeze)):
    raise ConfigError("Duplicate path in 'freeze.paths'")

  modes = {_validate_repo_path(p, allowed_roots): m for p, m in manifest.modes.items()}
  return manifest.model_copy(update={"freeze": _PathsSection(paths=freeze), "modes": modes})


def load_manifest(repo_layout: RepoLayout) -> Manifest:
  try:
    with open(repo_layout.manifest, encoding="utf-8") as f:
      content = f.read()
  except OSError as exc:
    raise ConfigError(f"Failed to read manifest {repo_layout.manifest}: {exc}") from exc

  return parse_manifest(content, tuple(os.path.basename(d) for d in repo_layout.managed))
