"""Adversarial tests for trued.lib.paths."""

from __future__ import annotations

import os
import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib.errors import PathError
from trued.lib.paths import normalize_path

_SAFE_SEGMENT = st.text(
  alphabet=string.ascii_letters + string.digits + "_- ",
  min_size=1,
  max_size=12,
).filter(lambda s: s not in {".", ".."})


class TestNormalizePath:
  @pytest.mark.parametrize(
    ("raw_path", "expected"),
    [
      pytest.param("/etc/hosts", "/etc/hosts", id="simple_abs"),
      pytest.param("/etc//./hosts/", "/etc/hosts", id="collapses_slashes_and_dot"),
      pytest.param("/", "/", id="root"),
      pytest.param("///", "/", id="multiple_root_slashes"),
      pytest.param("/var/caf\u00e9/\U0001f680", "/var/caf\u00e9/\U0001f680", id="unicode_emoji"),
    ],
  )
  def test_valid_absolute_paths(self, raw_path: str, expected: str) -> None:
    assert normalize_path(raw_path) == expected

  @pytest.mark.parametrize(
    ("raw_path", "expected"),
    [
      pytest.param("files/etc/hosts", "files/etc/hosts", id="simple_rel"),
      pytest.param("./files//etc/", "files/etc", id="dot_and_trailing_slash"),
      pytest.param(".", ".", id="current_dir"),
      pytest.param("", ".", id="empty_normalizes_to_dot"),
    ],
  )
  def test_valid_relative_paths(self, raw_path: str, expected: str) -> None:
    assert normalize_path(raw_path, require_relative=True) == expected

  @pytest.mark.parametrize(
    ("raw_path", "require_relative", "match"),
    [
      pytest.param("/etc/\x00passwd", False, "null byte", id="null_byte_abs"),
      pytest.param("files/\x00a", True, "null byte", id="null_byte_rel"),
      pytest.param("/etc/../passwd", False, "traversal", id="dotdot_mid_abs"),
      pytest.param("../secret", True, "traversal", id="dotdot_start_rel"),
      pytest.param("files/..", True, "traversal", id="dotdot_end_rel"),
      pytest.param("..", True, "traversal", id="bare_dotdot"),
      pytest.param("relative/path", False, "must be absolute", id="rel_when_abs_required"),
      pytest.param("", False, "must be absolute", id="empty_when_abs_required"),
      pytest.param("   ", False, "must be absolute", id="whitespace_when_abs_required"),
      pytest.param("/abs/path", True, "must be relative", id="abs_when_rel_required"),
    ],
  )
  def test_rejects_invalid_paths(self, raw_path: str, require_relative: bool, match: str) -> None:
    with pytest.raises(PathError, match=match):
      normalize_path(raw_path, require_relative=require_relative)

  def test_allowed_roots_prefix_boundary_attack(self) -> None:
    # /etc2 must NOT match allowed root /etc
    with pytest.raises(PathError, match="outside"):
      normalize_path("/etc2/passwd", allowed_roots=["/etc"])
    assert normalize_path("/etc", allowed_roots=["/etc"]) == "/etc"
    assert normalize_path("/etc/pacman.conf", allowed_roots=["/etc/"]) == "/etc/pacman.conf"

  def test_allowed_roots_empty_sequence_rejects_all(self) -> None:
    with pytest.raises(PathError, match="outside"):
      normalize_path("/etc/hosts", allowed_roots=[])

  def test_allowed_roots_requires_absolute_roots(self) -> None:
    with pytest.raises(PathError, match="must be absolute"):
      normalize_path("/etc/hosts", allowed_roots=["etc"])

  def test_allowed_roots_with_relative_path(self) -> None:
    assert (
      normalize_path(
        "etc/hosts",
        allowed_roots=["/repo/files"],
        require_relative=True,
      )
      == "etc/hosts"
    )

  def test_does_not_resolve_symlinks(self, tmp_path: os.PathLike[str]) -> None:
    link = os.path.join(tmp_path, "link")
    os.symlink("/etc/passwd", link)
    assert normalize_path(link) == link

  def test_does_not_mutate_allowed_roots_input(self) -> None:
    roots = ["/etc/", "/var/log/"]
    snapshot = list(roots)
    normalize_path("/etc/hosts", allowed_roots=roots)
    assert roots == snapshot

  @given(st.lists(_SAFE_SEGMENT, min_size=1, max_size=5))
  @settings(max_examples=50)
  def test_idempotency_property_absolute(self, segments: list[str]) -> None:
    raw = "/" + "//".join(segments) + "/"
    once = normalize_path(raw)
    twice = normalize_path(once)
    assert once == twice
    assert os.path.isabs(once)
    assert ".." not in once.split(os.sep)
    assert "\x00" not in once

  @given(st.lists(_SAFE_SEGMENT, min_size=1, max_size=5))
  @settings(max_examples=50)
  def test_idempotency_property_relative(self, segments: list[str]) -> None:
    raw = "./" + "//".join(segments) + "/"
    once = normalize_path(raw, require_relative=True)
    twice = normalize_path(once, require_relative=True)
    assert once == twice
    assert not os.path.isabs(once)
    assert ".." not in once.split(os.sep)
