"""Adversarial tests for trued.commands.pull."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from trued.commands import pull as _mod
from trued.common import layout as _paths_mod

CONTRACT = SimpleNamespace(
  pull_cmd=_mod.pull_cmd,
  RepoLayout=_paths_mod.RepoLayout,
)


def _setup_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[_paths_mod.RepoLayout, Path, Path]:
  repo = tmp_path / "repo"
  fake_home = tmp_path / "home"
  sys_dir = tmp_path / "sys"
  for d in (repo / "files", repo / "home", repo / "modules", fake_home, sys_dir):
    d.mkdir(parents=True)
  monkeypatch.setenv("HOME", str(fake_home))
  return CONTRACT.RepoLayout(root=repo, user=""), fake_home, sys_dir


def test_pull_copies_files_preserves_modes_and_symlinks(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, fake_home, sys_dir = _setup_layout(tmp_path, monkeypatch)

  sys_secret = sys_dir / "secret.key"
  sys_secret.write_text("SECRET")
  sys_secret.chmod(0o600)

  dotfile = fake_home / ".bashrc"
  dotfile.write_text("export PATH=...\n")
  dotfile.chmod(0o644)

  dangling = fake_home / "broken_link"
  dangling.symlink_to("/nonexistent/target/café")

  dir_target = fake_home / "dir_target"
  dir_target.mkdir()
  (dir_target / "a.txt").write_text("a")
  (dir_target / "sub_link").symlink_to(dotfile)

  res = CliRunner().invoke(
    CONTRACT.pull_cmd,
    [str(sys_secret), str(dotfile), str(dangling), str(dir_target)],
    obj={"layout": layout},
  )
  assert res.exit_code == 0

  expected_secret = layout.files_dir / sys_secret.relative_to("/").with_name("600.secret.key")
  assert expected_secret.read_text() == "SECRET"
  assert (layout.home_dir / ".bashrc").read_text() == "export PATH=...\n"
  assert (layout.home_dir / "broken_link").is_symlink()
  assert (layout.home_dir / "broken_link").readlink() == Path("/nonexistent/target/café")
  assert (layout.home_dir / "dir_target" / "a.txt").read_text() == "a"
  assert (layout.home_dir / "dir_target" / "sub_link").readlink() == dotfile


def test_pull_skips_existing_without_force_and_overwrites_with_force(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, fake_home, _ = _setup_layout(tmp_path, monkeypatch)

  dot = fake_home / ".vimrc"
  dot.write_text("new-content")
  dot.chmod(0o644)

  repo_dest = layout.home_dir / ".vimrc"
  repo_dest.write_text("old-content")

  res_skip = CliRunner().invoke(CONTRACT.pull_cmd, [str(dot)], obj={"layout": layout})
  assert res_skip.exit_code == 0
  assert repo_dest.read_text() == "old-content"
  assert "Pulled: 0 item(s)." in res_skip.output

  res_force = CliRunner().invoke(CONTRACT.pull_cmd, ["--force", str(dot)], obj={"layout": layout})
  assert res_force.exit_code == 0
  assert repo_dest.read_text() == "new-content"
  assert "Pulled: 1 item(s)." in res_force.output

  # Overwrite existing symlink in repo with regular file via --force
  repo_dest.unlink()
  repo_dest.symlink_to("/elsewhere")
  dot.write_text("after-symlink")
  res_force2 = CliRunner().invoke(CONTRACT.pull_cmd, ["-f", str(dot)], obj={"layout": layout})
  assert res_force2.exit_code == 0
  assert not repo_dest.is_symlink()
  assert repo_dest.read_text() == "after-symlink"


def test_pull_dry_run_and_partial_errors(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, fake_home, _ = _setup_layout(tmp_path, monkeypatch)
  good = fake_home / "good.txt"
  good.write_text("ok")
  good.chmod(0o644)
  missing = fake_home / "missing.txt"

  res_dry = CliRunner().invoke(CONTRACT.pull_cmd, ["--dry-run", str(good)], obj={"layout": layout})
  assert res_dry.exit_code == 0
  assert not (layout.home_dir / "good.txt").exists()
  assert "Would pull: 1 item(s)." in res_dry.output

  # Missing + bare home dir + valid file in same invocation
  res_mix = CliRunner().invoke(
    CONTRACT.pull_cmd,
    [str(missing), str(fake_home), str(good)],
    obj={"layout": layout},
  )
  assert res_mix.exit_code == 0
  assert (layout.home_dir / "good.txt").read_text() == "ok"
  assert "Pulled: 1 item(s)." in res_mix.output


def test_pull_special_file_fifo_records_error_gracefully(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """Pulling a FIFO special file should warn and report 0 pulled, not crash with SpecialFileError."""
  layout, fake_home, _ = _setup_layout(tmp_path, monkeypatch)
  fifo = fake_home / "my.pipe"
  os.mkfifo(fifo)

  res = CliRunner().invoke(CONTRACT.pull_cmd, [str(fifo)], obj={"layout": layout})
  assert res.exit_code == 0, f"Unexpected crash: {res.exception!r}"
