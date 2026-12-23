"""Minimal console output and confirmation prompts."""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path
from typing import Literal, TextIO

import click

Style = Literal["bold", "dim", "red", "green", "yellow", "cyan"]

_CODES: dict[Style, str] = {
  "bold": "1",
  "dim": "2",
  "red": "31",
  "green": "32",
  "yellow": "33",
  "cyan": "36",
}


def _color_enabled(stream: TextIO) -> bool:
  return stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def paint(text: str, style: Style, *, stream: TextIO | None = None) -> str:
  """Wrap *text* in an ANSI style, only when *stream* is a TTY."""
  target = sys.stdout if stream is None else stream
  if not _color_enabled(target):
    return text
  return f"\033[{_CODES[style]}m{text}\033[0m"


def _epaint(text: str, style: Style) -> str:
  return paint(text, style, stream=sys.stderr)


def heading(text: str) -> None:
  click.echo(f"\n{paint(text, 'bold')}")


def info(message: str) -> None:
  click.echo(f"  {paint('·', 'dim')} {paint(message, 'dim')}")


def ok(message: str) -> None:
  click.echo(f"  {paint('✓', 'green')} {message}")


def warn(message: str) -> None:
  click.echo(f"  {_epaint('!', 'yellow')} {message}", err=True)


def error(message: str) -> None:
  click.echo(f"  {_epaint('✗', 'red')} {message}", err=True)


def trace(exc: BaseException) -> None:
  """Print a clean, formatted traceback to stderr."""
  error(f"{type(exc).__name__}: {exc}")
  for frame in traceback.extract_tb(exc.__traceback__):
    loc = _epaint(f"{Path(frame.filename).name}:{frame.lineno}", "cyan")
    fn = _epaint(frame.name, "dim")
    line = _epaint(frame.line or "", "dim")
    click.echo(f"  {_epaint('·', 'dim')} at {loc} in {fn}  →  {line}", err=True)


def step(verb: str, target: str, *, dry_run: bool = False) -> None:
  if dry_run:
    click.echo(f"  {paint('~', 'yellow')} {paint(verb.ljust(8), 'yellow')} {paint(target, 'dim')}")
  else:
    click.echo(f"  {paint('→', 'cyan')} {paint(verb.ljust(8), 'cyan')} {target}")


def confirm(question: str, *, default: bool = False) -> bool:
  """Ask a yes/no question. Non-interactive sessions always return False."""
  if not sys.stdin.isatty():
    warn(f"non-interactive session, answering 'no': {question}")
    return False

  suffix = "Y/n" if default else "y/N"
  prompt = f"  {_epaint('?', 'cyan')} {question} {_epaint(f'[{suffix}]', 'dim')} "
  while True:
    click.echo(prompt, nl=False, err=True)
    try:
      answer = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
      click.echo(err=True)
      return False
    if not answer:
      return default
    if answer in {"y", "yes"}:
      return True
    if answer in {"n", "no"}:
      return False
