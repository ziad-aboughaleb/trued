"""Adversarial tests for trued.common.layout."""

from __future__ import annotations

import pwd
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.common import layout as _mod

CONTRACT = SimpleNamespace(
  DEFAULT_FILE_MODE=_mod.DEFAULT_FILE_MODE,
  DEFAULT_DIR_MODE=_mod.DEFAULT_DIR_MODE,
  PathMeta=_mod.PathMeta,
  RepoLayout=_mod.RepoLayout,
  fast_scan=_mod.fast_scan,
  RepoError=_err_mod.RepoError,
)


def _make_valid_repo(root: Path) -> Path:
  (root / "files").mkdir(parents=True, exist_ok=True)
  (root / "home").mkdir(parents=True, exist_ok=True)
  (root / "modules").mkdir(parents=True, exist_ok=True)
  return root


def test_path_meta_defaults_and_immutability() -> None:
  meta = CONTRACT.PathMeta()
  assert meta.mode is None
  assert meta.no_sync is False
  with pytest.raises(AttributeError):
    meta.mode = 0o600  # type: ignore[misc]


def test_repo_layout_resolves_root_and_home_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  fake_home = tmp_path / "fake_home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  monkeypatch.delenv("SUDO_USER", raising=False)
  monkeypatch.delenv("USER", raising=False)

  rel_root = tmp_path / "sub" / ".." / "repo"
  layout = CONTRACT.RepoLayout(root=rel_root)
  assert layout.root == (tmp_path / "repo").resolve()
  assert layout.home_path == fake_home
  assert layout.files_dir == layout.root / "files"
  assert layout.home_dir == layout.root / "home"
  assert layout.modules_dir == layout.root / "modules"


def test_repo_layout_unknown_user_raises_repo_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  def fake_getpwnam(name: str) -> object:
    raise KeyError(name)

  monkeypatch.setattr(pwd, "getpwnam", fake_getpwnam)
  with pytest.raises(CONTRACT.RepoError):
    CONTRACT.RepoLayout(root=tmp_path, user="ghost_user_xyz")


def test_repo_layout_missing_and_validate(tmp_path: Path) -> None:
  layout = CONTRACT.RepoLayout(root=tmp_path, user="")
  assert set(layout.missing()) == {layout.files_dir, layout.home_dir, layout.modules_dir}
  with pytest.raises(CONTRACT.RepoError):
    layout.validate_repo()

  _make_valid_repo(tmp_path)
  assert layout.missing() == []
  assert layout.validate_repo() is layout


@pytest.mark.parametrize(
  ("rel_path", "expected_subpath", "expected_mode", "expected_no_sync"),
  [
    pytest.param("files/etc/fstab", "/etc/fstab", None, False, id="simple_system_file"),
    pytest.param("files/etc/0600.shadow", "/etc/shadow", 0o600, False, id="three_digit_mode"),
    pytest.param("files/usr/local/bin/4755.suid", "/usr/local/bin/suid", 0o4755, False, id="four_digit_mode"),
    pytest.param("files/etc/ns.resolv.conf", "/etc/resolv.conf", None, True, id="nosync_prefix"),
    pytest.param("files/etc/ns.0640.secret.conf", "/etc/secret.conf", 0o640, True, id="nosync_then_mode"),
    pytest.param("files/etc/0640.ns.secret.conf", "/etc/secret.conf", 0o640, True, id="mode_then_nosync"),
    pytest.param("files/etc/0600.0644.conf", "/etc/conf", 0o644, False, id="chained_modes_last_wins"),
    pytest.param("files/etc/800.conf", "/etc/800.conf", None, False, id="invalid_octal_digit_8"),
    pytest.param("files/etc/99.conf", "/etc/99.conf", None, False, id="two_digit_not_mode"),
    pytest.param("files/etc/12345.conf", "/etc/12345.conf", None, False, id="five_digit_not_mode"),
    pytest.param("files/etc/ns.", "/etc/ns.", None, False, id="trailing_dot_no_name"),
    pytest.param("files/etc/café 🚀.conf", "/etc/café 🚀.conf", None, False, id="unicode_emoji_filename"),
    pytest.param("home/.bashrc", "HOME/.bashrc", None, False, id="home_dotfile"),
    pytest.param("home/.ssh/0600.id_ed25519", "HOME/.ssh/id_ed25519", 0o600, False, id="home_nested_mode"),
    pytest.param("home/ns.cache.json", "HOME/cache.json", None, True, id="home_nosync"),
  ],
)
def test_repo_to_system_valid_mappings(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  rel_path: str,
  expected_subpath: str,
  expected_mode: int | None,
  expected_no_sync: bool,
) -> None:
  fake_home = tmp_path / "user_home"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")

  for candidate in (Path(rel_path), layout.root / rel_path):
    sys_path, meta = layout.repo_to_system(candidate)
    if expected_subpath.startswith("HOME/"):
      expected = fake_home / expected_subpath.removeprefix("HOME/")
    else:
      expected = Path(expected_subpath)
    assert sys_path == expected
    assert meta == CONTRACT.PathMeta(mode=expected_mode, no_sync=expected_no_sync)


