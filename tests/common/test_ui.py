"""Adversarial pytest suite for trued.common.ui."""

from __future__ import annotations

import io
import sys
from unittest.mock import MagicMock

import click
import pytest

from trued.common import ui as ui_module

# Contract bindings (update here if module/callable identifiers change)
PAINT = ui_module.paint
CONFIRM = ui_module.confirm
GROUP_CLS = ui_module.StyledGroup
COMMAND_CLS = ui_module.StyledCommand


def _fake_stream(text: str = "", *, tty: bool = False) -> io.StringIO:
  stream = io.StringIO(text)
  stream.isatty = lambda: tty  # type: ignore[method-defined]
  return stream


def test_paint_respects_tty_no_color_and_dumb_term(monkeypatch: pytest.MonkeyPatch) -> None:
  tty_out = _fake_stream(tty=True)
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")
  colored = PAINT("ready", "green", stream=tty_out)
  assert colored == "\033[32mready\033[0m"

  monkeypatch.setenv("NO_COLOR", "1")
  assert PAINT("ready", "green", stream=tty_out) == "ready"

  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "dumb")
  assert PAINT("ready", "green", stream=tty_out) == "ready"

  monkeypatch.setenv("TERM", "xterm-256color")
  non_tty = _fake_stream(tty=False)
  assert PAINT("ready", "green", stream=non_tty) == "ready"


def test_output_helpers_route_stdout_and_stderr(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: False)

  ui_module.heading("Title")
  ui_module.info("note")
  ui_module.ok("done")
  ui_module.step("copy", "/etc/fstab", dry_run=True)
  ui_module.step("copy", "/etc/fstab", dry_run=False)
  ui_module.warn("careful")
  ui_module.error("failed")

  captured = capsys.readouterr()
  assert "Title" in captured.out
  assert "note" in captured.out
  assert "done" in captured.out
  assert "~" in captured.out and "copy" in captured.out
  assert "→" in captured.out and "/etc/fstab" in captured.out
  assert "careful" in captured.err
  assert "failed" in captured.err
  assert "careful" not in captured.out
  assert "failed" not in captured.out


def test_confirm_non_interactive_always_false(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setattr(sys, "stdin", _fake_stream(tty=False))
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: False)

  assert CONFIRM("Proceed?", default=True) is False
  assert CONFIRM("Proceed?", default=False) is False
  assert "non-interactive" in capsys.readouterr().err


@pytest.mark.parametrize(
  ("inputs", "default", "expected"),
  [
    (["y"], False, True),
    (["YES"], False, True),
    (["n"], True, False),
    (["No"], True, False),
    ([""], True, True),
    ([""], False, False),
    (["maybe", "invalid", "y"], False, True),
  ],
)
def test_confirm_interactive_answers_and_retries(
  inputs: list[str], default: bool, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
  monkeypatch.setattr(sys, "stdin", _fake_stream(tty=True))
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: False)
  seq = iter(inputs)
  monkeypatch.setattr("builtins.input", lambda: next(seq))

  assert CONFIRM("Apply?", default=default) is expected


@pytest.mark.parametrize("exc", [EOFError(), KeyboardInterrupt()])
def test_confirm_eof_and_interrupt_return_false(
  exc: BaseException, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setattr(sys, "stdin", _fake_stream(tty=True))
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: False)
  monkeypatch.setattr("builtins.input", MagicMock(side_effect=exc))

  assert CONFIRM("Apply?", default=True) is False
  _ = capsys.readouterr()


def test_styled_group_help_renders_usage_options_and_visible_commands(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: False)

  @click.group(cls=GROUP_CLS, name="trued", context_settings={"help_option_names": ["-h", "--help"]})
  @click.option("--dry-run", is_flag=True, help="Preview changes.")
  def grp(dry_run: bool) -> None:
    """Declarative manager."""

  @grp.command(help="Initialize repo.")
  def init() -> None:
    pass

  @grp.command(hidden=True, help="Secret.")
  def debug() -> None:
    pass

  with click.Context(grp, info_name="trued") as ctx:
    help_text = grp.get_help(ctx)

  assert "Usage: trued" in help_text
  assert "Declarative manager." in help_text
  assert "--dry-run" in help_text
  assert "init" in help_text
  assert "debug" not in help_text


def test_styled_group_add_command_auto_styles_plain_command(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: True)

  @click.group(cls=GROUP_CLS, name="trued")
  def grp() -> None:
    pass

  @click.command(help="Remove undeclared files.")
  @click.option("--dry-run", is_flag=True, help="Preview changes.")
  def cleanup(dry_run: bool) -> None:
    pass

  grp.add_command(cleanup, name="cleanup")

  with click.Context(grp, info_name="trued") as root_ctx:
    with click.Context(cleanup, info_name="cleanup", parent=root_ctx) as sub_ctx:
      help_text = cleanup.get_help(sub_ctx)

  assert "\033[1mUsage:\033[0m trued cleanup" in help_text
  assert "\033[2mRemove undeclared files.\033[0m" in help_text
  assert "\033[1mOptions\033[0m:" in help_text
  assert "\033[32m--dry-run\033[0m" in help_text


def test_styled_command_direct_and_decorator_styling(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(ui_module, "_color_enabled", lambda _stream: True)

  @click.command(cls=COMMAND_CLS, help="Standalone styled command.")
  @click.option("--force", is_flag=True, help="Force action.")
  def standalone(force: bool) -> None:
    pass

  with click.Context(standalone, info_name="standalone") as ctx:
    help_text = standalone.get_help(ctx)

  assert "\033[1mUsage:\033[0m standalone" in help_text
  assert "\033[2mStandalone styled command.\033[0m" in help_text
  assert "\033[32m--force\033[0m" in help_text

  @click.group(cls=GROUP_CLS, name="trued")
  def grp() -> None:
    pass

  @grp.command(help="Decorated subcommand.")
  def init() -> None:
    pass

  assert isinstance(init, COMMAND_CLS)


def test_add_command_is_idempotent_for_already_styled_commands() -> None:
  @click.group(cls=GROUP_CLS, name="trued")
  def grp() -> None:
    pass

  @click.command(cls=COMMAND_CLS, help="Already styled.")
  def already_styled() -> None:
    pass

  original_cls = already_styled.__class__
  grp.add_command(already_styled, name="already")
  assert already_styled.__class__ is original_cls

  @click.command(help="Plain command.")
  def plain() -> None:
    pass

  grp.add_command(plain, name="plain")
  wrapped_cls = plain.__class__
  grp.add_command(plain, name="plain-again")
  assert plain.__class__ is wrapped_cls
