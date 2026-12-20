"""Adversarial pytest suite for trued.commands.init."""

from __future__ import annotations

import os
import pwd
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.commands import init as init_cmd_module
from trued.common import state, ui
from trued.common.errors import RepoError

# Single contract binding (update here if command identifier changes)
COMMAND = init_cmd_module.init_cmd


def _populate_valid_repo(root: Path) -> None:
  for name in ("files", "home", "modules"):
    (root / name).mkdir(parents=True, exist_ok=True)


def _bind_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, list[Path]]:
  state_file = tmp_path / "state" / "state.json"
  saved: list[Path] = []
  fake_home = tmp_path / "homes" / "trued"

  def _getpwnam(_name: str) -> SimpleNamespace:
    return SimpleNamespace(pw_dir=str(fake_home))

  def _save(root: Path) -> Path:
    resolved = root.expanduser().resolve()
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(str(resolved), encoding="utf-8")
    saved.append(resolved)
    return resolved

  monkeypatch.setattr(pwd, "getpwnam", _getpwnam)
  monkeypatch.setattr(state, "STATE_FILE", state_file)
  monkeypatch.setattr(state, "save_repo_path", _save)
  return state_file, saved


def test_init_creates_layout_and_saves_pointer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _pointer, saved = _bind_state(monkeypatch, tmp_path)
  ok_mock = MagicMock()
  step_mock = MagicMock()
  monkeypatch.setattr(ui, "ok", ok_mock)
  monkeypatch.setattr(ui, "step", step_mock)

  target = tmp_path / "dotfiles"
  res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  assert res.exit_code == 0
  for sub in ("files", "home", "modules"):
    assert (target / sub).is_dir()
  assert saved == [target.resolve()]
  assert step_mock.call_count == 3  # 3 mkdir steps; save is only a dry-run step
  ok_mock.assert_called_once()


def test_init_dry_run_makes_no_filesystem_or_state_mutations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer, saved = _bind_state(monkeypatch, tmp_path)
  step_mock = MagicMock()
  ok_mock = MagicMock()
  monkeypatch.setattr(ui, "step", step_mock)
  monkeypatch.setattr(ui, "ok", ok_mock)

  target = tmp_path / "new_repo"
  res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": True})

  assert res.exit_code == 0
  assert not target.exists()
  assert not pointer.exists()
  assert saved == []
  assert step_mock.call_count == 4
  ok_mock.assert_not_called()


