"""Manifest loading, validation, and in-place updates for trued."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from trued.common import fs
from trued.common.errors import ConfigError, PathError, SystemIOError
from trued.common.layout import RepoLayout
from trued.common.paths import normalize_path

_DEFAULT_MANIFEST = resources.files("trued.defaults").joinpath("trued.toml")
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


def _validate_mode(raw_path: str, raw_mode: Any) -> str:
  if not isinstance(raw_mode, str) or not _MODE_RE.fullmatch(raw_mode):
    raise ConfigError(f"'modes.{raw_path}' must be a 3- or 4-digit octal string, got {raw_mode!r}")
  if (mode := raw_mode.zfill(4)) not in _VALID_MODES:
    raise ConfigError(f"'modes.{raw_path}' has disallowed mode {mode!r}")
  return mode


def _validate_ignore_glob(raw_glob: Any) -> str:
  """Validate an absolute ignore glob pattern."""
  if not isinstance(raw_glob, str) or not raw_glob or "\x00" in raw_glob:
    raise ConfigError(f"Invalid ignore glob: {raw_glob!r}")
  if ".." in raw_glob.split("/"):
    raise ConfigError(f"Path traversal is not allowed in ignore glob: {raw_glob!r}")
  if not raw_glob.startswith("/"):
    raise ConfigError(f"Ignore glob must be absolute: {raw_glob!r}")
  return raw_glob.rstrip("/") or "/"


def _extract_list(data: dict[str, Any], section: str, validator: Any) -> tuple[str, ...]:
  raw_items = _require_table(data, section).get("paths", [])
  if not isinstance(raw_items, list):
    raise ConfigError(f"'{section}.paths' must be a list of strings, got {type(raw_items).__name__}")

  seen: dict[str, None] = {}
  for raw in raw_items:
    item = validator(raw)
    if item in seen:
      raise ConfigError(f"Duplicate entry in '{section}.paths': {item}")
    seen[item] = None
  return tuple(seen)


def _extract_modes(data: dict[str, Any], allowed_roots: tuple[str, ...]) -> dict[str, str]:
  modes: dict[str, str] = {}
  for raw_path, raw_mode in _require_table(data, "modes").items():
    path = _validate_repo_path(raw_path, allowed_roots)
    if path in modes:
      raise ConfigError(f"Duplicate path in 'modes': {path}")
    modes[path] = _validate_mode(raw_path, raw_mode)
  return modes


def _section_bounds(content: str, name: str) -> tuple[int, int] | None:
  match = re.search(rf"^\[{re.escape(name)}\]\s*$", content, re.MULTILINE)
  if not match:
    return None
  start = match.end()
  next_sec = re.search(r"^\[", content[start:], re.MULTILINE)
  return start, (start + next_sec.start() if next_sec else len(content))


def _insert_into_freeze(content: str, rel_path: str) -> str:
  """Insert rel_path into [freeze] paths = [...] on its own line, preserving comments."""
  entry = json.dumps(rel_path)
  bounds = _section_bounds(content, "freeze")
  if bounds is None:
    suffix = "" if not content or content.endswith("\n") else "\n"
    return f"{content}{suffix}\n[freeze]\npaths = [\n  {entry},\n]\n"

  start, end = bounds
  body = content[start:end]
  paths_match = re.search(r"(paths\s*=\s*\[)(.*?)(\])", body, re.DOTALL)
  if not paths_match:
    prefix = "\n" if not body.startswith("\n") else ""
    return f"{content[:start]}{prefix}paths = [\n  {entry},\n]\n{content[start:]}"

  lines = paths_match.group(2).rstrip().splitlines()
  for i in range(len(lines) - 1, -1, -1):
    stripped = lines[i].strip()
    if stripped and not stripped.startswith("#"):
      code, hash_char, comment = lines[i].partition("#")
      code_r = code.rstrip()
      if not code_r.endswith(","):
        lines[i] = f"{code_r},{code[len(code_r) :]}{hash_char}{comment}"
      break

  inner = "\n".join(lines).lstrip("\n")
  new_inner = f"\n{inner}\n  {entry},\n" if inner else f"\n  {entry},\n"
  new_body = body[: paths_match.start(2)] + new_inner + body[paths_match.end(2) :]
  return content[:start] + new_body + content[end:]


def _insert_into_modes(content: str, rel_path: str, mode: str) -> str:
  """Insert or update a key-value entry under [modes] without rewriting the file."""
  line = f"{json.dumps(rel_path)} = {json.dumps(mode)}"
  bounds = _section_bounds(content, "modes")
  if bounds is None:
    suffix = "" if not content or content.endswith("\n") else "\n"
    return f"{content}{suffix}\n[modes]\n{line}\n"

  start, end = bounds
  body = content[start:end]
  key_re = re.compile(
    rf"^(?:{re.escape(json.dumps(rel_path))}|{re.escape(rel_path)})\s*=\s*.*$",
    re.MULTILINE,
  )
  if key_re.search(body):
    new_body = key_re.sub(line, body, count=1)
  else:
    sep = "\n" if end < len(content) else ""
    new_body = f"{body.rstrip('\n')}\n{line}\n{sep}"
  return content[:start] + new_body + content[end:]


def create_default_manifest(repo_layout: RepoLayout) -> str:
  """Create the default manifest file if it does not already exist."""
  if not os.path.lexists(repo_layout.manifest):
    try:
      os.makedirs(os.path.dirname(repo_layout.manifest), exist_ok=True)
      fs.write_text(repo_layout.manifest, _DEFAULT_MANIFEST.read_text(encoding="utf-8"))
      fs.set_metadata(repo_layout.manifest, owner=repo_layout.user, group=repo_layout.user)
    except (OSError, SystemIOError) as exc:
      raise ConfigError(f"Failed to create default manifest {repo_layout.manifest}: {exc}") from exc
  return repo_layout.manifest


def update_manifest(
  repo_layout: RepoLayout,
  *,
  freeze_path: str | None = None,
  mode_entry: tuple[str, str] | None = None,
) -> None:
  """Append freeze.paths and/or [modes] entries in-place without rewriting the file."""
  create_default_manifest(repo_layout)
  allowed_roots = tuple(os.path.basename(d) for d in repo_layout.managed)
  current = load_manifest(repo_layout)

  try:
    with open(repo_layout.manifest, encoding="utf-8") as f:
      content = f.read()
  except OSError as exc:
    raise ConfigError(f"Failed to read manifest {repo_layout.manifest}: {exc}") from exc

  updated = content
  if freeze_path is not None:
    rel_freeze = _validate_repo_path(freeze_path, allowed_roots)
    if rel_freeze not in current.freeze:
      updated = _insert_into_freeze(updated, rel_freeze)

  if mode_entry is not None:
    raw_path, raw_mode = mode_entry
    rel_mode_path = _validate_repo_path(raw_path, allowed_roots)
    updated = _insert_into_modes(updated, rel_mode_path, _validate_mode(raw_path, raw_mode))

  if updated != content:
    try:
      with open(repo_layout.manifest, "w", encoding="utf-8") as f:
        f.write(updated)
    except OSError as exc:
      raise ConfigError(f"Failed to write manifest {repo_layout.manifest}: {exc}") from exc


def parse_manifest(content: str, allowed_roots: tuple[str, ...]) -> Manifest:
  """Parse and validate raw TOML manifest content."""
  try:
    data = tomllib.loads(content)
  except tomllib.TOMLDecodeError as exc:
    raise ConfigError(f"Failed to parse manifest TOML: {exc}") from exc

  return Manifest(
    config=_require_table(data, "config"),
    freeze=_extract_list(data, "freeze", lambda p: _validate_repo_path(p, allowed_roots)),
    ignore=_extract_list(data, "ignore", _validate_ignore_glob),
    modes=_extract_modes(data, allowed_roots),
  )


def load_manifest(repo_layout: RepoLayout) -> Manifest:
  """Read and parse the manifest file for a repository layout."""
  try:
    with open(repo_layout.manifest, encoding="utf-8") as f:
      content = f.read()
  except FileNotFoundError:
    return Manifest()
  except OSError as exc:
    raise ConfigError(f"Failed to read manifest {repo_layout.manifest}: {exc}") from exc

  return parse_manifest(content, tuple(os.path.basename(d) for d in repo_layout.managed))
