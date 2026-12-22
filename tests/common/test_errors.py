"""Adversarial tests for trued.common.errors."""

from __future__ import annotations

import math
import sys
from types import SimpleNamespace

import pytest

from trued.common import errors as _mod

CONTRACT = SimpleNamespace(
  BaseError=_mod.TruedError,
  RepoError=_mod.RepoError,
  ModuleError=_mod.ModuleError,
  CommandError=_mod.CommandError,
  StateError=_mod.StateError,
  CleanupError=_mod.CleanupError,
  PrivilegeError=_mod.PrivilegeError,
)

ALL_ERROR_CLASSES = (
  CONTRACT.BaseError,
  CONTRACT.RepoError,
  CONTRACT.ModuleError,
  CONTRACT.CommandError,
  CONTRACT.StateError,
  CONTRACT.CleanupError,
  CONTRACT.PrivilegeError,
)

SUBCLASS_ERROR_CLASSES = ALL_ERROR_CLASSES[1:]


@pytest.mark.parametrize("err_cls", SUBCLASS_ERROR_CLASSES, ids=lambda c: c.__name__)
def test_subclasses_inherit_from_base_and_exception(err_cls: type[Exception]) -> None:
  assert issubclass(err_cls, CONTRACT.BaseError)
  assert issubclass(err_cls, Exception)
  assert err_cls.exit_code == 1


def test_base_error_default_exit_code() -> None:
  assert CONTRACT.BaseError.exit_code == 1
  err = CONTRACT.BaseError("boom")
  assert err.exit_code == 1


@pytest.mark.parametrize(
  "payload",
  [
    pytest.param("", id="empty_string"),
    pytest.param("   ", id="whitespace_only"),
    pytest.param("café 🚀\nline2", id="unicode_emoji_newline"),
    pytest.param("before\x00after", id="null_byte"),
    pytest.param(None, id="none_value"),
    pytest.param(0, id="zero"),
    pytest.param(-1, id="negative_one"),
    pytest.param(sys.maxsize, id="sys_maxsize"),
    pytest.param(float("inf"), id="pos_inf"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(object(), id="sentinel_object"),
    pytest.param(["unhashable", {"nested": {1, 2}}], id="nested_unhashable"),
  ],
)
@pytest.mark.parametrize("err_cls", ALL_ERROR_CLASSES, ids=lambda c: c.__name__)
def test_error_construction_and_raising_with_edge_payloads(err_cls: type[Exception], payload: object) -> None:
  with pytest.raises(CONTRACT.BaseError) as exc_info:
    raise err_cls(payload)

  assert isinstance(exc_info.value, err_cls)
  assert exc_info.value.args == (payload,)
  if isinstance(payload, float) and math.isnan(payload):
    assert math.isnan(exc_info.value.args[0])


def test_multiple_args_and_input_isolation() -> None:
  mutable = ["a", "b"]
  snapshot = list(mutable)
  err = CONTRACT.CommandError("failed", mutable, 42)
  assert err.args[0] == "failed"
  assert err.args[1] == snapshot
  assert err.args[2] == 42
  assert mutable == snapshot


def test_subclass_catch_isolation() -> None:
  for cls_a in SUBCLASS_ERROR_CLASSES:
    for cls_b in SUBCLASS_ERROR_CLASSES:
      if cls_a is cls_b:
        continue
      with pytest.raises(cls_a):
        try:
          raise cls_a("msg")
        except cls_b:
          pytest.fail(f"{cls_a.__name__} unexpectedly caught by {cls_b.__name__}")
