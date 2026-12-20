"""Adversarial pytest suite for trued.core.cleanup."""

from __future__ import annotations

import os
import re
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from trued.common import ui
from trued.common.errors import CleanupError
from trued.core import cleanup as cleanup_module
from trued.core import ignores

# Single binding point for the cleanup contract under test.
CLEANUP_FN = cleanup_module.cleanup_filesystem
REPORT_TYPE = cleanup_module.CleanupReport


def _compile_patterns(*raw_regexes: str) -> set[re.Pattern[str]]:
  return {re.compile(pat) for pat in raw_regexes}


def _allow_all_except_regex(excluded_regex: str) -> object:
  matcher = re.compile(excluded_regex)

  def _is_ignored(path: Path, _patterns: set[re.Pattern[str]]) -> bool:
    return bool(matcher.search(str(path)))

  return _is_ignored


def test_empty_ignore_patterns_rejected_before_walk(tmp_path: Path) -> None:
  stray = tmp_path / "stray.txt"
  stray.write_text("x")

  with pytest.raises(CleanupError):
    CLEANUP_FN(set(), root=tmp_path, home_root=tmp_path / "home")

  assert stray.exists()


def test_removes_undeclared_files_and_preserves_ignored_and_empty_dirs(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  (root / "etc" / "empty_dir").mkdir(parents=True)
  home.mkdir(parents=True)

  undeclared = root / "etc" / "rogue.conf"
  kept_file = root / "etc" / "managed.conf"
  undeclared.write_text("bad")
  kept_file.write_text("good")

  monkeypatch.setattr(ignores, "is_ignored", _allow_all_except_regex(r"/etc/managed\.conf$"))

  report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert isinstance(report, REPORT_TYPE)
  assert set(report.removed_files) == {undeclared}
  assert report.removed_symlinks == ()
  assert report.errors == ()
  assert not undeclared.exists()
  assert kept_file.exists()
  assert (root / "etc" / "empty_dir").is_dir()


def test_prunes_ignored_directory_outside_home_without_descending(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  ignored_dir = root / "opt" / "vendor"
  ignored_dir.mkdir(parents=True)
  home.mkdir(parents=True)
  nested_file = ignored_dir / "should_survive.bin"
  nested_file.write_text("keep")

  monkeypatch.setattr(ignores, "is_ignored", _allow_all_except_regex(r"/opt/vendor$"))

  report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert report.removed_files == ()
  assert report.removed_symlinks == ()
  assert nested_file.exists()


def test_home_keeps_regular_files_and_removes_broken_symlinks_even_if_ignored(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  user_dir = home / "alice"
  user_dir.mkdir(parents=True)

  regular_dotfile = user_dir / ".bashrc"
  regular_dotfile.write_text("export PS1=$")

  broken_home_link = user_dir / "dangling"
  broken_home_link.symlink_to(root / "missing-target")

  valid_target = user_dir / "real.txt"
  valid_target.write_text("ok")
  valid_home_link = user_dir / "valid_link"
  valid_home_link.symlink_to(valid_target)

  monkeypatch.setattr(ignores, "is_ignored", lambda _p, _pats: True)

  report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert regular_dotfile.exists()
  assert valid_home_link.is_symlink()
  assert not broken_home_link.exists()
  assert not broken_home_link.is_symlink()
  assert set(report.removed_symlinks) == {broken_home_link}
  assert report.removed_files == ()


def test_directory_symlinks_and_mountpoints_are_handled_safely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  (root / "mnt" / "usb").mkdir(parents=True)
  home.mkdir(parents=True)

  mount_file = root / "mnt" / "usb" / "inside_mount.txt"
  mount_file.write_text("do not touch")

  broken_dir_link = root / "var"
  broken_dir_link.symlink_to(root / "does-not-exist")

  real_dir = root / "real_dir"
  real_dir.mkdir()
  real_file = real_dir / "inside_real_dir.txt"
  real_file.write_text("untouched")
  valid_dir_link = root / "alias_dir"
  valid_dir_link.symlink_to(real_dir, target_is_directory=True)

  with monkeypatch.context() as mp:
    mp.setattr(ignores, "is_ignored", lambda _p, _pats: False)
    mp.setattr(os.path, "ismount", lambda p: Path(p) == root / "mnt")
    report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  # The mountpoint is pruned, not traversed or removed.
  assert mount_file.exists()
  assert set(report.removed_symlinks) == {broken_dir_link}
  assert not broken_dir_link.exists() and not broken_dir_link.is_symlink()
  # A symlink to a directory is not descended into; it is preserved as a symlink.
  assert valid_dir_link.is_symlink()
  assert real_dir.is_dir()
  # The real directory's regular file is undeclared, so it is removed as a file.
  assert not real_file.exists()
  assert set(report.removed_files) == {real_file}
  assert report.errors == ()


def test_unreadable_or_looped_symlink_not_treated_as_broken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  root.mkdir()
  home.mkdir()

  cycle_a = root / "cycle_a"
  cycle_b = root / "cycle_b"
  cycle_a.symlink_to(cycle_b)
  cycle_b.symlink_to(cycle_a)

  perm_link = root / "restricted_link"
  perm_link.symlink_to(root / "missing")

  orig_stat = os.stat

  def _stat_with_eacces(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
    if Path(path) == perm_link:
      raise PermissionError(13, "Permission denied")
    return orig_stat(path, *args, **kwargs)

  with monkeypatch.context() as mp:
    mp.setattr(ignores, "is_ignored", lambda _p, _pats: False)
    mp.setattr(os, "stat", _stat_with_eacces)
    report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  # ELOOP and PermissionError are not classified as broken symlinks. Outside
  # home, the first cycle link is unlinked as an undeclared entry, which breaks
  # the cycle; the remaining link is then dangling and reported as broken.
  assert report.errors == ()
  assert len(report.removed_symlinks) == 1
  assert set(report.removed_symlinks) <= {cycle_a, cycle_b}
  assert perm_link in report.removed_files
  assert set(report.removed_files) == {cycle_a, cycle_b, perm_link} - set(report.removed_symlinks)
  assert not cycle_a.is_symlink()
  assert not cycle_b.is_symlink()
  assert not perm_link.is_symlink()


def test_dry_run_is_idempotent_and_reports_without_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  root.mkdir()
  home.mkdir()

  rogue = root / "extra.txt"
  rogue.write_text("data")
  broken = root / "dead_link"
  broken.symlink_to(root / "gone")

  step_mock = MagicMock()
  monkeypatch.setattr(ui, "step", step_mock)
  monkeypatch.setattr(ignores, "is_ignored", lambda _p, _pats: False)
  patterns = _compile_patterns(r"^$")

  first = CLEANUP_FN(patterns, root=root, home_root=home, dry_run=True)
  second = CLEANUP_FN(patterns, root=root, home_root=home, dry_run=True)

  assert first == second
  assert set(first.removed_files) == {rogue}
  assert set(first.removed_symlinks) == {broken}
  assert rogue.exists()
  assert broken.is_symlink()
  assert step_mock.call_count == 4


def test_unlink_and_walk_os_errors_are_collected_and_isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  root.mkdir()
  home.mkdir()

  locked = root / "locked.txt"
  free_file = root / "free.txt"
  locked.write_text("a")
  free_file.write_text("b")

  orig_unlink = Path.unlink

  def _failing_unlink(self: Path, *args: object, **kwargs: object) -> None:
    if self == locked:
      raise OSError("device busy")
    orig_unlink(self, *args, **kwargs)

  def _walk_with_error(
    _root: os.PathLike[str] | str,
    *,
    topdown: bool = True,
    followlinks: bool = False,
    onerror: object = None,
  ) -> object:
    if callable(onerror):
      onerror(OSError(13, "Permission denied", str(root / "unreadable_dir")))
    yield (str(root), [], ["locked.txt", "free.txt"])

  monkeypatch.setattr(ignores, "is_ignored", lambda _p, _pats: False)
  monkeypatch.setattr(Path, "unlink", _failing_unlink)
  monkeypatch.setattr(os, "walk", _walk_with_error)

  report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert set(report.removed_files) == {free_file}
  assert not free_file.exists()
  assert locked.exists()
  assert len(report.errors) == 2
  error_paths = {p for p, _msg in report.errors}
  assert error_paths == {locked, root / "unreadable_dir"}


def test_permission_denied_target_is_reported_without_aborting(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  home.mkdir(parents=True)

  denied = root / "denied.txt"
  free_file = root / "free.txt"
  denied.write_text("a")
  free_file.write_text("b")

  orig_unlink = Path.unlink

  def _deny_unlink(self: Path, *args: object, **kwargs: object) -> None:
    if self == denied:
      raise PermissionError(13, "Permission denied")
    orig_unlink(self, *args, **kwargs)

  with monkeypatch.context() as mp:
    mp.setattr(ignores, "is_ignored", lambda _p, _pats: False)
    mp.setattr(Path, "unlink", _deny_unlink)
    report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert report.removed_files == (free_file,)
  assert report.removed_symlinks == ()
  assert len(report.errors) == 1
  err_path, err_msg = report.errors[0]
  assert err_path == denied
  assert "Permission denied" in err_msg
  assert denied.exists()
  assert not free_file.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses directory write permissions")
def test_read_only_directory_target_reports_permission_error(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  root = tmp_path / "sysroot"
  home = root / "home"
  home.mkdir(parents=True)

  readonly = root / "readonly"
  readonly.mkdir()
  blocked = readonly / "blocked.txt"
  blocked.write_text("a")
  free_file = root / "free.txt"
  free_file.write_text("b")
  readonly.chmod(0o555)

  with ExitStack() as stack:
    stack.callback(readonly.chmod, 0o755)
    with monkeypatch.context() as mp:
      mp.setattr(ignores, "is_ignored", lambda _p, _pats: False)
      report = CLEANUP_FN(_compile_patterns(r"^$"), root=root, home_root=home)

  assert report.removed_files == (free_file,)
  assert report.removed_symlinks == ()
  assert len(report.errors) == 1
  err_path, err_msg = report.errors[0]
  assert err_path == blocked
  assert "Permission denied" in err_msg
  assert blocked.exists()
  assert not free_file.exists()
