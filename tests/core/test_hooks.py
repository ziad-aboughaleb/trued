"""Adversarial tests for trued.core.hooks."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.common import layout as _paths_mod
from trued.core import hooks as _mod

CONTRACT = SimpleNamespace(
  detect_changed=_mod.detect_changed,
  run_change_hooks=_mod.run_change_hooks,
  run_post_hooks=_mod.run_post_hooks,
  RepoLayout=_paths_mod.RepoLayout,
  CommandError=_err_mod.CommandError,
)


def _make_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[_paths_mod.RepoLayout, Path, Path]:
  repo = tmp_path / "repo"
  sys_root = tmp_path / "sys"
  home_root = tmp_path / "home"
  for d in (repo / "files", repo / "home", repo / "modules", sys_root, home_root):
    d.mkdir(parents=True)
  monkeypatch.setenv("HOME", str(home_root))
  return CONTRACT.RepoLayout(root=repo, user=""), sys_root, home_root


def _place_sys_file(layout: _paths_mod.RepoLayout, sys_path: Path, content: str | None) -> Path:
  repo_file = layout.files_dir / sys_path.relative_to("/")
  repo_file.parent.mkdir(parents=True, exist_ok=True)
  if content is not None:
    repo_file.write_text(content, encoding="utf-8")
  return repo_file


def test_detect_changed_empty_repo_and_missing_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "empty_repo", user="")
  assert CONTRACT.detect_changed(layout) == set()


def test_detect_changed_detects_missing_modified_and_ignores_nosync(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, sys_root, _ = _make_layout(tmp_path, monkeypatch)

  same = sys_root / "same.conf"
  same.write_text("equal\n")
  _place_sys_file(layout, same, "equal\n")

  modified = sys_root / "modified.conf"
  modified.write_text("disk\n")
  _place_sys_file(layout, modified, "repo\n")

  missing = sys_root / "missing.conf"
  _place_sys_file(layout, missing, "new\n")

  nosync = sys_root / "secret.conf"
  nosync.write_text("disk-secret\n")
  ns_repo = layout.files_dir / nosync.relative_to("/").with_name("ns.secret.conf")
  ns_repo.parent.mkdir(parents=True, exist_ok=True)
  ns_repo.write_text("repo-secret\n")

  changed = CONTRACT.detect_changed(layout)
  assert changed == {modified, missing}
  # Determinism
  assert CONTRACT.detect_changed(layout) == changed


def test_detect_changed_symlink_and_directory_mismatch(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, sys_root, _ = _make_layout(tmp_path, monkeypatch)

  # Matching symlink (including broken symlink with identical target)
  link_same = sys_root / "link_same"
  link_same.symlink_to("/nonexistent/target")
  repo_same = _place_sys_file(layout, link_same, None)
  repo_same.symlink_to("/nonexistent/target")

  # Differing symlink target
  link_diff = sys_root / "link_diff"
  link_diff.symlink_to("/target/a")
  repo_diff = _place_sys_file(layout, link_diff, None)
  repo_diff.symlink_to("/target/b")

  # Directory on disk vs regular file in repo
  dir_on_disk = sys_root / "dir_conflict"
  dir_on_disk.mkdir()
  _place_sys_file(layout, dir_on_disk, "file-content")

  changed = CONTRACT.detect_changed(layout)
  assert link_same not in changed
  assert link_diff in changed
  assert dir_on_disk in changed


def test_detect_changed_home_symlink_to_repo_not_marked_changed(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """Home file symlinked to its repo counterpart (the normal applied state) should NOT report changed."""
  layout, _, home_root = _make_layout(tmp_path, monkeypatch)
  repo_dot = layout.home_dir / ".bashrc"
  repo_dot.write_text("export X=1\n")
  disk_dot = home_root / ".bashrc"
  disk_dot.symlink_to(repo_dot)

  assert CONTRACT.detect_changed(layout) == set()


def test_run_change_hooks_dedupes_preserves_order_and_isolates_inputs(
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  executed: list[list[str]] = []

  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    executed.append(cmd)
    return subprocess.CompletedProcess(cmd, 0)

  monkeypatch.setattr(subprocess, "run", fake_run)

  hooks_map = {
    "/etc/a": ["  echo first  ", "", "   ", "echo shared"],
    "/etc/b": ["echo shared", "echo second"],
    "/etc/untouched": ["echo never"],
  }
  hooks_snapshot = {k: list(v) for k, v in hooks_map.items()}
  changed = {Path("/etc/a"), Path("/etc/b")}
  changed_snapshot = set(changed)

  CONTRACT.run_change_hooks(hooks_map, changed, dry_run=False)
  assert hooks_map == hooks_snapshot
  assert changed == changed_snapshot
  assert executed == [
    ["sh", "-c", "echo first"],
    ["sh", "-c", "echo shared"],
    ["sh", "-c", "echo second"],
  ]


def test_run_change_hooks_dry_run_and_empty_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
  executed: list[object] = []
  monkeypatch.setattr(subprocess, "run", lambda *a, **kw: executed.append((a, kw)))

  CONTRACT.run_change_hooks({"/etc/a": ["echo hi"]}, [Path("/etc/a")], dry_run=True)
  CONTRACT.run_change_hooks({}, set())
  assert executed == []


def test_run_post_hooks_dedupes_and_propagates_failure(monkeypatch: pytest.MonkeyPatch) -> None:
  executed: list[str] = []

  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    executed.append(cmd[2])
    if cmd[2] == "fail":
      return subprocess.CompletedProcess(cmd, 2)
    return subprocess.CompletedProcess(cmd, 0)

  monkeypatch.setattr(subprocess, "run", fake_run)

  hooks_list = ["echo 1", "  echo 1  ", "", "echo 2"]
  snapshot = list(hooks_list)
  CONTRACT.run_post_hooks(hooks_list)
  assert hooks_list == snapshot
  assert executed == ["echo 1", "echo 2"]

  executed.clear()
  CONTRACT.run_post_hooks(["fail", "echo after"], dry_run=True)
  assert executed == []

  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.run_post_hooks(["fail", "echo after"])


@pytest.mark.parametrize(
  "bad_hooks",
  [
    pytest.param(None, id="none"),
    pytest.param(0, id="int_zero"),
    pytest.param([123], id="non_str_item"),
  ],
)
def test_run_post_hooks_invalid_types_raise(bad_hooks: object) -> None:
  with pytest.raises((TypeError, AttributeError)):
    CONTRACT.run_post_hooks(bad_hooks)  # type: ignore[arg-type]
