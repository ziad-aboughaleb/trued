"""Adversarial pytest suite for trued.commands.init."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.commands import init as init_cmd_module
from trued.common import paths, state, ui
from trued.common.errors import RepoError

# Single contract binding (update here if command identifier changes)
COMMAND = init_cmd_module.init_cmd


def _populate_valid_repo(root: Path) -> None:
  for name in ("files", "home", "modules"):
    (root / name).mkdir(parents=True, exist_ok=True)


def _bind_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, list[Path]]:
  pointer = tmp_path / "state" / "repo_path"
  saved: list[Path] = []

  def _save(root: Path) -> Path:
    resolved = root.expanduser().resolve()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(str(resolved), encoding="utf-8")
    saved.append(resolved)
    return resolved

  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "save_repo_path", _save)
  return pointer, saved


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
  assert step_mock.call_count == 4  # 3 mkdir + 1 save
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

  res1 = CliRunner().invoke(COMMAND, [str(repo)], obj={"dry_run": False})
  res2 = CliRunner().invoke(COMMAND, [str(repo)], obj={"dry_run": False})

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

  assert res.exit_code != 0
  assert isinstance(res.exception, RepoError)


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
  monkeypatch.setattr(paths.RepoLayout, "is_valid", lambda self: False)
  monkeypatch.setattr(Path, "mkdir", MagicMock(side_effect=PermissionError("eacces")))

  target = tmp_path / "locked"
  res = CliRunner().invoke(COMMAND, [str(target)], obj={"dry_run": False})

  assert res.exit_code != 0
  assert isinstance(res.exception, RepoError)
