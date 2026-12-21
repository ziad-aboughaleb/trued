"""Adversarial pytest suite for trued.common.system."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from trued.common import system as system_module

# Contract bindings (update here if module/callable identifiers change)
DETECT_FACTS = system_module.detect_facts
FACTS_TYPE = system_module.SystemFacts


def _write_gpu_card(drm_dir: Path, card_name: str, vendor_id: str | None) -> None:
  dev_dir = drm_dir / card_name / "device"
  dev_dir.mkdir(parents=True, exist_ok=True)
  if vendor_id is not None:
    (dev_dir / "vendor").write_text(vendor_id, encoding="utf-8")


def test_facts_immutability_and_detect_facts_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(socket, "gethostname", lambda: "edge-node")
  monkeypatch.setattr(system_module, "_detect_cpu_vendor", lambda: "amd")
  monkeypatch.setattr(system_module, "_detect_gpu_vendors", lambda: ("amd", "nvidia"))
  monkeypatch.setattr(system_module, "_detect_is_laptop", lambda: True)

  facts = DETECT_FACTS()

  assert isinstance(facts, FACTS_TYPE)
  assert facts.hostname == "edge-node"
  assert facts.cpu_vendor == "amd"
  assert facts.gpu_vendors == ("amd", "nvidia")
  assert facts.is_laptop is True

  with pytest.raises(AttributeError):
    facts.hostname = "mutated"  # type: ignore[misc]


@pytest.mark.parametrize(
  ("cpuinfo_text", "expected"),
  [
    ("processor : 0\nvendor_id : AuthenticAMD\n", "amd"),
    ("vendor_id\t: GenuineIntel\n", "intel"),
    ("vendor_id : CentaurHauls\n", "centaurhauls"),
    ("flags : fpu vme\n", "unknown"),
    ("", "unknown"),
  ],
)
def test_cpu_vendor_parsing_and_fallbacks(tmp_path: Path, cpuinfo_text: str, expected: str) -> None:
  cpuinfo = tmp_path / "cpuinfo"
  cpuinfo.write_text(cpuinfo_text, encoding="utf-8")

  assert system_module._detect_cpu_vendor(cpuinfo) == expected
  assert system_module._detect_cpu_vendor(tmp_path / "missing_cpuinfo") == "unknown"


def test_gpu_vendor_deduplication_ordering_and_malformed_entries(tmp_path: Path) -> None:
  drm = tmp_path / "drm"
  _write_gpu_card(drm, "card10", "0x10DE\n")
  _write_gpu_card(drm, "card2", "0x8086\n")
  _write_gpu_card(drm, "card1", "0x10de\n")  # duplicate vendor after sorting
  _write_gpu_card(drm, "card0", "0X1234\n")  # unknown PCI vendor ID preserved raw, lowercased
  _write_gpu_card(drm, "card3", None)  # missing vendor file skipped
  (drm / "renderD128").mkdir(parents=True)  # non-card entry ignored

  first = system_module._detect_gpu_vendors(drm)
  second = system_module._detect_gpu_vendors(drm)

  assert first == second == ("0x1234", "nvidia", "intel")
  assert system_module._detect_gpu_vendors(tmp_path / "missing_drm") == ()


@pytest.mark.parametrize("chassis_code", ["8", "9", "10", "14", "30", "31", "32"])
def test_laptop_detection_via_dmi_chassis_codes(tmp_path: Path, chassis_code: str) -> None:
  chassis = tmp_path / "chassis_type"
  chassis.write_text(f"  {chassis_code}\n", encoding="utf-8")
  power = tmp_path / "power_supply"
  power.mkdir()

  assert system_module._detect_is_laptop(chassis, power) is True


def test_laptop_detection_via_battery_fallback_and_missing_files(tmp_path: Path) -> None:
  chassis = tmp_path / "chassis_type"
  chassis.write_text("3\n", encoding="utf-8")  # desktop chassis
  power_with_bat = tmp_path / "power_bat"
  (power_with_bat / "BAT0").mkdir(parents=True)
  (power_with_bat / "AC").mkdir(parents=True)

  assert system_module._detect_is_laptop(chassis, power_with_bat) is True

  power_no_bat = tmp_path / "power_ac_only"
  (power_no_bat / "AC").mkdir(parents=True)
  assert system_module._detect_is_laptop(chassis, power_no_bat) is False

  assert system_module._detect_is_laptop(tmp_path / "missing_chassis", tmp_path / "missing_power") is False
