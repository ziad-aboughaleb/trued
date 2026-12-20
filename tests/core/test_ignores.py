"""Adversarial behavioral tests for ignore rule building and path iteration."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common import paths, runner
from trued.common.errors import RepoError
from trued.core import ignores


def _make_layout(tmp_path: Path) -> paths.RepoLayout:
  root = tmp_path / "repo"
  layout = paths.RepoLayout(root=root)
  layout.files_dir.mkdir(parents=True, exist_ok=True)
  layout.home_dir.mkdir(parents=True, exist_ok=True)
  layout.modules_dir.mkdir(parents=True, exist_ok=True)
  return layout


def _stub_pacman_empty(monkeypatch: pytest.MonkeyPatch, lines: list[str] | None = None) -> None:
  payload = "\n".join(lines or [])
  monkeypatch.setattr(
    runner,
    "run",
    lambda *_args, **_kwargs: type("Res", (), {"returncode": 0, "stdout": payload})(),
  )


def test_build_ignore_patterns_rejects_missing_files_dir(tmp_path: Path) -> None:
  layout = paths.RepoLayout(root=tmp_path / "missing_repo")
  with pytest.raises(RepoError):
    ignores.build_ignore_patterns(layout)


def test_build_ignore_patterns_includes_files_and_home_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  _stub_pacman_empty(monkeypatch, ["/usr/bin/pacman_owned\n", "/etc/ignored_dir/\n"])
  layout = _make_layout(tmp_path)

  sys_root = tmp_path / "sysroot"
  home_root = tmp_path / "home"
  monkeypatch.setattr(layout, "home_path", home_root)
  monkeypatch.setattr(
    layout,
    "repo_to_system",
    lambda entry: (sys_root / entry.relative_to(layout.files_dir), None),
  )

  repo_file = layout.files_dir / "etc" / "app.conf"
  repo_file.parent.mkdir(parents=True, exist_ok=True)
  repo_file.write_text("ok", encoding="utf-8")

  home_file = layout.home_dir / ".config" / "dconf" / "user"
  home_file.parent.mkdir(parents=True, exist_ok=True)
  home_file.write_text("cfg", encoding="utf-8")

  rules = ignores.build_ignore_patterns(layout)
  assert ignores.is_ignored(sys_root / "etc" / "app.conf", rules) is True
  assert ignores.is_ignored(home_root / ".config" / "dconf" / "user", rules) is True
  assert ignores.is_ignored("/usr/bin/pacman_owned", rules) is True
  assert ignores.is_ignored("/etc/ignored_dir", rules) is False


@pytest.mark.parametrize(
  "candidate",
  [
    "/.snapshots/1",
    "/home/user/file",
    "/var/cache/pkg",
    "/usr/bin/bash",
    "/etc/sudoers",
    "/etc/ssh/sshd_config",
    "/etc/systemd/system/foo.service",
  ],
)
def test_critical_patterns_block_protected_paths(candidate: str) -> None:
  rules = ignores.IgnoreRules(
    patterns=tuple(
      ignores.__dict__["CRITICAL_PATTERNS"] and __import__("re").compile(p) for p in ignores.CRITICAL_PATTERNS
    ),
    exact=frozenset(),
  )
  assert ignores.is_ignored(candidate, rules) is True


def test_usr_local_is_not_blocked_by_critical_patterns() -> None:
  rules = ignores.build_ignore_patterns.__globals__["IgnoreRules"](
    patterns=tuple(__import__("re").compile(p) for p in ignores.CRITICAL_PATTERNS),
    exact=frozenset(),
  )
  assert ignores.is_ignored("/usr/local/bin/custom", rules) is False


def test_iter_unignored_files_yields_undeclared_and_stale_home_paths(tmp_path: Path) -> None:
  sys_root = tmp_path / "rootfs"
  home_root = sys_root / "home"
  (sys_root / "usr" / "local" / "bin").mkdir(parents=True)
  (home_root / "alice" / ".config").mkdir(parents=True)

  undeclared = sys_root / "usr" / "local" / "bin" / "rogue"
  undeclared.write_text("x", encoding="utf-8")

  declared_home = home_root / "alice" / ".config" / "keep"
  declared_home.write_text("keep", encoding="utf-8")

  stale_home = home_root / "alice" / ".config" / "stale"
  stale_home.write_text("stale", encoding="utf-8")

  broken_home_link = home_root / "alice" / ".config" / "broken_link"
  broken_home_link.symlink_to(tmp_path / "does_not_exist")

  rules = ignores.IgnoreRules(
    patterns=(),
    exact=frozenset({declared_home.as_posix()}),
  )
  managed = frozenset({declared_home.as_posix(), stale_home.as_posix(), broken_home_link.as_posix()})

  found = {
    p.as_posix()
    for p in ignores.iter_unignored_files(
      rules, sys_root, include_symlinks=True, state_managed=managed, home_root=home_root
    )
  }
  assert undeclared.as_posix() in found
  assert stale_home.as_posix() in found
  assert broken_home_link.as_posix() in found
  assert declared_home.as_posix() not in found


def test_iter_unignored_files_respects_include_symlinks_and_determinism(tmp_path: Path) -> None:
  root = tmp_path / "tree"
  root.mkdir()
  real_file = root / "a.txt"
  real_file.write_text("a", encoding="utf-8")
  link = root / "link.txt"
  link.symlink_to(tmp_path / "missing_target")

  rules = ignores.IgnoreRules(patterns=(), exact=frozenset())

  no_links = sorted(p.name for p in ignores.iter_unignored_files(rules, root, include_symlinks=False))
  assert no_links == ["a.txt"]

  with_links = sorted(p.name for p in ignores.iter_unignored_files(rules, root, include_symlinks=True))
  assert with_links == ["a.txt", "link.txt"]
