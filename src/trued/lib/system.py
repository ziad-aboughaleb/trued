"""Runtime Linux system and hardware fact detection."""

from __future__ import annotations

import os
import re
import socket
from dataclasses import dataclass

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
  machine_id: str
  cpu_vendor: str
  gpu_vendors: tuple[str, ...]
  is_laptop: bool


def _read_text(path: str) -> str | None:
  try:
    with open(path, encoding="utf-8") as f:
      return f.read().strip()
  except (OSError, UnicodeDecodeError):
    return None


def _detect_hostname() -> str:
  raw = socket.gethostname().strip()
  return raw.split(".", 1)[0] if raw else "unknown"


def _detect_machine_id(
  paths: tuple[str, ...] = ("/etc/machine-id", "/var/lib/dbus/machine-id"),
) -> str:
  for path in paths:
    if value := _read_text(path):
      return value
  return "unknown"


def _detect_cpu_vendor(cpuinfo: str = "/proc/cpuinfo") -> str:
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


def _detect_gpu_vendors(drm_dir: str = "/sys/class/drm") -> tuple[str, ...]:
  if not os.path.isdir(drm_dir):
    return ()

  cards: list[tuple[int, str]] = []
  try:
    with os.scandir(drm_dir) as it:
      for entry in it:
        if match := _CARD_RE.fullmatch(entry.name):
          cards.append((int(match.group(1)), entry.path))
  except OSError:
    return ()

  vendors: list[str] = []
  for _, card in sorted(cards):
    vendor_id = _read_text(os.path.join(card, "device", "vendor"))
    if not vendor_id:
      continue
    key = vendor_id.lower()
    name = _PCI_GPU_VENDORS.get(key, key)
    if name not in vendors:
      vendors.append(name)

  return tuple(vendors)


def _detect_is_laptop(
  chassis_file: str = "/sys/class/dmi/id/chassis_type",
  power_supply_dir: str = "/sys/class/power_supply",
  lid_dir: str = "/proc/acpi/button/lid",
) -> bool:
  chassis = _read_text(chassis_file)
  if chassis in _LAPTOP_CHASSIS_TYPES:
    return True
  if chassis in _DESKTOP_CHASSIS_TYPES:
    return False

  try:
    if os.path.isdir(lid_dir):
      with os.scandir(lid_dir) as it:
        if any(it):
          return True
  except OSError:
    pass

  try:
    with os.scandir(power_supply_dir) as it:
      supplies = [(entry.name, entry.path) for entry in it]
  except OSError:
    return False

  for name, path in supplies:
    if _read_text(os.path.join(path, "type")) != "Battery":
      continue
    if _read_text(os.path.join(path, "scope")) == "Device":
      continue
    if name.startswith("BAT"):
      return True

  return False


def detect_facts() -> SystemFacts:
  """Probe the current Linux host and return a frozen SystemFacts instance."""
  return SystemFacts(
    hostname=_detect_hostname(),
    machine_id=_detect_machine_id(),
    cpu_vendor=_detect_cpu_vendor(),
    gpu_vendors=_detect_gpu_vendors(),
    is_laptop=_detect_is_laptop(),
  )


if __name__ == "__main__":
  import json
  from dataclasses import asdict

  facts = detect_facts()
  print(json.dumps(asdict(facts), indent=2))
