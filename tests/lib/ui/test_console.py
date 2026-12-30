"""Adversarial tests for trued.lib.ui.console."""

from __future__ import annotations

import builtins
import io
import sys

import pytest

from trued.lib.ui import console


class _TtyBuffer(io.StringIO):
  def __init__(self, tty: bool) -> None:
    super().__init__()
    self._tty = tty

  def isatty(self) -> bool:
    return self._tty


class TestPaintAndPrinting:
  def test_paint_respects_tty_no_color_and_term_dumb(self, monkeypatch: pytest.MonkeyPatch) -> None:
    tty_stream = _TtyBuffer(True)
    non_tty_stream = _TtyBuffer(False)

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    assert console.paint("hi", "green", stream=tty_stream) == "\033[32mhi\033[0m"
    assert console.paint("hi", "green", stream=non_tty_stream) == "hi"

    monkeypatch.setenv("NO_COLOR", "")
    assert console.paint("hi", "red", stream=tty_stream) == "hi"

    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setenv("TERM", "dumb")
    assert console.paint("hi", "cyan", stream=tty_stream) == "hi"

  def test_output_helpers_and_trace(self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    console.heading("Title")
    console.info("detail")
    console.ok("done")
    console.warn("careful")
    console.error("failed")
    console.step("copy", "/etc/hosts")
    console.step("copy", "/etc/hosts", dry_run=True)

    captured = capsys.readouterr()
    assert "Title" in captured.out
    assert "detail" in captured.out
    assert "done" in captured.out
    assert "copy" in captured.out
    assert "careful" in captured.err
    assert "failed" in captured.err

    try:
      raise ValueError("bad value")
    except ValueError as exc:
      console.trace(exc)
    err_out = capsys.readouterr().err
    assert "ValueError: bad value" in err_out
    assert "test_console.py" in err_out

    # Exception without traceback must not crash trace()
    console.trace(RuntimeError("no tb"))
    assert "RuntimeError: no tb" in capsys.readouterr().err


class TestConfirm:
  def test_non_tty_returns_false_even_with_default_true(
    self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
  ) -> None:
    monkeypatch.setattr(sys, "stdin", _TtyBuffer(False))
    assert console.confirm("Proceed?", default=True) is False
    assert "Skipped prompt" in capsys.readouterr().err

  @pytest.mark.parametrize(
    ("inputs", "default", "expected"),
    [
      pytest.param([""], True, True, id="empty_default_true"),
      pytest.param([""], False, False, id="empty_default_false"),
      pytest.param(["invalid", "YES"], False, True, id="retry_then_yes"),
      pytest.param(["n"], True, False, id="explicit_no"),
    ],
  )
  def test_interactive_confirm_responses(
    self,
    monkeypatch: pytest.MonkeyPatch,
    inputs: list[str],
    default: bool,
    expected: bool,
  ) -> None:
    monkeypatch.setattr(sys, "stdin", _TtyBuffer(True))
    it = iter(inputs)
    monkeypatch.setattr(builtins, "input", lambda: next(it))
    assert console.confirm("Continue?", default=default) is expected

  @pytest.mark.parametrize("exc_type", [EOFError, KeyboardInterrupt])
  def test_confirm_handles_eof_and_interrupt(
    self, monkeypatch: pytest.MonkeyPatch, exc_type: type[BaseException]
  ) -> None:
    monkeypatch.setattr(sys, "stdin", _TtyBuffer(True))
    monkeypatch.setattr(builtins, "input", lambda: (_ for _ in ()).throw(exc_type()))
    assert console.confirm("Continue?", default=True) is False
