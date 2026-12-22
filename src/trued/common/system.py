"""Runtime Linux system and hardware fact detection."""

from __future__ import annotations

import re
import socket
from dataclasses import dataclass
from pathlib import Path

_PCI_GPU_VENDORS: dict[str, str] = {
  "0x10de": "nvidia",
  "0x1002": "amd",
  "0x8086": "intel",
}

_ARM_CPU_IMPLEMENTERS: dict[str, str] = {
  "0x41": "arm",
  "0x51": "qualcomm",
  "0x61": "apple",
}

_CARD_RE = re.compile(r"^card\d+$")
_LAPTOP_CHASSIS_TYPES: frozenset[str] = frozenset({"8", "9", "10", "14", "30", "31", "32"})
_DESKTOP_CHASSIS_TYPES: frozenset[str] = frozenset({"3", "4", "5", "6", "7", "15", "16", "17", "23", "24", "35"})


@dataclass(frozen=True)
class SystemFacts:
  """Immutable snapshot of host metadata and hardware attributes."""

  hostname: str
  cpu_vendor: str
  gpu_vendors: tuple[str, ...]
  is_laptop: bool


def _read_text(path: Path) -> str | None:
  try:
    return path.read_text(encoding="utf-8").strip()
  except (OSError, UnicodeDecodeError):
    return None


def _detect_hostname() -> str:
  return socket.gethostname()


def _detect_cpu_vendor(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
  text = _read_text(cpuinfo)
  if not text:
    return "unknown"

  for line in text.splitlines():
    if line.startswith("vendor_id"):
      raw = line.split(":", 1)[1].strip().lower()
      if "amd" in raw:
        return "amd"
      if "intel" in raw:
        return "intel"
      return raw
    if line.startswith("CPU implementer"):
      raw = line.split(":", 1)[1].strip().lower()
      return _ARM_CPU_IMPLEMENTERS.get(raw, raw)

  return "unknown"


def _detect_gpu_vendors(drm_dir: Path = Path("/sys/class/drm")) -> tuple[str, ...]:
  vendors: list[str] = []
  try:
    entries = sorted(drm_dir.iterdir())
  except OSError:
    return ()

  for card in entries:
    if not _CARD_RE.fullmatch(card.name):
      continue
    vendor_id = _read_text(card / "device" / "vendor")
    if not vendor_id:
      continue
    key = vendor_id.lower()
    name = _PCI_GPU_VENDORS.get(key, key)
    if name not in vendors:
      vendors.append(name)

  return tuple(vendors)


def _detect_is_laptop(
  chassis_file: Path = Path("/sys/class/dmi/id/chassis_type"),
  power_supply_dir: Path = Path("/sys/class/power_supply"),
) -> bool:
  chassis = _read_text(chassis_file)
  if chassis in _LAPTOP_CHASSIS_TYPES:
    return True
  if chassis in _DESKTOP_CHASSIS_TYPES:
    return False

  try:
    supplies = list(power_supply_dir.iterdir())
  except OSError:
    return False

  for supply in supplies:
    if _read_text(supply / "type") != "Battery":
      continue
    scope = _read_text(supply / "scope")
    if scope == "Device":
      continue
    if supply.name.startswith("BAT"):
      return True

  return False


def detect_facts() -> SystemFacts:
  """Probe the current Linux host and return a frozen SystemFacts instance."""
  return SystemFacts(
    hostname=_detect_hostname(),
    cpu_vendor=_detect_cpu_vendor(),
    gpu_vendors=_detect_gpu_vendors(),
    is_laptop=_detect_is_laptop(),
  )


if __name__ == "__main__":
  import json
  from dataclasses import asdict

  facts = detect_facts()
  print(json.dumps(asdict(facts), indent=2))
