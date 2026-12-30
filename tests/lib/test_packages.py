"""Adversarial tests for trued.lib.packages."""

from __future__ import annotations

import builtins
import io
import shutil
import string
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib import packages
from trued.lib.errors import CommandError

_PKG_NAME = st.text(alphabet=string.ascii_lowercase + string.digits + "-_.", min_size=1, max_size=12)


def _mock_pacman_env(
  monkeypatch: pytest.MonkeyPatch,
  *,
  local_pkgs: list[tuple[str, int]],
  sync_pkgs: list[str],
  pacman_conf: str = "[options]\n[core]\n[extra]\n",
) -> list[str]:
  registered: list[str] = []
  real_open = builtins.open

  def _open(file: object, *args: object, **kwargs: object) -> object:
    if str(file) == "/etc/pacman.conf":
      return io.StringIO(pacman_conf)
    return real_open(file, *args, **kwargs)  # type: ignore[call-overload]

  class _FakeHandle:
    def __init__(self, root: str, dbpath: str) -> None:
      pass

    def register_syncdb(self, name: str, flags: int) -> None:
      registered.append(name)

    def get_localdb(self) -> object:
      return SimpleNamespace(pkgcache=[SimpleNamespace(name=n, reason=r) for n, r in local_pkgs])

    def get_syncdbs(self) -> list[object]:
      return [SimpleNamespace(pkgcache=[SimpleNamespace(name=n) for n in sync_pkgs])]

  monkeypatch.setattr(builtins, "open", _open)
  monkeypatch.setattr(pyalpm, "Handle", _FakeHandle)
  return registered


class TestSplitPackages:
  def test_splits_deduplicates_and_sorts(self) -> None:
    native, aur = packages.split_packages(["vim", "aur:yay", "git", "vim", "aur:paru", "aur:yay"])
    assert native == ["git", "vim"]
    assert aur == ["paru", "yay"]

  def test_empty_input(self) -> None:
    assert packages.split_packages([]) == ([], [])

  @given(
    natives=st.lists(_PKG_NAME, max_size=10),
    aurs=st.lists(_PKG_NAME, max_size=10),
  )
  @settings(max_examples=40)
  def test_split_packages_round_trip_property(self, natives: list[str], aurs: list[str]) -> None:
    combined = [*natives, *(f"aur:{a}" for a in aurs)]
    got_native, got_aur = packages.split_packages(combined)
    assert got_native == sorted(set(natives))
    assert got_aur == sorted(set(aurs))


class TestPackageQueries:
  def test_list_installed_missing_and_extra(self, monkeypatch: pytest.MonkeyPatch) -> None:
    registered = _mock_pacman_env(
      monkeypatch,
      local_pkgs=[
        ("base", pyalpm.PKG_REASON_EXPLICIT),
        ("paru", pyalpm.PKG_REASON_EXPLICIT),
        ("glibc", pyalpm.PKG_REASON_DEPEND),
      ],
      sync_pkgs=["base", "git", "glibc"],
    )
    assert packages.list_installed() == {"base", "aur:paru"}
    assert registered == ["core", "extra"]
    assert packages.list_missing(["base", "git", "aur:paru", "aur:yay"]) == (["git"], ["yay"])
    assert packages.list_extra(["base"]) == ["aur:paru"]

  def test_list_installed_raises_command_error_on_missing_conf_or_pyalpm_error(
    self, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: (_ for _ in ()).throw(pyalpm.error("db fail")))
    with pytest.raises(CommandError, match="Failed to read pacman database"):
      packages.list_installed()

    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: SimpleNamespace(register_syncdb=lambda *a: None))
    real_open = builtins.open
    monkeypatch.setattr(
      builtins,
      "open",
      lambda file, *a, **kw: (
        (_ for _ in ()).throw(OSError("no conf")) if str(file) == "/etc/pacman.conf" else real_open(file, *a, **kw)
      ),
    )
    with pytest.raises(CommandError, match="Failed to read /etc/pacman.conf"):
      packages.list_installed()


