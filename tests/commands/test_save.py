"""Adversarial tests for trued.commands.save."""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands import save as _mod
from trued.common import ignores as _ignores_mod
from trued.common import layout as _paths_mod
from trued.common import system as _sys_mod
from trued.core import modules as _modules_mod

CONTRACT = SimpleNamespace(
  save_cmd=_mod.save_cmd,
  RepoLayout=_paths_mod.RepoLayout,
  load_modules=_modules_mod.load_modules,
  detect_facts=_sys_mod.detect_facts,
)


def _setup_save_boundaries(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  *,
  installed_native: str = "",
  installed_aur: str = "",
  pacman_files: list[str] | None = None,
  sys_units: str = "",
  user_units: str = "",
) -> tuple[_paths_mod.RepoLayout, Path, Path]:
  repo = tmp_path / "repo"
  fake_home = tmp_path / "home"
  fake_root = tmp_path / "fake_root"
  for d in (repo / "files", repo / "home", repo / "modules", fake_home, fake_root):
    d.mkdir(parents=True)
  monkeypatch.setenv("HOME", str(fake_home))
  monkeypatch.setenv("USER", "alice")
  monkeypatch.delenv("SUDO_USER", raising=False)
  import pwd

  monkeypatch.setattr(
    pwd,
    "getpwnam",
    lambda name: SimpleNamespace(pw_dir=str(fake_home), pw_uid=1000, pw_gid=1000, pw_name=name),
  )

  monkeypatch.setattr(socket, "gethostname", lambda: "savebox")
  orig_read_text = Path.read_text
  orig_iterdir = Path.iterdir

  def fake_read_text(self: Path, encoding: str = "utf-8", errors: str | None = None) -> str:
    s = str(self)
    if s == "/proc/cpuinfo":
      return "vendor_id : GenuineIntel\n"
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

  pkg_files = [(p.lstrip("/"), 10, 0o644) for p in (pacman_files or [])]

  class FakePkg:
    def __init__(self) -> None:
      self.files = pkg_files

  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache = [FakePkg()] if pkg_files else []

  class FakeHandle:
    def __init__(self, _root: str, _dbpath: str) -> None:
      pass

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)

  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if cmd == ["pacman", "-Qqen"]:
      return subprocess.CompletedProcess(cmd, 0, stdout=installed_native, stderr="")
    if cmd == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, 0, stdout=installed_aur, stderr="")
    if "list-unit-files" in cmd:
      out = user_units if "--user" in cmd else sys_units
      return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)

  orig_scandir = os.scandir

  def fake_scandir(path: str | os.PathLike[str] = "."):
    if os.fspath(path) == "/":
      return orig_scandir(fake_root)
    return orig_scandir(path)

  monkeypatch.setattr(os, "scandir", fake_scandir)
  monkeypatch.setattr(_ignores_mod, "get_ignore_patterns", lambda: (r".*\.ignored$",))
  return CONTRACT.RepoLayout(root=repo, user="alice"), fake_home, fake_root


