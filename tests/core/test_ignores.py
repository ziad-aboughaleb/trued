"""Adversarial pytest suite for trued.core.ignores."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trued.common import paths
from trued.common.errors import RepoError
from trued.core import ignores as ignores_module

# Contract bindings (update here if module/callable identifiers change)
BUILD_PATTERNS = ignores_module.build_ignore_patterns
IS_IGNORED = ignores_module.is_ignored


def _make_layout(root: Path, *, create_files_dir: bool = True) -> paths.RepoLayout:
  # Empty user means "use Path.home()" and avoids any /etc/passwd lookup.
  layout = paths.RepoLayout(root=root.resolve(), user="")
  if create_files_dir:
    layout.files_dir.mkdir(parents=True, exist_ok=True)
  return layout


def test_missing_files_dir_raises_repo_error(tmp_path: Path) -> None:
  layout = _make_layout(tmp_path / "repo", create_files_dir=False)

  with pytest.raises(RepoError):
    BUILD_PATTERNS(layout)

  file_as_dir = tmp_path / "not_a_dir"
  file_as_dir.write_text("x")
  layout_bad = paths.RepoLayout(root=file_as_dir, user="")
  with pytest.raises(RepoError):
    BUILD_PATTERNS(layout_bad)


@pytest.mark.parametrize(
  "target",
  [
    "/home",
    "/home/alice/.bashrc",
    "/var/log/syslog",
    "/bin/sh",
    "/sbin/init",
    "/lib/x86_64-linux-gnu/libc.so.6",
    "/lib64/ld-linux-x86-64.so.2",
    "/boot/vmlinuz",
    "/dev/null",
    "/proc/1/status",
    "/sys/class",
    "/run/systemd",
    "/tmp/scratch",
    "/root/.profile",
    "/opt/app",
    "/srv/www",
    "/mnt/usb",
    "/media/cdrom",
    "/usr/bin/env",
    "/usr/lib/python3",
    "/etc/passwd",
    "/etc/shadow-",
    "/etc/sudoers.d/10-admin",
    "/etc/ssh/sshd_config",
    "/etc/ssl/certs/ca.crt",
    "/etc/fstab",
    "/etc/hosts",
    "/etc/machine-id",
    "/etc/systemd/system/multi-user.target.wants",
    "/etc/systemd/user/default.target",
  ],
)
def test_critical_paths_are_ignored(tmp_path: Path, target: str) -> None:
  layout = _make_layout(tmp_path / "repo")
  patterns = BUILD_PATTERNS(layout)

  assert IS_IGNORED(target, patterns) is True
  assert IS_IGNORED(Path(target), patterns) is True


@pytest.mark.parametrize(
  "target",
  [
    "/usr/local/bin/tool",
    "/usr/local/etc/app.conf",
    "/etc/passwd.bak",
    "/etc/ssh2/config",
    "/etc/hostname.extra",
    "/etc/systemd/network/10-eth0.network",
    "/etc/nginx/nginx.conf",
  ],
)
def test_exceptions_and_regex_boundaries_not_falsely_ignored(tmp_path: Path, target: str) -> None:
  layout = _make_layout(tmp_path / "repo")
  patterns = BUILD_PATTERNS(layout)

  assert IS_IGNORED(target, patterns) is False


def test_managed_files_and_symlinks_are_escaped_and_exact_matched(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  repo_root = tmp_path / "repo"
  layout = _make_layout(repo_root)

  # Metacharacters in path segments must be escaped, not treated as regex.
  special_file = layout.files_dir / "etc" / "app[1].conf"
  special_file.parent.mkdir(parents=True)
  special_file.write_text("cfg")

  # Nested directory itself must not be added as a pattern; only files & symlinks.
  empty_sub = layout.files_dir / "etc" / "empty_sub"
  empty_sub.mkdir()

  # Symlink inside files_dir (including dangling symlink).
  broken_link = layout.files_dir / "etc" / "dangling.link"
  broken_link.symlink_to(tmp_path / "nonexistent-target")

  with monkeypatch.context() as mp:
    # RepoLayout is frozen, so patch the class method rather than the instance.
    mp.setattr(
      paths.RepoLayout,
      "repo_to_system",
      lambda self, p: Path("/") / p.relative_to(self.files_dir),
    )
    patterns = BUILD_PATTERNS(layout)

  # Snapshot and verify determinism / immutability of input pattern set.
  snapshot = set(patterns)

  assert IS_IGNORED("/etc/app[1].conf", patterns) is True
  assert IS_IGNORED("/etc/appXconf", patterns) is False
  assert IS_IGNORED("/etc/app[1].conf/extra", patterns) is False
  assert IS_IGNORED("/etc/dangling.link", patterns) is True
  assert IS_IGNORED("/etc/empty_sub", patterns) is False
  assert patterns == snapshot


def test_is_ignored_edge_cases_and_isolation() -> None:
  empty_patterns: set[re.Pattern[str]] = set()
  assert IS_IGNORED("/etc/passwd", empty_patterns) is False
  assert IS_IGNORED("", empty_patterns) is False

  custom = {re.compile(r"^/etc/custom\.conf$")}
  assert IS_IGNORED(Path("/etc//custom.conf"), custom) is True
  # `$` matches immediately before a single trailing newline, and Path preserves
  # that newline in as_posix(); two newlines no longer match.
  assert IS_IGNORED("/etc/custom.conf\n", custom) is True
  assert IS_IGNORED(Path("/etc/custom.conf\n"), custom) is True
  assert IS_IGNORED("/etc/custom.conf\n\n", custom) is False
  assert IS_IGNORED("/etc/custom.conf\r\n", custom) is False