class TestInstallAndRemove:
  def test_install_noop_when_nothing_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_pacman_env(monkeypatch, local_pkgs=[("git", pyalpm.PKG_REASON_EXPLICIT)], sync_pkgs=["git"])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not run")))
    packages.install(["git"])

  @pytest.mark.parametrize(
    "bad_aur",
    [
      pytest.param("aur:", id="empty_aur_name"),
      pytest.param("aur:../evil", id="dotdot_traversal"),
      pytest.param("aur:foo..bar", id="embedded_dotdot"),
      pytest.param("aur:-badflag", id="leading_dash"),
      pytest.param("aur:pkg;rm -rf /", id="shell_metachar"),
    ],
  )
  def test_install_rejects_malicious_aur_package_names(self, monkeypatch: pytest.MonkeyPatch, bad_aur: str) -> None:
    _mock_pacman_env(monkeypatch, local_pkgs=[], sync_pkgs=[])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not run")))
    with pytest.raises(CommandError, match="Invalid AUR package name"):
      packages.install(["git", bad_aur])

  def test_install_native_and_aur_dry_run_and_missing_tools(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    _mock_pacman_env(monkeypatch, local_pkgs=[], sync_pkgs=["git"])
    monkeypatch.setattr(shutil, "which", lambda cmd: None if cmd == "makechrootpkg" else f"/usr/bin/{cmd}")

    ran: list[list[str]] = []
    monkeypatch.setattr(
      subprocess,
      "run",
      lambda cmd, **kw: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""),
    )

    with pytest.raises(CommandError, match="Missing AUR build dependencies: devtools"):
      packages.install(["git", "aur:paru"], chroot_dir=str(tmp_path / "chroot"), dry_run=True)

    # With all tools present, dry_run=True prints steps without executing subprocess.run
    monkeypatch.setattr(shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    packages.install(["git", "aur:paru"], chroot_dir=str(tmp_path / "chroot"), dry_run=True)
    assert ran == []

  def test_install_aur_full_build_flow_and_missing_artifact_error(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_system_identity: None
  ) -> None:
    _mock_pacman_env(monkeypatch, local_pkgs=[], sync_pkgs=["git"])
    monkeypatch.setattr(shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    chroot_dir = tmp_path / "chroot"
    (chroot_dir / "root").mkdir(parents=True)

    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      calls.append(cmd)
      if cmd[0] == "git" and cmd[1] == "clone":
        build_dir = Path(cmd[-1])
        build_dir.mkdir(parents=True, exist_ok=True)
        (build_dir / "paru-1.0-1-x86_64.pkg.tar.zst").write_bytes(b"pkg")
        (build_dir / "paru-1.0-1-x86_64.pkg.tar.zst.sig").write_bytes(b"sig")
      return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    packages.install(["git", "aur:paru"], chroot_dir=str(chroot_dir), user="alice")

    assert calls[0] == ["pacman", "-S", "--needed", "--noconfirm", "git"]
    assert calls[1] == ["arch-nspawn", str(chroot_dir / "root"), "pacman", "-Syu", "--noconfirm"]
    assert calls[2][0:2] == ["git", "clone"]
    assert calls[3][:4] == ["makechrootpkg", "-c", "-r", str(chroot_dir)]
    assert calls[4][0:4] == ["pacman", "-U", "--needed", "--noconfirm"]
    assert calls[4][4].endswith("paru-1.0-1-x86_64.pkg.tar.zst")
    assert len(calls[4]) == 5  # .sig must be excluded

    # Missing artifact raises CommandError
    def _no_artifact_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      if cmd[0] == "git" and cmd[1] == "clone":
        Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
      return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _no_artifact_run)
    with pytest.raises(CommandError, match="no package archive produced"):
      packages.install(["aur:paru"], chroot_dir=str(chroot_dir))

  def test_remove_strips_aur_prefix_and_skips_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
      subprocess,
      "run",
      lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    packages.remove(["", "   "])
    assert calls == []

    packages.remove(["aur:yay", "htop", "aur:yay"])
    assert calls == [["pacman", "-Rns", "--noconfirm", "htop", "yay"]]
