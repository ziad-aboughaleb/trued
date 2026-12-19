"""Tests for trued.common.ui."""

from __future__ import annotations

import io
import subprocess
from unittest.mock import MagicMock

import pytest

from trued.common import ui
from trued.common.context import ctx


@pytest.fixture(autouse=True)
def _reset_ctx() -> None:
  ctx.reset()


class _FakeTTY(io.StringIO):
  def __init__(self, is_tty: bool) -> None:
    super().__init__()
    self._is_tty = is_tty

  def isatty(self) -> bool:
    return self._is_tty


def test_paint_respects_tty_and_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
  tty = _FakeTTY(True)
  non_tty = _FakeTTY(False)

  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")
  assert ui.paint("hi", "green", stream=tty) == "\033[32mhi\033[0m"
  assert ui.paint("hi", "green", stream=non_tty) == "hi"

  monkeypatch.setenv("NO_COLOR", "1")
  assert ui.paint("hi", "green", stream=tty) == "hi"

  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "dumb")
  assert ui.paint("hi", "green", stream=tty) == "hi"


def test_output_helpers(capsys: pytest.CaptureFixture[str]) -> None:
  ui.heading("trued")
  ui.info("note")
  ui.ok("done")
  ui.warn("careful")
  ui.error("boom")
  ui.step("copy", "/etc/fstab")
  ctx.configure(dry_run=True)
  ui.step("copy", "/etc/fstab")
  ctx.reset()

  captured = capsys.readouterr()
  assert "trued" in captured.out
  assert "note" in captured.out
  assert "done" in captured.out
  assert "copy" in captured.out
  assert "careful" in captured.err
  assert "boom" in captured.err


def test_step_dry_run_output_differs(capsys: pytest.CaptureFixture[str]) -> None:
  ui.step("copy", "/etc/fstab")
  normal = capsys.readouterr().out

  ctx.configure(dry_run=True)
  ui.step("copy", "/etc/fstab")
  dry = capsys.readouterr().out

  assert normal != dry
  assert "copy" in normal
  assert "copy" in dry


def test_confirm_non_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("sys.stdin", _FakeTTY(False))
  assert ui.confirm("Proceed?", default=True) is False


@pytest.mark.parametrize(
  ("raw", "default", "expected"),
  [
    ("y", False, True),
    ("YES", False, True),
    ("n", True, False),
    ("", True, True),
    ("", False, False),
  ],
)
def test_confirm_interactive(monkeypatch: pytest.MonkeyPatch, raw: str, default: bool, expected: bool) -> None:
  monkeypatch.setattr("sys.stdin", _FakeTTY(True))
  monkeypatch.setattr("builtins.input", lambda: raw)
  assert ui.confirm("Proceed?", default=default) is expected


def test_confirm_eof_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("sys.stdin", _FakeTTY(True))
  monkeypatch.setattr("builtins.input", MagicMock(side_effect=EOFError))
  assert ui.confirm("Proceed?", default=True) is False


def test_confirm_retries_on_invalid_input(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("sys.stdin", _FakeTTY(True))
  responses = iter(["maybe", "invalid", "y"])
  monkeypatch.setattr("builtins.input", lambda: next(responses))
  assert ui.confirm("Proceed?", default=False) is True


def test_verify_sudo_as_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 0)
  assert ui.verify_sudo() is True


def test_verify_sudo_non_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 1000)
  monkeypatch.setattr("sys.stdin", _FakeTTY(False))
  assert ui.verify_sudo() is False


def test_verify_sudo_calls_sudo_v(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 1000)
  monkeypatch.setattr("sys.stdin", _FakeTTY(True))
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["sudo", "-v"], 0))
  monkeypatch.setattr(subprocess, "run", mock_run)

  assert ui.verify_sudo("need root") is True
  mock_run.assert_called_once_with(["sudo", "-v"], check=False)


def test_verify_sudo_returns_false_on_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr("os.geteuid", lambda: 1000)
  monkeypatch.setattr("sys.stdin", _FakeTTY(True))
  mock_run = MagicMock(return_value=subprocess.CompletedProcess(["sudo", "-v"], 1))
  monkeypatch.setattr(subprocess, "run", mock_run)

  assert ui.verify_sudo("need root") is False
