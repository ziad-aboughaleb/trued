"""Adversarial tests for trued.commands.init."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from trued.commands import init as _mod
from trued.common import errors as _err_mod
from trued.common import layout as _paths_mod
from trued.core import state as _state_mod

CONTRACT = SimpleNamespace(
  init_cmd=_mod.init_cmd,
  RepoLayout=_paths_mod.RepoLayout,
  RepoError=_err_mod.RepoError,
  load_repo_path=_state_mod.load_repo_path,
)


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
  state_dir = tmp_path / "var_lib_trued"
  state_file = state_dir / "state.json"
  monkeypatch.setattr(_state_mod, "STATE_DIR", state_dir)
  monkeypatch.setattr(_state_mod, "STATE_FILE", state_file)
  fake_home = tmp_path / "home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  monkeypatch.delenv("SUDO_UID", raising=False)
  monkeypatch.delenv("SUDO_GID", raising=False)
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  return state_dir, state_file


def test_init_creates_structure_and_persists_state(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
) -> None:
  _, state_file = isolated_env
  repo = tmp_path / "new_repo"

  res = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  assert res.exit_code == 0
  assert (repo / "files").is_dir()
  assert (repo / "home").is_dir()
  assert (repo / "modules").is_dir()
  assert state_file.is_file()
  assert CONTRACT.load_repo_path() == repo.resolve()


def test_init_dry_run_makes_no_changes(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
) -> None:
  _, state_file = isolated_env
  repo = tmp_path / "dry_repo"

  res = CliRunner().invoke(CONTRACT.init_cmd, ["--dry-run", str(repo)])
  assert res.exit_code == 0
  assert not repo.exists()
  assert not state_file.exists()

  # Also honours ctx.obj["dry_run"]
  res2 = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)], obj={"dry_run": True})
  assert res2.exit_code == 0
  assert not repo.exists()
  assert not state_file.exists()


def test_init_adopts_existing_valid_repo_idempotently(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
) -> None:
  repo = tmp_path / "existing"
  for d in ("files", "home", "modules"):
    (repo / d).mkdir(parents=True)
  marker = repo / "modules" / "base.py"
  marker.write_text("PACKAGES = ['git']\n")

  res1 = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  res2 = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  assert res1.exit_code == 0
  assert res2.exit_code == 0
  assert marker.read_text() == "PACKAGES = ['git']\n"
  assert CONTRACT.load_repo_path() == repo.resolve()


def test_init_completes_partial_repo_with_two_dirs(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
) -> None:
  repo = tmp_path / "partial"
  (repo / "files").mkdir(parents=True)
  (repo / "home").mkdir(parents=True)

  res = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  assert res.exit_code == 0
  assert (repo / "modules").is_dir()
  assert CONTRACT.load_repo_path() == repo.resolve()


def test_init_rejects_file_or_nonempty_unrelated_dir(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
) -> None:
  as_file = tmp_path / "file_target"
  as_file.write_text("not a dir")
  res_file = CliRunner().invoke(CONTRACT.init_cmd, [str(as_file)])
  assert res_file.exit_code != 0

  nonempty = tmp_path / "nonempty"
  nonempty.mkdir()
  (nonempty / "random.txt").write_text("data")
  res_nonempty = CliRunner().invoke(CONTRACT.init_cmd, [str(nonempty)])
  assert res_nonempty.exit_code != 0
  assert isinstance(res_nonempty.exception, CONTRACT.RepoError)

  one_dir = tmp_path / "only_one"
  (one_dir / "files").mkdir(parents=True)
  res_one = CliRunner().invoke(CONTRACT.init_cmd, [str(one_dir)])
  assert res_one.exit_code != 0
  assert isinstance(res_one.exception, CONTRACT.RepoError)


def test_init_root_chowns_to_sudo_user(
  isolated_env: tuple[Path, Path],
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  chowns: list[tuple[Path, int, int]] = []
  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setenv("SUDO_UID", "1001")
  monkeypatch.setenv("SUDO_GID", "1002")
  monkeypatch.setattr(os, "chown", lambda p, u, g: chowns.append((Path(p), u, g)))

  repo = tmp_path / "sudo_repo"
  res = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  assert res.exit_code == 0
  assert {p for p, _, _ in chowns} == {repo, repo / "files", repo / "home", repo / "modules"}
  assert all(u == 1001 and g == 1002 for _, u, g in chowns)


def test_init_unicode_path(isolated_env: tuple[Path, Path], tmp_path: Path) -> None:
  repo = tmp_path / "café_🚀"
  res = CliRunner().invoke(CONTRACT.init_cmd, [str(repo)])
  assert res.exit_code == 0
  assert CONTRACT.load_repo_path() == repo.resolve()
