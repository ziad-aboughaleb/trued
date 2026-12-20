"""Repository state persistence in /var/lib/<app>/state.json."""

from __future__ import annotations

import json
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
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
  except OSError as exc:
    raise StateError(f"Failed to write state file {STATE_FILE}: {exc}") from exc


def _read_str_set(data: dict[str, object], key: str) -> set[str]:
  raw = data.get(key, [])
  if not isinstance(raw, list):
    return set()
  return {item for item in raw if isinstance(item, str)}


def save_repo_path(root: Path) -> Path:
  """Persist resolved repo root path in STATE_FILE."""
  resolved = root.expanduser().resolve()
  data = _read_state()
  data["repo_path"] = str(resolved)
  data.setdefault("files", [])
  data.setdefault("home", [])
  _write_state(data)
  return resolved


def load_repo_path() -> Path:
  """Read saved repo root path from STATE_FILE."""
  data = _read_state()
  saved = data.get("repo_path")
  if not isinstance(saved, str):
    raise RepoError("Repository not initialized")
  saved = saved.strip()
  if not saved:
    raise RepoError("Repository pointer is empty")
  return Path(saved)


def load_managed_files() -> dict[str, set[str]]:
  """Return persisted managed paths grouped by source ('files' and 'home')."""
  data = _read_state()
  return {
    "files": _read_str_set(data, "files"),
    "home": _read_str_set(data, "home"),
  }


def sync_managed_files(layout: paths.RepoLayout) -> dict[str, set[str]]:
  """Add newly declared repo/home files and drop entries missing from both repo and disk."""
  if not layout.files_dir.is_dir():
    raise RepoError(f"Missing files directory: {layout.files_dir}")

  declared_files: set[str] = set()
  for entry in layout.files_dir.rglob("*"):
    if entry.is_file() or entry.is_symlink():
      sys_path, _ = layout.repo_to_system(entry)
      declared_files.add(sys_path.as_posix())

  declared_home: set[str] = set()
  home_dir = getattr(layout, "home_dir", None)
  if isinstance(home_dir, Path) and home_dir.is_dir():
    for entry in home_dir.rglob("*"):
      if entry.is_file() or entry.is_symlink():
        rel = entry.relative_to(home_dir)
        declared_home.add((layout.home_path / rel).as_posix())

  data = _read_state()
  current_files = _read_str_set(data, "files")
  current_home = _read_str_set(data, "home")

  updated_files = declared_files | {p for p in current_files if Path(p).exists() or Path(p).is_symlink()}
  updated_home = declared_home | {p for p in current_home if Path(p).exists() or Path(p).is_symlink()}

  if updated_files != current_files or updated_home != current_home:
    data["files"] = sorted(updated_files)
    data["home"] = sorted(updated_home)
    _write_state(data)

  _prune_state_dir()
  return {"files": updated_files, "home": updated_home}
