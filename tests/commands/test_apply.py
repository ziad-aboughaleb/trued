"""Adversarial tests for trued.commands.apply."""

from __future__ import annotations

import json
import os
import pwd
import socket
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands import apply as _mod
from trued.common import layout as _paths_mod
from trued.core import state as _state_mod

CONTRACT = SimpleNamespace(
  apply_cmd=_mod.apply_cmd,
  RepoLayout=_paths_mod.RepoLayout,
)


def _setup_apply_boundaries(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  *,
  recorded_cmds: list[list[str]] | None = None,
) -> tuple[_paths_mod.RepoLayout, Path, Path]:
  repo = tmp_path / "repo"
  fake_home = tmp_path / "home"
  sys_root = tmp_path / "sys"
  state_dir = tmp_path / "var_lib_trued"
  for d in (repo / "files", repo / "home", repo / "modules", fake_home, sys_root, state_dir):
    d.mkdir(parents=True)

  state_file = state_dir / "state.json"
  state_file.write_text(json.dumps({"repo_path": str(repo), "files": [], "home": [], "drift": []}))
  monkeypatch.setattr(_state_mod, "STATE_DIR", state_dir)
  monkeypatch.setattr(_state_mod, "STATE_FILE", state_file)
  monkeypatch.setenv("HOME", str(fake_home))

  # Stub OS privilege / user / sysfs / process / pacman boundaries
  monkeypatch.setattr(os, "chown", lambda *_a: None)
  monkeypatch.setattr(os, "lchown", lambda *_a: None)
  monkeypatch.setattr(
    pwd,
    "getpwnam",
    lambda name: SimpleNamespace(pw_dir=str(fake_home), pw_uid=1000, pw_gid=1000, pw_name=name),
  )
  monkeypatch.setattr(socket, "gethostname", lambda: "testbox")

  orig_read_text = Path.read_text
  orig_iterdir = Path.iterdir

  def fake_read_text(self: Path, encoding: str = "utf-8", errors: str | None = None) -> str:
    s = str(self)
    if s == "/proc/cpuinfo":
      return "vendor_id : AuthenticAMD\n"
    if s == "/sys/class/dmi/id/chassis_type":
      return "3\n"
    if s.startswith("/sys/class/"):
      raise FileNotFoundError(s)
    return orig_read_text(self, encoding=encoding, errors=errors)

  def fake_iterdir(self: Path):
    if str(self) in ("/sys/class/drm", "/sys/class/power_supply"):
      return iter(())
    return orig_iterdir(self)

  monkeypatch.setattr(Path, "read_text", fake_read_text)
  monkeypatch.setattr(Path, "iterdir", fake_iterdir)

  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache: list[object] = []

  class FakeHandle:
    def __init__(self, _root: str, _dbpath: str) -> None:
      pass

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)

  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if recorded_cmds is not None:
      recorded_cmds.append(cmd)
    if cmd[:2] == ["pacman", "-Qqen"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="already-pkg\n", stderr="")
    if cmd[:2] == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    if "list-unit-files" in cmd:
      return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)
  return CONTRACT.RepoLayout(root=repo, user=""), fake_home, sys_root


