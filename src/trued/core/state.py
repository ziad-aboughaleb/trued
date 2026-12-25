"""Repository state persistence in /var/lib/<app>/state.json."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from trued import __app_name__
from trued.common import fs
from trued.common.errors import RepoError, StateError
from trued.common.layout import RepoLayout

STATE_DIR = Path("/var/lib") / __app_name__
STATE_FILE = STATE_DIR / "state.json"


@dataclass(frozen=True)
class RepoState:
  repo_path: Path
  files: set[Path]
  home: set[Path]
  drift: set[Path]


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
  tmp_path: Path | None = None
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
      mode="w",
      encoding="utf-8",
      dir=STATE_DIR,
      prefix=f".{STATE_FILE.stem}.",
      suffix=".tmp",
      delete=False,
    ) as tmp:
      tmp_path = Path(tmp.name)
      tmp.write(json.dumps(data, indent=2) + "\n")
    os.replace(tmp_path, STATE_FILE)
  except OSError as exc:
    if tmp_path is not None:
      tmp_path.unlink(missing_ok=True)
    raise StateError(f"Failed to write state file {STATE_FILE}: {exc}") from exc


def _read_path_set(data: dict[str, object], key: str) -> set[Path]:
  raw = data.get(key, [])
  if not isinstance(raw, list):
    return set()
  return {Path(item) for item in raw if isinstance(item, str)}


def _scan_declared(
  repo_layout: RepoLayout,
  source_dir: Path,
  *,
  globs: Sequence[str] | None = None,
) -> set[Path]:
  if not source_dir.is_dir():
    return set()
  return {
    repo_layout.to_system_path(entry)
    for entry in fs.scan(source_dir, globs=globs, apply_ignores=False, include_dirs=False)
  }


def _exists(path: Path) -> bool:
  return path.exists() or path.is_symlink()


def save_state(repo_layout: RepoLayout) -> Path:
  """Persist repo root path and initialize default tracking keys in STATE_FILE."""
  data = _read_state()
  data["repo_path"] = repo_layout.root.as_posix()
  data.setdefault("files", [])
  data.setdefault("home", [])
  data.setdefault("drift", [])
  _write_state(data)
  return repo_layout.root


def load_state() -> RepoState:
  """Read and validate persisted repository state from STATE_FILE."""
  data = _read_state()
  saved = data.get("repo_path")
  if not isinstance(saved, str) or not saved.strip():
    raise StateError("Repository not initialized")
  return RepoState(
    repo_path=Path(saved.strip()),
    files=_read_path_set(data, "files"),
    home=_read_path_set(data, "home"),
    drift=_read_path_set(data, "drift"),
  )


def sync_state(
  repo_layout: RepoLayout,
  *,
  globs: Sequence[str] | None = None,
) -> dict[str, set[Path]]:
  """Update managed files and move entries removed from repo (but still on disk) to drift."""
  if not repo_layout.files_dir.is_dir():
    raise RepoError(f"Missing files directory: {repo_layout.files_dir}")

  declared_files = _scan_declared(repo_layout, repo_layout.files_dir, globs=globs)
  declared_home = _scan_declared(repo_layout, repo_layout.home_dir, globs=globs)
  all_declared = declared_files | declared_home

  data = _read_state()
  current_files = _read_path_set(data, "files")
  current_home = _read_path_set(data, "home")
  current_drift = _read_path_set(data, "drift")

  removed_from_repo = (current_files | current_home | current_drift) - all_declared
  updated_drift = {p for p in removed_from_repo if _exists(p)}

  if declared_files != current_files or declared_home != current_home or updated_drift != current_drift:
    data["files"] = sorted(p.as_posix() for p in declared_files)
    data["home"] = sorted(p.as_posix() for p in declared_home)
    data["drift"] = sorted(p.as_posix() for p in updated_drift)
    _write_state(data)

  return {"files": declared_files, "home": declared_home, "drift": updated_drift}
