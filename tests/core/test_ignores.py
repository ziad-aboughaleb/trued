"""Adversarial pytest suite for trued.core.ignores."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from trued.common import paths, runner
from trued.common.errors import CommandError, RepoError
from trued.core import ignores as ignores_module

# Contract bindings (update here if module/callable identifiers change)
BUILD_PATTERNS = ignores_module.build_ignore_patterns
IS_IGNORED = ignores_module.is_ignored
IGNORE_RULES_CLS = ignores_module.IgnoreRules


def _make_layout(root: Path, *, create_files_dir: bool = True) -> paths.RepoLayout:
  # Empty user means "use Path.home()" and avoids any /etc/passwd lookup.
  layout = paths.RepoLayout(root=root.resolve(), user="")
  if create_files_dir:
    layout.files_dir.mkdir(parents=True, exist_ok=True)
  return layout


def _stub_pacman(
  monkeypatch: pytest.MonkeyPatch,
  *,
  stdout: str = "",
  returncode: int = 0,
  exc: Exception | None = None,
) -> None:
  def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if exc is not None:
      raise exc
    return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")

  monkeypatch.setattr(runner, "run", _fake_run)


def test_missing_files_dir_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _stub_pacman(monkeypatch)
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
    "/etc/pacman.d/gnupg",
    "/etc/ca-certificates",
    "/etc/passwd",
    "/etc/shadow-",
    "/etc/group",
    "/etc/gshadow-",
    "/etc/subuid",
    "/etc/subgid-",
    "/etc/.pwd.lock",
    "/etc/sudo.conf",
    "/etc/sudoers",
    "/etc/sudoers.d/10-admin",
    "/etc/doas.conf",
    "/etc/ssh/sshd_config",
    "/etc/ssl/certs/ca.crt",
    "/etc/pki",
    "/etc/security/limits.conf",
    "/etc/pam.d/login",
    "/etc/polkit-1",
    "/etc/crypttab",
    "/etc/fstab",
    "/etc/mtab",
    "/etc/nsswitch.conf",
    "/etc/hosts",
    "/etc/hosts.allow",
    "/etc/hosts.deny",
    "/etc/hostname",
    "/etc/resolv.conf",
    "/etc/machine-id",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d/custom.conf",
    "/etc/mkinitcpio.conf",
    "/etc/mkinitcpio.d/linux-cachyos.preset",
    "/etc/udev/rules.d/10.rules",
    "/etc/dbus-1/system.conf",
    "/etc/systemd/system/multi-user.target.wants",
    "/etc/systemd/user/default.target",
    "/etc/locale.gen",
    "/etc/localtime",
    "/etc/bash.bashrc",
    "/etc/profile",
    "/etc/os-release",
    "/etc/NetworkManager/system-connections/wifi.nmconnection",
    "/etc/X11/xorg.conf.d/00-keyboard.conf",
    "/etc/fonts/conf.d/10-hinting-slight.conf",
  ],
)
def test_critical_paths_are_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str) -> None:
  _stub_pacman(monkeypatch)
  layout = _make_layout(tmp_path / "repo")
  rules = BUILD_PATTERNS(layout)

  assert IS_IGNORED(target, rules) is True
  assert IS_IGNORED(Path(target), rules) is True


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
    "/etc/.updated",
    "/etc/environment",
    "/etc/locale.conf",
    "/etc/shells",
    "/etc/pacman.conf.pacnew",
    "/etc/NetworkManager/NetworkManager.conf",
  ],
)
def test_exceptions_and_regex_boundaries_not_falsely_ignored(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
  _stub_pacman(monkeypatch)
  layout = _make_layout(tmp_path / "repo")
  rules = BUILD_PATTERNS(layout)

  assert IS_IGNORED(target, rules) is False


def test_managed_files_and_symlinks_are_exact_matched_and_immutable(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  _stub_pacman(monkeypatch)
  layout = _make_layout(tmp_path / "repo")

  # Regex metacharacters in path segments must match literally.
  special_file = layout.files_dir / "etc" / "app[1].conf"
  special_file.parent.mkdir(parents=True)
  special_file.write_text("cfg")

  # Nested directory itself must not be added; only files & symlinks.
  empty_sub = layout.files_dir / "etc" / "empty_sub"
  empty_sub.mkdir()

  # Symlink inside files_dir (including dangling symlink).
  broken_link = layout.files_dir / "etc" / "dangling.link"
  broken_link.symlink_to(tmp_path / "nonexistent-target")

  with monkeypatch.context() as mp:
    mp.setattr(
      paths.RepoLayout,
      "repo_to_system",
      lambda self, p: (Path("/") / p.relative_to(self.files_dir), paths.PathMeta()),
    )
    rules = BUILD_PATTERNS(layout)

  snapshot = IGNORE_RULES_CLS(patterns=rules.patterns, exact=rules.exact)

  assert IS_IGNORED("/etc/app[1].conf", rules) is True
  assert IS_IGNORED("/etc/appXconf", rules) is False
  assert IS_IGNORED("/etc/app[1].conf/extra", rules) is False
  assert IS_IGNORED("/etc/dangling.link", rules) is True
  assert IS_IGNORED("/etc/empty_sub", rules) is False
  assert rules == snapshot

  with pytest.raises(AttributeError):
    rules.exact = frozenset()  # type: ignore[misc]


def test_pacman_managed_files_and_failure_resilience(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  layout = _make_layout(tmp_path / "repo")

  # Trailing-slash directories and blank lines must be skipped.
  _stub_pacman(
    monkeypatch,
    stdout="\n/etc/\n/etc/pacman-owned.conf\n/etc/some-dir/\n/etc/other[0].conf\n",
  )
  rules = BUILD_PATTERNS(layout)
  assert IS_IGNORED("/etc/pacman-owned.conf", rules) is True
  assert IS_IGNORED("/etc/other[0].conf", rules) is True
  assert IS_IGNORED("/etc/some-dir", rules) is False
  assert IS_IGNORED("/etc/some-dir/unowned.conf", rules) is False
  assert IS_IGNORED("/etc/unowned.conf", rules) is False

  # Non-zero exit code and CommandError fall back gracefully to empty pacman set.
  _stub_pacman(monkeypatch, stdout="/etc/should-not-load.conf\n", returncode=1)
  rules_nonzero = BUILD_PATTERNS(layout)
  assert IS_IGNORED("/etc/should-not-load.conf", rules_nonzero) is False

  _stub_pacman(monkeypatch, exc=CommandError("pacman not found"))
  rules_err = BUILD_PATTERNS(layout)
  assert IS_IGNORED("/etc/should-not-load.conf", rules_err) is False
  assert IS_IGNORED("/etc/passwd", rules_err) is True


def test_is_ignored_edge_cases_and_isolation() -> None:
  empty_rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset())
  assert IS_IGNORED("/etc/passwd", empty_rules) is False
  assert IS_IGNORED("", empty_rules) is False

  exact_rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset({"/etc/exact.conf"}))
  assert IS_IGNORED(Path("/etc//exact.conf"), exact_rules) is True
  assert IS_IGNORED("/etc/exact.conf\n", exact_rules) is False

  custom = IGNORE_RULES_CLS(
    patterns=(re.compile(r"^/etc/custom\.conf$"),),
    exact=frozenset(),
  )
  assert IS_IGNORED(Path("/etc//custom.conf"), custom) is True
  assert IS_IGNORED("/etc/custom.conf\n", custom) is True
  assert IS_IGNORED(Path("/etc/custom.conf\n"), custom) is True
  assert IS_IGNORED("/etc/custom.conf\n\n", custom) is False
  assert IS_IGNORED("/etc/custom.conf\r\n", custom) is False
