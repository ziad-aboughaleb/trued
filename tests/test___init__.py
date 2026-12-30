"""Adversarial tests for trued package root exports."""

from __future__ import annotations

import importlib
from importlib.metadata import PackageNotFoundError

import pytest

import trued
from trued.lib.modules import Context


class TestPackageRoot:
  def test_all_exports_exist_and_match(self) -> None:
    assert set(trued.__all__) == {"Context", "__app_name__", "__description__", "__version__"}
    assert trued.Context is Context
    assert trued.__app_name__ == "trued"
    assert isinstance(trued.__version__, str)
    assert trued.__version__ != ""

  def test_metadata_fallback_when_package_not_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(_name: str) -> object:
      raise PackageNotFoundError(_name)

    monkeypatch.setattr("importlib.metadata.metadata", _raise)
    reloaded = importlib.reload(trued)
    try:
      assert reloaded.__app_name__ == "trued"
      assert reloaded.__description__ is None
      assert reloaded.__version__ == "0.0.0.dev0"
    finally:
      monkeypatch.undo()
      importlib.reload(trued)
