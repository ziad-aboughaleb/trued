"""Tests for trued.common.ui."""

from __future__ import annotations

import io
import subprocess
from unittest.mock import MagicMock

import click
import pytest

from trued.common import ui


class _FakeStream(io.StringIO):
  def __init__(self, *, tty: bool) -> None:
    super().__init__()
    self._tty = tty

  def isatty(self) -> bool:
    return self._tty


# --- paint & color detection ---


def test_paint_applies_ansi_on_tty_without_opt_out(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")
  stream = _FakeStream(tty=True)

  assert ui.paint("hello", "green", stream=stream) == "\033[32mhello\033[0m"


def test_paint_disabled_when_not_tty(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm-256color")
  stream = _FakeStream(tty=False)

  assert ui.paint("hello", "red", stream=stream) == "hello"


@pytest.mark.parametrize("env_key,env_val", [("NO_COLOR", "1"), ("NO_COLOR", ""), ("TERM", "dumb")])
def test_paint_disabled_by_env(monkeypatch: pytest.MonkeyPatch, env_key: str, env_val: str) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.delenv("TERM", raising=False)
  monkeypatch.setenv(env_key, env_val)
  stream = _FakeStream(tty=True)

  assert ui.paint("hello", "bold", stream=stream) == "hello"


def test_paint_defaults_to_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.delenv("NO_COLOR", raising=False)
  monkeypatch.setenv("TERM", "xterm")
  fake_out = _FakeStream(tty=True)
  monkeypatch.setattr(ui.sys, "stdout", fake_out)

  assert ui.paint("ok", "cyan") == "\033[36mok\033[0m"


# --- Output helpers ---


def test_output_helpers_streams(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  ui.heading("Title")
  ui.info("note")
  ui.ok("done")
  ui.warn("careful")
  ui.error("boom")

  captured = capsys.readouterr()
  assert captured.out == "\nTitle\n  · note\n  ✓ done\n"
  assert captured.err == "  ! careful\n  ✗ boom\n"


def test_step_dry_run_vs_normal(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  ui.step("copy", "/etc/fstab", dry_run=True)
  ui.step("copy", "/etc/fstab", dry_run=False)

  out = capsys.readouterr().out.splitlines()
  assert out[0] == "  ~ copy     /etc/fstab"
  assert out[1] == "  → copy     /etc/fstab"


# --- confirm ---


def test_confirm_non_tty_returns_false_and_warns(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=False))

  assert ui.confirm("Continue?", default=True) is False
  assert "non-interactive session, answering 'no': Continue?" in capsys.readouterr().err


@pytest.mark.parametrize(
  ("responses", "default", "expected"),
  [
    (["y"], False, True),
    (["  YES  "], False, True),
    (["n"], True, False),
    (["No"], True, False),
    ([""], True, True),
    ([""], False, False),
    (["maybe", "dunno", "yes"], False, True),
  ],
)
def test_confirm_interactive_inputs(
  monkeypatch: pytest.MonkeyPatch,
  responses: list[str],
  default: bool,
  expected: bool,
) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=True))
  it = iter(responses)
  monkeypatch.setattr("builtins.input", lambda: next(it))

  assert ui.confirm("Apply?", default=default) is expected


@pytest.mark.parametrize("exc", [EOFError(), KeyboardInterrupt()])
def test_confirm_handles_eof_and_interrupt(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=True))

  def fail() -> str:
    raise exc

  monkeypatch.setattr("builtins.input", fail)
  assert ui.confirm("Apply?", default=True) is False


# --- verify_sudo ---


def test_verify_sudo_returns_true_when_root(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(ui.os, "geteuid", lambda: 0)
  mock_sub = MagicMock()
  monkeypatch.setattr(ui.subprocess, "run", mock_sub)

  assert ui.verify_sudo("needed") is True
  mock_sub.assert_not_called()


def test_verify_sudo_non_tty_returns_false_and_warns(
  monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  monkeypatch.setattr(ui.os, "geteuid", lambda: 1000)
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=False))

  assert ui.verify_sudo() is False
  assert "non-interactive session, cannot prompt for sudo" in capsys.readouterr().err


@pytest.mark.parametrize(("rc", "expected"), [(0, True), (1, False)])
def test_verify_sudo_runs_sudo_v(
  monkeypatch: pytest.MonkeyPatch,
  capsys: pytest.CaptureFixture[str],
  rc: int,
  expected: bool,
) -> None:
  monkeypatch.setenv("NO_COLOR", "1")
  monkeypatch.setattr(ui.os, "geteuid", lambda: 1000)
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=True))
  mock_sub = MagicMock(return_value=subprocess.CompletedProcess(["sudo", "-v"], rc))
  monkeypatch.setattr(ui.subprocess, "run", mock_sub)

  assert ui.verify_sudo("sudo needed") is expected
  mock_sub.assert_called_once_with(["sudo", "-v"], check=False)
  assert "sudo needed" in capsys.readouterr().out


@pytest.mark.parametrize("exc", [FileNotFoundError(), KeyboardInterrupt()])
def test_verify_sudo_handles_missing_sudo_and_interrupt(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
  monkeypatch.setattr(ui.os, "geteuid", lambda: 1000)
  monkeypatch.setattr(ui.sys, "stdin", _FakeStream(tty=True))

  def fail(*args: object, **kwargs: object) -> None:
    raise exc

  monkeypatch.setattr(ui.subprocess, "run", fail)
  assert ui.verify_sudo() is False


# --- StyledGroup ---


def test_styled_group_formats_help_and_hides_hidden_commands(
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  monkeypatch.setenv("NO_COLOR", "1")

  @click.group(cls=ui.StyledGroup, name="trued")
  @click.option("--dry-run", is_flag=True, help="Preview changes.")
  def cli(dry_run: bool) -> None:
    """Declarative system manager."""

  @cli.command()
  def init() -> None:
    """Initialize repo."""

  @cli.command(hidden=True)
  def secret() -> None:
    """Should not appear."""

  with click.Context(cli, info_name="trued") as ctx:
    help_text = cli.get_help(ctx)

  assert "Usage: trued [OPTIONS] COMMAND [ARGS]..." in help_text
  assert "Declarative system manager." in help_text
  assert "--dry-run" in help_text
  assert "init" in help_text
  assert "Initialize repo." in help_text
  assert "secret" not in help_text
