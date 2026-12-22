"""Adversarial tests for trued.common.system."""

from __future__ import annotations

import socket
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

from trued.common import system as _mod

CONTRACT = SimpleNamespace(
  SystemFacts=_mod.SystemFacts,
  detect_facts=_mod.detect_facts,
)


def _patch_sysfs(
  monkeypatch: pytest.MonkeyPatch,
  *,
  hostname: str = "archbox",
  cpuinfo: str | bytes | None = None,
  drm_cards: dict[str, str | None] | None = None,
  chassis_type: str | None = None,
  power_supplies: dict[str, dict[str, str]] | None = None,
) -> None:
  """Intercept OS boundary (socket + Path reads/listings for /proc and /sys only)."""
  monkeypatch.setattr(socket, "gethostname", lambda: hostname)

  orig_read_text = Path.read_text
  orig_iterdir = Path.iterdir

  def fake_read_text(self: Path, encoding: str = "utf-8", errors: str | None = None) -> str:
    s = str(self)
    if s == "/proc/cpuinfo":
      if cpuinfo is None:
        raise FileNotFoundError(s)
      if isinstance(cpuinfo, bytes):
        return cpuinfo.decode(encoding)
      return cpuinfo
    if s == "/sys/class/dmi/id/chassis_type":
      if chassis_type is None:
        raise FileNotFoundError(s)
      return chassis_type
    if s.startswith("/sys/class/drm/") and drm_cards is not None:
      parts = self.relative_to("/sys/class/drm").parts
      if len(parts) == 3 and parts[1:] == ("device", "vendor") and parts[0] in drm_cards:
        val = drm_cards[parts[0]]
        if val is None:
          raise FileNotFoundError(s)
        return val
      raise FileNotFoundError(s)
    if s.startswith("/sys/class/power_supply/") and power_supplies is not None:
      parts = self.relative_to("/sys/class/power_supply").parts
      if len(parts) == 2 and parts[0] in power_supplies and parts[1] in power_supplies[parts[0]]:
        return power_supplies[parts[0]][parts[1]]
      raise FileNotFoundError(s)
    return orig_read_text(self, encoding=encoding, errors=errors)

  def fake_iterdir(self: Path):
    s = str(self)
    if s == "/sys/class/drm":
      if drm_cards is None:
        raise FileNotFoundError(s)
      return iter([self / name for name in drm_cards])
    if s == "/sys/class/power_supply":
      if power_supplies is None:
        raise FileNotFoundError(s)
      return iter([self / name for name in power_supplies])
    return orig_iterdir(self)

  monkeypatch.setattr(Path, "read_text", fake_read_text)
  monkeypatch.setattr(Path, "iterdir", fake_iterdir)


def test_system_facts_is_frozen() -> None:
  facts = CONTRACT.SystemFacts(
    hostname="host",
    cpu_vendor="amd",
    gpu_vendors=("amd",),
    is_laptop=False,
  )
  with pytest.raises(FrozenInstanceError):
    facts.hostname = "mutated"  # type: ignore[misc]


@pytest.mark.parametrize(
  ("cpuinfo_text", "expected_vendor"),
  [
    pytest.param("processor\t: 0\nvendor_id\t: AuthenticAMD\n", "amd", id="x86_amd"),
    pytest.param("vendor_id : GenuineIntel\n", "intel", id="x86_intel"),
    pytest.param("vendor_id : CyrixInstead\n", "cyrixinstead", id="x86_other_lowercase"),
    pytest.param("CPU implementer : 0x41\n", "arm", id="arm_0x41"),
    pytest.param("CPU implementer : 0X51\n", "qualcomm", id="qualcomm_uppercase_hex"),
    pytest.param("CPU implementer : 0x61\n", "apple", id="apple_0x61"),
    pytest.param("CPU implementer : 0x4e\n", "0x4e", id="unknown_arm_implementer"),
    pytest.param("", "unknown", id="empty_cpuinfo"),
    pytest.param("model name : unknown\n", "unknown", id="no_vendor_line"),
    pytest.param(None, "unknown", id="missing_cpuinfo"),
  ],
)
def test_detect_facts_cpu_vendor_matrix(
  monkeypatch: pytest.MonkeyPatch,
  cpuinfo_text: str | None,
  expected_vendor: str,
) -> None:
  _patch_sysfs(monkeypatch, cpuinfo=cpuinfo_text)
  facts = CONTRACT.detect_facts()
  assert facts.cpu_vendor == expected_vendor


