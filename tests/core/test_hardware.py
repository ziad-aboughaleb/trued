"""Tests for trued.core.hardware."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.core import hardware
from trued.core.hardware import Hardware


@pytest.fixture(autouse=True)
def reset_hardware() -> Iterator[None]:
  Hardware.reset()
  yield
  Hardware.reset()


def test_hardware_singleton_caches_info(monkeypatch: pytest.MonkeyPatch) -> None:
  calls = 0

  def fake_vendor() -> str:
    nonlocal calls
    calls += 1
    return "GenuineIntel"

  monkeypatch.setattr(hardware.platform, "node", lambda: "archbox")
  monkeypatch.setattr(hardware.platform, "machine", lambda: "x86_64")
  monkeypatch.setattr(hardware, "_read_cpu_vendor", fake_vendor)
  monkeypatch.setattr(hardware, "_read_gpus", lambda: ("GPU 1",))
  monkeypatch.setattr(hardware, "_is_laptop", lambda: True)

  a = Hardware()
  b = Hardware()

  assert a is b
  assert calls == 1
  assert a.info.hostname == "archbox"
  assert a.info.arch == "x86_64"
  assert a.info.cpu_vendor == "GenuineIntel"
  assert a.info.gpus == ("GPU 1",)
  assert a.info.is_laptop is True


def test_read_cpu_vendor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  cpuinfo = tmp_path / "cpuinfo"
  cpuinfo.write_text("processor\t: 0\nvendor_id\t: AuthenticAMD\n", encoding="utf-8")

  real_path = hardware.Path
  monkeypatch.setattr(
    hardware,
    "Path",
    lambda p: cpuinfo if p == "/proc/cpuinfo" else real_path(p),
  )
  assert hardware._read_cpu_vendor() == "AuthenticAMD"


def test_read_gpus_filters_vga_and_3d(monkeypatch: pytest.MonkeyPatch) -> None:
  stdout = (
    '00:02.0 "VGA compatible controller" "Intel" "Iris Xe"\n'
    '01:00.0 "3D controller" "NVIDIA" "GA107"\n'
    '02:00.0 "Network controller" "Intel" "Wi-Fi 6"\n'
  )
  monkeypatch.setattr(
    hardware,
    "run",
    lambda cmd, check=False, capture=True: SimpleNamespace(returncode=0, stdout=stdout),
  )
  assert hardware._read_gpus() == (
    '00:02.0 "VGA compatible controller" "Intel" "Iris Xe"',
    '01:00.0 "3D controller" "NVIDIA" "GA107"',
  )


def test_read_gpus_returns_empty_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(
    hardware,
    "run",
    lambda cmd, check=False, capture=True: SimpleNamespace(returncode=1, stdout=""),
  )
  assert hardware._read_gpus() == ()


def test_is_laptop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
  power = tmp_path / "power_supply"
  power.mkdir()
  (power / "AC").mkdir()

  real_path = hardware.Path
  monkeypatch.setattr(
    hardware,
    "Path",
    lambda p: power if p == "/sys/class/power_supply" else real_path(p),
  )
  assert hardware._is_laptop() is False

  (power / "BAT0").mkdir()
  assert hardware._is_laptop() is True
