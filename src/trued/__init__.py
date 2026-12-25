from importlib.metadata import PackageNotFoundError, metadata

__app_name__ = "trued"

try:
  _meta = metadata(__package__ or __name__)
  __app_name__ = _meta["Name"]
  __description__ = _meta.get("Description")
  __version__ = _meta["Version"]
except PackageNotFoundError:
  __description__ = None
  __version__ = "0.0.0.dev0"

from trued.core.modules import Context

__all__ = ["Context", "__app_name__", "__description__", "__version__"]
