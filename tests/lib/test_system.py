"""Adversarial tests for trued.lib.system."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from trued.lib import system


def _setup_fake_sysfs(
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
  files: dict[str, str | bytes],
  dirs: tuple[str, ...] = (),
) -> None:
  """Map /etc, /var, /proc, /sys reads inside detect_facts() to tmp_path."""
  sysroot = tmp_path / "sysroot"
  sysroot.mkdir(exist_ok=True)
  for d in dirs:
    (sysroot / d.lstrip("/")).mkdir(parents=True, exist_ok=True)
  for path, content in files.items():
    target = sysroot / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
      target.write_bytes(content)
    else:
      target.write_text(content, encoding="utf-8")

  import builtins
  import os

  real_open = builtins.open
  real_isdir = os.path.isdir
  real_scandir = os.scandir

  def _remap(path: object) -> object:
    if isinstance(path, str) and path.startswith(("/etc/", "/var/", "/proc/", "/sys/")):
      return str(sysroot / path.lstrip("/"))
    return path

  monkeypatch.setattr(builtins, "open", lambda f, *a, **kw: real_open(_remap(f), *a, **kw))
  monkeypatch.setattr(os.path, "isdir", lambda p: real_isdir(_remap(p)))
  monkeypatch.setattr(os, "scandir", lambda p=".": real_scandir(_remap(p)))


class TestDetectFacts:
  def test_detects_amd_laptop_multi_gpu_and_fqdn_hostname(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "thinkpad.home.arpa\n")
    _setup_fake_sysfs(
      tmp_path,
      monkeypatch,
      files={
        "/etc/machine-id": "  deadbeef01  \n",
        "/proc/cpuinfo": "processor\t: 0\nmalformed_line\nvendor_id\t: AuthenticAMD\n",
        "/sys/class/drm/card0/device/vendor": "0x1002\n",
        "/sys/class/drm/card1/device/vendor": "0x10DE\n",
        "/sys/class/drm/card10/device/vendor": "0x8086\n",
        "/sys/class/drm/card2/device/vendor": "0x1002\n",
        "/sys/class/drm/renderD128/device/vendor": "0x9999\n",
        "/sys/class/dmi/id/chassis_type": "10\n",
      },
    )

    facts = system.detect_facts()
    assert facts == system.SystemFacts(
      hostname="thinkpad",
      machine_id="deadbeef01",
      cpu_vendor="amd",
      gpu_vendors=("amd", "nvidia", "intel"),
      is_laptop=True,
    )

  def test_arm_cpu_dbus_fallback_desktop_chassis_overrides_battery(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "   ")
    _setup_fake_sysfs(
      tmp_path,
      monkeypatch,
      files={
        "/var/lib/dbus/machine-id": "dbus-id-42",
        "/proc/cpuinfo": "CPU implementer\t: 0x61\n",
        "/sys/class/drm/card0/device/vendor": "0x1234\n",
        "/sys/class/dmi/id/chassis_type": "3\n",
        "/sys/class/power_supply/BAT0/type": "Battery\n",
      },
      dirs=("/proc/acpi/button/lid/LID0",),
    )

    facts = system.detect_facts()
    assert facts.hostname == "unknown"
    assert facts.machine_id == "dbus-id-42"
    assert facts.cpu_vendor == "apple"
    assert facts.gpu_vendors == ("0x1234",)
    assert facts.is_laptop is False

  def test_unknown_chassis_uses_battery_fallback_and_ignores_device_scope_batteries(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "box")
    _setup_fake_sysfs(
      tmp_path,
      monkeypatch,
      files={
        "/proc/cpuinfo": b"\xff\xfeinvalid",
        "/sys/class/power_supply/hidpp_battery_0/type": "Battery\n",
        "/sys/class/power_supply/hidpp_battery_0/scope": "Device\n",
        "/sys/class/power_supply/BAT0/type": "Mains\n",
      },
    )
    facts_no_bat = system.detect_facts()
    assert facts_no_bat.machine_id == "unknown"
    assert facts_no_bat.cpu_vendor == "unknown"
    assert facts_no_bat.gpu_vendors == ()
    assert facts_no_bat.is_laptop is False

    # Adding a system Battery named BAT1 turns is_laptop True
    _setup_fake_sysfs(
      tmp_path,
      monkeypatch,
      files={
        "/sys/class/power_supply/BAT1/type": "Battery\n",
        "/sys/class/power_supply/BAT1/scope": "System\n",
      },
    )
    assert system.detect_facts().is_laptop is True

  def test_lid_directory_marks_laptop_when_chassis_absent(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "laptop")
    _setup_fake_sysfs(
      tmp_path,
      monkeypatch,
      files={"/proc/cpuinfo": "vendor_id: GenuineIntel\n"},
      dirs=("/proc/acpi/button/lid/LID0",),
    )
    facts = system.detect_facts()
    assert facts.cpu_vendor == "intel"
    assert facts.is_laptop is True
