"""Adversarial tests for trued.commands.cleanup."""

from __future__ import annotations

import builtins
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import pyalpm
import pytest
from click.testing import CliRunner

from trued.commands.cleanup import cleanup_cmd
from trued.lib import drift, manifest, pacman, state
from trued.lib.layout import RepoLayout


class TestCleanupCmd:
  def test_no_drift_reports_clean(self, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=[])),
    )
    monkeypatch.setattr(drift, "get_system_tree", lambda root="/", exclude=(): set())

    res = CliRunner().invoke(
      cleanup_cmd,
      [],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "No drift found." in res.output

  def test_dry_run_previews_restore_warn_and_delete_without_mutating(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(drift, "RUNTIME_DIRS", tuple(d for d in drift.RUNTIME_DIRS if d != "/tmp"))
    drift_file = tmp_path / "drift" / "orphan.conf"
    drift_file.parent.mkdir(parents=True)
    drift_file.write_text("x", encoding="utf-8")

    home_unmanaged = Path(fake_repo.user_home) / ".unmanaged"
    home_unmanaged.write_text("u", encoding="utf-8")

    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(
        get_localdb=lambda: SimpleNamespace(
          pkgcache=[SimpleNamespace(name="pkg1", version="1.0-1", files=[("etc/pac.conf", 1, 0)])]
        )
      ),
    )

    def _fake_tree(root: str = "/", exclude: tuple[str, ...] = ()) -> set[str]:
      if root == "/":
        return {str(drift_file), str(drift_file.parent), "/etc/pac.conf"}
      return set()

    monkeypatch.setattr(drift, "get_system_tree", _fake_tree)

    res = CliRunner().invoke(
      cleanup_cmd,
      ["--dry-run"],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(ignore=(str(home_unmanaged),)),
        "state": state.RepoState(fake_repo.root, set(), set(), {"/etc/pac.conf", str(home_unmanaged)}),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "Restore from pacman" in res.output
    assert "Unmanaged paths" in res.output
    assert "Delete drift" in res.output
    assert "Dry run complete; no changes applied." in res.output
    assert drift_file.exists()

  def test_only_unmanaged_warnings_does_not_prompt_or_delete(
    self, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=[])),
    )
    monkeypatch.setattr(drift, "get_system_tree", lambda root="/", exclude=(): set())

    res = CliRunner().invoke(
      cleanup_cmd,
      [],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), {"/etc/ignored.conf"}),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "No paths to restore or delete." in res.output

  def test_deletes_drift_prunes_empty_parent_dirs_and_restores_pacman_file(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(drift, "RUNTIME_DIRS", tuple(d for d in drift.RUNTIME_DIRS if d != "/tmp"))
    sys_root = tmp_path / "sysroot"
    cache_dir = tmp_path / "cache"
    (sys_root / "etc").mkdir(parents=True)
    cache_dir.mkdir()
    monkeypatch.setattr(pacman, "_PACMAN_ROOT", str(sys_root))
    monkeypatch.setattr(pacman, "_PACMAN_CACHE", str(cache_dir))

    # Build real .pkg.tar.zst for restore
    import tarfile

    import zstandard

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tf:
      payload = b"restored"
      info = tarfile.TarInfo(name="etc/pac.conf")
      info.size = len(payload)
      tf.addfile(info, io.BytesIO(payload))
    (cache_dir / "pkg1-1.0-1-x86_64.pkg.tar.zst").write_bytes(zstandard.ZstdCompressor().compress(tar_buf.getvalue()))

    # Real drifted nested file + empty parent dir under tmp_path
    nested_dir = tmp_path / "drifted_dir" / "sub"
    nested_dir.mkdir(parents=True)
    nested_file = nested_dir / "stale.conf"
    nested_file.write_text("stale", encoding="utf-8")

    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(
        get_localdb=lambda: SimpleNamespace(
          pkgcache=[SimpleNamespace(name="pkg1", version="1.0-1", files=[("etc/pac.conf", 8, 0)])]
        )
      ),
    )

    def _fake_tree(root: str = "/", exclude: tuple[str, ...] = ()) -> set[str]:
      if root == "/":
        return {str(nested_file), str(nested_dir), str(nested_dir.parent)}
      return set()

    monkeypatch.setattr(drift, "get_system_tree", _fake_tree)

    res = CliRunner().invoke(
      cleanup_cmd,
      ["--yes"],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), {"/etc/pac.conf"}),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert (sys_root / "etc" / "pac.conf").read_bytes() == b"restored"
    assert not nested_file.exists()
    assert not nested_dir.exists()
    assert not nested_dir.parent.exists()

  def test_parent_dir_with_ignored_child_must_not_be_recursively_deleted(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(drift, "RUNTIME_DIRS", tuple(d for d in drift.RUNTIME_DIRS if d != "/tmp"))
    # Adversarial: /drifted/keep.txt is in [ignore], /drifted is returned by get_drift
    parent_dir = tmp_path / "drifted"
    parent_dir.mkdir()
    ignored_child = parent_dir / "keep.txt"
    ignored_child.write_text("important ignored file", encoding="utf-8")

    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=[])),
    )

    def _fake_tree(root: str = "/", exclude: tuple[str, ...] = ()) -> set[str]:
      if root == "/":
        return {str(parent_dir), str(ignored_child)}
      return set()

    monkeypatch.setattr(drift, "get_system_tree", _fake_tree)

    CliRunner().invoke(
      cleanup_cmd,
      ["--yes"],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(ignore=(str(ignored_child),)),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert ignored_child.exists(), "Ignored file inside drifted parent dir was wiped by rmtree!"

  def test_aborted_confirmation_leaves_drift_untouched(
    self, tmp_path: Path, fake_repo: RepoLayout, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(drift, "RUNTIME_DIRS", tuple(d for d in drift.RUNTIME_DIRS if d != "/tmp"))
    drift_file = tmp_path / "keep_on_abort.conf"
    drift_file.write_text("keep", encoding="utf-8")

    monkeypatch.setattr(
      pyalpm,
      "Handle",
      lambda r, d: SimpleNamespace(get_localdb=lambda: SimpleNamespace(pkgcache=[])),
    )
    monkeypatch.setattr(
      drift,
      "get_system_tree",
      lambda root="/", exclude=(): {str(drift_file)} if root == "/" else set(),
    )

    class _FakeTty(io.StringIO):
      def isatty(self) -> bool:
        return True

    monkeypatch.setattr(sys, "stdin", _FakeTty())
    monkeypatch.setattr(builtins, "input", lambda: "n")

    res = CliRunner().invoke(
      cleanup_cmd,
      [],
      obj={
        "layout": fake_repo,
        "manifest": manifest.Manifest(),
        "state": state.RepoState(fake_repo.root, set(), set(), set()),
      },
      catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert "Aborted." in res.output
    assert drift_file.exists()
