"""Adversarial pytest suite for trued.cli."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner

from trued import __app_name__, __version__
from trued import cli as cli_target
from trued.common import paths, state, ui
from trued.common.errors import PrivilegeError, RepoError, StateError, TruedError

# Contract bindings (update here if module/entrypoint identifiers change)
ROOT_GROUP: click.Group = cli_target.cli
ENTRYPOINT = cli_target.main


@pytest.fixture(autouse=True)
def _default_root_euid(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 0)


def _materialize_repo(root: Path) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=root.resolve())
  for req in layout.required_paths:
    req.mkdir(parents=True, exist_ok=True)
  return layout


def _register_probe_command(
  monkeypatch: pytest.MonkeyPatch,
  name: str = "probe",
  *,
  side_effect: object | None = None,
) -> list[dict[str, object]]:
  captured: list[dict[str, object]] = []

  @click.command(name=name)
  @click.pass_context
  def probe(ctx: click.Context) -> None:
    captured.append(dict(ctx.obj or {}))
    if callable(side_effect):
      side_effect(ctx)

  monkeypatch.setitem(ROOT_GROUP.commands, name, probe)
  return captured


def test_subcommand_contract_registered() -> None:
  assert {"init", "cleanup"}.issubset(ROOT_GROUP.commands.keys())
  assert ROOT_GROUP.commands["init"].name == "init"
  assert ROOT_GROUP.commands["cleanup"].name == "cleanup"


@pytest.mark.parametrize("args", [["-h"], ["--help"], ["-v"], ["--version"]])
def test_meta_flags_bypass_privilege_and_repo_guards(
  args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 65534)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "absent")
  monkeypatch.setattr(state, "load_repo_path", MagicMock(side_effect=AssertionError("should not load")))

  result = CliRunner().invoke(ROOT_GROUP, args)

  assert result.exit_code == 0
  if "v" in args[0]:
    assert __app_name__ in result.output
    assert __version__ in result.output
  else:
    assert "Usage:" in result.output


def test_bare_invocation_does_not_enforce_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "absent")

  result = CliRunner().invoke(ROOT_GROUP, [])

  assert result.exit_code in {0, 2}


@pytest.mark.parametrize("uid", [1, 1000, 65534, 2**31 - 1])
def test_non_root_rejected_before_subcommand_execution(
  uid: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: uid)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "absent")
  save_mock = MagicMock()
  load_mock = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", save_mock)
  monkeypatch.setattr(state, "load_repo_path", load_mock)
  captured = _register_probe_command(monkeypatch)

  with pytest.raises(PrivilegeError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  assert captured == []
  save_mock.assert_not_called()
  load_mock.assert_not_called()


def test_non_root_init_rejected_without_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  save_mock = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", save_mock)

  with pytest.raises(PrivilegeError):
    CliRunner().invoke(ROOT_GROUP, ["init", "/tmp/unprivileged-repo"], catch_exceptions=False)

  save_mock.assert_not_called()


def test_non_root_dry_run_bypasses_privilege_for_init_and_probes(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  layout = _materialize_repo(tmp_path / "repo")
  pointer = tmp_path / "pointer"
  pointer.write_text(str(layout.root))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: layout.root)

  target = tmp_path / "dry-init"
  save_mock = MagicMock()
  monkeypatch.setattr(state, "save_repo_path", save_mock)
  res_init = CliRunner().invoke(ROOT_GROUP, ["--dry-run", "init", str(target)])
  assert res_init.exit_code == 0
  assert not target.exists()
  save_mock.assert_not_called()

  captured = _register_probe_command(monkeypatch)
  res_probe = CliRunner().invoke(ROOT_GROUP, ["--dry-run", "probe"])
  assert res_probe.exit_code == 0
  assert captured == [{"dry_run": True, "layout": layout}]


def test_non_root_dry_run_still_enforces_repo_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(os, "geteuid", lambda: 1000)
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing")
  captured = _register_probe_command(monkeypatch)

  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["--dry-run", "probe"], catch_exceptions=False)

  assert captured == []


def test_context_isolation_and_determinism_across_invocations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _materialize_repo(tmp_path / "repo")
  pointer = tmp_path / "pointer"
  pointer.write_text(str(layout.root))
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", lambda: layout.root)

  def mutator(ctx: click.Context) -> None:
    ctx.obj["dry_run"] = "corrupted"
    ctx.obj["injected"] = True

  captured = _register_probe_command(monkeypatch, side_effect=mutator)

  r1 = CliRunner().invoke(ROOT_GROUP, ["probe"])
  r2 = CliRunner().invoke(ROOT_GROUP, ["probe"])
  r3 = CliRunner().invoke(ROOT_GROUP, ["--dry-run", "probe"])

  assert r1.exit_code == 0
  assert r2.exit_code == 0
  assert r3.exit_code == 0
  assert captured[0] == {"dry_run": False, "layout": layout}
  assert captured[1] == {"dry_run": False, "layout": layout}
  assert captured[2] == {"dry_run": True, "layout": layout}


def test_repo_guard_failure_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  captured = _register_probe_command(monkeypatch)

  # 1. Missing state pointer
  monkeypatch.setattr(state, "REPO_POINTER", tmp_path / "missing")
  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  # 2. Corrupt state pointer
  pointer = tmp_path / "pointer"
  pointer.write_text("\x00invalid\n")
  monkeypatch.setattr(state, "REPO_POINTER", pointer)
  monkeypatch.setattr(state, "load_repo_path", MagicMock(side_effect=StateError("bad pointer")))
  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  # 3. Deleted repo target
  gone = tmp_path / "gone"
  monkeypatch.setattr(state, "load_repo_path", lambda: gone)
  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  # 4. Incomplete repo directory
  partial = tmp_path / "partial"
  partial.mkdir()
  monkeypatch.setattr(state, "load_repo_path", lambda: partial)
  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  # 5. File where repo directory is expected
  file_repo = tmp_path / "file_repo"
  file_repo.write_text("not a dir")
  monkeypatch.setattr(state, "load_repo_path", lambda: file_repo)
  with pytest.raises(RepoError):
    CliRunner().invoke(ROOT_GROUP, ["probe"], catch_exceptions=False)

  assert captured == []


def test_entrypoint_error_boundary_and_bug_propagation(monkeypatch: pytest.MonkeyPatch) -> None:
  err_mock = MagicMock()
  monkeypatch.setattr(ui, "error", err_mock)

  for domain_exc in (TruedError("base"), PrivilegeError("no root"), RepoError("no repo"), StateError("bad state")):
    monkeypatch.setattr(cli_target, "cli", MagicMock(side_effect=domain_exc))
    with pytest.raises(SystemExit) as exc_info:
      ENTRYPOINT()
    assert exc_info.value.code == 1

  assert err_mock.call_count == 4

  monkeypatch.setattr(cli_target, "cli", MagicMock(side_effect=KeyError("internal")))
  with pytest.raises(KeyError):
    ENTRYPOINT()
