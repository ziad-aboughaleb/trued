"""Repository pointer persistence in /var/lib/<app>."""

from __future__ import annotations

from pathlib import Path

from trued import __app_name__
from trued.common.errors import RepoError, StateError
from trued.common.paths import RepoLayout, validate_repo

STATE_DIR = Path("/var/lib") / __app_name__
REPO_POINTER = STATE_DIR / "repo_path"


def save_repo_path(root: Path) -> RepoLayout:
  """Validate and persist repo path in STATE_DIR (world-readable)."""
  root = root.expanduser().resolve()
  layout = validate_repo(RepoLayout(root))
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    REPO_POINTER.write_text(str(root), encoding="utf-8")
  except OSError as exc:
    raise StateError(f"Failed to write repo pointer {REPO_POINTER}: {exc}") from exc
  return layout


def find_repo(root: Path | None = None) -> RepoLayout:
  """Load and validate repo from explicit path or saved pointer."""
  if root is not None:
    return validate_repo(RepoLayout(root))
  if not REPO_POINTER.is_file():
    raise RepoError("Repository not initialized")
  try:
    saved = REPO_POINTER.read_text(encoding="utf-8").strip()
  except OSError as exc:
    raise StateError(f"Failed to read repo pointer {REPO_POINTER}: {exc}") from exc
  if not saved:
    raise RepoError("Repository pointer is empty")
  return validate_repo(RepoLayout(Path(saved)))
