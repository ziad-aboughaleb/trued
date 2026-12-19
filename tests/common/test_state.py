"""Tests for trued.common.state."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from trued.common import state
from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.common.state import find_repo, save_repo_path


@pytest.fixture(autouse=True)
def reset_layout() -> Iterator[None]:
  RepoLayout.reset()
  yield
  RepoLayout.reset()


def _make_repo(root: Path) -> Path:
  (root / "files").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  return root


def test_save_and_find_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  state_dir = tmp_path / "state"
  pointer = state_dir / "repo_path"
  monkeypatch.setattr(state, "STATE_DIR", state_dir)
  monkeypatch.setattr(state, "REPO_POINTER", pointer)

  repo_root = _make_repo(tmp_path / "repo")
  save_repo_path(repo_root)
  assert pointer.read_text(encoding="utf-8").strip() == str(repo_root.resolve())

  RepoLayout.reset()
  found = find_repo()
  assert found.root == repo_root.resolve()


def test_find_repo_raises_when_uninitialized(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing_pointer")
  with pytest.raises(RepoError, match="not initialized"):
    find_repo()
