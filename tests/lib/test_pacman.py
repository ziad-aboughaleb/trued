"""Adversarial tests for trued.lib.pacman."""

from __future__ import annotations

import io
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
import zstandard

from trued.lib import pacman
from trued.lib.errors import CommandError


def _make_pkg_tar_zst(archive_path: Path, members: dict[str, bytes]) -> None:
  tar_buf = io.BytesIO()
  with tarfile.open(fileobj=tar_buf, mode="w") as tf:
    for rel, payload in members.items():
      info = tarfile.TarInfo(name=rel)
      info.size = len(payload)
      tf.addfile(info, io.BytesIO(payload))
  cctx = zstandard.ZstdCompressor()
  archive_path.write_bytes(cctx.compress(tar_buf.getvalue()))


def _make_pkg_tar_gz(archive_path: Path, members: dict[str, bytes]) -> None:
  with tarfile.open(archive_path, mode="w:gz") as tf:
    for rel, payload in members.items():
      info = tarfile.TarInfo(name=rel)
      info.size = len(payload)
      tf.addfile(info, io.BytesIO(payload))


class TestRestoreFromPacman:
  def test_raises_when_no_package_owns_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_handle = SimpleNamespace(
      get_localdb=lambda: SimpleNamespace(
        pkgcache=[SimpleNamespace(name="bash", version="5.2-1", files=[("usr/bin/bash", 1, 0)])]
      )
    )
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)
    with pytest.raises(CommandError, match="no pacman package owns"):
      pacman.restore_from_pacman("/etc/nonexistent")

  def test_dry_run_returns_owner_without_touching_cache_or_network(self, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_handle = SimpleNamespace(
      get_localdb=lambda: SimpleNamespace(
        pkgcache=[SimpleNamespace(name="pacman", version="7.0-1", files=[("etc/pacman.conf", 1, 0)])]
      )
    )
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)
    monkeypatch.setattr(
      subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no download in dry_run"))
    )
    assert pacman.restore_from_pacman("/etc/pacman.conf", dry_run=True) == "pacman"

  def test_restores_from_cached_zst_archive_ignoring_sig(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sys_root = tmp_path / "root"
    cache_dir = tmp_path / "cache"
    sys_root.mkdir()
    cache_dir.mkdir()
    monkeypatch.setattr(pacman, "_PACMAN_ROOT", str(sys_root))
    monkeypatch.setattr(pacman, "_PACMAN_CACHE", str(cache_dir))

    (cache_dir / "foo-1.0-1-x86_64.pkg.tar.zst.sig").write_bytes(b"sig")
    _make_pkg_tar_zst(
      cache_dir / "foo-1.0-1-x86_64.pkg.tar.zst",
      {"etc/foo.conf": b"restored=1\n"},
    )

    fake_handle = SimpleNamespace(
      get_localdb=lambda: SimpleNamespace(
        pkgcache=[SimpleNamespace(name="foo", version="1.0-1", files=[("etc/foo.conf", 11, 0)])]
      )
    )
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)

    assert pacman.restore_from_pacman("/etc/foo.conf") == "foo"
    assert (sys_root / "etc" / "foo.conf").read_bytes() == b"restored=1\n"

  def test_cache_miss_downloads_and_restores_non_zst_archive(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    sys_root = tmp_path / "root"
    cache_dir = tmp_path / "cache"
    sys_root.mkdir()
    cache_dir.mkdir()
    monkeypatch.setattr(pacman, "_PACMAN_ROOT", str(sys_root))
    monkeypatch.setattr(pacman, "_PACMAN_CACHE", str(cache_dir))

    fake_handle = SimpleNamespace(
      get_localdb=lambda: SimpleNamespace(
        pkgcache=[SimpleNamespace(name="bar", version="2.0-1", files=[("etc/bar.conf", 5, 0)])]
      )
    )
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)

    def _fake_download(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      assert cmd == ["pacman", "-Sw", "--noconfirm", "bar"]
      _make_pkg_tar_gz(cache_dir / "bar-2.0-1-x86_64.pkg.tar.gz", {"etc/bar.conf": b"bar=2"})
      return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _fake_download)
    assert pacman.restore_from_pacman("/etc/bar.conf") == "bar"
    assert (sys_root / "etc" / "bar.conf").read_bytes() == b"bar=2"

  def test_raises_when_cache_still_missing_or_member_absent(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    sys_root = tmp_path / "root"
    cache_dir = tmp_path / "cache"
    sys_root.mkdir()
    cache_dir.mkdir()
    monkeypatch.setattr(pacman, "_PACMAN_ROOT", str(sys_root))
    monkeypatch.setattr(pacman, "_PACMAN_CACHE", str(cache_dir))

    fake_handle = SimpleNamespace(
      get_localdb=lambda: SimpleNamespace(
        pkgcache=[SimpleNamespace(name="baz", version="1.0-1", files=[("etc/baz.conf", 5, 0)])]
      )
    )
    monkeypatch.setattr(pyalpm, "Handle", lambda r, d: fake_handle)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))

    with pytest.raises(CommandError, match="cached archive missing"):
      pacman.restore_from_pacman("/etc/baz.conf")

    # Archive exists but lacks requested member
    _make_pkg_tar_zst(cache_dir / "baz-1.0-1-x86_64.pkg.tar.zst", {"etc/other.conf": b"x"})
    with pytest.raises(CommandError, match="not found in"):
      pacman.restore_from_pacman("/etc/baz.conf")
