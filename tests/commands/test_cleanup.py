"""Adversarial tests for trued.commands.cleanup."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands import cleanup as _mod
from trued.common import errors as _err_mod
from trued.common import ignores as _ignores_mod
from trued.common import paths as _paths_mod
from trued.core import state as _state_mod

CONTRACT = SimpleNamespace(
  CleanupReport=_mod.CleanupReport,
  cleanup_filesystem=_mod.cleanup_filesystem,
  cleanup_cmd=_mod.cleanup_cmd,
  RepoLayout=_paths_mod.RepoLayout,
  CleanupError=_err_mod.CleanupError,
)


def _mock_pyalpm(monkeypatch: pytest.MonkeyPatch, managed_files: list[str] | None = None) -> None:
  files = [(p.lstrip("/"), 10, 0o644) for p in (managed_files or [])]

  class FakePkg:
    def __init__(self) -> None:
      self.files = files

  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache = [FakePkg()] if files else []

  class FakeHandle:
    def __init__(self, _root: str, _dbpath: str) -> None:
      pass

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)


def _make_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _paths_mod.RepoLayout:
  repo = tmp_path / "repo"
  for sub in ("files", "home", "modules"):
    (repo / sub).mkdir(parents=True, exist_ok=True)
  fake_home = tmp_path / "home"
  fake_home.mkdir(exist_ok=True)
  monkeypatch.setenv("HOME", str(fake_home))
  return CONTRACT.RepoLayout(root=repo, user="")


def test_cleanup_filesystem_empty_ignore_patterns_raises(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  _mock_pyalpm(monkeypatch)
  monkeypatch.setattr(_ignores_mod, "get_ignore_patterns", lambda: ())
  layout = _make_layout(tmp_path, monkeypatch)
  with pytest.raises(CONTRACT.CleanupError):
    CONTRACT.cleanup_filesystem(layout, root=tmp_path)


def test_cleanup_filesystem_protects_critical_paths_with_real_ignores(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  _mock_pyalpm(monkeypatch)
  layout = _make_layout(tmp_path, monkeypatch)

  # tmp_path lives under /tmp/, which real ignore patterns protect
  protected_drift = tmp_path / "drift_under_tmp.conf"
  protected_drift.write_text("keep")

  report = CONTRACT.cleanup_filesystem(
    layout,
    root=tmp_path,
    state_drift={str(protected_drift)},
    scan=False,
    dry_run=False,
  )
  assert protected_drift.exists()
  assert report.ignored_drifts == (protected_drift,)
  assert report.removed_drifts == ()


def test_cleanup_filesystem_removes_drift_and_respects_dry_run_and_managed(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  managed_file = tmp_path / "managed.conf"
  managed_file.write_text("managed")
  pacman_file = tmp_path / "pacman.conf"
  pacman_file.write_text("pacman")
  drift_file = tmp_path / "drift.conf"
  drift_file.write_text("stale")
  drift_dir = tmp_path / "drift_dir"
  drift_dir.mkdir()
  missing_drift = tmp_path / "already_gone.conf"

  _mock_pyalpm(monkeypatch, [str(pacman_file)])
  monkeypatch.setattr(_ignores_mod, "get_ignore_patterns", lambda: (r"^/etc/shadow$",))
  layout = _make_layout(tmp_path, monkeypatch)

  drift_input = {str(managed_file), str(pacman_file), str(drift_file), str(drift_dir), str(missing_drift)}
  drift_snapshot = set(drift_input)
  managed_input = {str(managed_file)}
  managed_snapshot = set(managed_input)

  # Dry-run removes nothing from disk
  dry_report = CONTRACT.cleanup_filesystem(
    layout,
    root=tmp_path,
    state_managed=managed_input,
    state_drift=drift_input,
    dry_run=True,
  )
  assert drift_input == drift_snapshot
  assert managed_input == managed_snapshot
  assert drift_file.exists()
  assert drift_dir in dry_report.removed_drifts
  assert drift_file in dry_report.removed_drifts
  assert set(dry_report.ignored_drifts) == {managed_file, pacman_file}

  # Real run unlinks drift_file, records IsADirectoryError on drift_dir
  real_report = CONTRACT.cleanup_filesystem(
    layout,
    root=tmp_path,
    state_managed=managed_input,
    state_drift=drift_input,
    dry_run=False,
  )
  assert not drift_file.exists()
  assert managed_file.exists()
  assert pacman_file.exists()
  assert real_report.removed_drifts == (drift_file,)
  assert len(real_report.errors) == 1
  assert real_report.errors[0][0] == drift_dir


def test_cleanup_filesystem_scan_finds_undeclared_without_drifts(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """scan=True must find undeclared files and broken symlinks even when state_drift is empty."""
  _mock_pyalpm(monkeypatch)
  monkeypatch.setattr(_ignores_mod, "get_ignore_patterns", lambda: (r"^/etc/shadow$",))
  layout = _make_layout(tmp_path, monkeypatch)

  scan_root = tmp_path / "sys_root"
  scan_root.mkdir()
  undeclared = scan_root / "undeclared.txt"
  undeclared.write_text("stray")
  broken = scan_root / "broken_link"
  broken.symlink_to(scan_root / "nowhere")

  report = CONTRACT.cleanup_filesystem(
    layout,
    root=scan_root,
    state_managed=set(),
    state_drift=set(),
    scan=True,
    dry_run=True,
  )
  assert undeclared in report.removed_files
  assert broken in report.removed_symlinks


def test_cleanup_filesystem_scan_does_not_duplicate_across_multiple_drifts(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """scan=True must scan the root once regardless of how many state_drift entries exist."""
  _mock_pyalpm(monkeypatch)
  monkeypatch.setattr(_ignores_mod, "get_ignore_patterns", lambda: (r"^/etc/shadow$",))
  layout = _make_layout(tmp_path, monkeypatch)

  scan_root = tmp_path / "sys_root"
  scan_root.mkdir()
  undeclared = scan_root / "undeclared.txt"
  undeclared.write_text("stray")
  drift1 = scan_root / "d1.txt"
  drift2 = scan_root / "d2.txt"
  drift1.write_text("1")
  drift2.write_text("2")

  report = CONTRACT.cleanup_filesystem(
    layout,
    root=scan_root,
    state_managed=set(),
    state_drift={str(drift1), str(drift2)},
    scan=True,
    dry_run=True,
  )
  assert report.removed_files.count(undeclared) == 1


def test_cleanup_cmd_reads_state_and_reports_warnings(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  _mock_pyalpm(monkeypatch)
  state_dir = tmp_path / "var_lib_trued"
  state_dir.mkdir()
  state_file = state_dir / "state.json"
  monkeypatch.setattr(_state_mod, "STATE_DIR", state_dir)
  monkeypatch.setattr(_state_mod, "STATE_FILE", state_file)

  layout = _make_layout(tmp_path, monkeypatch)
  protected = tmp_path / "protected_drift.txt"
  protected.write_text("x")
  state_file.write_text(
    json.dumps({"repo_path": str(layout.root), "files": [], "home": [], "drift": [str(protected)]})
  )

  res = CliRunner().invoke(CONTRACT.cleanup_cmd, ["--dry-run"], obj={"layout": layout})
  assert res.exit_code == 0
  assert "Would remove: 0 drifted path(s)" in res.output
  assert protected.exists()
