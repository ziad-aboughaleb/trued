"""Adversarial tests for trued.lib.state."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trued.lib import state
from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout


class TestStateLoadAndSave:
  def test_load_state_errors_on_missing_malformed_and_non_dict(self, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not initialized"):
      state.load_state()

    sf = Path(state.STATE_FILE)
    sf.parent.mkdir(parents=True, exist_ok=True)

    for bad_content, match in [
      ("{not json", "Failed to read state file"),
      ("[]", "expected JSON object"),
      ('"string"', "expected JSON object"),
      ('{"repo_path": ""}', "no state found"),
      ('{"repo_path": "   "}', "no state found"),
      ('{"repo_path": 123}', "no state found"),
    ]:
      sf.write_text(bad_content, encoding="utf-8")
      with pytest.raises(ConfigError, match=match):
        state.load_state()

  def test_load_state_ignores_corrupt_collection_types_and_strips_repo_path(self) -> None:
    sf = Path(state.STATE_FILE)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(
      json.dumps(
        {
          "repo_path": "  /srv/repo  ",
          "files": ["/etc/a", 42, None],
          "home": "not-a-list",
          "drift": ["/etc/old"],
        }
      ),
      encoding="utf-8",
    )
    loaded = state.load_state()
    assert loaded == state.RepoState(
      repo_path="/srv/repo",
      files={"/etc/a"},
      home=set(),
      drift={"/etc/old"},
    )

  def test_load_state_rejects_symlink_state_file(self, tmp_path: Path) -> None:
    real = tmp_path / "real.json"
    real.write_text('{"repo_path": "/srv/repo"}', encoding="utf-8")
    sf = Path(state.STATE_FILE)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.symlink_to(real)

    with pytest.raises(ConfigError, match="Failed to read state file"):
      state.load_state()

  def test_save_and_sync_state_lifecycle(self, fake_repo: RepoLayout, tmp_path: Path) -> None:
    # Create declared file and symlink in repo
    sys_etc = tmp_path / "sys_etc_target"
    sys_etc.write_text("target", encoding="utf-8")
    repo_file = Path(fake_repo.files_dir) / "etc" / "app.conf"
    repo_file.parent.mkdir(parents=True)
    repo_file.write_text("k=v", encoding="utf-8")

    repo_link = Path(fake_repo.home_dir) / ".broken_link"
    repo_link.symlink_to("/nonexistent/target")

    saved_root = state.save_state(fake_repo)
    assert saved_root == fake_repo.root

    loaded = state.load_state()
    assert loaded.repo_path == fake_repo.root
    assert loaded.files == {"/etc/app.conf"}
    assert loaded.home == {f"{fake_repo.user_home}/.broken_link"}
    assert loaded.drift == set()

    # Now simulate removing the home link from repo while it still exists on system
    sys_link = Path(fake_repo.user_home) / ".broken_link"
    sys_link.symlink_to("/still/broken")
    repo_link.unlink()

    synced = state.sync_state(fake_repo)
    assert synced.home == set()
    # Even a broken symlink on system is lexists() == True so it stays in drift
    assert synced.drift == {str(sys_link)}

    # Once deleted from system, sync removes it from drift
    sys_link.unlink()
    synced2 = state.sync_state(fake_repo)
    assert synced2.drift == set()

  def test_sync_state_requires_files_dir(self, tmp_path: Path) -> None:
    broken_layout = RepoLayout(root=str(tmp_path / "empty_repo"), user="alice", user_home="/home/alice")
    with pytest.raises(ConfigError, match="missing"):
      state.sync_state(broken_layout)
