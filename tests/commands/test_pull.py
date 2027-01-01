"""Adversarial tests for trued.commands.pull."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

from trued.commands import pull as pull_module
from trued.commands.pull import pull_cmd
from trued.lib import manifest, state
from trued.lib.errors import ConfigError, PathError
from trued.lib.layout import RepoLayout


class TestPullCmd:
  def test_rejects_missing_path_and_broken_symlink(self, tmp_path: Path, fake_repo: RepoLayout) -> None:
    runner = CliRunner()
    ctx_obj = {"layout": fake_repo, "manifest": manifest.Manifest()}

    res_missing = runner.invoke(pull_cmd, [str(tmp_path / "missing.txt")], obj=ctx_obj, catch_exceptions=True)
    assert isinstance(res_missing.exception, PathError)
    assert "does not exist" in str(res_missing.exception)

    broken = tmp_path / "broken_link"
    broken.symlink_to(tmp_path / "nonexistent")
    res_broken = runner.invoke(pull_cmd, [str(broken)], obj=ctx_obj, catch_exceptions=True)
    assert isinstance(res_broken.exception, PathError)
    assert "broken symlink" in str(res_broken.exception)

  def test_dry_run_does_not_copy_or_modify_manifest_or_state(self, tmp_path: Path, fake_repo: RepoLayout) -> None:
    src = Path(fake_repo.user_home) / ".bashrc"
    src.write_text("export X=1\n", encoding="utf-8")
    src.chmod(0o600)

    runner = CliRunner()
    res = runner.invoke(
      pull_cmd,
      ["--dry-run", "--freeze", "--mode", str(src)],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert not (Path(fake_repo.home_dir) / ".bashrc").exists()
    assert not Path(fake_repo.manifest).exists()
    assert not Path(state.STATE_FILE).exists()

  def test_pulls_home_symlink_with_freeze_and_mode_updates_manifest_and_state(
    self, tmp_path: Path, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    state.save_state(fake_repo)
    target = tmp_path / "real_secret"
    target.write_text("secret\n", encoding="utf-8")
    target.chmod(0o600)
    link = Path(fake_repo.user_home) / ".secret"
    link.symlink_to(target)

    runner = CliRunner()
    res = runner.invoke(
      pull_cmd,
      ["--freeze", "--mode", str(link)],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res.exit_code == 0

    copied = Path(fake_repo.home_dir) / ".secret"
    assert copied.is_file() and not copied.is_symlink()
    assert copied.read_text(encoding="utf-8") == "secret\n"
    assert stat.S_IMODE(copied.stat().st_mode) == 0o600

    loaded = manifest.load_manifest(fake_repo)
    assert "home/.secret" in loaded.freeze
    assert loaded.modes["home/.secret"] == "0600"
    assert str(link) in state.load_state().home

  def test_warns_on_non_default_mode_without_mode_flag(
    self, tmp_path: Path, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    src = tmp_path / "private.key"
    src.write_text("key", encoding="utf-8")
    src.chmod(0o600)

    runner = CliRunner()
    res = runner.invoke(
      pull_cmd,
      [str(src)],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "Non-default mode 0600" in res.output

  def test_pulls_nested_dir_recursively_sets_owner_on_tree_and_parents(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    calls: list[tuple[str, bool]] = []

    def spy(path: str, *, owner=None, group=None, mode=None, recursive: bool = False) -> None:
      calls.append((path, recursive))
      assert owner == fake_repo.user and group == fake_repo.user

    monkeypatch.setattr(pull_module.fs, "set_metadata", spy)

    src_dir = tmp_path / "etc" / "foo" / "bar"
    src_dir.mkdir(parents=True)
    (src_dir / "nested.conf").write_text("ok\n", encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(
      pull_cmd,
      [str(src_dir)],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res.exit_code == 0

    dst = fake_repo.to_repo_path(str(src_dir))
    assert (dst, True) in calls
    parent = str(Path(dst).parent)
    assert (parent, False) in calls

  def test_disallowed_mode_with_mode_flag_raises_config_error(
    self, tmp_path: Path, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    src = tmp_path / "weird.bin"
    src.write_text("x", encoding="utf-8")
    src.chmod(0o601)

    runner = CliRunner()
    res = runner.invoke(
      pull_cmd,
      ["--mode", str(src)],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=True,
    )
    assert isinstance(res.exception, ConfigError)
    assert "disallowed mode" in str(res.exception)