@pytest.mark.parametrize(
  "bad_repo_path",
  [
    pytest.param(Path(""), id="empty_path"),
    pytest.param(Path("files"), id="bare_files_dir"),
    pytest.param(Path("home"), id="bare_home_dir"),
    pytest.param(Path("modules/base.py"), id="modules_dir_rejected"),
    pytest.param(Path("unsorted/etc/foo"), id="unknown_prefix"),
    pytest.param(Path("files/etc/../passwd"), id="traversal_dotdot"),
    pytest.param(Path("/outside/repo/files/etc/foo"), id="outside_repo_absolute"),
  ],
)
def test_repo_to_system_invalid_paths_raise_repo_error(tmp_path: Path, bad_repo_path: Path) -> None:
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")
  with pytest.raises(CONTRACT.RepoError):
    layout.repo_to_system(bad_repo_path)


def test_system_to_repo_maps_files_and_home_with_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  fake_home = tmp_path / "alice"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")

  default_file = fake_home / ".bashrc"
  default_file.write_text("export A=1\n")
  default_file.chmod(0o644)
  assert layout.system_to_repo(default_file) == layout.home_dir / ".bashrc"

  secret_file = fake_home / ".ssh" / "id"
  secret_file.parent.mkdir()
  secret_file.write_text("key")
  secret_file.chmod(0o600)
  assert layout.system_to_repo(secret_file) == layout.home_dir / ".ssh" / "600.id"

  suid_file = tmp_path / "suid_bin"
  suid_file.write_text("bin")
  suid_file.chmod(0o4755)
  rel_suid = suid_file.relative_to("/")
  assert layout.system_to_repo(suid_file) == layout.files_dir / rel_suid.with_name("4755.suid_bin")

  symlink_file = fake_home / "link"
  symlink_file.symlink_to(default_file)
  assert layout.system_to_repo(symlink_file) == layout.home_dir / "link"

  nonexistent_sys = Path("/etc/trued-does-not-exist")
  assert layout.system_to_repo(nonexistent_sys) == layout.files_dir / "etc" / "trued-does-not-exist"


@pytest.mark.parametrize(
  "bad_sys_path",
  [
    pytest.param(Path("relative/file"), id="relative_path"),
    pytest.param(Path("/"), id="bare_root"),
    pytest.param(Path("/etc/../passwd"), id="traversal_dotdot"),
  ],
)
def test_system_to_repo_invalid_paths_raise(tmp_path: Path, bad_sys_path: Path) -> None:
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")
  with pytest.raises(CONTRACT.RepoError):
    layout.system_to_repo(bad_sys_path)


def test_system_to_repo_rejects_bare_home_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  fake_home = tmp_path / "alice"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")
  with pytest.raises(CONTRACT.RepoError):
    layout.system_to_repo(fake_home)


def test_system_to_repo_double_leading_slash_does_not_leak_value_error(tmp_path: Path) -> None:
  """POSIX double-slash path '//etc/foo' is_absolute() is True, must raise RepoError not ValueError."""
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")
  with pytest.raises(CONTRACT.RepoError):
    layout.system_to_repo(Path("//etc/foo"))


