"""Tests for trued.core.ignores."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trued.common import paths
from trued.common.errors import RepoError
from trued.core import ignores


def _make_layout(tmp_path: Path, *, create_files_dir: bool = True) -> paths.RepoLayout:
  layout = paths.RepoLayout(root=tmp_path.resolve())
  if create_files_dir:
    layout.files_dir.mkdir(parents=True, exist_ok=True)
  return layout


# --- build_ignore_patterns() guards & return shape ---


def test_build_raises_when_files_dir_missing(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path, create_files_dir=False)
  with pytest.raises(RepoError, match="Missing files directory"):
    ignores.build_ignore_patterns(layout)


def test_build_raises_when_files_dir_is_a_file(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path, create_files_dir=False)
  layout.files_dir.parent.mkdir(parents=True, exist_ok=True)
  layout.files_dir.write_text("not a directory")
  with pytest.raises(RepoError, match="Missing files directory"):
    ignores.build_ignore_patterns(layout)


def test_build_allows_empty_files_dir_and_returns_set_of_compiled_regexes(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  patterns = ignores.build_ignore_patterns(layout)

  assert isinstance(patterns, set)
  assert len(patterns) == len(set(ignores.CRITICAL_PATTERNS))
  assert all(isinstance(p, re.Pattern) for p in patterns)


# --- CRITICAL_PATTERNS: root dirs & /usr/local carve-out ---


@pytest.mark.parametrize(
  "target",
  [
    "/home",
    "/home/ziad/.bashrc",
    "/var",
    "/var/log/syslog",
    "/bin/sh",
    "/sbin/init",
    "/lib/libc.so.6",
    "/lib64/ld-linux.so.2",
    "/boot/vmlinuz",
    "/dev/null",
    "/proc/cpuinfo",
    "/sys/class/net",
    "/run/systemd",
    "/tmp/file",
    "/root/.ssh/id_rsa",
    "/opt/app",
    "/srv/www",
    "/mnt/disk",
    "/media/usb",
  ],
)
def test_critical_root_dirs_are_ignored(tmp_path: Path, target: str) -> None:
  patterns = ignores.build_ignore_patterns(_make_layout(tmp_path))
  assert ignores.is_ignored(target, patterns) is True


@pytest.mark.parametrize(
  "target",
  [
    "/usr",
    "/usr/",
    "/usr/bin/python3",
    "/usr/lib/systemd/system/sshd.service",
    "/usr/share/doc",
    "/usr/localfoo",
    "/usr/localfoo/bar",
  ],
)
def test_usr_except_usr_local_is_ignored(tmp_path: Path, target: str) -> None:
  patterns = ignores.build_ignore_patterns(_make_layout(tmp_path))
  assert ignores.is_ignored(target, patterns) is True


@pytest.mark.parametrize(
  "target",
  [
    "/usr/local",
    "/usr/local/",
    "/usr/local/bin/mytool",
    "/usr/local/etc/app.conf",
    "/variable",
    "/home2/file",
  ],
)
def test_usr_local_and_lookalike_prefixes_are_not_ignored(tmp_path: Path, target: str) -> None:
  patterns = ignores.build_ignore_patterns(_make_layout(tmp_path))
  assert ignores.is_ignored(target, patterns) is False


# --- CRITICAL_PATTERNS: security, identity, boot-critical /etc & systemd ---


@pytest.mark.parametrize(
  "target",
  [
    "/etc/passwd",
    "/etc/passwd-",
    "/etc/shadow",
    "/etc/shadow-",
    "/etc/group",
    "/etc/group-",
    "/etc/gshadow",
    "/etc/gshadow-",
    "/etc/subuid",
    "/etc/subgid",
    "/etc/.pwd.lock",
    "/etc/sudoers",
    "/etc/sudoers.d",
    "/etc/sudoers.d/wheel",
    "/etc/doas.conf",
    "/etc/ssh/sshd_config",
    "/etc/ssl/private/key.pem",
    "/etc/pki/tls/cert.pem",
    "/etc/security/limits.conf",
    "/etc/pam.d/system-auth",
    "/etc/crypttab",
    "/etc/fstab",
    "/etc/mtab",
    "/etc/nsswitch.conf",
    "/etc/hosts",
    "/etc/hostname",
    "/etc/resolv.conf",
    "/etc/machine-id",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d/custom.conf",
    "/etc/shells",
    "/etc/profile",
    "/etc/environment",
    "/etc/os-release",
    "/etc/hosts.allow",
    "/etc/hosts.deny",
    "/etc/systemd/system/nginx.service",
    "/etc/systemd/user/app.service",
  ],
)
def test_critical_etc_and_systemd_paths_are_ignored(tmp_path: Path, target: str) -> None:
  patterns = ignores.build_ignore_patterns(_make_layout(tmp_path))
  assert ignores.is_ignored(target, patterns) is True


@pytest.mark.parametrize(
  "target",
  [
    "/etc/sudoers_backup",
    "/etc/ssh_custom/config",
    "/etc/hosts_extra",
    "/etc/nginx/nginx.conf",
    "/etc/systemd/journald.conf",
  ],
)
def test_non_critical_etc_and_lookalike_names_are_not_ignored(tmp_path: Path, target: str) -> None:
  patterns = ignores.build_ignore_patterns(_make_layout(tmp_path))
  assert ignores.is_ignored(target, patterns) is False


# --- Managed files from layout.files_dir ---


def test_build_ignores_exact_managed_files_not_parent_dirs_or_siblings(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  managed = layout.files_dir / "etc" / "nginx" / "nginx.conf"
  managed.parent.mkdir(parents=True)
  managed.write_text("worker_processes 1;")

  patterns = ignores.build_ignore_patterns(layout)

  assert ignores.is_ignored("/etc/nginx/nginx.conf", patterns) is True
  assert ignores.is_ignored(Path("/etc/nginx/nginx.conf"), patterns) is True
  assert ignores.is_ignored("/etc/nginx", patterns) is False
  assert ignores.is_ignored("/etc/nginx/other.conf", patterns) is False
  assert ignores.is_ignored("/etc/nginx/nginxXconf", patterns) is False


def test_build_includes_symlinks_without_following_them(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  link = layout.files_dir / "etc" / "app" / "broken.conf"
  link.parent.mkdir(parents=True)
  link.symlink_to("/does/not/exist")

  patterns = ignores.build_ignore_patterns(layout)

  assert ignores.is_ignored("/etc/app/broken.conf", patterns) is True


def test_build_escapes_regex_metacharacters_in_filenames(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  weird = layout.files_dir / "etc" / "app" / "a+b(1).[cfg]"
  weird.parent.mkdir(parents=True)
  weird.write_text("ok")

  patterns = ignores.build_ignore_patterns(layout)

  assert ignores.is_ignored("/etc/app/a+b(1).[cfg]", patterns) is True
  assert ignores.is_ignored("/etc/app/ab1.c", patterns) is False


def test_build_deduplicates_patterns_when_managed_file_matches_critical(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path)
  critical_copy = layout.files_dir / "etc" / "sudoers"
  critical_copy.parent.mkdir(parents=True)
  critical_copy.write_text("nope")

  patterns = ignores.build_ignore_patterns(layout)
  raw = {p.pattern for p in patterns}

  assert len(patterns) == len(raw)
  assert ignores.is_ignored("/etc/sudoers", patterns) is True


def test_is_ignored_with_empty_pattern_set() -> None:
  assert ignores.is_ignored("/etc/nginx/nginx.conf", set()) is False
  assert ignores.is_ignored("/etc/sudoers", set()) is False
