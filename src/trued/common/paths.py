"""Repository and system path definitions."""

from __future__ import annotations

import os
import pwd
from pathlib import Path
from typing import Self

from trued import __app_name__
from trued.common.context import ctx
from trued.common.errors import RepoError, StateError
from trued.common.runner import run
from trued.common.ui import verify_sudo

STATE_DIR = Path("/var/lib") / __app_name__
REPO_POINTER = STATE_DIR / "repo_path"


def _target_home() -> Path:
  """Return the target user's home directory (ctx.user > SUDO_USER > current)."""
  if ctx.user:
    try:
      return Path(pwd.getpwnam(ctx.user).pw_dir)
    except KeyError as exc:
      raise RepoError(f"Unknown user: {ctx.user}") from exc
  if (sudo_user := os.environ.get("SUDO_USER")) and sudo_user != "root":
    try:
      return Path(pwd.getpwnam(sudo_user).pw_dir)
    except KeyError:
      pass
  return Path.home()


class RepoLayout:
  """Singleton representing the resolved trued repository layout."""

  _instance: Self | None = None
  root: Path

  def __new__(cls, root: Path | None = None) -> Self:
    if cls._instance is None:
      if root is None:
        raise RepoError("RepoLayout has not been initialized with a root path.")
      instance = super().__new__(cls)
      instance.root = root.resolve()
      cls._instance = instance
    elif root is not None and root.resolve() != cls._instance.root:
      cls._instance.root = root.resolve()
    return cls._instance

  @classmethod
  def reset(cls) -> None:
    """Clear the singleton instance (useful for tests)."""
    cls._instance = None

  @property
  def manifest(self) -> Path:
    return self.root / f"{__app_name__}.toml"  # optional user configs

  @property
  def files_dir(self) -> Path:
    return self.root / "files"  # required system files

  @property
  def home_dir(self) -> Path:
    return self.root / "home"  # required home dir for dotfiles syncing

  @property
  def modules_dir(self) -> Path:
    return self.root / "modules"  # required modules dir

  @property
  def required_paths(self) -> tuple[Path, ...]:
    return (self.files_dir, self.home_dir, self.modules_dir)

  def missing(self) -> list[Path]:
    """Return any required repo entries that do not exist."""
    return [p for p in self.required_paths if not p.is_dir()]

  def is_valid(self) -> bool:
    return not self.missing()

  def repo_to_system(self, repo_path: Path) -> Path:
    """Map a path under repo/files/ or repo/home/ to its system/home path."""
    abs_path = Path(os.path.abspath(repo_path))
    home_dir = Path(os.path.abspath(self.home_dir))
    files_dir = Path(os.path.abspath(self.files_dir))

    if abs_path.is_relative_to(home_dir):
      return _target_home() / abs_path.relative_to(home_dir)
    if abs_path.is_relative_to(files_dir):
      return Path("/") / abs_path.relative_to(files_dir)
    raise RepoError(f"path is not inside {self.files_dir} or {self.home_dir}: {repo_path}")

  def system_to_repo(self, system_path: Path) -> Path:
    """Map a home or system path to its mirror inside repo/home/ or repo/files/."""
    abs_path = Path(os.path.abspath(system_path))
    home = Path(os.path.abspath(_target_home()))

    if abs_path.is_relative_to(home):
      return self.home_dir / abs_path.relative_to(home)
    return self.files_dir / abs_path.relative_to("/")


def _validate_repo(repo: RepoLayout) -> RepoLayout:
  """Raise RepoError if the repo is missing required entries."""
  if not repo.is_valid():
    missing = ", ".join(str(p) for p in repo.missing())
    raise RepoError(f"invalid {__app_name__} repository at {repo.root} (missing: {missing})")
  return repo


def save_repo_path(root: Path) -> RepoLayout:
  """Validate and persist the repository path in STATE_DIR (world-readable)."""
  repo = _validate_repo(RepoLayout(root=root.expanduser().resolve()))
  try:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.chmod(0o755)
    REPO_POINTER.write_text(f"{repo.root}\n", encoding="utf-8")
    REPO_POINTER.chmod(0o644)
  except PermissionError:
    verify_sudo()
    run(["mkdir", "-p", "-m", "755", str(STATE_DIR)], sudo=True)
    run(
      [
        "sh",
        "-c",
        'printf "%s\\n" "$1" > "$2" && chmod 644 "$2"',
        "_",
        str(repo.root),
        str(REPO_POINTER),
      ],
      sudo=True,
    )
  except OSError as e:
    raise StateError(f"failed to save repo path to {REPO_POINTER}: {e}") from e
  return repo


def find_repo(root: Path | None = None) -> RepoLayout:
  """Load and validate the repo from an explicit path or the saved pointer."""
  if root is not None:
    repo = RepoLayout(root=root.expanduser().resolve())
  elif REPO_POINTER.is_file() and (saved := REPO_POINTER.read_text(encoding="utf-8").strip()):
    repo = RepoLayout(root=Path(saved))
  else:
    raise RepoError(f"{__app_name__} is not initialized. Run '{__app_name__} init <path>' first.")
  return _validate_repo(repo)