def test_save_dry_run_makes_zero_repo_changes(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  layout, _, fake_root = _setup_save_boundaries(
    tmp_path,
    monkeypatch,
    installed_native="htop\n",
    sys_units="sshd.service enabled\n",
  )
  untracked = fake_root / "new_untracked.conf"
  untracked.write_text("untracked")

  res = CliRunner().invoke(CONTRACT.save_cmd, ["--dry-run"], obj={"layout": layout})
  assert res.exit_code == 0
  assert not (layout.modules_dir / "99-unsorted.py").exists()
  assert not (layout.root / "unsorted").exists()


def test_save_captures_drift_packages_units_updated_files_and_untracked(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  sys_dir = tmp_path / "sys_managed"
  sys_dir.mkdir()
  managed_disk = sys_dir / "app.conf"
  managed_disk.write_text("updated-on-disk")
  ns_disk = sys_dir / "secret.conf"
  ns_disk.write_text("changed-secret")

  layout, _, fake_root = _setup_save_boundaries(
    tmp_path,
    monkeypatch,
    installed_native="git\nneovim\n",
    installed_aur="paru\n",
    pacman_files=[],
    sys_units="sshd.service enabled\nbluetooth.service enabled\n",
    user_units="pipewire.service enabled\n",
  )
  (layout.modules_dir / "01-base.py").write_text("PACKAGES = ['git']\nSYSTEM_UNITS = ['sshd.service']\n")

  # Declared managed file (out of sync) and ns. file (must NOT be updated)
  repo_app = layout.files_dir / managed_disk.relative_to("/")
  repo_app.parent.mkdir(parents=True)
  repo_app.write_text("stale-in-repo")

  repo_ns = layout.files_dir / ns_disk.relative_to("/").with_name("ns.secret.conf")
  repo_ns.write_text("original-in-repo")

  # Untracked file, ns.-counterpart in unsorted/, ignored file, and symlink under fake_root
  untracked = fake_root / "custom.conf"
  untracked.write_text("café 🚀")
  unsorted_ns_disk = fake_root / "local_only.conf"
  unsorted_ns_disk.write_text("disk-local-only")
  unsorted_ns_repo = layout.root / "unsorted" / unsorted_ns_disk.relative_to("/").with_name("ns.local_only.conf")
  unsorted_ns_repo.parent.mkdir(parents=True)
  unsorted_ns_repo.write_text("repo-local-only")
  ignored = fake_root / "skip.ignored"
  ignored.write_text("ignored")
  untracked_link = fake_root / "stray_link"
  untracked_link.symlink_to("/dev/null")

  res = CliRunner().invoke(CONTRACT.save_cmd, [], obj={"layout": layout})
  assert res.exit_code == 0

  # 99-unsorted.py generated and valid
  unsorted_mod = layout.modules_dir / "99-unsorted.py"
  assert unsorted_mod.is_file()
  reloaded = CONTRACT.load_modules(layout, CONTRACT.detect_facts())
  assert set(reloaded.packages) == {"git", "neovim", "aur:paru"}
  assert set(reloaded.system_units) == {"sshd.service", "bluetooth.service"}
  assert reloaded.user_units == ["pipewire.service"]

  # Updated out-of-sync file, untouched ns. file (neither updated in files/ nor copied to unsorted/)
  assert repo_app.read_text() == "updated-on-disk"
  assert repo_ns.read_text() == "original-in-repo"
  assert not (layout.root / "unsorted" / ns_disk.relative_to("/")).exists()

  # Untracked file saved to unsorted/; unsorted/ ns. counterpart, symlink, and ignored skipped
  saved_untracked = layout.root / "unsorted" / untracked.relative_to("/")
  assert saved_untracked.read_text() == "café 🚀"
  assert unsorted_ns_repo.read_text() == "repo-local-only"
  assert not (layout.root / "unsorted" / unsorted_ns_disk.relative_to("/")).exists()
  assert not (layout.root / "unsorted" / ignored.relative_to("/")).exists()
  assert not (layout.root / "unsorted" / untracked_link.relative_to("/")).exists()


def test_save_preserves_escaped_systemd_unit_names_in_generated_module(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """Systemd unit names containing backslashes (e.g. mnt-my\\x2ddrive.mount) must remain valid and exact."""
  escaped_unit = r"mnt-my\x2ddrive.mount"
  layout, _, _ = _setup_save_boundaries(
    tmp_path,
    monkeypatch,
    sys_units=f"{escaped_unit} enabled\n",
  )

  res = CliRunner().invoke(CONTRACT.save_cmd, [], obj={"layout": layout})
  assert res.exit_code == 0
  reloaded = CONTRACT.load_modules(layout, CONTRACT.detect_facts())
  assert reloaded.system_units == [escaped_unit]


def test_save_handles_untracked_file_under_custom_home_without_crashing(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """If fast_scan('/') encounters a file inside layout.home_path, save must not crash with ValueError."""
  layout, _, fake_root = _setup_save_boundaries(tmp_path, monkeypatch)
  # Put a symlink inside fake_root pointing or place fake_home directly under fake_root
  custom_home = fake_root / "custom_user_home"
  custom_home.mkdir()
  (custom_home / ".bashrc").write_text("hi")
  monkeypatch.setenv("HOME", str(custom_home))
  layout_custom = CONTRACT.RepoLayout(root=layout.root, user="")

  res = CliRunner().invoke(CONTRACT.save_cmd, [], obj={"layout": layout_custom})
  assert res.exit_code == 0, f"Unexpected crash: {res.exception!r}"


def test_save_preserves_existing_unsorted_items_on_incremental_drift(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  """Incremental save runs must merge new drift into 99-unsorted.py instead of overwriting prior sections."""
  layout, _, _ = _setup_save_boundaries(
    tmp_path,
    monkeypatch,
    installed_native="htop\n",
    sys_units="",
  )

  # Run 1: only package drift
  res1 = CliRunner().invoke(CONTRACT.save_cmd, [], obj={"layout": layout})
  assert res1.exit_code == 0

  # Run 2: introduce system unit drift (packages are already in 99-unsorted.py)
  orig_run = subprocess.run

  def fake_run_with_unit(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if "list-unit-files" in cmd and "--user" not in cmd:
      return subprocess.CompletedProcess(cmd, 0, stdout="sshd.service enabled\n", stderr="")
    return orig_run(cmd, **_kwargs)

  monkeypatch.setattr(subprocess, "run", fake_run_with_unit)

  res2 = CliRunner().invoke(CONTRACT.save_cmd, [], obj={"layout": layout})
  assert res2.exit_code == 0

  reloaded = CONTRACT.load_modules(layout, CONTRACT.detect_facts())
  assert reloaded.packages == ["htop"]
  assert reloaded.system_units == ["sshd.service"]
