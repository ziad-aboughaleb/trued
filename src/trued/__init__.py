"""trued: minimal, strict, drift-aware declarative system manager for Arch Linux."""

from importlib.metadata import PackageNotFoundError, metadata

__app_name__ = "trued"

try:
  _meta = metadata(__package__ or __name__)
  __app_name__ = _meta["Name"]
  __version__ = _meta["Version"]
except PackageNotFoundError:
  __version__ = "0.0.0.dev0"

__all__ = ["__app_name__", "__version__"]