def test_init_adopts_existing_valid_repo_idempotently(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _pointer, saved = _bind_state(monkeypatch, tmp_path)
  ok_mock = MagicMock()
  monkeypatch.setattr(ui, "ok", ok_mock)

  repo = tmp_path / "existing"
  _populate_valid_repo(repo)
  (repo / "files" / "keep.conf").write_text("x", encoding="utf-8")

  runner = CliRunner()
  res1 = runner.invoke(COMMAND, [str(repo)], obj={"dry_run": False})
  res2 = runner.invoke(COMMAND, [str(repo)], obj={"dry_run": False})

  assert res1.exit_code == res2.exit_code == 0
  assert (repo / "files" / "keep.conf").read_text(encoding="utf-8") == "x"
  assert saved == [repo.resolve(), repo.resolve()]
  assert ok_mock.call_count == 2


def test_init_adopts_existing_valid_repo_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  pointer, saved = _bind_state(monkeypatch, tmp_path)
  step_mock = MagicMock()
  monkeypatch.setattr(ui, "step", step_mock)

  repo = tmp_path / "existing"
  _populate_valid_repo(repo)

  res = CliRunner().invoke(COMMAND, [str(repo)], obj={"dry_run": True})

  assert res.exit_code == 0
  assert not pointer.exists()
  assert saved == []
  step_mock.assert_called_once()


@pytest.mark.parametrize("existing_subdirs", [["files"], ["home"], ["modules"], ["files", "home"]])
def test_init_partial_repo_in_non_empty_dir_succeeds_when_two_or_more_match(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing_subdirs: list[str]
) -> None:
  _bind_state(monkeypatch, tmp_path)
  target = tmp_path / "partial"
  target.mkdir()
  for d in existing_subdirs:
    (target / d).mkdir()
  (target / "README.md").write_text("notes", encoding="utf-8")

  res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  if len(existing_subdirs) < 2:
    assert res.exit_code != 0
    assert isinstance(res.exception, RepoError)
  else:
    assert res.exit_code == 0
    for d in ("files", "home", "modules"):
      assert (target / d).is_dir()


def test_init_rejects_file_at_target_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_state(monkeypatch, tmp_path)
  not_a_dir = tmp_path / "file.txt"
  not_a_dir.write_text("hello", encoding="utf-8")

  res = CliRunner().invoke(COMMAND, [str(not_a_dir)], obj={"dry_run": False})

  assert res.exit_code == 2
  assert isinstance(res.exception, SystemExit)
  assert not_a_dir.read_text(encoding="utf-8") == "hello"


def test_init_rejects_non_directory_target_after_click_validation(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  _bind_state(monkeypatch, tmp_path)
  target = tmp_path / "not_a_directory"
  target.mkdir()
  resolved_target = target.resolve()
  orig_is_dir = Path.is_dir

  def _is_dir(self: Path) -> bool:
    return False if self == resolved_target else orig_is_dir(self)

  with monkeypatch.context() as mp:
    # Click's Path type validates with os.stat, so this stub only affects the
    # command's post-validation is_dir() check.
    mp.setattr(Path, "is_dir", _is_dir)
    res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  assert res.exit_code != 0
  assert isinstance(res.exception, RepoError)
  assert not (target / "files").exists()


def test_init_tilde_expansion_and_missing_ctx_obj(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _pointer, saved = _bind_state(monkeypatch, tmp_path)
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))

  res = CliRunner().invoke(COMMAND, ["~/my-trued"], obj=None)

  assert res.exit_code == 0
  assert saved == [(fake_home / "my-trued").resolve()]


def test_init_wraps_mkdir_oserror_in_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_state(monkeypatch, tmp_path)
  target = tmp_path / "locked"

  with monkeypatch.context() as mp:
    mp.setattr(Path, "mkdir", MagicMock(side_effect=PermissionError("eacces")))
    res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  assert res.exit_code != 0
  assert isinstance(res.exception, RepoError)
  assert not target.exists()


def test_repeated_cli_runner_invocations_do_not_leak_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _pointer, saved = _bind_state(monkeypatch, tmp_path)
  ok_mock = MagicMock()
  step_mock = MagicMock()
  monkeypatch.setattr(ui, "ok", ok_mock)
  monkeypatch.setattr(ui, "step", step_mock)

  runner = CliRunner()
  dry_target = tmp_path / "dry_repo"
  live_a = tmp_path / "repo_a"
  live_b = tmp_path / "repo_b"

  res_dry = runner.invoke(COMMAND, [str(dry_target)], obj={"dry_run": True})
  res_a = runner.invoke(COMMAND, [str(live_a)], obj={"dry_run": False})
  res_b = runner.invoke(COMMAND, [str(live_b)], obj={"dry_run": False})

  assert [res.exit_code for res in (res_dry, res_a, res_b)] == [0, 0, 0]
  assert not dry_target.exists()
  for target in (live_a, live_b):
    for sub in ("files", "home", "modules"):
      assert (target / sub).is_dir()
  assert saved == [live_a.resolve(), live_b.resolve()]
  assert ok_mock.call_count == 2
  assert step_mock.call_count == 4 + 3 + 3


def test_init_chowns_created_dirs_to_sudo_user_when_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_state(monkeypatch, tmp_path)
  chown_calls: list[tuple[Path, int, int]] = []

  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setenv("SUDO_UID", "1000")
  monkeypatch.setenv("SUDO_GID", "1000")
  monkeypatch.setattr(os, "chown", lambda p, uid, gid: chown_calls.append((Path(p), uid, gid)))

  target = tmp_path / "sudo_repo"
  res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  assert res.exit_code == 0
  expected_paths = {target.resolve(), *(target.resolve() / d for d in ("files", "home", "modules"))}
  assert {p for p, _, _ in chown_calls} == expected_paths
  assert all(uid == 1000 and gid == 1000 for _, uid, gid in chown_calls)


def test_init_skips_chown_when_non_root_or_missing_sudo_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _bind_state(monkeypatch, tmp_path)
  chown_mock = MagicMock()
  monkeypatch.setattr(os, "chown", chown_mock)

  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setenv("SUDO_UID", "1000")
  monkeypatch.setenv("SUDO_GID", "1000")
  res1 = CliRunner().invoke(COMMAND, [str(tmp_path / "non_root")], obj={"dry_run": False})

  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.delenv("SUDO_UID", raising=False)
  monkeypatch.delenv("SUDO_GID", raising=False)
  res2 = CliRunner().invoke(COMMAND, [str(tmp_path / "no_env")], obj={"dry_run": False})

  assert res1.exit_code == res2.exit_code == 0
  chown_mock.assert_not_called()
