"""Adversarial tests for trued.commands.save."""

from __future__ import annotations

import builtins
import io
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands.save import save_cmd
from trued.lib import manifest, state
from trued.lib.layout import RepoLayout


def _mock_runtime_boundaries(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  *,
  installed_pkgs: list[str] | None = None,
  declared_pkgs: list[str] | None = None,
  enabled_sys_units: list[str] | None = None,
  enabled_usr_units: list[str] | None = None,
) -> None:
  monkeypatch.setattr(socket, "gethostname", lambda: "testhost")

  real_open = builtins.open

  def _open(file: object, *a: object, **kw: object) -> object:
    if str(file) == "/etc/pacman.conf":
      return io.StringIO("[core]\n")
    return real_open(file, *a, **kw)  # type: ignore[call-overload]

  monkeypatch.setattr(builtins, "open", _open)

  pkgs = installed_pkgs or []
  decl = declared_pkgs or []
  fake_handle = SimpleNamespace(
    register_syncdb=lambda *a: None,
    get_localdb=lambda: SimpleNamespace(
      pkgcache=[SimpleNamespace(name=p, reason=pyalpm.PKG_REASON_EXPLICIT) for p in pkgs]
    ),
    get_syncdbs=lambda: [SimpleNamespace(pkgcache=[SimpleNamespace(name=p) for p in pkgs])],
  )
  monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)

  sys_u = enabled_sys_units or []
  usr_u = enabled_usr_units or []

  def _fake_sub_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
    if "--global" in cmd:
      out = "\n".join(f"{u} enabled" for u in usr_u)
    else:
      out = "\n".join(f"{u} enabled" for u in sys_u)
    return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

  monkeypatch.setattr(subprocess, "run", _fake_sub_run)
  if decl:
    pass


class TestSaveCmd:
  def test_saves_modified_skips_frozen_missing_and_broken_symlinks(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    state.save_state(fake_repo)
    _mock_runtime_boundaries(tmp_path, monkeypatch)

    # 1. Modified unfrozen home file -> saved
    repo_mod = Path(fake_repo.home_dir) / ".bashrc"
    repo_mod.write_text("old\n", encoding="utf-8")
    sys_mod = Path(fake_repo.user_home) / ".bashrc"
    sys_mod.write_text("new\n", encoding="utf-8")

    # 2. Frozen home file -> NOT overwritten
    repo_frz = Path(fake_repo.home_dir) / ".frozen"
    repo_frz.write_text("keep-repo\n", encoding="utf-8")
    sys_frz = Path(fake_repo.user_home) / ".frozen"
    sys_frz.write_text("changed-sys\n", encoding="utf-8")

    # 3. Missing system path -> warned & skipped
    repo_miss = Path(fake_repo.home_dir) / ".missing_on_sys"
    repo_miss.write_text("x\n", encoding="utf-8")

    # 4. Broken symlink on system -> warned & skipped
    repo_brk = Path(fake_repo.home_dir) / ".broken"
    repo_brk.write_text("x\n", encoding="utf-8")
    sys_brk = Path(fake_repo.user_home) / ".broken"
    sys_brk.symlink_to(tmp_path / "nowhere")

    # 5. Unchanged file with non-default mode 0600 -> warns when --mode not passed
    repo_priv = Path(fake_repo.home_dir) / ".priv"
    repo_priv.write_text("secret\n", encoding="utf-8")
    sys_priv = Path(fake_repo.user_home) / ".priv"
    sys_priv.write_text("secret\n", encoding="utf-8")
    sys_priv.chmod(0o600)

    mf = manifest.Manifest(freeze=("home/.frozen",), modes={"home/.bashrc": "0600"})
    runner = CliRunner()
    res = runner.invoke(
      save_cmd,
      [],
      obj={"layout": fake_repo, "manifest": mf},
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert repo_mod.read_text(encoding="utf-8") == "new\n"
    assert repo_frz.read_text(encoding="utf-8") == "keep-repo\n"
    assert "Skipped missing system path" in res.output
    assert "Skipped broken symlink" in res.output
    assert "Mode mismatch" in res.output
    assert "Non-default mode 0600" in res.output
    assert "Saved 1 file(s)." in res.output
    assert state.load_state().home != set()

  def test_mode_and_unsorted_flags_and_dry_run(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    _mock_runtime_boundaries(
      tmp_path,
      monkeypatch,
      installed_pkgs=["htop", "neovim"],
      enabled_sys_units=["sshd.service"],
      enabled_usr_units=["pipewire.service"],
    )

    repo_priv = Path(fake_repo.home_dir) / ".key"
    repo_priv.write_text("k", encoding="utf-8")
    sys_priv = Path(fake_repo.user_home) / ".key"
    sys_priv.write_text("k2", encoding="utf-8")
    sys_priv.chmod(0o600)

    runner = CliRunner()
    # Dry run must not write manifest, repo file, or 99-unsorted.py
    res_dry = runner.invoke(
      save_cmd,
      ["--dry-run", "--mode", "--unsorted"],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res_dry.exit_code == 0
    assert repo_priv.read_text(encoding="utf-8") == "k"
    assert not (Path(fake_repo.modules_dir) / "99-unsorted.py").exists()
    assert not Path(fake_repo.manifest).exists()

    # Live run writes repo file, records mode, and writes 99-unsorted.py
    res = runner.invoke(
      save_cmd,
      ["--mode", "--unsorted"],
      obj={"layout": fake_repo, "manifest": manifest.Manifest()},
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert repo_priv.read_text(encoding="utf-8") == "k2"
    assert manifest.load_manifest(fake_repo).modes["home/.key"] == "0600"
    unsorted_file = Path(fake_repo.modules_dir) / "99-unsorted.py"
    assert unsorted_file.is_file()
    unsorted_text = unsorted_file.read_text(encoding="utf-8")
    assert '"htop"' in unsorted_text
    assert '"sshd.service"' in unsorted_text
    assert '"pipewire.service"' in unsorted_text
