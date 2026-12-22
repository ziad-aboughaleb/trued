"""Adversarial tests for trued.common.ignores."""

from __future__ import annotations

import re
import sys
from types import SimpleNamespace

import pyalpm
import pytest

from trued.common import ignores as _mod

CONTRACT = SimpleNamespace(
  get_ignore_patterns=_mod.get_ignore_patterns,
  get_pacman_managed=_mod.get_pacman_managed,
)


def _matches_any(path: str, patterns: tuple[str, ...]) -> bool:
  return any(re.search(pat, path) for pat in patterns)


def test_ignore_patterns_type_nonempty_and_deterministic() -> None:
  first = CONTRACT.get_ignore_patterns()
  second = CONTRACT.get_ignore_patterns()
  assert isinstance(first, tuple)
  assert len(first) > 0
  assert first == second
  for pattern in first:
    assert isinstance(pattern, str)
    re.compile(pattern)


@pytest.mark.parametrize(
  ("path", "should_ignore"),
  [
    pytest.param("/.snapshots", True, id="root_hidden_entry"),
    pytest.param("/.snapshots/1/snapshot", True, id="root_hidden_nested"),
    pytest.param("/home", True, id="home_root"),
    pytest.param("/home/alice/.bashrc", True, id="home_nested"),
    pytest.param("/home2/data", False, id="home_prefix_lookalike"),
    pytest.param("/var/lib/trued/state.json", True, id="var_nested"),
    pytest.param("/tmp/file", True, id="tmp_nested"),
    pytest.param("/usr/bin/python", True, id="usr_bin"),
    pytest.param("/usr/local", False, id="usr_local_root"),
    pytest.param("/usr/local/bin/custom", False, id="usr_local_bin"),
    pytest.param("/usr/localfoo/bar", True, id="usr_local_lookalike"),
    pytest.param("/etc/pacman.conf", True, id="pacman_conf"),
    pytest.param("/etc/pacman.d/gnupg/pubring.gpg", True, id="pacman_gnupg"),
    pytest.param("/etc/pacman.d/mirrorlist-backup", True, id="mirrorlist_backup"),
    pytest.param("/etc/pacman.d/mirrorlist", False, id="mirrorlist_regular"),
    pytest.param("/etc/passwd", True, id="passwd"),
    pytest.param("/etc/passwd-", True, id="passwd_backup"),
    pytest.param("/etc/sudoers.d/wheel", True, id="sudoers_dir"),
    pytest.param("/etc/ssh/sshd_config", True, id="ssh_config"),
    pytest.param("/etc/hosts", True, id="hosts"),
    pytest.param("/etc/hosts.allow", True, id="hosts_allow"),
    pytest.param("/etc/hosts.deny", True, id="hosts_deny"),
    pytest.param("/etc/systemd/system/sshd.service", True, id="systemd_system"),
    pytest.param("/etc/systemd/user/app.service", True, id="systemd_user"),
    pytest.param("/etc/systemd/journald.conf", False, id="systemd_journald_conf"),
    pytest.param("/etc/foo.pacnew", True, id="pacnew_suffix"),
    pytest.param("/etc/foo.pacsave", True, id="pacsave_suffix"),
    pytest.param("/etc/foo.pacnew.bak", False, id="pacnew_not_at_end"),
    pytest.param("/etc/custom/app.conf", False, id="custom_etc_file"),
    pytest.param("", False, id="empty_string"),
    pytest.param("etc/passwd", False, id="relative_path"),
    pytest.param("/etc/café🚀.conf", False, id="unicode_custom_etc"),
    pytest.param("/etc/foo\x00.pacnew", True, id="null_byte_before_pacnew"),
  ],
)
def test_ignore_patterns_matching_matrix(path: str, should_ignore: bool) -> None:
  patterns = CONTRACT.get_ignore_patterns()
  assert _matches_any(path, patterns) is should_ignore


def test_get_pacman_managed_filters_dirs_and_prefixes_slash(monkeypatch: pytest.MonkeyPatch) -> None:
  captured_args: list[tuple[str, str]] = []

  class FakePkg:
    def __init__(self, files: list[tuple[str, int, int]]) -> None:
      self.files = files

  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache = [
        FakePkg(
          [
            ("etc/", 0, 0o755),
            ("etc/pacman.conf", 1024, 0o644),
            ("usr/bin/env", 512, 0o755),
            ("usr/share/café 🚀/readme.txt", 10, 0o644),
          ]
        ),
        FakePkg(
          [
            ("etc/pacman.conf", 1024, 0o644),  # duplicate across packages
            ("var/lib/", 0, 0o755),
          ]
        ),
      ]

  class FakeHandle:
    def __init__(self, root: str, dbpath: str) -> None:
      captured_args.append((root, dbpath))

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)

  result = CONTRACT.get_pacman_managed(root="/mnt/root", dbpath="/mnt/db")
  assert captured_args == [("/mnt/root", "/mnt/db")]
  assert result == {
    "/etc/pacman.conf",
    "/usr/bin/env",
    "/usr/share/café 🚀/readme.txt",
  }


def test_get_pacman_managed_empty_pkgcache(monkeypatch: pytest.MonkeyPatch) -> None:
  class FakeLocalDb:
    def __init__(self) -> None:
      self.pkgcache: list[object] = []

  class FakeHandle:
    def __init__(self, root: str, dbpath: str) -> None:
      pass

    def get_localdb(self) -> FakeLocalDb:
      return FakeLocalDb()

  monkeypatch.setattr(pyalpm, "Handle", FakeHandle)
  assert CONTRACT.get_pacman_managed() == set()


def test_get_pacman_managed_missing_dbpath_raises(tmp_path) -> None:
  missing_db = str(tmp_path / "nonexistent_pacman_db")
  with pytest.raises((pyalpm.error, OSError)):
    CONTRACT.get_pacman_managed(root=str(tmp_path), dbpath=missing_db)


@pytest.mark.parametrize(
  ("bad_root", "bad_db"),
  [
    pytest.param(None, "/var/lib/pacman", id="none_root"),
    pytest.param("/", None, id="none_dbpath"),
    pytest.param(0, "/var/lib/pacman", id="int_zero_root"),
    pytest.param(sys.maxsize, "/var/lib/pacman", id="int_max_root"),
  ],
)
def test_get_pacman_managed_wrong_types(bad_root: object, bad_db: object) -> None:
  with pytest.raises((TypeError, pyalpm.error)):
    CONTRACT.get_pacman_managed(root=bad_root, dbpath=bad_db)  # type: ignore[arg-type]
