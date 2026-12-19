"""Tests for trued.core.injector."""

from __future__ import annotations

from pathlib import Path

import pytest

from trued.common.errors import RepoError
from trued.common.paths import RepoLayout
from trued.core import injector
from trued.core.hardware import Hardware, HardwareInfo
from trued.core.injector import build_globals, exec_module, load_all_modules


@pytest.fixture(autouse=True)
def _reset_singletons() -> None:
  Hardware.reset()


def _make_repo(root: Path) -> RepoLayout:
  (root / "files").mkdir(parents=True)
  (root / "home").mkdir(parents=True)
  (root / "modules").mkdir(parents=True)
  return RepoLayout(root=root)


def test_build_globals_uses_hardware_and_target_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  fake_hw = HardwareInfo(
    hostname="archbox",
    arch="x86_64",
    cpu_vendor="AuthenticAMD",
    gpus=("GPU0",),
    is_laptop=True,
  )
  monkeypatch.setattr(injector, "Hardware", lambda: type("H", (), {"info": fake_hw})())
  monkeypatch.setattr(injector, "_target_home", lambda: tmp_path)
  monkeypatch.setenv("SUDO_USER", "ziad")

  g = build_globals()
  assert g == {
    "USER": "ziad",
    "HOME": str(tmp_path),
    "HOSTNAME": "archbox",
    "ARCH": "x86_64",
    "CPU_VENDOR": "AuthenticAMD",
    "GPUS": ("GPU0",),
    "IS_LAPTOP": True,
  }


def test_exec_module_dynamic_and_injected_globals(tmp_path: Path) -> None:
  mod_file = tmp_path / "host.py"
  mod_file.write_text(
    """
PACKAGES = ["amd-ucode"] if CPU_VENDOR == "AuthenticAMD" else ["intel-ucode"]
if IS_LAPTOP:
  PACKAGES += ["tlp"]
def hook():
  pass
POST_HOOKS = [hook]
""",
    encoding="utf-8",
  )

  mod = exec_module(mod_file, extra_globals={"CPU_VENDOR": "AuthenticAMD", "IS_LAPTOP": True})
  assert mod.packages == ("amd-ucode", "tlp")
  assert len(mod.post_hooks) == 1


@pytest.mark.parametrize(
  "bad_code",
  [
    "import os\n",
    "from pathlib import Path\n",
    "x = __import__('os')\n",
    "open('/etc/passwd')\n",
    "eval('1+1')\n",
    "exec('pass')\n",
    "compile('1', '', 'eval')\n",
    "getattr(str, 'upper')\n",
    "globals()\n",
    "x = ().__class__\n",
  ],
)
def test_exec_module_blocks_escapes(tmp_path: Path, bad_code: str) -> None:
  mod_file = tmp_path / "bad.py"
  mod_file.write_text(bad_code, encoding="utf-8")
  with pytest.raises(RepoError):
    exec_module(mod_file, extra_globals={})


def test_load_all_modules_aggregates(tmp_path: Path) -> None:
  layout = _make_repo(tmp_path / "repo")
  (layout.modules_dir / "01-base.py").write_text("PACKAGES = ['base']\n", encoding="utf-8")
  (layout.modules_dir / "02-host.py").write_text("PACKAGES = [HOSTNAME]\n", encoding="utf-8")

  mset = load_all_modules(layout, extra_globals={"HOSTNAME": "archbox"})
  assert mset.packages == frozenset({"base", "archbox"})