def test_apply_dry_run_makes_zero_fs_or_command_mutations(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  cmds: list[list[str]] = []
  layout, fake_home, sys_root = _setup_apply_boundaries(tmp_path, monkeypatch, recorded_cmds=cmds)

  sys_target = sys_root / "app.conf"
  repo_sys = layout.files_dir / sys_target.relative_to("/")
  repo_sys.parent.mkdir(parents=True)
  repo_sys.write_text("config\n")

  repo_dot = layout.home_dir / ".zshrc"
  repo_dot.write_text("zsh\n")

  (layout.modules_dir / "base.py").write_text(
    f"""
PACKAGES = ["new-pkg"]
SYSTEM_UNITS = ["sshd.service"]
CHANGE_HOOKS = {{{str(sys_target)!r}: ["echo changed"]}}
POST_HOOKS = ["echo post"]
"""
  )

  res = CliRunner().invoke(CONTRACT.apply_cmd, ["--dry-run"], obj={"layout": layout})
  assert res.exit_code == 0
  assert not sys_target.exists()
  assert not (fake_home / ".zshrc").exists()
  # Only read-only queries (pacman -Q / systemctl list-unit-files) ran
  assert not any("pacman" in c and "-S" in c for c in cmds)
  assert not any("enable" in c for c in cmds)
  assert not any(c[0] == "sh" for c in cmds)


def test_apply_enforces_files_symlinks_nosync_packages_units_and_hooks(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  cmds: list[list[str]] = []
  layout, fake_home, sys_root = _setup_apply_boundaries(tmp_path, monkeypatch, recorded_cmds=cmds)

  # 1. Normal system file with custom mode 0600
  sys_secret = sys_root / "0600.secret"  # note target name is secret
  real_secret_target = sys_root / "secret"
  repo_secret = layout.files_dir / sys_secret.relative_to("/")
  repo_secret.parent.mkdir(parents=True)
  repo_secret.write_text("top-secret")

  # 2. No-sync system file: ns. is strictly a save flag; apply always overwrites when differing
  ns_target = sys_root / "local.conf"
  repo_ns = layout.files_dir / ns_target.relative_to("/").with_name("ns.local.conf")
  repo_ns.write_text("initial")

  # 3. Symlink in repo/files/
  sys_link = sys_root / "sys_link"
  repo_link = layout.files_dir / sys_link.relative_to("/")
  repo_link.symlink_to("/some/target")

  # 4. Normal home file (symlinked) and ns. home file (copied)
  repo_dot = layout.home_dir / ".bashrc"
  repo_dot.write_text("export A=1\n")
  repo_home_ns = layout.home_dir / "ns.0600.local.env"
  repo_home_ns.write_text("LOCAL=1\n")

  (layout.modules_dir / "00-main.py").write_text(
    f"""
PACKAGES = ["already-pkg", "ripgrep"]
SYSTEM_UNITS = ["sshd.service"]
USER_UNITS = ["pipewire.service"]
CHANGE_HOOKS = {{{str(real_secret_target)!r}: ["echo reload-secret"]}}
POST_HOOKS = ["echo done"]
"""
  )

  res = CliRunner().invoke(CONTRACT.apply_cmd, ["-y"], obj={"layout": layout})
  assert res.exit_code == 0

  assert real_secret_target.read_text() == "top-secret"
  assert stat.S_IMODE(real_secret_target.stat().st_mode) == 0o600
  assert ns_target.read_text() == "initial"
  assert sys_link.is_symlink() and sys_link.readlink() == Path("/some/target")

  home_dot = fake_home / ".bashrc"
  assert home_dot.is_symlink() and home_dot.readlink() == repo_dot
  home_ns = fake_home / "local.env"
  assert not home_ns.is_symlink() and home_ns.read_text() == "LOCAL=1\n"
  assert stat.S_IMODE(home_ns.stat().st_mode) == 0o600

  assert ["pacman", "-S", "--needed", "--noconfirm", "ripgrep"] in cmds
  assert ["systemctl", "enable", "sshd.service"] in cmds
  assert ["systemctl", "enable", "pipewire.service"] in cmds
  assert ["sh", "-c", "echo reload-secret"] in cmds
  assert ["sh", "-c", "echo done"] in cmds

  # Second run: modify ns_target on disk -> apply overwrites it back to repo copy; secret hook must NOT fire
  cmds.clear()
  ns_target.write_text("user-modified")
  res2 = CliRunner().invoke(CONTRACT.apply_cmd, ["-y"], obj={"layout": layout})
  assert res2.exit_code == 0
  assert ns_target.read_text() == "initial"
  assert ["sh", "-c", "echo reload-secret"] not in cmds


def test_apply_home_symlink_does_not_falsely_trigger_change_hook_when_already_synced(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """An already-symlinked home file matching repo must not fire its CHANGE_HOOK on subsequent apply."""
  cmds: list[list[str]] = []
  layout, fake_home, _ = _setup_apply_boundaries(tmp_path, monkeypatch, recorded_cmds=cmds)

  repo_dot = layout.home_dir / ".zshrc"
  repo_dot.write_text("export Z=1\n")
  disk_dot = fake_home / ".zshrc"
  disk_dot.symlink_to(repo_dot)

  (layout.modules_dir / "hooks.py").write_text(f"CHANGE_HOOKS = {{{str(disk_dot)!r}: ['echo home-changed']}}\n")

  res = CliRunner().invoke(CONTRACT.apply_cmd, [], obj={"layout": layout})
  assert res.exit_code == 0
  assert ["sh", "-c", "echo home-changed"] not in cmds


def test_apply_continues_when_one_file_raises_os_error(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, fake_home, sys_root = _setup_apply_boundaries(tmp_path, monkeypatch)

  # Target on disk is an existing directory where repo wants a symlink -> unlink raises IsADirectoryError
  conflict = fake_home / "conflict"
  conflict.mkdir()
  (layout.home_dir / "conflict").write_text("x")

  ok_file = sys_root / "ok.conf"
  repo_ok = layout.files_dir / ok_file.relative_to("/")
  repo_ok.parent.mkdir(parents=True)
  repo_ok.write_text("fine")

  res = CliRunner().invoke(CONTRACT.apply_cmd, ["-y"], obj={"layout": layout})
  assert res.exit_code == 0
  assert ok_file.read_text() == "fine"


def test_apply_prompts_and_aborts_without_yes_flag(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  cmds: list[list[str]] = []
  layout, _, _ = _setup_apply_boundaries(tmp_path, monkeypatch, recorded_cmds=cmds)
  (layout.modules_dir / "00-main.py").write_text('PACKAGES = ["already-pkg", "ripgrep"]\n')

  # Non-interactive stdin -> ui.confirm returns False -> aborts before mutating
  res = CliRunner().invoke(CONTRACT.apply_cmd, [], obj={"layout": layout})
  assert res.exit_code == 0
  assert "Aborted." in res.output
  assert not any(c[:2] == ["pacman", "-S"] for c in cmds)


def test_apply_removes_undeclared_packages_and_disables_undeclared_units_with_yes(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  cmds: list[list[str]] = []
  layout, _, _ = _setup_apply_boundaries(tmp_path, monkeypatch, recorded_cmds=cmds)

  orig_run = subprocess.run

  def fake_run_with_extra_unit(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    cmds.append(cmd)
    if cmd[:2] == ["pacman", "-Qqen"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="keep-pkg\nextra-pkg\n", stderr="")
    if cmd[:2] == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="extra-aur\n", stderr="")
    if "list-unit-files" in cmd and "--user" not in cmd:
      return subprocess.CompletedProcess(cmd, 0, stdout="extra.service enabled\n", stderr="")
    if "list-unit-files" in cmd and "--user" in cmd:
      return subprocess.CompletedProcess(cmd, 0, stdout="extra-user.service enabled\n", stderr="")
    return orig_run(cmd, **_kwargs)

  monkeypatch.setattr(subprocess, "run", fake_run_with_extra_unit)
  (layout.modules_dir / "00-main.py").write_text('PACKAGES = ["keep-pkg"]\nSYSTEM_UNITS = []\nUSER_UNITS = []\n')

  res = CliRunner().invoke(CONTRACT.apply_cmd, ["-y"], obj={"layout": layout})
  assert res.exit_code == 0
  assert ["pacman", "-Rns", "--noconfirm", "extra-aur", "extra-pkg"] in cmds
  assert ["systemctl", "disable", "extra.service"] in cmds
