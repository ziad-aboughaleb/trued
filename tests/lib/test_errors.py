"""Adversarial tests for trued.lib.errors."""

from __future__ import annotations

import pytest

from trued.lib.errors import (
  CommandError,
  ConfigError,
  PathError,
  SystemIOError,
  TruedError,
)


class TestErrorHierarchy:
  @pytest.mark.parametrize(
    "exc_cls",
    [
      pytest.param(TruedError, id="base"),
      pytest.param(ConfigError, id="config"),
      pytest.param(PathError, id="path"),
      pytest.param(CommandError, id="command"),
      pytest.param(SystemIOError, id="system_io"),
    ],
  )
  def test_inheritance_and_exit_code(self, exc_cls: type[TruedError]) -> None:
    err = exc_cls("boom \u2603")
    assert isinstance(err, TruedError)
    assert isinstance(err, Exception)
    assert err.exit_code == 1
    assert str(err) == "boom \u2603"

  def test_empty_message_is_allowed(self) -> None:
    err = ConfigError("")
    assert str(err) == ""
    assert err.exit_code == 1
