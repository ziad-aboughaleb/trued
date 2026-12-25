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

_CARD_RE = re.compile(r"^card(\d+)$")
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
  raw = socket.gethostname().strip()
  return raw.split(".", 1)[0] if raw else "unknown"


def _detect_cpu_vendor(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
  text = _read_text(cpuinfo)
  if not text:
    return "unknown"

  for line in text.splitlines():
    if ":" not in line:
      continue
    key, value = (part.strip() for part in line.split(":", 1))
    if key == "vendor_id":
      raw = value.lower()
      if "amd" in raw:
        return "amd"
      if "intel" in raw:
        return "intel"
      return raw
    if key == "CPU implementer":
      raw = value.lower()
      return _ARM_CPU_IMPLEMENTERS.get(raw, raw)

  return "unknown"


def _detect_gpu_vendors(drm_dir: Path = Path("/sys/class/drm")) -> tuple[str, ...]:
  if not drm_dir.is_dir():
    return ()

  cards: list[tuple[int, Path]] = []
  try:
    for entry in drm_dir.iterdir():
      if match := _CARD_RE.fullmatch(entry.name):
        cards.append((int(match.group(1)), entry))
  except OSError:
    return ()

  vendors: list[str] = []
  for _, card in sorted(cards):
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
  lid_dir: Path = Path("/proc/acpi/button/lid"),
) -> bool:
  chassis = _read_text(chassis_file)
  if chassis in _LAPTOP_CHASSIS_TYPES:
    return True
  if chassis in _DESKTOP_CHASSIS_TYPES:
    return False

  try:
    if lid_dir.is_dir() and any(lid_dir.iterdir()):
      return True
  except OSError:
    pass

  try:
    supplies = list(power_supply_dir.iterdir())
  except OSError:
    return False

  for supply in supplies:
    if _read_text(supply / "type") != "Battery":
      continue
    if _read_text(supply / "scope") == "Device":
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
