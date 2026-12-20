"""Adversarial pytest suite for trued.commands.cleanup."""

from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.commands import cleanup as cleanup_module
from trued.common import ui
from trued.common.errors import CleanupError
from trued.core import ignores

# Single binding points for the cleanup contract under test.
CLEANUP_CMD = cleanup_module.cleanup_cmd
CLEANUP_FN = cleanup_module.cleanup_filesystem
REPORT_TYPE = cleanup_module.CleanupReport
IGNORE_RULES_CLS = ignores.IgnoreRules


def _rules(
  *raw_regexes: str,
  exact: frozenset[str] | set[str] = frozenset(),
) -> ignores.IgnoreRules:
  return IGNORE_RULES_CLS(
    patterns=tuple(re.compile(pat) for pat in raw_regexes),
    exact=frozenset(exact),
  )


def _fake_layout(home_path: Path) -> SimpleNamespace:
  return SimpleNamespace(home_path=home_path)


def test_empty_ignore_rules_rejected_before_walk(tmp_path: Path) -> None:
  stray = tmp_path / "stray.txt"
  stray.write_text("x", encoding="utf-8")

  with pytest.raises(CleanupError):
    CLEANUP_FN(_rules(), root=tmp_path, home_root=tmp_path / "home")

  assert stray.exists()


def test_cmd_removes_undeclared_and_reports_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home"
  home.mkdir()
  layout = _fake_layout(home)

  f1 = tmp_path / "rogue.conf"
  s1 = tmp_path / "dead_link"
  report = REPORT_TYPE(removed_files=(f1,), removed_symlinks=(s1,), errors=())

  info_mock = MagicMock()
  warn_mock = MagicMock()
  monkeypatch.setattr(ignores, "build_ignore_patterns", lambda _layout: _rules(r"^$"))
  monkeypatch.setattr(cleanup_module, "cleanup_filesystem", lambda *a, **kw: report)
  monkeypatch.setattr(ui, "info", info_mock)
  monkeypatch.setattr(ui, "warn", warn_mock)

  result = CliRunner().invoke(CLEANUP_CMD, [], obj={"layout": layout})

  assert result.exit_code == 0
  info_mock.assert_called_once_with("Removed: 1 file(s), 1 broken symlink(s).")
  warn_mock.assert_not_called()


def test_cmd_dry_run_via_flag_and_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home"
  home.mkdir()
  layout = _fake_layout(home)

  seen_calls: list[tuple[Path, bool]] = []

  def _fake_cleanup(_rules_arg: object, *, home_root: Path, dry_run: bool) -> cleanup_module.CleanupReport:
    seen_calls.append((home_root, dry_run))
    return REPORT_TYPE(removed_files=(), removed_symlinks=(), errors=())

  info_mock = MagicMock()
  monkeypatch.setattr(ignores, "build_ignore_patterns", lambda _layout: _rules(r"^$"))
  monkeypatch.setattr(cleanup_module, "cleanup_filesystem", _fake_cleanup)
  monkeypatch.setattr(ui, "info", info_mock)

  runner = CliRunner()
  r_flag = runner.invoke(CLEANUP_CMD, ["--dry-run"], obj={"layout": layout})
  r_ctx = runner.invoke(CLEANUP_CMD, [], obj={"layout": layout, "dry_run": True})

  assert r_flag.exit_code == 0
  assert r_ctx.exit_code == 0
  assert seen_calls == [(home, True), (home, True)]
  assert info_mock.call_count == 2
  assert all(call.args[0] == "Would remove: 0 file(s), 0 broken symlink(s)." for call in info_mock.call_args_list)


def test_cmd_warns_on_cleanup_errors_without_crashing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  home = tmp_path / "home"
  home.mkdir()
  layout = _fake_layout(home)

  bad = tmp_path / "locked.txt"
  report = REPORT_TYPE(
    removed_files=(),
    removed_symlinks=(),
    errors=((bad, "Permission denied"),),
  )

  warn_mock = MagicMock()
  monkeypatch.setattr(ignores, "build_ignore_patterns", lambda _layout: _rules(r"^$"))
  monkeypatch.setattr(cleanup_module, "cleanup_filesystem", lambda *a, **kw: report)
  monkeypatch.setattr(ui, "warn", warn_mock)

  result = CliRunner().invoke(CLEANUP_CMD, [], obj={"layout": layout})

  assert result.exit_code == 0
  warn_mock.assert_called_once_with(f"Failed to remove {bad}: Permission denied")


def test_home_keeps_regular_files_and_removes_broken_symlinks_only(tmp_path: Path) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  user_dir = home / "alice"
  user_dir.mkdir(parents=True)

  dotfile = user_dir / ".bashrc"
  dotfile.write_text("export PS1=$", encoding="utf-8")

  broken = user_dir / "dangling"
  broken.symlink_to(root / "missing")

  ignored_broken = user_dir / "ignored_dangling"
  ignored_broken.symlink_to(root / "missing")

  valid_target = user_dir / "real.txt"
  valid_target.write_text("ok", encoding="utf-8")
  valid_link = user_dir / "valid_link"
  valid_link.symlink_to(valid_target)

  rules = _rules(exact={str(ignored_broken)})
  report = CLEANUP_FN(rules, root=root, home_root=home)

  assert dotfile.exists()
  assert valid_link.is_symlink()
  assert ignored_broken.is_symlink()
  assert not broken.is_symlink()
  assert set(report.removed_symlinks) == {broken}
  assert report.removed_files == ()


def test_dry_run_is_idempotent_and_leaves_disk_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  home.mkdir(parents=True)

  rogue = root / "extra.txt"
  rogue.write_text("data", encoding="utf-8")
  broken = root / "dead_link"
  broken.symlink_to(root / "gone")

  step_mock = MagicMock()
  monkeypatch.setattr(ui, "step", step_mock)
  rules = _rules(r"^$")

  first = CLEANUP_FN(rules, root=root, home_root=home, dry_run=True)
  second = CLEANUP_FN(rules, root=root, home_root=home, dry_run=True)

  assert first == second
  assert set(first.removed_files) == {rogue}
  assert set(first.removed_symlinks) == {broken}
  assert rogue.exists()
  assert broken.is_symlink()
  assert step_mock.call_count == 4


def test_unreadable_or_looped_symlink_not_treated_as_broken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  home.mkdir(parents=True)

  cycle_a = root / "cycle_a"
  cycle_b = root / "cycle_b"
  cycle_a.symlink_to(cycle_b)
  cycle_b.symlink_to(cycle_a)

  perm_link = root / "restricted"
  perm_link.symlink_to(root / "missing")

  orig_stat = os.stat

  def _stat_eacces(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
    if Path(path) == perm_link:
      raise PermissionError(13, "Permission denied")
    return orig_stat(path, *args, **kwargs)

  monkeypatch.setattr(os, "stat", _stat_eacces)
  report = CLEANUP_FN(_rules(r"^$"), root=root, home_root=home)

  assert report.errors == ()
  assert report.removed_symlinks == ()
  assert report.removed_files == ()
  assert cycle_a.is_symlink()
  assert cycle_b.is_symlink()
  assert perm_link.is_symlink()
