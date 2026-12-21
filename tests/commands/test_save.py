"""Adversarial pytest suite for trued.commands.save."""

from __future__ import annotations

import pwd
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from trued.commands import save as save_module
from trued.common import paths, runner, system
from trued.common.errors import CommandError
from trued.core import ignores, modules

# Contract binding (update here if module/callable identifier changes)
SAVE_CMD = save_module.save_cmd


def _make_layout(
  root: Path,
  *,
  user: str = "",
  monkeypatch: pytest.MonkeyPatch | None = None,
) -> paths.RepoLayout:
  if user and monkeypatch is not None:
    monkeypatch.setattr(pwd, "getpwnam", lambda _u: SimpleNamespace(pw_dir=str(root.resolve())))
  layout = paths.RepoLayout(root=root.resolve(), user=user)
  layout.files_dir.mkdir(parents=True, exist_ok=True)
  layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def _stub_external(
  monkeypatch: pytest.MonkeyPatch,
  *,
  cmd_responses: dict[tuple[str, ...], subprocess.CompletedProcess[str] | Exception] | None = None,
  loaded: dict[str, list[str]] | None = None,
  unignored_files: list[Path] | None = None,
) -> list[list[str]]:
  seen_cmds: list[list[str]] = []
  responses = cmd_responses or {}

  def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    seen_cmds.append(list(cmd))
    resp = responses.get(tuple(cmd))
    if isinstance(resp, Exception):
      raise resp
    if resp is not None:
      return resp
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(runner, "run", _fake_run)
  monkeypatch.setattr(system, "detect_facts", lambda: {})
  monkeypatch.setattr(
    modules,
    "load_modules",
    lambda _layout, _facts: loaded or {"PACKAGES": [], "SYSTEM_UNITS": [], "USER_UNITS": []},
  )
  monkeypatch.setattr(
    ignores,
    "build_ignore_patterns",
    lambda _layout: ignores.IgnoreRules(patterns=(), exact=frozenset()),
  )
  monkeypatch.setattr(
    ignores,
    "iter_unignored_files",
    lambda _rules, include_symlinks=False: iter(unignored_files or []),
  )
  return seen_cmds


def _exec_module(path: Path) -> dict[str, object]:
  ns: dict[str, object] = {}
  exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
  return ns


def test_save_captures_drift_packages_units_and_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", user="alice", monkeypatch=monkeypatch)
  sys_file = tmp_path / "sysroot" / "etc" / "custom.conf"
  sys_file.parent.mkdir(parents=True)
  sys_file.write_text("hello=1\n", encoding="utf-8")

  monkeypatch.setattr(
    paths.RepoLayout,
    "system_to_repo",
    lambda self, p: self.files_dir / "etc" / p.name,
  )

  _stub_external(
    monkeypatch,
    cmd_responses={
      ("pacman", "-Qqen"): subprocess.CompletedProcess(["pacman", "-Qqen"], 0, stdout="vim\ngit\n\n", stderr=""),
      ("pacman", "-Qqem"): subprocess.CompletedProcess(["pacman", "-Qqem"], 0, stdout="yay\n", stderr=""),
      ("systemctl", "list-unit-files", "--state=enabled", "--no-legend", "--plain"): (
        subprocess.CompletedProcess([], 0, stdout="sshd.service enabled\nNetworkManager.service enabled\n", stderr="")
      ),
      (
        "systemctl",
        "--user",
        "-M",
        "alice@",
        "list-unit-files",
        "--state=enabled",
        "--no-legend",
        "--plain",
      ): subprocess.CompletedProcess([], 0, stdout="pipewire.service enabled\n", stderr=""),
    },
    loaded={
      "PACKAGES": ["git"],
      "SYSTEM_UNITS": ["NetworkManager.service"],
      "USER_UNITS": [],
    },
    unignored_files=[sys_file],
  )

  result = CliRunner().invoke(SAVE_CMD, [], obj={"layout": layout})
  assert result.exit_code == 0, result.output

  mod_file = layout.modules_dir / "99-unsorted.py"
  assert mod_file.is_file()
  ns = _exec_module(mod_file)
  assert ns["PACKAGES"] == ["aur:yay", "vim"]
  assert ns["SYSTEM_UNITS"] == ["sshd.service"]
  assert ns["USER_UNITS"] == ["pipewire.service"]

  saved_file = layout.root / "unsorted" / "etc" / "custom.conf"
  assert saved_file.is_file()
  assert saved_file.read_text(encoding="utf-8") == "hello=1\n"


