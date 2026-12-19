"""Tests for trued.core.ignores."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.core.ignores import IgnoreSet, build_ignore_set


@pytest.fixture(autouse=True)
def _reset_layout() -> None:
  RepoLayout.reset()


def test_ignore_set_matches_patterns_and_managed() -> None:
  ignores = IgnoreSet(["/etc/ssl/certs/*"], managed=["/etc/hosts"])
  assert ignores.is_ignored("/etc/ssl/certs/ca.pem")
  assert ignores.is_ignored("/etc/hosts")
  assert not ignores.is_ignored("/etc/hostname")
  assert not ignores.matches("/etc/hosts")


def test_build_ignore_set_missing_files_dir(tmp_path: Path) -> None:
  RepoLayout(tmp_path / "repo")
  with pytest.raises(RepoError, match="Missing files directory"):
    build_ignore_set()


def test_build_ignore_set_empty_files_dir(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  (repo / "files").mkdir(parents=True)
  RepoLayout(repo)
  with pytest.raises(RepoError, match="Files directory is empty"):
    build_ignore_set()


def test_build_ignore_set_collects_files_and_units(tmp_path: Path) -> None:
  repo = tmp_path / "repo"
  target = repo / "files" / "etc" / "nginx" / "nginx.conf"
  target.parent.mkdir(parents=True)
  target.write_text("worker_processes 1;\n", encoding="utf-8")

  RepoLayout(repo)
  ignores = build_ignore_set(units=["sshd.service"], user_units=["pipewire.service"])

  assert "/etc/nginx/nginx.conf" in ignores.managed
  assert ignores.is_ignored("/etc/nginx/nginx.conf")
  assert ignores.is_ignored("/etc/passwd")
  assert ignores.is_ignored("/etc/systemd/system/sshd.service")
  assert ignores.is_ignored("/etc/systemd/system/multi-user.target.wants/sshd.service")
  assert ignores.is_ignored("/etc/systemd/user/pipewire.service")
  assert not ignores.is_ignored("/etc/fstab")
