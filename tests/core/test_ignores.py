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
ITER_UNIGNORED = ignores_module.iter_unignored_files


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

  special_file = layout.files_dir / "etc" / "app[1].conf"
  special_file.parent.mkdir(parents=True)
  special_file.write_text("cfg")

  empty_sub = layout.files_dir / "etc" / "empty_sub"
  empty_sub.mkdir()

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


def test_iter_unignored_files_prunes_ignored_dirs_and_files(tmp_path: Path) -> None:
  kept_dir = tmp_path / "kept"
  kept_dir.mkdir()
  kept_file = kept_dir / "a.conf"
  kept_file.write_text("ok", encoding="utf-8")

  ignored_dir = tmp_path / "ignored_dir"
  ignored_dir.mkdir()
  (ignored_dir / "hidden.conf").write_text("skip", encoding="utf-8")

  ignored_file = kept_dir / "exact.conf"
  ignored_file.write_text("skip", encoding="utf-8")

  rules = IGNORE_RULES_CLS(
    patterns=(re.compile(rf"^{re.escape(str(ignored_dir))}(/|$)"),),
    exact=frozenset({str(ignored_file)}),
  )

  found = set(ITER_UNIGNORED(rules, tmp_path))
  assert found == {kept_file}


def test_iter_unignored_files_when_root_is_ignored(tmp_path: Path) -> None:
  (tmp_path / "file.txt").write_text("x", encoding="utf-8")
  rules = IGNORE_RULES_CLS(
    patterns=(),
    exact=frozenset({tmp_path.as_posix()}),
  )

  assert list(ITER_UNIGNORED(rules, tmp_path)) == []


def test_iter_unignored_files_symlink_toggle(tmp_path: Path) -> None:
  real_dir = tmp_path / "real_dir"
  real_dir.mkdir()
  real_file = real_dir / "data.conf"
  real_file.write_text("data", encoding="utf-8")

  file_link = tmp_path / "file_link"
  file_link.symlink_to(real_file)

  dir_link = tmp_path / "dir_link"
  dir_link.symlink_to(real_dir)

  broken_link = tmp_path / "broken_link"
  broken_link.symlink_to(tmp_path / "does_not_exist")

  rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset())

  with_links = set(ITER_UNIGNORED(rules, tmp_path, include_symlinks=True))
  assert with_links == {real_file, file_link, dir_link, broken_link}

  without_links = set(ITER_UNIGNORED(rules, tmp_path, include_symlinks=False))
  assert without_links == {real_file}


def test_iter_unignored_files_cyclic_symlink_does_not_loop(tmp_path: Path) -> None:
  sub = tmp_path / "sub"
  sub.mkdir()
  loop = sub / "self"
  loop.symlink_to(tmp_path)

  rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset())
  found = set(ITER_UNIGNORED(rules, tmp_path, include_symlinks=True))
  assert found == {loop}


def test_iter_unignored_files_missing_root_and_str_input(tmp_path: Path) -> None:
  rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset())
  assert list(ITER_UNIGNORED(rules, tmp_path / "missing")) == []

  target = tmp_path / "hello.txt"
  target.write_text("hi", encoding="utf-8")
  assert list(ITER_UNIGNORED(rules, str(tmp_path))) == [target]


# ---------------------------------------------------------------------------
# state_managed / home_root behavior
# ---------------------------------------------------------------------------


def test_iter_unignored_state_managed_home_bypasses_pattern_but_respects_exact(tmp_path: Path) -> None:
  home_root = tmp_path / "home"
  stale_home = home_root / "alice" / ".old_rc"
  stale_home.parent.mkdir(parents=True)
  stale_home.write_text("stale", encoding="utf-8")

  exact_home = home_root / "alice" / ".managed_rc"
  exact_home.write_text("keep", encoding="utf-8")

  # Simulate /home being blocked by a critical regex, and one path still in exact.
  rules = IGNORE_RULES_CLS(
    patterns=(re.compile(rf"^{re.escape(home_root.as_posix())}(/|$)"),),
    exact=frozenset({exact_home.as_posix()}),
  )

  found = list(
    ITER_UNIGNORED(
      rules,
      tmp_path,
      state_managed={stale_home.as_posix(), exact_home.as_posix()},
      home_root=home_root,
    )
  )
  assert found == [stale_home]


def test_iter_unignored_state_managed_outside_home_still_respects_critical_patterns(tmp_path: Path) -> None:
  home_root = tmp_path / "home"
  home_root.mkdir()

  # Sibling directory sharing a string prefix with home_root (e.g. /home2 vs /home)
  sibling_home = tmp_path / "home2" / "secret.conf"
  sibling_home.parent.mkdir(parents=True)
  sibling_home.write_text("nope", encoding="utf-8")

  rules = IGNORE_RULES_CLS(
    patterns=(re.compile(rf"^{re.escape((tmp_path / 'home2').as_posix())}(/|$)"),),
    exact=frozenset(),
  )

  found = list(
    ITER_UNIGNORED(
      rules,
      tmp_path,
      state_managed={sibling_home.as_posix()},
      home_root=home_root,
    )
  )
  assert found == []


def test_iter_unignored_state_managed_deduplicates_and_filters_root_and_missing(tmp_path: Path) -> None:
  root = tmp_path / "root"
  root.mkdir()
  already_yielded = root / "a.conf"
  already_yielded.write_text("a", encoding="utf-8")

  outside_root = tmp_path / "other" / "b.conf"
  outside_root.parent.mkdir(parents=True)
  outside_root.write_text("b", encoding="utf-8")

  missing_file = root / "gone.conf"
  dangling_link = root / "dangling.link"
  dangling_link.symlink_to(tmp_path / "nowhere")

  rules = IGNORE_RULES_CLS(patterns=(), exact=frozenset())

  # Already-yielded file appears only once; outside_root & missing_file are skipped.
  found = list(
    ITER_UNIGNORED(
      rules,
      root,
      state_managed={
        already_yielded.as_posix(),
        outside_root.as_posix(),
        missing_file.as_posix(),
        dangling_link.as_posix(),
      },
      include_symlinks=True,
    )
  )
  assert found.count(already_yielded) == 1
  assert outside_root not in found
  assert missing_file not in found
  assert dangling_link in found


def test_iter_unignored_state_managed_respects_include_symlinks_false(tmp_path: Path) -> None:
  home_root = tmp_path / "home"
  home_root.mkdir()
  dangling = home_root / ".old_link"
  dangling.symlink_to(tmp_path / "nonexistent")

  rules = IGNORE_RULES_CLS(
    patterns=(re.compile(rf"^{re.escape(home_root.as_posix())}(/|$)"),),
    exact=frozenset(),
  )

  with_links = list(
    ITER_UNIGNORED(rules, tmp_path, include_symlinks=True, state_managed={dangling.as_posix()}, home_root=home_root)
  )
  without_links = list(
    ITER_UNIGNORED(rules, tmp_path, include_symlinks=False, state_managed={dangling.as_posix()}, home_root=home_root)
  )
  assert with_links == [dangling]
  assert without_links == []
