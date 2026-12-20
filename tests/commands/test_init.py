"""Tests for trued.commands.init."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner

from trued.commands.init import init
from trued.common import paths, state, ui
from trued.common.errors import RepoError


def _make_root_cli() -> click.Group:
  @click.group()
  @click.option("--dry-run", is_flag=True)
  @click.pass_context
  def cli(ctx: click.Context, dry_run: bool) -> None:
    ctx.ensure_object(dict)
    ctx.obj["dry_run"] = dry_run

  cli.add_command(init)
  return cli


def _invoke(
  args: list[str],
  *,
  obj: dict[str, object] | None = None,
  catch_exceptions: bool = True,
):
  runner = CliRunner()
  return runner.invoke(init, args, obj=obj, catch_exceptions=catch_exceptions)


# --- Happy paths ---


def test_init_creates_required_dirs_and_saves_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "dotfiles"
  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)
  mock_ok = MagicMock()
  monkeypatch.setattr(ui, "ok", mock_ok)

  res = _invoke([str(repo)])

  assert res.exit_code == 0
  layout = paths.RepoLayout(root=repo.resolve())
  for d in layout.required_paths:
    assert d.is_dir()
  assert saved == [repo.resolve()]
  mock_ok.assert_called_once_with(f"Initialized repository at {repo.resolve()}")


def test_init_accepts_existing_empty_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "empty_repo"
  repo.mkdir()
  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)

  res = _invoke([str(repo)])

  assert res.exit_code == 0
  assert saved == [repo.resolve()]


def test_init_creates_missing_parent_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "deep" / "nested" / "trued-repo"
  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)

  res = _invoke([str(repo)])

  assert res.exit_code == 0
  assert repo.is_dir()
  assert saved == [repo.resolve()]


def test_init_expands_tilde_and_resolves_relative_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setenv("HOME", str(tmp_path))
  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)

  res = _invoke(["~/my-repo/../my-repo"])

  assert res.exit_code == 0
  expected = (tmp_path / "my-repo").resolve()
  assert expected.is_dir()
  assert saved == [expected]


# --- Adoption & partial layout rules ---


def test_init_adopts_valid_repo_without_mkdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "valid"
  layout = paths.RepoLayout(root=repo.resolve())
  for d in layout.required_paths:
    d.mkdir(parents=True)

  saved: list[Path] = []
  mock_mkdir = MagicMock()
  mock_ok = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", saved.append)
  monkeypatch.setattr(Path, "mkdir", mock_mkdir)
  monkeypatch.setattr(ui, "ok", mock_ok)

  res = _invoke([str(repo)])

  assert res.exit_code == 0
  mock_mkdir.assert_not_called()
  assert saved == [repo.resolve()]
  mock_ok.assert_called_once_with(f"Adopted existing repository at {repo.resolve()}")


def test_init_adopts_valid_repo_dry_run_skips_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "valid-dry"
  layout = paths.RepoLayout(root=repo.resolve())
  for d in layout.required_paths:
    d.mkdir(parents=True)

  mock_save = MagicMock()
  mock_step = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)
  monkeypatch.setattr(ui, "step", mock_step)

  res = CliRunner().invoke(_make_root_cli(), ["--dry-run", "init", str(repo)])

  assert res.exit_code == 0
  mock_save.assert_not_called()
  mock_step.assert_called_once_with("save", str(state.REPO_POINTER), dry_run=True)


def test_init_allows_partial_repo_with_two_matching_dirs_and_completes_it(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  repo = tmp_path / "partial-2"
  layout = paths.RepoLayout(root=repo.resolve())
  required = list(layout.required_paths)
  assert len(required) >= 2
  for d in required[:2]:
    d.mkdir(parents=True)
  # Even with an extra unrelated file present, >=2 matching layout dirs should pass
  (repo / "README.md").write_text("my dots")

  saved: list[Path] = []
  monkeypatch.setattr(state, "save_repo_path", saved.append)

  res = _invoke([str(repo)])

  assert res.exit_code == 0
  for d in required:
    assert d.is_dir()
  assert saved == [repo.resolve()]


def test_init_rejects_partial_repo_with_only_one_matching_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "partial-1"
  layout = paths.RepoLayout(root=repo.resolve())
  required = list(layout.required_paths)
  required[0].mkdir(parents=True)
  monkeypatch.setattr(paths.RepoLayout, "is_valid", lambda self: False)

  with pytest.raises(RepoError, match="Directory is not empty"):
    _invoke([str(repo)], catch_exceptions=False)


def test_init_ignores_file_with_same_name_as_layout_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "file-impostors"
  repo.mkdir()
  layout = paths.RepoLayout(root=repo.resolve())
  for d in list(layout.required_paths)[:2]:
    d.parent.mkdir(parents=True, exist_ok=True)
    d.write_text("not a dir")
  monkeypatch.setattr(paths.RepoLayout, "is_valid", lambda self: False)

  # d.is_dir() is False for files, so matched == 0 < 2 -> rejected as non-empty
  with pytest.raises(RepoError, match="Directory is not empty"):
    _invoke([str(repo)], catch_exceptions=False)


# --- dry_run ---


def test_init_dry_run_via_cli_flag_makes_no_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "dry-repo"
  mock_save = MagicMock()
  mock_step = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)
  monkeypatch.setattr(ui, "step", mock_step)

  res = CliRunner().invoke(_make_root_cli(), ["--dry-run", "init", str(repo)])

  assert res.exit_code == 0
  assert not repo.exists()
  mock_save.assert_not_called()
  layout = paths.RepoLayout(root=repo.resolve())
  assert mock_step.call_count == len(layout.required_paths) + 1
  mock_step.assert_called_with("save", str(state.REPO_POINTER), dry_run=True)


def test_init_works_when_ctx_obj_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "no-obj-repo"
  monkeypatch.setattr(state, "save_repo_path", lambda p: None)

  res = _invoke([str(repo)], obj=None)

  assert res.exit_code == 0
  assert repo.is_dir()


# --- Failure / edge cases ---


def test_init_rejects_existing_file_path(tmp_path: Path) -> None:
  file_path = tmp_path / "not_a_dir"
  file_path.write_text("hi")

  res = _invoke([str(file_path)])
  assert res.exit_code != 0


def test_init_rejects_non_directory_race(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  target = tmp_path / "target"
  target.mkdir()
  monkeypatch.setattr(Path, "is_dir", lambda self: False if self == target.resolve() else True)

  with pytest.raises(RepoError, match="Path is not a directory"):
    _invoke([str(target)], catch_exceptions=False)


def test_init_rejects_non_empty_directory_with_stray_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "nonempty"
  repo.mkdir()
  (repo / "stray.txt").write_text("oops")
  monkeypatch.setattr(paths.RepoLayout, "is_valid", lambda self: False)

  with pytest.raises(RepoError, match="Directory is not empty"):
    _invoke([str(repo)], catch_exceptions=False)


def test_init_wraps_mkdir_oserror_in_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = tmp_path / "unwritable"
  mock_save = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", mock_save)

  def fail_mkdir(self: Path, *args: object, **kwargs: object) -> None:
    raise PermissionError("permission denied")

  monkeypatch.setattr(Path, "mkdir", fail_mkdir)

  with pytest.raises(RepoError, match="Failed to create directory"):
    _invoke([str(repo)], catch_exceptions=False)

  mock_save.assert_not_called()


def test_init_missing_path_argument_fails() -> None:
  res = _invoke([])
  assert res.exit_code != 0