@pytest.mark.parametrize(
  "filename",
  [
    pytest.param("404.html", id="numeric_prefix_html"),
    pytest.param("ns.conf", id="ns_dot_conf"),
  ],
)
def test_roundtrip_filename_starting_with_prefix_pattern(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  filename: str,
) -> None:
  """Round-trip system_to_repo -> repo_to_system must preserve ordinary filenames like '404.html' or 'ns.conf'."""
  fake_home = tmp_path / "alice"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")

  orig = fake_home / filename
  orig.write_text("data")
  orig.chmod(0o644)
  mapped = layout.system_to_repo(orig)
  roundtripped, _meta = layout.repo_to_system(mapped)
  assert roundtripped == orig


def test_roundtrip_metamorphic_property(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  fake_home = tmp_path / "alice"
  fake_home.mkdir()
  monkeypatch.setenv("HOME", str(fake_home))
  layout = CONTRACT.RepoLayout(root=tmp_path / "repo", user="")

  for rel in ("a.txt", "nested/dir/config.toml", ".hidden", "café/🚀.txt"):
    p = fake_home / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    p.chmod(0o600)
    repo_p = layout.system_to_repo(p)
    back, meta = layout.repo_to_system(repo_p)
    assert back == p
    assert meta.mode == 0o600
    assert meta.no_sync is False


def test_fast_scan_symlinks_ignores_and_monotonicity(tmp_path: Path) -> None:
  (tmp_path / "keep").mkdir()
  (tmp_path / "keep" / "a.txt").write_text("a")
  (tmp_path / "keep" / "b.log").write_text("b")
  (tmp_path / "skip_dir").mkdir()
  (tmp_path / "skip_dir" / "secret.txt").write_text("s")
  (tmp_path / "broken_link").symlink_to(tmp_path / "missing_target")
  (tmp_path / "dir_link").symlink_to(tmp_path / "keep")

  all_entries = set(CONTRACT.fast_scan(tmp_path))
  # Symlinks yielded, directory symlink NOT descended into
  assert tmp_path / "keep" / "a.txt" in all_entries
  assert tmp_path / "keep" / "b.log" in all_entries
  assert tmp_path / "broken_link" in all_entries
  assert tmp_path / "dir_link" in all_entries
  assert tmp_path / "skip_dir" / "secret.txt" in all_entries

  exact_set = {str(tmp_path / "skip_dir")}
  exact_snapshot = set(exact_set)
  pruned = set(CONTRACT.fast_scan(tmp_path, ignore_exact=exact_set, ignore_patterns=(r"\.log$",)))
  assert exact_set == exact_snapshot  # input isolation
  assert pruned < all_entries  # strict monotonicity
  assert tmp_path / "skip_dir" / "secret.txt" not in pruned
  assert tmp_path / "keep" / "b.log" not in pruned
  assert tmp_path / "keep" / "a.txt" in pruned


def test_fast_scan_single_pass_generator_patterns_and_missing_root(tmp_path: Path) -> None:
  assert list(CONTRACT.fast_scan(tmp_path / "does_not_exist")) == []

  (tmp_path / "a.txt").write_text("a")
  (tmp_path / "b.tmp").write_text("b")
  pat_gen = (p for p in [r"\.tmp$"])
  found = list(CONTRACT.fast_scan(tmp_path, ignore_patterns=pat_gen))
  assert found == [tmp_path / "a.txt"]


def test_fast_scan_on_regular_file_root_handles_gracefully(tmp_path: Path) -> None:
  """Passing a regular file as root to fast_scan should return empty, not crash with NotADirectoryError."""
  file_path = tmp_path / "regular.txt"
  file_path.write_text("hello")
  assert list(CONTRACT.fast_scan(file_path)) == []


@pytest.mark.parametrize(
  "bad_val",
  [
    pytest.param(0, id="int_zero"),
    pytest.param(-1, id="negative_one"),
    pytest.param(sys.maxsize, id="sys_maxsize"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(None, id="none"),
  ],
)
def test_fast_scan_invalid_root_type_raises(bad_val: object) -> None:
  with pytest.raises(TypeError):
    list(CONTRACT.fast_scan(bad_val))  # type: ignore[arg-type]
