"""Adversarial tests for trued.lib.fs."""

from __future__ import annotations

import grp
import os
import pwd
import stat
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib import fs
from trued.lib.errors import PathError, SystemIOError


class TestGetSystemTree:
  def test_collects_files_dirs_and_symlinks_without_following_dir_symlinks(self, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")

    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "a.txt").write_text("a", encoding="utf-8")
    (root / "link_dir").symlink_to(outside)
    (root / "broken").symlink_to(tmp_path / "missing")

    tree = fs.get_system_tree(str(root))
    assert str(root / "sub") in tree
    assert str(root / "sub" / "a.txt") in tree
    assert str(root / "link_dir") in tree
    assert str(root / "broken") in tree
    assert str(outside / "secret.txt") not in tree
    assert str(root / "link_dir" / "secret.txt") not in tree

  def test_excludes_subtrees_and_missing_root(self, tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "keep").mkdir(parents=True)
    (root / "keep" / "ok.txt").write_text("ok", encoding="utf-8")
    (root / "skip").mkdir(parents=True)
    (root / "skip" / "no.txt").write_text("no", encoding="utf-8")

    tree = fs.get_system_tree(str(root), exclude=[str(root / "skip") + "/"])
    assert tree == {str(root / "keep"), str(root / "keep" / "ok.txt")}
    assert fs.get_system_tree(str(tmp_path / "does_not_exist")) == set()

  def test_exclude_root_itself_returns_empty(self, tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "file.txt").write_text("x", encoding="utf-8")
    assert fs.get_system_tree(str(root), exclude=[str(root)]) == set()


class TestReadAndWriteText:
  def test_round_trip_unicode_and_mode(self, tmp_path: Path) -> None:
    target = tmp_path / "nested" / "caf\u00e9.txt"
    content = "line1\n\U0001f680 caf\u00e9\r\n"
    fs.write_text(str(target), content, mode=0o600)
    assert fs.read_text(str(target)) == content
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

  def test_read_rejects_symlink_directory_invalid_utf8_and_missing(self, tmp_path: Path) -> None:
    real = tmp_path / "real.txt"
    real.write_text("hi", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(real)
    bad_utf8 = tmp_path / "binary.bin"
    bad_utf8.write_bytes(b"\xff\xfe\xfd")
    sub = tmp_path / "dir"
    sub.mkdir()

    for bad in (link, bad_utf8, sub, tmp_path / "missing.txt"):
      with pytest.raises(SystemIOError):
        fs.read_text(str(bad))

  def test_write_text_over_existing_directory_raises_without_leaking_tmp(self, tmp_path: Path) -> None:
    target_dir = tmp_path / "target_dir"
    target_dir.mkdir()
    with pytest.raises(SystemIOError):
      fs.write_text(str(target_dir), "hello")
    assert [p.name for p in tmp_path.iterdir()] == ["target_dir"]

  def test_write_text_surrogate_raises_system_io_error_without_leaking_tmp(self, tmp_path: Path) -> None:
    target = tmp_path / "bad_surrogate.txt"
    with pytest.raises(SystemIOError):
      fs.write_text(str(target), "\ud800")
    assert list(tmp_path.iterdir()) == []

  @given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=500))
  @settings(max_examples=30)
  def test_write_read_round_trip_property(self, tmp_path_factory: pytest.TempPathFactory, payload: str) -> None:
    tmp_dir = tmp_path_factory.mktemp("prop")
    target = tmp_dir / "data.txt"
    fs.write_text(str(target), payload)
    assert fs.read_text(str(target)) == payload


