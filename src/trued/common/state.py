"""Repository pointer persistence in /var/lib/<app>."""

from __future__ import annotations

from pathlib import Path

from trued import __app_name__
from trued.common.errors import RepoError, StateError

STATE_DIR = Path("/var/lib") / __app_name__
REPO_POINTER = STATE_DIR / "repo_path"


def save_repo_path(root: Path) -> Path:
  """Persist resolved repo root path in STATE_DIR."""
  resolved = root.expanduser().resolve()
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    REPO_POINTER.write_text(str(resolved), encoding="utf-8")
  except OSError as exc:
    raise StateError(f"Failed to write repo pointer {REPO_POINTER}: {exc}") from exc
  return resolved


def load_repo_path() -> Path:
  """Read saved repo root path from STATE_DIR."""
  if not REPO_POINTER.is_file():
    raise RepoError("Repository not initialized")
  try:
    saved = REPO_POINTER.read_text(encoding="utf-8").strip()
  except OSError as exc:
    raise StateError(f"Failed to read repo pointer {REPO_POINTER}: {exc}") from exc
  if not saved:
    raise RepoError("Repository pointer is empty")
  return Path(saved)
