"""Minimal console output and confirmation prompts."""

from __future__ import annotations

import os
import re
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

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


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


def _visible_len(text: str) -> int:
  return len(_ANSI_RE.sub("", text))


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


def trace(exc: BaseException) -> None:
  """Print a clean, formatted traceback to stderr."""
  error(f"{type(exc).__name__}: {exc}")
  for frame in traceback.extract_tb(exc.__traceback__):
    loc = _epaint(f"{Path(frame.filename).name}:{frame.lineno}", "cyan")
    fn = _epaint(frame.name, "dim")
    line = _epaint(frame.line or "", "dim")
    click.echo(f"  {_epaint('·', 'dim')} at {loc} in {fn}  →  {line}", err=True)


def _write_dl(formatter: click.HelpFormatter, rows: list[tuple[str, str]], col_spacing: int = 2) -> None:
  """Write a definition list aligned by visible (non-ANSI) width."""
  if not rows:
    return
  col_width = max(_visible_len(term) for term, _ in rows) + col_spacing
  for term, definition in rows:
    pad = " " * max(1, col_width - _visible_len(term))
    formatter.write(f"  {term}{pad}{definition}\n")


class StyledArgument(click.Argument):
  """Click Argument with an optional help description."""

  def __init__(self, *args, help: str = "", **kwargs) -> None:
    super().__init__(*args, **kwargs)
    self.help = help


class StyledCommand(click.Command):
  """Click Command with styled usage, help text, arguments, and options."""

  def format_usage(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    pieces = self.collect_usage_pieces(ctx)
    formatter.write(f"{paint('Usage:', 'bold')} {ctx.command_path} {' '.join(pieces)}\n")

  def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    if self.help:
      formatter.write(f"\n  {paint(self.help, 'dim')}\n")

  def format_arguments(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    args = [
      (paint(param.make_metavar(ctx), "cyan"), paint(getattr(param, "help", ""), "dim"))
      for param in self.get_params(ctx)
      if isinstance(param, click.Argument)
    ]
    if args:
      with formatter.section(paint("Arguments", "bold")):
        _write_dl(formatter, args)

  def format_options(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    opts = [
      (paint(rv[0], "green"), paint(rv[1], "dim"))
      for param in self.get_params(ctx)
      if isinstance(param, click.Option) and (rv := param.get_help_record(ctx)) is not None
    ]
    if opts:
      with formatter.section(paint("Options", "bold")):
        _write_dl(formatter, opts)


class StyledGroup(click.Group):
  """Click Group that styles itself and all registered subcommands."""

  command_class = StyledCommand

  def add_command(self, cmd: click.Command, name: str | None = None) -> None:
    if type(cmd) is click.Command:
      cmd.__class__ = StyledCommand
    super().add_command(cmd, name=name)

  def format_usage(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    pieces = self.collect_usage_pieces(ctx)
    formatter.write(f"{paint('Usage:', 'bold')} {ctx.command_path} {' '.join(pieces)}\n")

  def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    if self.help:
      formatter.write(f"\n  {paint(self.help, 'dim')}\n")

  def format_arguments(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    args = [
      (paint(param.make_metavar(ctx), "cyan"), paint(getattr(param, "help", ""), "dim"))
      for param in self.get_params(ctx)
      if isinstance(param, click.Argument)
    ]
    if args:
      with formatter.section(paint("Arguments", "bold")):
        _write_dl(formatter, args)

  def format_options(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    opts = [
      (paint(rv[0], "green"), paint(rv[1], "dim"))
      for param in self.get_params(ctx)
      if isinstance(param, click.Option) and (rv := param.get_help_record(ctx)) is not None
    ]
    if opts:
      with formatter.section(paint("Options", "bold")):
        _write_dl(formatter, opts)
    self.format_commands(ctx, formatter)

  def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    commands: list[tuple[str, str]] = []
    for subcommand in self.list_commands(ctx):
      cmd = self.get_command(ctx, subcommand)
      if cmd is None or cmd.hidden:
        continue
      help_str = cmd.get_short_help_str(limit=formatter.width)
      commands.append((paint(subcommand, "cyan"), paint(help_str, "dim")))
    if commands:
      with formatter.section(paint("Commands", "bold")):
        _write_dl(formatter, commands)


if __name__ == "__main__":

  def _sep() -> None:
    click.echo(paint("\n" + "─" * 50, "dim"))

  heading("trued")
  info("checking repository state")
  ok("/etc/pacman.conf")
  warn("missing optional hook")
  error("failed to read repository path")

  step("copy", "/etc/fstab", dry_run=True)
  step("copy", "/etc/fstab")

  _sep()
  heading("traceback")
  try:
    _ = {"a": 1}["missing"]
  except KeyError as exc:
    trace(exc)

  _sep()
  heading("help output")

  @click.group(cls=StyledGroup, name="trued", context_settings={"help_option_names": ["-h", "--help"]})
  @click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
  def _demo(dry_run: bool) -> None:
    """Minimal, strict, drift-aware declarative system and dotfile manager."""

  @click.command()
  @click.option("--dry-run", is_flag=True, help="Preview changes without applying.")
  @click.argument("path", cls=StyledArgument, help="Directory where the repository will be created.")
  def init(dry_run: bool, path: str) -> None:
    """Initialize a new trued repository at PATH."""

  _demo.add_command(init)

  with click.Context(_demo, info_name="trued") as demo_ctx:
    click.echo(_demo.get_help(demo_ctx))
    _sep()
    heading("subcommand help")
    with click.Context(init, info_name="init", parent=demo_ctx) as sub_ctx:
      click.echo(init.get_help(sub_ctx))

  _sep()
  heading("prompts")
  if confirm("Apply changes?", default=True):
    ok("confirmed")
  else:
    warn("cancelled")