class TestCopy:
  def test_copy_file_preserves_mode_and_handles_samefile_noop(self, tmp_path: Path) -> None:
    src = tmp_path / "script.sh"
    src.write_bytes(b"#!/bin/sh\necho ok\n")
    src.chmod(0o750)
    dst = tmp_path / "sub" / "script.sh"

    fs.copy(str(src), str(dst), chunk_size=4)
    assert dst.read_bytes() == b"#!/bin/sh\necho ok\n"
    assert stat.S_IMODE(dst.stat().st_mode) == 0o750

    # Copying file onto itself must be a safe no-op
    fs.copy(str(src), str(src))
    assert src.read_bytes() == b"#!/bin/sh\necho ok\n"

  def test_copy_preserves_and_dereferences_symlinks(self, tmp_path: Path) -> None:
    target = tmp_path / "target.txt"
    target.write_text("payload", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(target)

    dst_kept = tmp_path / "kept.txt"
    fs.copy(str(link), str(dst_kept), preserve_symlinks=True)
    assert dst_kept.is_symlink()
    assert os.readlink(dst_kept) == str(target)

    dst_deref = tmp_path / "deref.txt"
    fs.copy(str(link), str(dst_deref), preserve_symlinks=False)
    assert not dst_deref.is_symlink()
    assert dst_deref.read_text(encoding="utf-8") == "payload"

  def test_copy_over_broken_symlink_replaces_destination(self, tmp_path: Path) -> None:
    src = tmp_path / "src.txt"
    src.write_text("fresh", encoding="utf-8")
    dst = tmp_path / "broken_dst"
    dst.symlink_to(tmp_path / "nonexistent")

    fs.copy(str(src), str(dst))
    assert not dst.is_symlink()
    assert dst.read_text(encoding="utf-8") == "fresh"

  def test_copy_directory_tree_into_existing_dir(self, tmp_path: Path) -> None:
    src = tmp_path / "src_dir"
    (src / "nested").mkdir(parents=True)
    (src / "nested" / "a.txt").write_text("new", encoding="utf-8")
    (src / "sym").symlink_to("nested/a.txt")

    dst = tmp_path / "dst_dir"
    (dst / "nested").mkdir(parents=True)
    (dst / "nested" / "a.txt").write_text("old", encoding="utf-8")
    (dst / "keep.txt").write_text("keep", encoding="utf-8")

    fs.copy(str(src), str(dst), preserve_symlinks=True)
    assert (dst / "nested" / "a.txt").read_text(encoding="utf-8") == "new"
    assert (dst / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (dst / "sym").is_symlink()

  def test_copy_rejects_missing_source_and_fifo(self, tmp_path: Path) -> None:
    with pytest.raises(SystemIOError, match="does not exist"):
      fs.copy(str(tmp_path / "missing"), str(tmp_path / "dst"))

    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(SystemIOError, match="unsupported file type"):
      fs.copy(str(fifo), str(tmp_path / "dst"))


class TestEqualMetadataAndDelete:
  def test_equal_across_sizes_chunks_symlinks_and_missing(self, tmp_path: Path) -> None:
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    c = tmp_path / "c.bin"
    a.write_bytes(b"0123456789abcdef")
    b.write_bytes(b"0123456789abcdef")
    c.write_bytes(b"0123456789abcdeX")

    assert fs.equal(str(a), str(a)) is True
    assert fs.equal(str(a), str(b), chunk_size=3) is True
    assert fs.equal(str(a), str(c), chunk_size=3) is False
    assert fs.equal(str(a), str(tmp_path / "missing")) is False

    broken = tmp_path / "broken"
    broken.symlink_to(tmp_path / "nowhere")
    assert fs.equal(str(broken), str(broken)) is False

    subdir = tmp_path / "subdir"
    subdir.mkdir()
    assert fs.equal(str(subdir), str(subdir)) is False

  def test_set_metadata_mode_and_errors(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")
    fs.set_metadata(str(f), mode=0o600)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600

    # Unknown user raises SystemIOError
    with pytest.raises(SystemIOError):
      fs.set_metadata(str(f), owner="definitely_no_such_user_xyz")

    # Symlink mode change is skipped; chown boundary verified via mock
    link = tmp_path / "link.txt"
    link.symlink_to(f)
    chown_calls: list[tuple[str, int, int, bool]] = []
    monkeypatch.setattr(pwd, "getpwnam", lambda n: pwd.struct_passwd((n, "x", 1000, 1000, "", "/home/u", "/bin/sh")))
    monkeypatch.setattr(grp, "getgrnam", lambda n: grp.struct_group((n, "x", 1001, [])))
    monkeypatch.setattr(
      os, "chown", lambda p, u, g, *, follow_symlinks=True: chown_calls.append((p, u, g, follow_symlinks))
    )

    fs.set_metadata(str(link), owner="u", group="g", mode=0o777)
    assert chown_calls == [(str(link), 1000, 1001, False)]

  def test_set_metadata_recursive_and_non_recursive(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "tree"
    (root / "sub").mkdir(parents=True)
    nested_file = root / "sub" / "a.txt"
    nested_file.write_text("a", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    dir_link = root / "link_to_outside"
    dir_link.symlink_to(outside)

    chown_calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(pwd, "getpwnam", lambda n: pwd.struct_passwd((n, "x", 1000, 1000, "", "/home/u", "/bin/sh")))
    monkeypatch.setattr(grp, "getgrnam", lambda n: grp.struct_group((n, "x", 1001, [])))
    monkeypatch.setattr(os, "chown", lambda p, u, g, *, follow_symlinks=True: chown_calls.append((p, follow_symlinks)))

    fs.set_metadata(str(root), owner="u", group="g", recursive=False)
    assert chown_calls == [(str(root), False)]

    chown_calls.clear()
    fs.set_metadata(str(root), owner="u", group="g", recursive=True)
    expected = {str(root), str(root / "sub"), str(nested_file), str(dir_link)}
    assert {p for p, _ in chown_calls} == expected
    assert all(follow is False for _, follow in chown_calls)
    assert str(outside) not in {p for p, _ in chown_calls}

  def test_delete_file_symlink_dir_missing_and_root_guard(self, tmp_path: Path) -> None:
    with pytest.raises(PathError, match="root path"):
      fs.delete("/")

    f = tmp_path / "f.txt"
    f.write_text("bye", encoding="utf-8")
    fs.delete(str(f))
    assert not f.exists()

    # Broken symlink must be deleted without error
    broken = tmp_path / "broken"
    broken.symlink_to(tmp_path / "missing")
    fs.delete(str(broken))
    assert not broken.is_symlink()

    # Directory tree
    d = tmp_path / "tree"
    (d / "nested").mkdir(parents=True)
    (d / "nested" / "x.txt").write_text("x", encoding="utf-8")
    fs.delete(str(d))
    assert not d.exists()

    # Non-existent path is a no-op
    fs.delete(str(tmp_path / "absent"))
