"""Adversarial tests for trued.commands.init."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from trued.commands.init import init_cmd
from trued.lib import state
from trued.lib.errors import ConfigError


class TestInitCmd:
  def test_fresh_init_dry_run_makes_no_changes(self, tmp_path: Path, mock_system_identity: None) -> None:
    target = tmp_path / "new_repo"
    runner = CliRunner()
    res = runner.invoke(init_cmd, ["--dry-run", str(target)], obj={"user": "alice"}, catch_exceptions=False)
    assert res.exit_code == 0
    assert not target.exists()
    assert not Path(state.STATE_FILE).exists()

  def test_fresh_init_creates_layout_manifest_and_state(self, tmp_path: Path, mock_system_identity: None) -> None:
    target = tmp_path / "new_repo"
    runner = CliRunner()
    res = runner.invoke(init_cmd, [str(target)], obj={"user": "alice"}, catch_exceptions=False)
    assert res.exit_code == 0
    assert (target / "files").is_dir()
    assert (target / "home").is_dir()
    assert (target / "modules").is_dir()
    assert (target / "trued.toml").is_file()
    assert state.load_state().repo_path == str(target)

  def test_adopts_existing_valid_repo_without_overwriting_manifest(
    self, tmp_path: Path, mock_system_identity: None
  ) -> None:
    target = tmp_path / "existing_repo"
    (target / "files").mkdir(parents=True)
    (target / "home").mkdir()
    (target / "modules").mkdir()
    custom_toml = '[config]\ndefault_user = "alice"\n'
    (target / "trued.toml").write_text(custom_toml, encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(init_cmd, [str(target)], obj={"user": "alice"}, catch_exceptions=False)
    assert res.exit_code == 0
    assert "Adopted repository" in res.output
    assert (target / "trued.toml").read_text(encoding="utf-8") == custom_toml
    assert state.load_state().repo_path == str(target)

    # Dry run adoption does not write state
    Path(state.STATE_FILE).unlink()
    res_dry = runner.invoke(init_cmd, ["--dry-run", str(target)], obj={"user": "alice"}, catch_exceptions=False)
    assert res_dry.exit_code == 0
    assert not Path(state.STATE_FILE).exists()

  def test_rejects_regular_file_and_non_empty_unrelated_dir(self, tmp_path: Path, mock_system_identity: None) -> None:
    file_target = tmp_path / "afile"
    file_target.write_text("x", encoding="utf-8")
    runner = CliRunner()

    # Click's Path(file_okay=False) catches regular files or init_cmd raises ConfigError
    res_file = runner.invoke(init_cmd, [str(file_target)], obj={"user": "alice"}, catch_exceptions=True)
    assert res_file.exit_code != 0

    non_empty = tmp_path / "unrelated"
    non_empty.mkdir()
    (non_empty / "something.txt").write_text("hi", encoding="utf-8")
    res_dir = runner.invoke(init_cmd, [str(non_empty)], obj={"user": "alice"}, catch_exceptions=True)
    assert isinstance(res_dir.exception, ConfigError)
    assert "not empty" in str(res_dir.exception)

  def test_partial_repo_with_two_required_dirs_is_completed(self, tmp_path: Path, mock_system_identity: None) -> None:
    partial = tmp_path / "partial"
    (partial / "files").mkdir(parents=True)
    (partial / "home").mkdir()
    (partial / "README.md").write_text("notes", encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(init_cmd, [str(partial)], obj={"user": "alice"}, catch_exceptions=False)
    assert res.exit_code == 0
    assert (partial / "modules").is_dir()
    assert (partial / "trued.toml").is_file()
