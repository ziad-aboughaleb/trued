"""Read-only system hardware detection (singleton)."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from trued.common.runner import run


@dataclass(frozen=True, slots=True)
class HardwareInfo:
  """Snapshot of host hardware and platform facts."""

  hostname: str
  arch: str
  cpu_vendor: str
  gpus: tuple[str, ...]
  is_laptop: bool


def _read_cpu_vendor() -> str:
  try:
    for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
      if line.startswith("vendor_id"):
        return line.split(":", 1)[1].strip()
  except OSError:
    pass
  return "unknown"


def _read_gpus() -> tuple[str, ...]:
  try:
    result = run(["lspci", "-mm"], check=False, capture=True)
    if result.returncode != 0:
      return ()
    gpus: list[str] = []
    for line in result.stdout.splitlines():
      if "VGA compatible controller" in line or "3D controller" in line:
        gpus.append(line.strip())
    return tuple(gpus)
  except Exception:
    return ()


def _is_laptop() -> bool:
  power_supply = Path("/sys/class/power_supply")
  if not power_supply.is_dir():
    return False
  return any(p.name.startswith("BAT") for p in power_supply.iterdir())


class Hardware:
  """Cached read-only singleton for host hardware facts."""

  _instance: Self | None = None
  info: HardwareInfo

  def __new__(cls) -> Self:
    if cls._instance is None:
      cls._instance = super().__new__(cls)
      cls._instance.info = HardwareInfo(
        hostname=platform.node(),
        arch=platform.machine(),
        cpu_vendor=_read_cpu_vendor(),
        gpus=_read_gpus(),
        is_laptop=_is_laptop(),
      )
    return cls._instance

  @classmethod
  def reset(cls) -> None:
    """Clear singleton instance (for tests)."""
    cls._instance = None
