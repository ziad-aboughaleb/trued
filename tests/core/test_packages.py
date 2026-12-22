"""Adversarial tests for trued.core.packages."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.core import packages as _mod

CONTRACT = SimpleNamespace(
  CHROOT_DIR=_mod.CHROOT_DIR,
  AUR_URL=_mod.AUR_URL,
  split_packages=_mod.split_packages,
  list_installed=_mod.list_installed,
  list_missing=_mod.list_missing,
  list_extra=_mod.list_extra,
  install=_mod.install,
  remove=_mod.remove,
  CommandError=_err_mod.CommandError,
)


def _mock_pacman_query(
  monkeypatch: pytest.MonkeyPatch,
  *,
  native_out: str = "",
  aur_out: str = "",
  native_rc: int = 0,
  aur_rc: int = 0,
  raise_fnf: bool = False,
  calls: list[list[str]] | None = None,
) -> None:
  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if calls is not None:
      calls.append(cmd)
    if raise_fnf:
      raise FileNotFoundError(cmd[0])
    if cmd == ["pacman", "-Qqen"]:
      return subprocess.CompletedProcess(cmd, native_rc, stdout=native_out, stderr="")
    if cmd == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, aur_rc, stdout=aur_out, stderr="")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)


@pytest.mark.parametrize(
  ("items", "expected"),
  [
    pytest.param([], ([], []), id="empty_list"),
    pytest.param(set(), ([], []), id="empty_set"),
    pytest.param(["vim", "git", "vim"], (["git", "vim"], []), id="dedupe_and_sort_native"),
    pytest.param(["aur:yay", "git", "aur:paru", "aur:yay"], (["git"], ["paru", "yay"]), id="mixed_native_and_aur"),
    pytest.param(["aur:aur:double"], ([], ["aur:double"]), id="only_strips_single_prefix"),
  ],
)
def test_split_packages_matrix_and_input_isolation(
  items: list[str] | set[str],
  expected: tuple[list[str], list[str]],
) -> None:
  snapshot = type(items)(items)
  native, aur = CONTRACT.split_packages(items)
  assert items == snapshot
  assert (native, aur) == expected


def test_split_packages_metamorphic_invariants() -> None:
  samples = ["zsh", "aur:paru", "base", "aur:yay", "aur:yay", "neovim"]
  native, aur = CONTRACT.split_packages(samples)
  assert native == sorted(native)
  assert aur == sorted(aur)
  assert len(native) + len(aur) == len(set(samples))


@pytest.mark.parametrize(
  "bad_input",
  [
    pytest.param(None, id="none"),
    pytest.param(0, id="int_zero"),
    pytest.param([["unhashable"]], id="nested_unhashable_list"),
    pytest.param([None], id="list_containing_none"),
  ],
)
def test_split_packages_invalid_inputs_raise(bad_input: object) -> None:
  with pytest.raises((TypeError, AttributeError)):
    CONTRACT.split_packages(bad_input)  # type: ignore[arg-type]


def test_list_installed_parses_native_and_foreign_and_handles_failures(monkeypatch: pytest.MonkeyPatch) -> None:
  _mock_pacman_query(monkeypatch, native_out=" git \n\nvim\n", aur_out=" paru \n")
  assert CONTRACT.list_installed() == {"git", "vim", "aur:paru"}

  _mock_pacman_query(monkeypatch, native_rc=1, aur_rc=1, native_out="ignored\n", aur_out="ignored\n")
  assert CONTRACT.list_installed() == set()

  _mock_pacman_query(monkeypatch, raise_fnf=True)
  assert CONTRACT.list_installed() == set()


def test_list_missing_computes_set_difference(monkeypatch: pytest.MonkeyPatch) -> None:
  _mock_pacman_query(monkeypatch, native_out="git\nbash\n", aur_out="yay\n")
  declared = ["git", "neovim", "aur:yay", "aur:paru"]
  snapshot = list(declared)
  missing_native, missing_aur = CONTRACT.list_missing(declared)
  assert declared == snapshot
  assert missing_native == ["neovim"]
  assert missing_aur == ["paru"]


def test_install_all_present_does_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  calls: list[list[str]] = []
  _mock_pacman_query(monkeypatch, native_out="git\n", aur_out="yay\n", calls=calls)
  CONTRACT.install(["git", "aur:yay"], chroot_dir=tmp_path / "chroot", dry_run=False)
  assert calls == [["pacman", "-Qqen"], ["pacman", "-Qqem"]]


def test_install_dry_run_skips_mutations_and_commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  calls: list[list[str]] = []
  _mock_pacman_query(monkeypatch, native_out="", aur_out="", calls=calls)
  chroot = tmp_path / "chroot"
  CONTRACT.install(["vim", "aur:paru"], chroot_dir=chroot, dry_run=True)
  assert not chroot.exists()
  assert calls == [["pacman", "-Qqen"], ["pacman", "-Qqem"]]


def test_install_native_and_aur_new_chroot_happy_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  calls: list[list[str]] = []
  chroot = tmp_path / "chroot"
  chown_calls: list[tuple[str, str | None]] = []

  def fake_chown(path: object, user: object = None, group: object = None) -> None:
    chown_calls.append((str(path), str(user)))

  def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    calls.append(cmd)
    if cmd[:2] == ["pacman", "-Qqen"] or cmd[:2] == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    if cmd[0] == "git" and cmd[1] == "clone":
      dest = Path(cmd[-1])
      dest.mkdir(parents=True, exist_ok=True)
      (dest / "PKGBUILD").write_text("pkgname=paru")
    if cmd[0] == "makechrootpkg":
      cwd = Path(str(kwargs["cwd"]))
      (cwd / "paru-1.0-1-x86_64.pkg.tar.zst").write_text("archive")
      (cwd / "paru-1.0-1-x86_64.pkg.tar.zst.sig").write_text("sig")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)
  monkeypatch.setattr(shutil, "chown", fake_chown)

  CONTRACT.install(["git", "aur:paru"], chroot_dir=chroot, user="builder", dry_run=False)
  assert chroot.is_dir()
  assert any(c[:3] == ["pacman", "-S", "--needed"] for c in calls)
  assert any(c[0] == "mkarchroot" for c in calls)
  assert any(c[:2] == ["git", "clone"] for c in calls)
  assert any(c[0] == "makechrootpkg" for c in calls)
  u_cmds = [c for c in calls if c[:2] == ["pacman", "-U"]]
  assert len(u_cmds) == 1
  assert any(arg.endswith(".pkg.tar.zst") for arg in u_cmds[0])
  assert not any(arg.endswith(".sig") for arg in u_cmds[0])
  assert len(chown_calls) >= 2


def test_install_aur_existing_chroot_and_missing_artifact_raises(
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
) -> None:
  calls: list[list[str]] = []
  chroot = tmp_path / "chroot"
  (chroot / "root").mkdir(parents=True)

  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    calls.append(cmd)
    if cmd[:2] == ["pacman", "-Qqen"] or cmd[:2] == ["pacman", "-Qqem"]:
      return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    if cmd[0] == "git" and cmd[1] == "clone":
      Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.install(["aur:broken"], chroot_dir=chroot, dry_run=False)
  assert any(c[0] == "arch-nspawn" for c in calls)


@pytest.mark.parametrize(
  "bad_pkg",
  [
    pytest.param("aur:", id="empty_aur_name"),
    pytest.param("aur:../escape", id="traversal_aur_name"),
    pytest.param("aur:foo\x00bar", id="null_byte_aur_name"),
  ],
)
def test_install_rejects_malformed_aur_package_names(
  monkeypatch: pytest.MonkeyPatch,
  tmp_path: Path,
  bad_pkg: str,
) -> None:
  """Malformed AUR package names should fail validation before invoking git/tempdir."""
  calls: list[list[str]] = []
  _mock_pacman_query(monkeypatch, calls=calls)
  (tmp_path / "chroot" / "root").mkdir(parents=True)
  with pytest.raises((CONTRACT.CommandError, ValueError)):
    CONTRACT.install([bad_pkg], chroot_dir=tmp_path / "chroot", dry_run=False)
  assert not any(c[0] == "git" for c in calls)


@pytest.mark.parametrize("bad_val", [None, 0, -1, sys.maxsize])
def test_install_wrong_types_raise(bad_val: object) -> None:
  with pytest.raises(TypeError):
    CONTRACT.install(bad_val)  # type: ignore[arg-type]


def test_list_extra_computes_undeclared_without_aur_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
  _mock_pacman_query(monkeypatch, native_out="git\nhtop\n", aur_out="yay\nparu\n")
  declared = ["git", "aur:yay"]
  snapshot = list(declared)
  extra = CONTRACT.list_extra(declared)
  assert declared == snapshot
  assert extra == ["htop", "paru"]


def test_remove_empty_or_dry_run_skips_pacman(monkeypatch: pytest.MonkeyPatch) -> None:
  calls: list[list[str]] = []
  _mock_pacman_query(monkeypatch, calls=calls)

  CONTRACT.remove([], dry_run=False)
  CONTRACT.remove(["   ", ""], dry_run=False)
  CONTRACT.remove(["htop", "aur:paru"], dry_run=True)
  assert calls == []


def test_remove_strips_aur_prefix_dedupes_and_runs_pacman_rns(monkeypatch: pytest.MonkeyPatch) -> None:
  calls: list[list[str]] = []
  _mock_pacman_query(monkeypatch, calls=calls)

  CONTRACT.remove(["aur:paru", "htop", "paru"], dry_run=False)
  assert calls == [["pacman", "-Rns", "--noconfirm", "htop", "paru"]]
