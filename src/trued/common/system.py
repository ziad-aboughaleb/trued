"""Runtime Linux system and hardware fact detection."""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

_PCI_GPU_VENDORS: dict[str, str] = {
  "0x10de": "nvidia",
  "0x1002": "amd",
  "0x8086": "intel",
}

_LAPTOP_CHASSIS_TYPES: frozenset[str] = frozenset({"8", "9", "10", "14", "30", "31", "32"})


@dataclass(frozen=True)
class SystemFacts:
  """Immutable snapshot of host metadata and hardware attributes."""

  hostname: str
  cpu_vendor: str
  gpu_vendors: tuple[str, ...]
  is_laptop: bool


def _detect_hostname() -> str:
  return socket.gethostname()


def _detect_cpu_vendor(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
  try:
    for line in cpuinfo.read_text(encoding="utf-8").splitlines():
      if line.startswith("vendor_id"):
        raw = line.split(":", 1)[1].strip().lower()
        if "amd" in raw:
          return "amd"
        if "intel" in raw:
          return "intel"
        return raw
  except OSError:
    pass
  return "unknown"


def _detect_gpu_vendors(drm_dir: Path = Path("/sys/class/drm")) -> tuple[str, ...]:
  vendors: list[str] = []
  try:
    for card in sorted(drm_dir.glob("card[0-9]*")):
      vendor_file = card / "device" / "vendor"
      if not vendor_file.is_file():
        continue
      vendor_id = vendor_file.read_text(encoding="utf-8").strip().lower()
      name = _PCI_GPU_VENDORS.get(vendor_id, vendor_id)
      if name not in vendors:
        vendors.append(name)
  except OSError:
    pass
  return tuple(vendors)


def _detect_is_laptop(
  chassis_file: Path = Path("/sys/class/dmi/id/chassis_type"),
  power_supply_dir: Path = Path("/sys/class/power_supply"),
) -> bool:
  try:
    if chassis_file.is_file():
      chassis = chassis_file.read_text(encoding="utf-8").strip()
      if chassis in _LAPTOP_CHASSIS_TYPES:
        return True
  except OSError:
    pass

  try:
    for supply in power_supply_dir.iterdir():
      if supply.name.startswith("BAT"):
        return True
  except OSError:
    pass

  return False


def detect_facts() -> SystemFacts:
  """Probe the current Linux host and return a frozen SystemFacts instance."""
  return SystemFacts(
    hostname=_detect_hostname(),
    cpu_vendor=_detect_cpu_vendor(),
    gpu_vendors=_detect_gpu_vendors(),
    is_laptop=_detect_is_laptop(),
  )
