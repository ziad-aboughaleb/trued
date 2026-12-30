"""Adversarial tests for trued.commands.apply."""

from __future__ import annotations

import builtins
import io
import socket
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands.apply import apply_cmd
from trued.lib import drift, manifest, state
from trued.lib.layout import RepoLayout


def _mock_apply_boundaries(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  *,
  installed_pkgs: list[str] | None = None,
  enabled_sys_units: list[str] | None = None,
  enabled_usr_units: list[str] | None = None,
) -> list[list[str]]:
  monkeypatch.setattr(socket, "gethostname", lambda: "applybox")

  real_open = builtins.open

  def _open(file: object, *a: object, **kw: object) -> object:
    if str(file) == "/etc/pacman.conf":
      return io.StringIO("[core]\n")
    return real_open(file, *a, **kw)  # type: ignore[call-overload]

  monkeypatch.setattr(builtins, "open", _open)

  pkgs = installed_pkgs or []
  fake_handle = SimpleNamespace(
    register_syncdb=lambda *a: None,
    get_localdb=lambda: SimpleNamespace(
      pkgcache=[SimpleNamespace(name=p, reason=pyalpm.PKG_REASON_EXPLICIT, files=[]) for p in pkgs]
    ),
    get_syncdbs=lambda: [SimpleNamespace(pkgcache=[SimpleNamespace(name=p) for p in [*pkgs, "git", "vim"]])],
  )
  monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)

  sys_u = enabled_sys_units or []
  usr_u = enabled_usr_units or []
  ran_cmds: list[list[str]] = []

  def _fake_sub_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
    ran_cmds.append(cmd)
    if "list-unit-files" in cmd:
      out = "\n".join(f"{u} enabled" for u in (usr_u if "--global" in cmd else sys_u))
      return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", _fake_sub_run)
  monkeypatch.setattr(drift, "get_drift", lambda *a, **kw: ())
  return ran_cmds


class TestApplyCmd:
  def test_up_to_date_exits_early(self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_apply_boundaries(tmp_path, monkeypatch)
    runner = CliRunner()
    res = runner.invoke(
      apply_cmd,
      [],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "System is up to date." in res.output

  def test_dry_run_previews_all_sections_without_mutating(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    ran_cmds = _mock_apply_boundaries(
      tmp_path,
      monkeypatch,
      installed_pkgs=["extra_pkg"],
      enabled_sys_units=["old.service"],
      enabled_usr_units=["old-usr.service"],
    )
    (Path(fake_repo.home_dir) / ".zshrc").write_text("z", encoding="utf-8")
    (Path(fake_repo.modules_dir) / "01.py").write_text(
      """
PACKAGES = ["git"]
SYSTEM_UNITS = ["sshd.service"]
USER_UNITS = ["pipewire.service"]
CHANGE_HOOKS = {"home/.zshrc": ["echo changed"]}
POST_HOOKS = ["echo post"]
""",
      encoding="utf-8",
    )

    runner = CliRunner()
    res = runner.invoke(
      apply_cmd,
      ["--dry-run"],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "Dry run complete; no changes applied." in res.output
    assert not (Path(fake_repo.user_home) / ".zshrc").exists()
    # Only systemctl list-unit-files queries ran; no install/remove/enable/disable/hook commands
    assert all("list-unit-files" in cmd for cmd in ran_cmds)

  def test_apply_yes_syncs_files_replaces_symlinks_sets_modes_runs_hooks_and_invokes_cleanup(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    ran_cmds = _mock_apply_boundaries(
      tmp_path,
      monkeypatch,
      installed_pkgs=["bloat"],
      enabled_sys_units=["bloat.service"],
      enabled_usr_units=["bloat-usr.service"],
    )

    # Repo home file -> user_home (replaces existing symlink on system!)
    repo_key = Path(fake_repo.home_dir) / ".ssh" / "id"
    repo_key.parent.mkdir(parents=True)
    repo_key.write_text("SECRET", encoding="utf-8")
    sys_key = Path(fake_repo.user_home) / ".ssh" / "id"
    sys_key.parent.mkdir(parents=True)
    sys_key.symlink_to("/tmp/elsewhere")

    (Path(fake_repo.modules_dir) / "01.py").write_text(
      """
PACKAGES = ["git"]
SYSTEM_UNITS = ["sshd.service"]
USER_UNITS = ["pipewire.service"]
CHANGE_HOOKS = {"home/.ssh/id": ["echo key_hook"]}
POST_HOOKS = ["echo post_hook"]
""",
      encoding="utf-8",
    )

    mf = manifest.Manifest(modes={"home/.ssh/id": "0600"})
    runner = CliRunner()
    res = runner.invoke(
      apply_cmd,
      ["--yes", "--now"],
      obj={"layout": fake_repo, "manifest": mf, "state": state.RepoState(fake_repo.root, set(), set(), set())},
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert sys_key.is_file() and not sys_key.is_symlink()
    assert sys_key.read_text(encoding="utf-8") == "SECRET"
    assert stat.S_IMODE(sys_key.stat().st_mode) == 0o600
    assert ["pacman", "-S", "--needed", "--noconfirm", "git"] in ran_cmds
    assert ["pacman", "-Rns", "--noconfirm", "bloat"] in ran_cmds
    assert ["systemctl", "enable", "--now", "sshd.service"] in ran_cmds
    assert ["systemctl", "--global", "enable", "pipewire.service"] in ran_cmds
    assert ["systemctl", "disable", "--now", "bloat.service"] in ran_cmds
    assert ["systemctl", "--global", "disable", "bloat-usr.service"] in ran_cmds
    assert ["sh", "-c", "echo key_hook"] in ran_cmds
    assert ["sh", "-c", "echo post_hook"] in ran_cmds
    assert "Applied changes." in res.output
    assert "No drift found." in res.output

  def test_declining_file_sync_skips_file_coupled_change_hooks(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    ran_cmds = _mock_apply_boundaries(tmp_path, monkeypatch)
    (Path(fake_repo.home_dir) / ".bashrc").write_text("new", encoding="utf-8")
    (Path(fake_repo.modules_dir) / "01.py").write_text(
      'CHANGE_HOOKS = {"home/.bashrc": ["echo should_not_run"]}\n',
      encoding="utf-8",
    )
    # Non-TTY stdin makes ui.confirm return False
    res = CliRunner().invoke(
      apply_cmd,
      [],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert not (Path(fake_repo.user_home) / ".bashrc").exists()
    assert ["sh", "-c", "echo should_not_run"] not in ran_cmds
