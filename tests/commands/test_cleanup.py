"""Adversarial behavioral tests for the cleanup command and filesystem pass."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from trued.commands import cleanup as cleanup_mod
from trued.common import paths, state
from trued.common.errors import CleanupError
from trued.core import ignores


def _make_layout(tmp_path: Path) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=tmp_path / "repo")
  layout.files_dir.mkdir(parents=True, exist_ok=True)
  layout.home_dir.mkdir(parents=True, exist_ok=True)
  layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def test_cleanup_filesystem_rejects_empty_rules(tmp_path: Path) -> None:
  empty = ignores.IgnoreRules(patterns=(), exact=frozenset())
  with pytest.raises(CleanupError):
    cleanup_mod.cleanup_filesystem(empty, root=tmp_path, home_root=tmp_path / "home")


def test_cleanup_filesystem_dry_run_makes_no_mutations(tmp_path: Path) -> None:
  root = tmp_path / "root"
  home_root = root / "home"
  (root / "usr" / "local" / "bin").mkdir(parents=True)
  (home_root / "ziad").mkdir(parents=True)

  rogue = root / "usr" / "local" / "bin" / "rogue"
  rogue.write_text("x", encoding="utf-8")

  broken = root / "usr" / "local" / "bin" / "broken"
  broken.symlink_to(tmp_path / "missing")

  rules = ignores.IgnoreRules(patterns=(), exact=frozenset({"/etc/keep"}))
  report = cleanup_mod.cleanup_filesystem(
    rules,
    root=root,
    home_root=home_root,
    state_managed=frozenset(),
    dry_run=True,
  )

  assert rogue in report.removed_files
  assert broken in report.removed_symlinks
  assert rogue.exists()
  assert broken.is_symlink()


def test_cleanup_filesystem_removes_undeclared_and_stale_home_broken_symlinks(tmp_path: Path) -> None:
  root = tmp_path / "root"
  home_root = root / "home"
  (root / "usr" / "local" / "bin").mkdir(parents=True)
  (home_root / "ziad" / ".config").mkdir(parents=True)

  undeclared = root / "usr" / "local" / "bin" / "undeclared"
  undeclared.write_text("remove me", encoding="utf-8")

  valid_target = root / "usr" / "local" / "bin" / "target"
  valid_target.write_text("ok", encoding="utf-8")
  valid_link = root / "usr" / "local" / "bin" / "valid_link"
  valid_link.symlink_to(valid_target)

  kept_home = home_root / "ziad" / ".config" / "keep"
  kept_home.write_text("keep", encoding="utf-8")

  stale_broken_home_link = home_root / "ziad" / ".config" / "old_link"
  stale_broken_home_link.symlink_to(tmp_path / "gone")

  undeclared_broken_home_link = home_root / "ziad" / ".config" / "untracked_broken"
  undeclared_broken_home_link.symlink_to(tmp_path / "gone2")

  rules = ignores.IgnoreRules(
    patterns=(),
    exact=frozenset({valid_target.as_posix(), kept_home.as_posix()}),
  )
  managed = frozenset({kept_home.as_posix(), stale_broken_home_link.as_posix()})

  report = cleanup_mod.cleanup_filesystem(
    rules,
    root=root,
    home_root=home_root,
    state_managed=managed,
    dry_run=False,
  )

  assert undeclared in report.removed_files
  assert stale_broken_home_link in report.removed_symlinks
  assert not undeclared.exists()
  assert not stale_broken_home_link.exists()
  assert valid_link.is_symlink()
  assert kept_home.exists()
  assert undeclared_broken_home_link.is_symlink()


def test_cleanup_cmd_merges_files_and_home_state_and_context_dry_run(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  layout = _make_layout(tmp_path)
  captured: dict[str, object] = {}

  monkeypatch.setattr(
    state,
    "load_managed_files",
    lambda: {"files": {"/etc/a"}, "home": {"/home/ziad/.config/b"}},
  )
  monkeypatch.setattr(
    ignores,
    "build_ignore_patterns",
    lambda _layout: ignores.IgnoreRules(patterns=(), exact=frozenset({"/etc/a", "/home/ziad/.config/b"})),
  )

  def _fake_cleanup(rules: ignores.IgnoreRules, **kwargs: object) -> cleanup_mod.CleanupReport:
    captured["rules"] = rules
    captured["kwargs"] = kwargs
    return cleanup_mod.CleanupReport(removed_files=(), removed_symlinks=(), errors=())

  monkeypatch.setattr(cleanup_mod, "cleanup_filesystem", _fake_cleanup)

  res = CliRunner().invoke(
    cleanup_mod.cleanup_cmd,
    [],
    obj={"layout": layout, "dry_run": True},
  )
  assert res.exit_code == 0
  assert captured["kwargs"]["state_managed"] == {"/etc/a", "/home/ziad/.config/b"}  # type: ignore[index]
  assert captured["kwargs"]["home_root"] == layout.home_path  # type: ignore[index]
  assert captured["kwargs"]["dry_run"] is True  # type: ignore[index]


def test_cleanup_filesystem_records_unlink_errors_without_aborting(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "root"
  root.mkdir()
  f1 = root / "a"
  f2 = root / "b"
  f1.write_text("1", encoding="utf-8")
  f2.write_text("2", encoding="utf-8")

  orig_unlink = Path.unlink

  def _flaky_unlink(self: Path, *args: object, **kwargs: object) -> None:
    if self == f1:
      raise PermissionError("denied")
    orig_unlink(self, *args, **kwargs)

  monkeypatch.setattr(Path, "unlink", _flaky_unlink)

  rules = ignores.IgnoreRules(patterns=(), exact=frozenset({"/nonexistent"}))
  report = cleanup_mod.cleanup_filesystem(rules, root=root, home_root=tmp_path / "home")

  assert len(report.errors) == 1
  assert report.errors[0][0] == f1
  assert f2 in report.removed_files
  assert not f2.exists()
