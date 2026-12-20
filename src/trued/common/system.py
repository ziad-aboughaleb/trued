from dataclasses import dataclass


@dataclass(frozen=True)
class SystemFacts:
  user: str
  hostname: str
  cpu_vendor: str
  gpu_vendors: tuple[str, ...]
  is_laptop: bool
