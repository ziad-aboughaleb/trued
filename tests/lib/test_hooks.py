"""Adversarial tests for trued.lib.hooks."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from trued.lib import hooks
from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout


class TestCollectChangeHooks:
  def test_collects_and_deduplicates_on_diff_or_missing_and_does_not_mutate_input(
    self, fake_repo: RepoLayout, tmp_path: Path
  ) -> None:
    # 1. File in repo matches system -> should NOT trigger
    same_repo = Path(fake_repo.home_dir) / ".same"
    same_sys = Path(fake_repo.user_home) / ".same"
    same_repo.write_text("equal", encoding="utf-8")
    same_sys.write_text("equal", encoding="utf-8")

    # 2. File in repo differs from system -> triggers
    diff_repo = Path(fake_repo.home_dir) / ".diff"
    diff_sys = Path(fake_repo.user_home) / ".diff"
    diff_repo.write_text("new", encoding="utf-8")
    diff_sys.write_text("old", encoding="utf-8")

    # 3. Missing on system -> triggers
    miss_repo = Path(fake_repo.home_dir) / ".missing"
    miss_repo.write_text("hello", encoding="utf-8")

    # 4. Missing in repo -> should NOT trigger
    # 5. Directory in repo with modified child
    dir_repo = Path(fake_repo.home_dir) / ".config" / "app"
    dir_repo.mkdir(parents=True)
    (dir_repo / "cfg.toml").write_text("v=2", encoding="utf-8")
    dir_sys = Path(fake_repo.user_home) / ".config" / "app"
    dir_sys.mkdir(parents=True)
    (dir_sys / "cfg.toml").write_text("v=1", encoding="utf-8")

    change_map = {
      "home/.same": ["echo skip"],
      "home/.diff": [" echo one ", "", "   ", "echo two"],
      f"{fake_repo.home_dir}/.missing": ["echo two", "echo three"],
      "home/.not_in_repo": ["echo ghost"],
      str(dir_sys): ["echo dir_changed"],
    }
    snapshot = {k: list(v) for k, v in change_map.items()}

    collected = hooks.collect_change_hooks(change_map, fake_repo)
    assert collected == ["echo one", "echo two", "echo three", "echo dir_changed"]
    assert change_map == snapshot

  def test_symlinks_and_broken_symlinks_comparison(self, fake_repo: RepoLayout) -> None:
    repo_link = Path(fake_repo.home_dir) / ".sym"
    sys_link = Path(fake_repo.user_home) / ".sym"
    repo_link.symlink_to("/nonexistent/a")
    sys_link.symlink_to("/nonexistent/a")
    assert hooks.collect_change_hooks({"home/.sym": ["echo same_link"]}, fake_repo) == []

    sys_link.unlink()
    sys_link.symlink_to("/nonexistent/b")
    assert hooks.collect_change_hooks({"home/.sym": ["echo diff_link"]}, fake_repo) == ["echo diff_link"]

    sys_link.unlink()
    sys_link.write_text("regular file", encoding="utf-8")
    assert hooks.collect_change_hooks({"home/.sym": ["echo type_diff"]}, fake_repo) == ["echo type_diff"]

  @pytest.mark.parametrize("bad_target", ["", "   ", "modules/foo.py", "files/../home/a"])
  def test_invalid_target_key_raises_config_error(self, fake_repo: RepoLayout, bad_target: str) -> None:
    with pytest.raises(ConfigError):
      hooks.collect_change_hooks({bad_target: ["echo hi"]}, fake_repo)


class TestRunHooks:
  def test_runs_sequentially_and_collects_failures_without_aborting(self, tmp_path: Path) -> None:
    marker = tmp_path / "marker.txt"
    failures = hooks.run_hooks(
      [
        f"printf 'a' >> {marker}",
        "exit 2",
        f"printf 'b' >> {marker}",
        "false",
      ]
    )
    assert marker.read_text(encoding="utf-8") == "ab"
    assert len(failures) == 2
    assert failures[0][0] == "exit 2"
    assert "exit 2" in failures[0][1]
    assert failures[1][0] == "false"

  def test_dry_run_skips_execution(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
      subprocess,
      "run",
      lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must not execute in dry-run")),
    )
    assert hooks.run_hooks(["rm -rf /", "exit 1"], dry_run=True) == []
