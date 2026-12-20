"""Adversarial behavioral tests for the trued CLI entrypoint."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from trued import cli as cli_mod
from trued.common import paths, state
from trued.common.errors import RepoError, TruedError


@dataclass
class _SyncRecorder:
  calls: list[Path]
  fail_with: Exception | None = None

  def __call__(self, layout: paths.RepoLayout) -> dict[str, list[str]]:
    if self.fail_with is not None:
      raise self.fail_with
    self.calls.append(layout.root)
    return {"files": [], "home": []}


def _materialize_repo(root: Path) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=root)
  layout.files_dir.mkdir(parents=True, exist_ok=True)
  layout.home_dir.mkdir(parents=True, exist_ok=True)
  layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def _write_state_file(
  state_file: Path, repo_root: Path, *, files: list[str] | None = None, home: list[str] | None = None
) -> None:
  state_file.parent.mkdir(parents=True, exist_ok=True)
  payload = {
    "repo": str(repo_root),
    "files": files or [],
    "home": home or [],
  }
  state_file.write_text(json.dumps(payload), encoding="utf-8")


def _install_probe_command(
  monkeypatch: pytest.MonkeyPatch, name: str = "probe", *, raise_error: bool = False
) -> list[dict[str, object]]:
  seen: list[dict[str, object]] = []

  @click.command(name=name)
  @click.pass_context
  def _probe(ctx: click.Context) -> None:
    seen.append({"obj": dict(ctx.obj or {}), "euid": os.geteuid()})
    if raise_error:
      raise RepoError("simulated command failure")

  monkeypatch.delitem(cli_mod.cli.commands, name, raising=False)
  cli_mod.cli.add_command(_probe, name=name)
  return seen


@pytest.mark.parametrize("args", [["-h"], ["--help"], ["-v"], ["--version"]])
def test_meta_flags_bypass_privilege_and_state_guards(
  args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  sync = _SyncRecorder(calls=[])
  monkeypatch.setattr(os, "geteuid", lambda: 65534)
  monkeypatch.setattr(state, "STATE_FILE", tmp_path / "missing" / "state.json")
  monkeypatch.setattr(state, "sync_managed_files", sync)

  res = CliRunner().invoke(cli_mod.cli, args)
  assert res.exit_code == 0
  assert sync.calls == []


def test_bare_invocation_does_not_enforce_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  sync = _SyncRecorder(calls=[])
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "STATE_FILE", tmp_path / "missing" / "state.json")
  monkeypatch.setattr(state, "sync_managed_files", sync)

  res = CliRunner().invoke(cli_mod.cli, [])
  assert res.exit_code in (0, 2)
  assert sync.calls == []


@pytest.mark.parametrize("uid", [1, 1000, 65534, 2**31 - 1])
def test_non_root_rejected_before_subcommand_execution(
  uid: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  seen = _install_probe_command(monkeypatch)
  sync = _SyncRecorder(calls=[])
  monkeypatch.setattr(os, "geteuid", lambda: uid)
  monkeypatch.setattr(state, "STATE_FILE", tmp_path / "state.json")
  monkeypatch.setattr(state, "sync_managed_files", sync)

  res = CliRunner().invoke(cli_mod.cli, ["probe"])
  assert res.exit_code != 0
  assert seen == []
  assert sync.calls == []


def test_pre_and_post_sync_run_for_guarded_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = _materialize_repo(tmp_path / "repo")
  state_file = tmp_path / "var_lib_trued" / "state.json"
  _write_state_file(state_file, repo.root)

  seen = _install_probe_command(monkeypatch)
  sync = _SyncRecorder(calls=[])
  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setattr(state, "STATE_FILE", state_file)
  monkeypatch.setattr(state, "sync_managed_files", sync)

  res = CliRunner().invoke(cli_mod.cli, ["probe"])
  assert res.exit_code == 0
  assert len(seen) == 1
  assert isinstance(seen[0]["obj"].get("layout"), paths.RepoLayout)
  assert sync.calls == [repo.root, repo.root]


def test_post_sync_skipped_when_command_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = _materialize_repo(tmp_path / "repo")
  state_file = tmp_path / "state.json"
  _write_state_file(state_file, repo.root)

  _install_probe_command(monkeypatch, raise_error=True)
  sync = _SyncRecorder(calls=[])
  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setattr(state, "STATE_FILE", state_file)
  monkeypatch.setattr(state, "sync_managed_files", sync)

  runner = CliRunner()
  res = runner.invoke(cli_mod.cli, ["probe"])
  assert res.exit_code != 0
  assert isinstance(res.exception, TruedError)
  assert sync.calls == [repo.root]


def test_init_command_triggers_post_sync_when_state_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  repo = _materialize_repo(tmp_path / "repo")
  state_file = tmp_path / "state.json"
  sync = _SyncRecorder(calls=[])

  def _fake_init_callback(ctx: click.Context, *_args: object, **_kwargs: object) -> None:
    if not (ctx.obj or {}).get("dry_run"):
      _write_state_file(state_file, repo.root)

  fake_init = click.Command("init", callback=_fake_init_callback)
  monkeypatch.setattr(cli_mod, "init_cmd", fake_init)
  monkeypatch.delitem(cli_mod.cli.commands, "init", raising=False)
  cli_mod.cli.add_command(fake_init, name="init")

  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setattr(state, "STATE_FILE", state_file)
  monkeypatch.setattr(state, "sync_managed_files", sync)

  dry = CliRunner().invoke(cli_mod.cli, ["init"], obj={"dry_run": True})
  assert dry.exit_code == 0
  assert sync.calls == []

  live = CliRunner().invoke(cli_mod.cli, ["init"], obj={"dry_run": False})
  assert live.exit_code == 0
  assert sync.calls == [repo.root]


@pytest.mark.parametrize(
  "setup_mode",
  ["missing_file", "corrupt_json", "invalid_repo"],
)
def test_repo_guard_failure_modes(setup_mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  seen = _install_probe_command(monkeypatch)
  sync = _SyncRecorder(calls=[])
  state_file = tmp_path / "state.json"

  if setup_mode == "corrupt_json":
    state_file.write_text("{not-json", encoding="utf-8")
  elif setup_mode == "invalid_repo":
    _write_state_file(state_file, tmp_path / "nonexistent_repo")

  monkeypatch.setattr(os, "geteuid", lambda: 0)
  monkeypatch.setattr(state, "STATE_FILE", state_file)
  monkeypatch.setattr(state, "sync_managed_files", sync)

  res = CliRunner().invoke(cli_mod.cli, ["probe"])
  assert res.exit_code != 0
  assert seen == []
  assert sync.calls == []


def test_main_exits_nonzero_on_trued_error(monkeypatch: pytest.MonkeyPatch) -> None:
  def _boom(*_args: object, **_kwargs: object) -> None:
    raise RepoError("boom")

  monkeypatch.setattr(cli_mod, "cli", _boom)
  with pytest.raises(SystemExit) as exc:
    cli_mod.main()
  assert exc.value.code == 1
