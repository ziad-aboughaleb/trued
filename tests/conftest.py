"""Shared safety fixtures for the trued adversarial test suite."""

from __future__ import annotations

import grp
import os
import pwd
import shutil
from pathlib import Path

import pytest

from trued.lib import state
from trued.lib.layout import RepoLayout


@pytest.fixture(autouse=True)
def _isolate_state_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  """Redirect state directory and file to tmp_path so tests never touch /var/lib."""
  state_dir = tmp_path / "state"
  monkeypatch.setattr(state, "STATE_DIR", str(state_dir))
  monkeypatch.setattr(state, "STATE_FILE", str(state_dir / "state.json"))


@pytest.fixture
def fake_repo(tmp_path: Path) -> RepoLayout:
  """Create a complete RepoLayout tree inside tmp_path."""
  root = tmp_path / "repo"
  home = tmp_path / "home" / "alice"
  (root / "files").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  home.mkdir(parents=True)
  return RepoLayout(root=str(root), user="alice", user_home=str(home))


@pytest.fixture
def mock_system_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  """Mock passwd, group, and chown system boundaries for alice and root."""
  alice_home = str(tmp_path / "home" / "alice")
  users = {
    "root": pwd.struct_passwd(("root", "x", 0, 0, "", "/root", "/bin/bash")),
    "alice": pwd.struct_passwd(("alice", "x", 1000, 1000, "", alice_home, "/bin/bash")),
  }
  groups = {
    "root": grp.struct_group(("root", "x", 0, [])),
    "alice": grp.struct_group(("alice", "x", 1000, [])),
  }

  def _getpwnam(name: str) -> pwd.struct_passwd:
    if name not in users:
      raise KeyError(name)
    return users[name]

  def _getgrnam(name: str) -> grp.struct_group:
    if name not in groups:
      raise KeyError(name)
    return groups[name]

  monkeypatch.setattr(pwd, "getpwnam", _getpwnam)
  monkeypatch.setattr(grp, "getgrnam", _getgrnam)
  monkeypatch.setattr(os, "chown", lambda *args, **kwargs: None)
  monkeypatch.setattr(shutil, "chown", lambda *args, **kwargs: None)
