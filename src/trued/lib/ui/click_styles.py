"""Custom Click classes with ANSI-styled help output."""

from __future__ import annotations

import re
import textwrap

import click

from .console import paint

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _visible_len(text: str) -> int:
  return len(_ANSI_RE.sub("", text))


def _write_dl(
  formatter: click.HelpFormatter,
  rows: list[tuple[str, str]],
  *,
  term_style: str = "cyan",
  col_spacing: int = 2,
) -> None:
  """Write a definition list aligned by visible width with wrapped descriptions."""
  if not rows:
    return

  col_width = max(_visible_len(term) for term, _ in rows) + col_spacing
  max_def_width = max(20, formatter.width - col_width - 2)
  indent = " " * (col_width + 2)

  for term, definition in rows:
    styled_term = paint(term, term_style)
    pad = " " * max(1, col_width - _visible_len(term))
    if not definition:
      formatter.write(f"  {styled_term}\n")
      continue

    lines = textwrap.wrap(definition, width=max_def_width) or [""]
    formatter.write(f"  {styled_term}{pad}{paint(lines[0], 'dim')}\n")
    for line in lines[1:]:
      formatter.write(f"{indent}{paint(line, 'dim')}\n")


class StyledArgument(click.Argument):
  """Click Argument with an optional help description."""

  def __init__(self, *args, help: str = "", **kwargs) -> None:
    super().__init__(*args, **kwargs)
    self.help = help


class StyledCommand(click.Command):
  """Click Command with styled usage, help text, arguments, and options."""

  def format_help(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    self.format_usage(ctx, formatter)
    self.format_help_text(ctx, formatter)
    self.format_arguments(ctx, formatter)
    self.format_options(ctx, formatter)
    self.format_epilog(ctx, formatter)

  def format_usage(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    pieces = self.collect_usage_pieces(ctx)
    usage = " ".join([ctx.command_path, *pieces])
    formatter.write(f"{paint('Usage:', 'bold')} {usage}\n")

  def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    if not self.help:
      return
    wrapped = textwrap.wrap(self.help, width=max(20, formatter.width - 2))
    formatter.write("\n")
    for line in wrapped:
      formatter.write(f"  {paint(line, 'dim')}\n")

  def format_arguments(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    args = [
      (param.make_metavar(ctx), getattr(param, "help", ""))
      for param in self.get_params(ctx)
      if isinstance(param, click.Argument)
    ]
    if args:
      with formatter.section(paint("Arguments", "bold")):
        _write_dl(formatter, args, term_style="cyan")

  def format_options(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    opts = [
      (rv[0], rv[1])
      for param in self.get_params(ctx)
      if isinstance(param, click.Option) and (rv := param.get_help_record(ctx)) is not None
    ]
    if opts:
      with formatter.section(paint("Options", "bold")):
        _write_dl(formatter, opts, term_style="green")


class StyledGroup(StyledCommand, click.Group):
  """Click Group that styles itself and all registered subcommands."""

  command_class = StyledCommand
  group_class = type  # type: ignore[assignment]

  def add_command(self, cmd: click.Command, name: str | None = None) -> None:
    if type(cmd) is click.Group:
      cmd.__class__ = StyledGroup
    elif type(cmd) is click.Command:
      cmd.__class__ = StyledCommand
    super().add_command(cmd, name=name)

  def format_options(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    super().format_options(ctx, formatter)
    self.format_commands(ctx, formatter)

  def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
    commands: list[tuple[str, str]] = []
    for subcommand in self.list_commands(ctx):
      cmd = self.get_command(ctx, subcommand)
      if cmd is None or cmd.hidden:
        continue
      help_str = cmd.get_short_help_str(limit=formatter.width)
      commands.append((subcommand, help_str))
    if commands:
      with formatter.section(paint("Commands", "bold")):
        _write_dl(formatter, commands, term_style="cyan")