def test_detect_facts_gpu_vendors_dedup_sort_and_filter(monkeypatch: pytest.MonkeyPatch) -> None:
  _patch_sysfs(
    monkeypatch,
    drm_cards={
      "card1": "0x10de\n",
      "card0": "0x8086\n",
      "card2": "0X10DE\n",  # duplicate nvidia
      "card3": "0x1002\n",
      "card4": "0x9999\n",  # unknown hex
      "card5": None,  # missing vendor file
      "card0-DP-1": "0x10de\n",  # connector, not card\d+
      "renderD128": "0x10de\n",  # render node, not card\d+
    },
  )
  facts = CONTRACT.detect_facts()
  assert facts.gpu_vendors == ("intel", "nvidia", "amd", "0x9999")


@pytest.mark.parametrize(
  ("chassis_type", "supplies", "expected_laptop"),
  [
    pytest.param("10\n", None, True, id="chassis_notebook"),
    pytest.param("31", {"AC": {"type": "Mains"}}, True, id="chassis_convertible"),
    pytest.param("3", {"BAT0": {"type": "Battery", "scope": "System"}}, False, id="chassis_desktop_overrides_bat"),
    pytest.param("2", {"BAT0": {"type": "Battery"}}, True, id="unknown_chassis_falls_back_to_bat"),
    pytest.param(None, {"BAT1": {"type": "Battery", "scope": "System"}}, True, id="missing_chassis_bat1"),
    pytest.param(None, {"hidpp_battery_0": {"type": "Battery", "scope": "Device"}}, False, id="mouse_battery_ignored"),
    pytest.param(
      None, {"BAT_MOUSE": {"type": "Battery", "scope": "Device"}}, False, id="bat_prefix_device_scope_ignored"
    ),
    pytest.param(None, {"AC0": {"type": "Mains"}}, False, id="mains_only"),
    pytest.param(None, None, False, id="no_dmi_no_power_supply"),
  ],
)
def test_detect_facts_laptop_detection(
  monkeypatch: pytest.MonkeyPatch,
  chassis_type: str | None,
  supplies: dict[str, dict[str, str]] | None,
  expected_laptop: bool,
) -> None:
  _patch_sysfs(monkeypatch, chassis_type=chassis_type, power_supplies=supplies, hostname="my-🚀-host")
  facts = CONTRACT.detect_facts()
  assert facts.is_laptop is expected_laptop
  assert facts.hostname == "my-🚀-host"


def test_detect_facts_determinism(monkeypatch: pytest.MonkeyPatch) -> None:
  _patch_sysfs(
    monkeypatch,
    hostname="host1",
    cpuinfo="vendor_id : AuthenticAMD\n",
    drm_cards={"card0": "0x1002"},
    chassis_type="9",
  )
  assert CONTRACT.detect_facts() == CONTRACT.detect_facts()


def test_detect_facts_handles_corrupt_non_utf8_sysfs(monkeypatch: pytest.MonkeyPatch) -> None:
  """Corrupt non-UTF8 bytes in /proc/cpuinfo should not crash detect_facts."""
  _patch_sysfs(monkeypatch, cpuinfo=b"\xff\xfe\xfd")
  facts = CONTRACT.detect_facts()
  assert facts.cpu_vendor == "unknown"
