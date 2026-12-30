"""Adversarial tests for trued.lib.ui.click_styles."""

from __future__ import annotations

import click
from click.testing import CliRunner

from trued.lib.ui.click_styles import StyledArgument, StyledCommand, StyledGroup


class TestClickStyles:
  def test_help_rendering_at_narrow_width_with_arguments_options_and_hidden_cmds(self) -> None:
    @click.group(cls=StyledGroup, context_settings={"max_content_width": 12})
    @click.option("--dry-run", "-d", is_flag=True, help="Preview changes without modifying disk.")
    def grp(dry_run: bool) -> None:
      """Top-level description that wraps cleanly."""

    @grp.command()
    @click.argument("path", cls=StyledArgument, help="Target path description.")
    def visible(path: str) -> None:
      """Visible command help text."""

    @grp.command(hidden=True)
    def secret() -> None:
      """Should not appear."""

    @grp.command()
    @click.argument("empty_arg", cls=StyledArgument)
    def no_help_arg(empty_arg: str) -> None:
      pass

    runner = CliRunner()
    res = runner.invoke(grp, ["--help"])
    assert res.exit_code == 0
    assert "Usage:" in res.output
    assert "Options" in res.output
    assert "Commands" in res.output
    assert "visible" in res.output
    assert "secret" not in res.output

    sub_res = runner.invoke(grp, ["visible", "--help"])
    assert sub_res.exit_code == 0
    assert "Arguments" in sub_res.output
    assert "PATH" in sub_res.output
    assert "Target path description." in sub_res.output

    no_help_res = runner.invoke(grp, ["no-help-arg", "--help"])
    assert no_help_res.exit_code == 0
    assert "EMPTY_ARG" in no_help_res.output

  def test_add_command_promotes_plain_command_and_group(self) -> None:
    root = StyledGroup(name="root")
    plain_cmd = click.Command(name="c")
    plain_grp = click.Group(name="g")

    root.add_command(plain_cmd)
    root.add_command(plain_grp)

    assert isinstance(plain_cmd, StyledCommand)
    assert isinstance(plain_grp, StyledGroup)

  def test_nested_group_decorator_works_on_styled_group(self) -> None:
    root = StyledGroup(name="root")

    @root.group()
    def sub() -> None:
      """Nested subgroup."""

    assert isinstance(sub, click.Group)
