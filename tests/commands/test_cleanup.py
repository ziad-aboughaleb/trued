"""Adversarial pytest suite for trued.commands.cleanup."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from trued.commands import cleanup as cleanup_cmd_module
from trued.common import ui
from trued.common.errors import CleanupError, RepoError

# Contract binding (update here if command identifier changes)
COMMAND = cleanup_cmd_module.cleanup_cmd


def _make_layout(tmp_path: Path, *, name: str = "alice") -> SimpleNamespace:
  root = tmp_path / "repo"
  files_dir = root / "files"
  home_dir = root / "home"
  modules_dir = root / "modules"
  for d in (files_dir, home_dir, modules_dir):
    d.mkdir(parents=True, exist_ok=True)
  return SimpleNamespace(
    root=root,
    user=name,
    home_path=tmp_path / "home" / name,
    files_dir=files_dir,
    home_dir=home_dir,
    modules_dir=modules_dir,
  )


def test_command_name_contract() -> None:
  assert COMMAND.name == "cleanup"


def test_cleanup_cmd_normal_execution_and_dry_run_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path)
  patterns = {MagicMock()}
  report = SimpleNamespace(
    removed_files=(Path("/etc/a"), Path("/etc/b")),
    removed_symlinks=(Path("/etc/broken"),),
    errors=(),
  )

  build_mock = MagicMock(return_value=patterns)
  run_mock = MagicMock(return_value=report)
  info_mock = MagicMock()
  warn_mock = MagicMock()

  monkeypatch.setattr(cleanup_cmd_module.ignores, "build_ignore_patterns", build_mock)
  monkeypatch.setattr(cleanup_cmd_module.cleanup, "cleanup_filesystem", run_mock)
  monkeypatch.setattr(ui, "info", info_mock)
  monkeypatch.setattr(ui, "warn", warn_mock)

  res_live = CliRunner().invoke(COMMAND, obj={"layout": layout, "dry_run": False})
  assert res_live.exit_code == 0
  build_mock.assert_called_once_with(layout)
  run_mock.assert_called_once_with(patterns, home_root=layout.home_path, dry_run=False)
  info_mock.assert_called_once_with("Removed: 2 file(s), 1 broken symlink(s).")
  warn_mock.assert_not_called()

  build_mock.reset_mock()
  run_mock.reset_mock()
  info_mock.reset_mock()

  res_dry = CliRunner().invoke(COMMAND, obj={"layout": layout, "dry_run": True})
  assert res_dry.exit_code == 0
  run_mock.assert_called_once_with(patterns, home_root=layout.home_path, dry_run=True)
  info_mock.assert_called_once_with("Would remove: 2 file(s), 1 broken symlink(s).")


def test_cleanup_cmd_reports_all_errors_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path)
  errs = (
    (Path("/etc/locked"), "device busy"),
    (Path("/usr/local/bin/stale"), "permission denied"),
  )
  report = SimpleNamespace(removed_files=(), removed_symlinks=(), errors=errs)

  monkeypatch.setattr(cleanup_cmd_module.ignores, "build_ignore_patterns", lambda _l: {MagicMock()})
  monkeypatch.setattr(cleanup_cmd_module.cleanup, "cleanup_filesystem", lambda *_a, **_kw: report)

  info_mock = MagicMock()
  warn_mock = MagicMock()
  monkeypatch.setattr(ui, "info", info_mock)
  monkeypatch.setattr(ui, "warn", warn_mock)

  res = CliRunner().invoke(COMMAND, obj={"layout": layout})
  assert res.exit_code == 0
  info_mock.assert_called_once_with("Removed: 0 file(s), 0 broken symlink(s).")
  assert [call.args[0] for call in warn_mock.call_args_list] == [
    "Failed to remove /etc/locked: device busy",
    "Failed to remove /usr/local/bin/stale: permission denied",
  ]


@pytest.mark.parametrize("ctx_obj", [None, {}, {"dry_run": True}])
def test_missing_layout_in_context_raises_key_error(ctx_obj: dict[str, object] | None) -> None:
  res = CliRunner().invoke(COMMAND, obj=ctx_obj)
  assert res.exit_code != 0
  assert isinstance(res.exception, KeyError)


@pytest.mark.parametrize("domain_exc", [RepoError("missing files"), CleanupError("empty patterns")])
def test_propagates_domain_errors_without_swallowing(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, domain_exc: Exception
) -> None:
  layout = _make_layout(tmp_path)
  monkeypatch.setattr(cleanup_cmd_module.ignores, "build_ignore_patterns", MagicMock(side_effect=domain_exc))

  res = CliRunner().invoke(COMMAND, obj={"layout": layout, "dry_run": False})
  assert res.exit_code != 0
  assert type(res.exception) is type(domain_exc)


def test_repeated_cli_runner_invocations_keep_per_invocation_context(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  layout = _make_layout(tmp_path)
  report = SimpleNamespace(removed_files=(), removed_symlinks=(), errors=())
  run_mock = MagicMock(return_value=report)
  monkeypatch.setattr(cleanup_cmd_module.ignores, "build_ignore_patterns", lambda _layout: {MagicMock()})
  monkeypatch.setattr(cleanup_cmd_module.cleanup, "cleanup_filesystem", run_mock)

  runner = CliRunner()
  results = [
    runner.invoke(COMMAND, obj={"layout": layout, "dry_run": False}),
    runner.invoke(COMMAND, obj={"layout": layout, "dry_run": True}),
    runner.invoke(COMMAND, obj={"layout": layout}),
  ]

  assert [res.exit_code for res in results] == [0, 0, 0]
  assert run_mock.call_count == 3
  assert [call.kwargs["dry_run"] for call in run_mock.call_args_list] == [False, True, False]
  for call in run_mock.call_args_list:
    assert call.args[0] is not None
    assert call.kwargs["home_root"] == layout.home_path
