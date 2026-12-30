"""Adversarial tests for trued.lib.ui package exports."""

from __future__ import annotations

from trued.lib import ui


class TestUiPackage:
  def test_all_exports_present(self) -> None:
    expected = {
      "StyledArgument",
      "StyledCommand",
      "StyledGroup",
      "confirm",
      "error",
      "heading",
      "info",
      "ok",
      "paint",
      "step",
      "trace",
      "warn",
    }
    assert set(ui.__all__) == expected
    for name in expected:
      assert hasattr(ui, name)
