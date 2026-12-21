"""Repository state persistence in /var/lib/<app>/state.json."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from trued import __app_name__
from trued.common import paths
from trued.common.errors import RepoError, StateError

STATE_DIR = Path("/var/lib") / __app_name__
STATE_FILE = STATE_DIR / "state.json"


def _prune_state_dir() -> None:
  """Remove any unexpected files or subdirectories from STATE_DIR."""
  if not STATE_DIR.is_dir():
    return
  for entry in STATE_DIR.iterdir():
    if entry == STATE_FILE:
      continue
    if entry.is_dir() and not entry.is_symlink():
      shutil.rmtree(entry)
    else:
      entry.unlink()


def _read_state() -> dict[str, object]:
  if not STATE_FILE.is_file():
    return {}
  try:
    data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
  except (OSError, json.JSONDecodeError) as exc:
    raise StateError(f"Failed to read state file {STATE_FILE}: {exc}") from exc
  if not isinstance(data, dict):
    raise StateError(f"Invalid state file format in {STATE_FILE}")
  return data


def _write_state(data: dict[str, object]) -> None:
  tmp = STATE_FILE.with_suffix(".tmp")
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)
  except OSError as exc:
    tmp.unlink(missing_ok=True)
    raise StateError(f"Failed to write state file {STATE_FILE}: {exc}") from exc


def _read_str_set(data: dict[str, object], key: str) -> set[str]:
  raw = data.get(key, [])
  if not isinstance(raw, list):
    return set()
  return {item for item in raw if isinstance(item, str)}


def _scan_declared(layout: paths.RepoLayout, source_dir: Path) -> set[str]:
  if not source_dir.is_dir():
    return set()
  return {layout.repo_to_system(entry)[0].as_posix() for entry in paths.fast_scan(source_dir)}


def _exists(path_str: str) -> bool:
  p = Path(path_str)
  return p.exists() or p.is_symlink()


def save_repo_path(root: Path) -> Path:
  """Persist resolved repo root path in STATE_FILE."""
  resolved = root.expanduser().resolve()
  data = _read_state()
  data["repo_path"] = str(resolved)
  data.setdefault("files", [])
  data.setdefault("home", [])
  data.setdefault("drift", [])
  _write_state(data)
  return resolved


def load_repo_path() -> Path:
  """Read saved repo root path from STATE_FILE."""
  saved = _read_state().get("repo_path")
  if not isinstance(saved, str) or not saved.strip():
    raise RepoError("Repository not initialized")
  return Path(saved.strip())


def load_managed_files() -> dict[str, set[str]]:
  """Return persisted managed paths grouped by source ('files', 'home', and 'drift')."""
  data = _read_state()
  return {
    "files": _read_str_set(data, "files"),
    "home": _read_str_set(data, "home"),
    "drift": _read_str_set(data, "drift"),
  }


def sync_managed_files(layout: paths.RepoLayout) -> dict[str, set[str]]:
  """Update managed files and move entries removed from repo (but still on disk) to drift."""
  if not layout.files_dir.is_dir():
    raise RepoError(f"Missing files directory: {layout.files_dir}")

  declared_files = _scan_declared(layout, layout.files_dir)
  declared_home = _scan_declared(layout, layout.home_dir)
  all_declared = declared_files | declared_home

  data = _read_state()
  current_files = _read_str_set(data, "files")
  current_home = _read_str_set(data, "home")
  current_drift = _read_str_set(data, "drift")

  # Previously tracked paths no longer in the repo, but still present on disk
  removed_from_repo = (current_files | current_home | current_drift) - all_declared
  updated_drift = {p for p in removed_from_repo if _exists(p)}

  if declared_files != current_files or declared_home != current_home or updated_drift != current_drift:
    data["files"] = sorted(declared_files)
    data["home"] = sorted(declared_home)
    data["drift"] = sorted(updated_drift)
    _write_state(data)

  _prune_state_dir()
  return {"files": declared_files, "home": declared_home, "drift": updated_drift}
