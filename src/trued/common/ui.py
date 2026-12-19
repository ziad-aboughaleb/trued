"""Minimal console output and confirmation prompts."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Literal, TextIO

import click

from trued import __app_name__

Style = Literal[
  "bold",
  "dim",
  "red",
  "green",
  "yellow",
  "cyan",
]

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


def heading(text: str) -> None:
  click.echo(f"\n{paint(text, 'bold')}")


def info(message: str) -> None:
  click.echo(f"  {paint('·', 'dim')} {paint(message, 'dim')}")


def ok(message: str) -> None:
  click.echo(f"  {paint('✓', 'green')} {message}")


def warn(message: str) -> None:
  click.echo(f"  {paint('!', 'yellow', stream=sys.stderr)} {message}", err=True)


def error(message: str) -> None:
  click.echo(f"  {paint('✗', 'red', stream=sys.stderr)} {message}", err=True)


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
  click.echo(
    f"  {paint('?', 'cyan', stream=sys.stderr)} {question} {paint(f'[{suffix}]', 'dim', stream=sys.stderr)} ",
    nl=False,
    err=True,
  )
  try:
    answer = input().strip().lower()
  except (EOFError, KeyboardInterrupt):
    click.echo(err=True)
    return False
  if not answer:
    return default
  return answer in {"y", "yes"}


def verify_sudo(reason: str | None = None) -> bool:
  """Verify privileges via sudo password prompt, or return True if already root."""
  if os.geteuid() == 0:
    return True
  if not sys.stdin.isatty():
    warn("non-interactive session, cannot prompt for sudo")
    return False
  if reason:
    info(reason)
  try:
    return subprocess.run(["sudo", "-v"], check=False).returncode == 0
  except (FileNotFoundError, KeyboardInterrupt):
    click.echo(err=True)
    return False


if __name__ == "__main__":
  heading(__app_name__)
  info("checking repository state")
  ok("/etc/pacman.conf")
  warn("missing optional hook")
  error("failed to read repository path")
  step("copy", "/etc/fstab", dry_run=True)
  step("copy", "/etc/fstab")

  heading("prompts")
  if confirm("Apply changes?", default=True):
    ok("confirmed")
  else:
    warn("cancelled")

  if verify_sudo("sudo required for system changes"):
    ok("sudo verified")
  else:
    error("sudo authentication failed")
