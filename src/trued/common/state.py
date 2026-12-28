"""Repository state persistence in /var/lib/<app>/state.json."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass

from trued import __app_name__
from trued.common import fs
from trued.common.errors import ConfigError, SystemIOError
from trued.common.fs import get_system_tree
from trued.common.layout import RepoLayout

STATE_DIR = os.path.join("/var/lib", __app_name__)
STATE_FILE = os.path.join(STATE_DIR, "state.json")


@dataclass(frozen=True)
class RepoState:
  repo_path: str
  files: set[str]
  home: set[str]
  drift: set[str]


def _read_state() -> dict[str, object]:
  if not os.path.lexists(STATE_FILE):
    return {}
  try:
    data = json.loads(fs.read_text(STATE_FILE))
  except (SystemIOError, json.JSONDecodeError) as exc:
    raise ConfigError(f"Failed to read state file {STATE_FILE}: {exc}") from exc
  if not isinstance(data, dict):
    raise ConfigError(f"Invalid state file format in {STATE_FILE}")
  return data


def _write_state(data: dict[str, object]) -> None:
  try:
    fs.write_text(STATE_FILE, json.dumps(data, indent=2) + "\n")
  except SystemIOError as exc:
    raise ConfigError(f"Failed to write state file {STATE_FILE}: {exc}") from exc


def _read_path_set(data: dict[str, object], key: str) -> set[str]:
  raw = data.get(key, [])
  if not isinstance(raw, list):
    return set()
  return {item for item in raw if isinstance(item, str)}


def _scan_declared(
  repo_layout: RepoLayout,
  source_dir: str,
  *,
  exclude: Sequence[str] = (),
) -> set[str]:
  if not os.path.isdir(source_dir):
    return set()
  return {
    repo_layout.to_system_path(entry)
    for entry in get_system_tree(source_dir, exclude=exclude)
    if not os.path.isdir(entry) or os.path.islink(entry)
  }


def save_state(repo_layout: RepoLayout) -> str:
  """Persist repo root path and initialize default tracking keys in STATE_FILE."""
  data = _read_state()
  data["repo_path"] = repo_layout.root
  data.setdefault("files", [])
  data.setdefault("home", [])
  data.setdefault("drift", [])
  _write_state(data)
  sync_state(repo_layout)
  return repo_layout.root


def load_state() -> RepoState:
  """Read and validate persisted repository state from STATE_FILE."""
  data = _read_state()
  saved = data.get("repo_path")
  if not isinstance(saved, str) or not saved.strip():
    raise ConfigError("Repository not initialized")
  return RepoState(
    repo_path=saved.strip(),
    files=_read_path_set(data, "files"),
    home=_read_path_set(data, "home"),
    drift=_read_path_set(data, "drift"),
  )


def sync_state(
  repo_layout: RepoLayout,
  *,
  exclude: Sequence[str] = (),
) -> dict[str, set[str]]:
  """Update managed files and move entries removed from repo (but still on disk) to drift."""
  if not os.path.isdir(repo_layout.files_dir):
    raise ConfigError(f"Missing files directory: {repo_layout.files_dir}")

  declared_files = _scan_declared(repo_layout, repo_layout.files_dir, exclude=exclude)
  declared_home = _scan_declared(repo_layout, repo_layout.home_dir, exclude=exclude)
  all_declared = declared_files | declared_home

  data = _read_state()
  current_files = _read_path_set(data, "files")
  current_home = _read_path_set(data, "home")
  current_drift = _read_path_set(data, "drift")

  removed_from_repo = (current_files | current_home | current_drift) - all_declared
  updated_drift = {p for p in removed_from_repo if os.path.lexists(p)}

  if declared_files != current_files or declared_home != current_home or updated_drift != current_drift:
    data["files"] = sorted(declared_files)
    data["home"] = sorted(declared_home)
    data["drift"] = sorted(updated_drift)
    _write_state(data)

  return {"files": declared_files, "home": declared_home, "drift": updated_drift}
