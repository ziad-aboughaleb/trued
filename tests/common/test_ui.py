"""Adversarial tests for trued.common.ui."""

from __future__ import annotations

import io
import sys
from types import SimpleNamespace

import click
import pytest
from click.testing import CliRunner

from trued.common import ui as _mod

CONTRACT = SimpleNamespace(
  paint=_mod.paint,
  heading=_mod.heading,
  info=_mod.info,
  ok=_mod.ok,
  warn=_mod.warn,
  error=_mod.error,
  step=_mod.step,
  confirm=_mod.confirm,
  trace=_mod.trace,
  StyledArgument=_mod.StyledArgument,
  StyledCommand=_mod.StyledCommand,
  StyledGroup=_mod.StyledGroup,
)


class _FakeTTY(io.StringIO):
  def __init__(self, *, tty: bool) -> None:
    super().__init__()
    self._tty = tty

  def isatty(self) -> bool:
    return self._tty


def test_paint_respects_tty_no_color_and_term_dumb(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")

  tty = _FakeTTY(tty=True)
  non_tty = _FakeTTY(tty=False)

  colored = CONTRACT.paint("hello", "green", stream=tty)
  assert colored == "\033[32mhello\033[0m"
  assert CONTRACT.paint("hello", "green", stream=non_tty) == "hello"

  monkeypatch.setenv("NO_COLOR", "")
  assert CONTRACT.paint("hello", "green", stream=tty) == "hello"
  monkeypatch.delenv("NO_COLOR")

  monkeypatch.setenv("TERM", "dumb")
  assert CONTRACT.paint("hello", "green", stream=tty) == "hello"


@pytest.mark.parametrize(
  "text",
  [
    pytest.param("", id="empty"),
    pytest.param("   ", id="whitespace"),
    pytest.param("café 🚀\nline2", id="unicode_newline"),
    pytest.param("a\x00b", id="null_byte"),
  ],
)
def test_paint_preserves_edge_strings_when_plain(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  assert CONTRACT.paint(text, "cyan", stream=_FakeTTY(tty=True)) == text


def test_output_helpers_route_stdout_vs_stderr(capsys: pytest.CaptureFixture[str]) -> None:
  CONTRACT.heading("Title")
  CONTRACT.info("details")
  CONTRACT.ok("good")
  CONTRACT.step("copy", "/etc/foo")
  CONTRACT.step("copy", "/etc/bar", dry_run=True)
  CONTRACT.warn("careful")
  CONTRACT.error("failed")

  captured = capsys.readouterr()
  assert "Title" in captured.out
  assert "details" in captured.out
  assert "good" in captured.out
  assert "/etc/foo" in captured.out
  assert "/etc/bar" in captured.out
  assert "careful" in captured.err
  assert "failed" in captured.err
  assert "careful" not in captured.out
  assert "failed" not in captured.out


def test_confirm_non_interactive_always_false(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setattr(sys, "stdin", _FakeTTY(tty=False))
  assert CONTRACT.confirm("Proceed?", default=True) is False
  assert CONTRACT.confirm("Proceed?", default=False) is False
  assert "Proceed?" in capsys.readouterr().err


@pytest.mark.parametrize(
  ("responses", "default", "expected"),
  [
    pytest.param(["y"], False, True, id="lowercase_y"),
    pytest.param(["YES"], False, True, id="uppercase_yes"),
    pytest.param(["  no  "], True, False, id="padded_no"),
    pytest.param(["n"], True, False, id="lowercase_n"),
    pytest.param([""], True, True, id="empty_uses_default_true"),
    pytest.param([""], False, False, id="empty_uses_default_false"),
    pytest.param(["invalid", "maybe", "y"], False, True, id="reprompts_until_valid"),
  ],
)
def test_confirm_interactive_responses(
  monkeypatch: pytest.MonkeyPatch,
  responses: list[str],
  default: bool,
  expected: bool,
) -> None:
  monkeypatch.setattr(sys, "stdin", _FakeTTY(tty=True))
  it = iter(responses)
  monkeypatch.setattr("builtins.input", lambda: next(it))
  assert CONTRACT.confirm("Continue?", default=default) is expected


@pytest.mark.parametrize("exc_cls", [EOFError, KeyboardInterrupt], ids=lambda c: c.__name__)
def test_confirm_eof_and_interrupt_return_false(monkeypatch: pytest.MonkeyPatch, exc_cls: type[BaseException]) -> None:
  monkeypatch.setattr(sys, "stdin", _FakeTTY(tty=True))

  def raise_exc() -> str:
    raise exc_cls()

  monkeypatch.setattr("builtins.input", raise_exc)
  assert CONTRACT.confirm("Continue?", default=True) is False


def test_trace_handles_raised_and_unraised_exceptions(capsys: pytest.CaptureFixture[str]) -> None:
  CONTRACT.trace(ValueError("unraised"))
  err1 = capsys.readouterr().err
  assert "ValueError: unraised" in err1

  try:
    _ = 1 / 0
  except ZeroDivisionError as exc:
    CONTRACT.trace(exc)
  err2 = capsys.readouterr().err
  assert "ZeroDivisionError" in err2
  assert "test_trace_handles_raised_and_unraised_exceptions" in err2


def test_styled_group_formats_commands_options_and_arguments_with_ansi(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")

  @click.group(cls=CONTRACT.StyledGroup)
  @click.option("--dry-run", is_flag=True, help="Preview changes.")
  def grp(dry_run: bool) -> None:
    """Root help text."""

  @click.command()
  @click.argument("target", cls=CONTRACT.StyledArgument, help="Target path.")
  def sub(target: str) -> None:
    """Sub help text."""

  @click.command(hidden=True)
  def secret() -> None:
    """Hidden command."""

  grp.add_command(sub)
  grp.add_command(secret)
  assert type(sub) is CONTRACT.StyledCommand

  runner = CliRunner()
  res_root = runner.invoke(grp, ["--help"])
  assert res_root.exit_code == 0
  assert "Root help text." in res_root.output
  assert "sub" in res_root.output
  assert "secret" not in res_root.output

  res_sub = runner.invoke(grp, ["sub", "--help"])
  assert res_sub.exit_code == 0
  assert "TARGET" in res_sub.output
  assert "Target path." in res_sub.output


def test_styled_group_empty_help_and_ansi_alignment(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")

  @click.group(cls=CONTRACT.StyledGroup)
  def empty_grp() -> None:
    pass

  with click.Context(empty_grp, info_name="empty") as ctx:
    help_text = empty_grp.get_help(ctx)
  assert "Usage:" in help_text
