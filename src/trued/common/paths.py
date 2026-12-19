"""Repository and system path definitions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

STATE_DIR = Path("/var/lib/trued")
REPO_POINTER = STATE_DIR / "repo_path"


@dataclass(frozen=True)
class RepoLayout:
  """Directory and file layout for a trued repository."""

  root: Path

  @property
  def manifest(self) -> Path:
    return self.root / "trued.toml"  # optional user configs

  @property
  def files_dir(self) -> Path:
    return self.root / "files"  # required system files

  @property
  def home_dir(self) -> Path:
    return self.root / "home"  # optional home dir for dotfiles syncing

  @property
  def modules_dir(self) -> Path:
    return self.root / "modules"  # required modules dir

  @property
  def required_paths(self) -> tuple[Path, ...]:
    return (self.files_dir, self.modules_dir)

  def is_valid(self) -> bool:
    return self.files_dir.is_dir() and self.modules_dir.is_dir()

  def missing(self) -> list[Path]:
    """Return any required repo entries that do not exist."""
    return [p for p in self.required_paths if not p.exists()]

  def repo_to_system(self, repo_path: Path) -> Path:
    """Map a path under repo/files/ or repo/home/ to its system/home path."""
    resolved = repo_path.resolve()
    if resolved.is_relative_to(self.home_dir.resolve()):
      return Path.home() / resolved.relative_to(self.home_dir.resolve())
    if resolved.is_relative_to(self.files_dir.resolve()):
      return Path("/") / resolved.relative_to(self.files_dir.resolve())
    raise ValueError(f"path is not inside {self.files_dir} or {self.home_dir}: {repo_path}")

  def system_to_repo(self, system_path: Path) -> Path:
    """Map a home or system path to its mirror inside repo/home/ or repo/files/."""
    resolved = system_path.resolve()
    home = Path.home().resolve()
    if resolved.is_relative_to(home):
      return self.home_dir / resolved.relative_to(home)
    return self.files_dir / resolved.relative_to("/")


def _validate_repo(repo: RepoLayout) -> RepoLayout:
  """Raise FileNotFoundError if the repo is missing required entries."""
  if not repo.is_valid():
    missing = ", ".join(str(p) for p in repo.missing())
    raise FileNotFoundError(f"invalid trued repository at {repo.root} (missing: {missing})")
  return repo


def save_repo_path(root: Path) -> RepoLayout:
  """Validate and persist the repository path in /var/lib/trued (world-readable)."""
  repo = _validate_repo(RepoLayout(root=root.expanduser().resolve()))
  STATE_DIR.mkdir(parents=True, exist_ok=True)
  STATE_DIR.chmod(0o755)
  REPO_POINTER.write_text(str(repo.root) + "\n", encoding="utf-8")
  REPO_POINTER.chmod(0o644)
  return repo


def find_repo(root: Path | None = None) -> RepoLayout:
  """Load and validate the repo from an explicit path or the saved pointer."""
  if root is not None:
    repo = RepoLayout(root=root.expanduser().resolve())
  elif REPO_POINTER.is_file() and (saved := REPO_POINTER.read_text(encoding="utf-8").strip()):
    repo = RepoLayout(root=Path(saved))
  else:
    raise FileNotFoundError("trued is not initialized. Run 'trued init <path>' first.")
  return _validate_repo(repo)