def test_save_dry_run_makes_no_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")
  sys_file = tmp_path / "sample.conf"
  sys_file.write_text("x", encoding="utf-8")
  monkeypatch.setattr(
    paths.RepoLayout,
    "system_to_repo",
    lambda self, p: self.files_dir / "etc" / p.name,
  )

  _stub_external(
    monkeypatch,
    cmd_responses={
      ("pacman", "-Qqen"): subprocess.CompletedProcess([], 0, stdout="neovim\n", stderr=""),
    },
    unignored_files=[sys_file],
  )

  result = CliRunner().invoke(SAVE_CMD, ["--dry-run"], obj={"layout": layout})
  assert result.exit_code == 0, result.output
  assert not (layout.modules_dir / "99-unsorted.py").exists()
  assert not (layout.root / "unsorted").exists()


def test_save_zero_drift_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")
  _stub_external(monkeypatch)

  result = CliRunner().invoke(SAVE_CMD, [], obj={"layout": layout})
  assert result.exit_code == 0, result.output
  assert not (layout.modules_dir / "99-unsorted.py").exists()
  assert not (layout.root / "unsorted").exists()


def test_save_handles_command_errors_and_nonzero_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")
  _stub_external(
    monkeypatch,
    cmd_responses={
      ("pacman", "-Qqen"): CommandError("pacman missing"),
      ("pacman", "-Qqem"): subprocess.CompletedProcess([], 1, stdout="bad-pkg\n", stderr="err"),
      ("systemctl", "list-unit-files", "--state=enabled", "--no-legend", "--plain"): CommandError("systemctl missing"),
    },
  )

  result = CliRunner().invoke(SAVE_CMD, [], obj={"layout": layout})
  assert result.exit_code == 0, result.output
  assert not (layout.modules_dir / "99-unsorted.py").exists()


def test_save_warns_and_continues_on_copy_oserror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")
  bad_file = tmp_path / "unreadable.conf"
  bad_file.write_text("secret", encoding="utf-8")
  good_file = tmp_path / "readable.conf"
  good_file.write_text("ok", encoding="utf-8")

  monkeypatch.setattr(
    paths.RepoLayout,
    "system_to_repo",
    lambda self, p: self.files_dir / "etc" / p.name,
  )
  real_copy2 = shutil.copy2

  def _flaky_copy2(src: Path, dst: Path) -> object:
    if Path(src) == bad_file:
      raise PermissionError("Permission denied")
    return real_copy2(src, dst)

  monkeypatch.setattr(shutil, "copy2", _flaky_copy2)
  _stub_external(monkeypatch, unignored_files=[bad_file, good_file])

  result = CliRunner().invoke(SAVE_CMD, [], obj={"layout": layout})
  assert result.exit_code == 0, result.output
  assert not (layout.root / "unsorted" / "etc" / "unreadable.conf").exists()
  assert (layout.root / "unsorted" / "etc" / "readable.conf").is_file()


def test_save_empty_user_omits_machine_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo", user="")
  seen_cmds = _stub_external(monkeypatch)

  result = CliRunner().invoke(SAVE_CMD, [], obj={"layout": layout})
  assert result.exit_code == 0, result.output
  assert all("-M" not in cmd for cmd in seen_cmds)


def test_save_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")
  sys_file = tmp_path / "cfg.conf"
  sys_file.write_text("v1\n", encoding="utf-8")
  monkeypatch.setattr(
    paths.RepoLayout,
    "system_to_repo",
    lambda self, p: self.files_dir / "etc" / p.name,
  )

  _stub_external(
    monkeypatch,
    cmd_responses={
      ("pacman", "-Qqen"): subprocess.CompletedProcess([], 0, stdout="b\na\n", stderr=""),
    },
    unignored_files=[sys_file],
  )

  runner_cli = CliRunner()
  assert runner_cli.invoke(SAVE_CMD, [], obj={"layout": layout}).exit_code == 0
  first_mod = (layout.modules_dir / "99-unsorted.py").read_text(encoding="utf-8")

  assert runner_cli.invoke(SAVE_CMD, [], obj={"layout": layout}).exit_code == 0
  second_mod = (layout.modules_dir / "99-unsorted.py").read_text(encoding="utf-8")
  assert first_mod == second_mod
