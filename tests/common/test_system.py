"""Tests for trued.common.system."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from trued.common import system

# --- SystemFacts immutability ---


def test_system_facts_is_frozen() -> None:
  facts = system.SystemFacts(
    hostname="box",
    cpu_vendor="amd",
    gpu_vendors=("amd",),
    is_laptop=False,
  )
  with pytest.raises(FrozenInstanceError):
    facts.hostname = "other"  # type: ignore[misc]


# --- _detect_hostname ---


def test_detect_hostname_uses_socket(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(system.socket, "gethostname", lambda: "thinkpad")
  assert system._detect_hostname() == "thinkpad"


# --- _detect_cpu_vendor ---


@pytest.mark.parametrize(
  ("content", "expected"),
  [
    ("processor\t: 0\nvendor_id\t: AuthenticAMD\nmodel name\t: Ryzen\n", "amd"),
    ("processor\t: 0\nvendor_id\t: GenuineIntel\nmodel name\t: Core\n", "intel"),
    ("processor\t: 0\nvendor_id\t: CustomVendor\n", "customvendor"),
    ("processor\t: 0\nmodel name\t: ARM\n", "unknown"),
    ("", "unknown"),
  ],
)
def test_detect_cpu_vendor(tmp_path: Path, content: str, expected: str) -> None:
  cpuinfo = tmp_path / "cpuinfo"
  cpuinfo.write_text(content, encoding="utf-8")
  assert system._detect_cpu_vendor(cpuinfo) == expected


def test_detect_cpu_vendor_missing_file_returns_unknown(tmp_path: Path) -> None:
  assert system._detect_cpu_vendor(tmp_path / "missing") == "unknown"


def test_detect_cpu_vendor_handles_oserror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  cpuinfo = tmp_path / "cpuinfo"
  cpuinfo.write_text("vendor_id\t: AuthenticAMD\n", encoding="utf-8")

  def raise_perm(self: Path, *args: object, **kwargs: object) -> str:
    raise PermissionError("denied")

  monkeypatch.setattr(Path, "read_text", raise_perm)
  assert system._detect_cpu_vendor(cpuinfo) == "unknown"


# --- _detect_gpu_vendors ---


def test_detect_gpu_vendors_maps_deduplicates_and_skips_connectors(tmp_path: Path) -> None:
  drm = tmp_path / "drm"
  drm.mkdir()

  # Mapped vendors + duplicate intel card
  for card, vendor in [
    ("card0", "0x8086\n"),
    ("card1", "0x10de\n"),
    ("card2", "0x8086\n"),
    ("card3", "0x1002\n"),
  ]:
    vendor_dir = drm / card / "device"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "vendor").write_text(vendor, encoding="utf-8")

  # Unmapped PCI vendor ID
  other = drm / "card4" / "device"
  other.mkdir(parents=True)
  (other / "vendor").write_text("0x1af4\n", encoding="utf-8")

  # Connector node (no device/vendor)
  (drm / "card0-DP-1").mkdir()

  # Non-card entry
  other_entry = drm / "renderD128" / "device"
  other_entry.mkdir(parents=True)
  (other_entry / "vendor").write_text("0x9999\n", encoding="utf-8")

  assert system._detect_gpu_vendors(drm) == ("intel", "nvidia", "amd", "0x1af4")


def test_detect_gpu_vendors_normalizes_case_and_whitespace(tmp_path: Path) -> None:
  drm = tmp_path / "drm"
  for card, vendor in [("card0", "  0X8086 \n"), ("card1", "\t0x10DE\n"), ("card2", "0x10de")]:
    vendor_dir = drm / card / "device"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "vendor").write_text(vendor, encoding="utf-8")

  assert system._detect_gpu_vendors(drm) == ("intel", "nvidia")


def test_detect_gpu_vendors_missing_dir_returns_empty_tuple(tmp_path: Path) -> None:
  assert system._detect_gpu_vendors(tmp_path / "missing_drm") == ()


def test_detect_gpu_vendors_unreadable_card_aborts_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
  """Documents current behavior: try/except wraps the whole loop so an OSError returns ()."""
  drm = tmp_path / "drm"
  for card, vendor in [("card0", "0x8086"), ("card1", "0x1002")]:
    vendor_dir = drm / card / "device"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "vendor").write_text(vendor, encoding="utf-8")

  orig_read_text = Path.read_text

  def fail_on_card0(self: Path, *args: object, **kwargs: object) -> str:
    if "card0" in str(self):
      raise OSError("device busy")
    return orig_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

  monkeypatch.setattr(Path, "read_text", fail_on_card0)
  assert system._detect_gpu_vendors(drm) == ()


# --- _detect_is_laptop ---


@pytest.mark.parametrize("chassis", ["8", "9", "10", "14", "30", "31", "32"])
def test_detect_is_laptop_true_for_laptop_chassis_types(tmp_path: Path, chassis: str) -> None:
  chassis_file = tmp_path / "chassis_type"
  chassis_file.write_text(f"{chassis}\n", encoding="utf-8")
  ps_dir = tmp_path / "power_supply"
  ps_dir.mkdir()

  assert system._detect_is_laptop(chassis_file, ps_dir) is True


def test_detect_is_laptop_falls_back_to_battery_supply(tmp_path: Path) -> None:
  chassis_file = tmp_path / "chassis_type"
  chassis_file.write_text("3\n", encoding="utf-8")  # Desktop
  ps_dir = tmp_path / "power_supply"
  (ps_dir / "AC").mkdir(parents=True)
  (ps_dir / "BAT0").mkdir(parents=True)

  assert system._detect_is_laptop(chassis_file, ps_dir) is True


def test_detect_is_laptop_falls_back_to_battery_when_chassis_unreadable(
  tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
  chassis_file = tmp_path / "chassis_type"
  chassis_file.write_text("3\n", encoding="utf-8")
  ps_dir = tmp_path / "power_supply"
  (ps_dir / "BAT1").mkdir(parents=True)

  def fail_read(self: Path, *args: object, **kwargs: object) -> str:
    raise PermissionError("denied")

  monkeypatch.setattr(Path, "read_text", fail_read)
  assert system._detect_is_laptop(chassis_file, ps_dir) is True


@pytest.mark.parametrize("bad_chassis", ["3", "", "unknown", "999", "  \n"])
def test_detect_is_laptop_non_laptop_or_unknown_chassis_without_battery_is_false(
  tmp_path: Path, bad_chassis: str
) -> None:
  chassis_file = tmp_path / "chassis_type"
  chassis_file.write_text(bad_chassis, encoding="utf-8")
  ps_dir = tmp_path / "power_supply"
  ps_dir.mkdir()

  assert system._detect_is_laptop(chassis_file, ps_dir) is False


def test_detect_is_laptop_missing_paths_returns_false(tmp_path: Path) -> None:
  assert system._detect_is_laptop(tmp_path / "no_chassis", tmp_path / "no_ps") is False


# --- detect_facts ---


def test_detect_facts_combines_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(system, "_detect_hostname", lambda: "archbox")
  monkeypatch.setattr(system, "_detect_cpu_vendor", lambda: "amd")
  monkeypatch.setattr(system, "_detect_gpu_vendors", lambda: ("intel", "nvidia"))
  monkeypatch.setattr(system, "_detect_is_laptop", lambda: True)

  facts = system.detect_facts()
  assert facts == system.SystemFacts(
    hostname="archbox",
    cpu_vendor="amd",
    gpu_vendors=("intel", "nvidia"),
    is_laptop=True,
  )
