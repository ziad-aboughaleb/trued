"""Adversarial tests for trued.lib.units."""

from __future__ import annotations

import subprocess

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib import units
from trued.lib.errors import CommandError


class TestUnits:
  def test_list_enabled_parses_system_and_user_scopes(self, monkeypatch: pytest.MonkeyPatch) -> None:
    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      seen_cmds.append(cmd)
      stdout = "NetworkManager.service   enabled   enabled\n\nsshd.service enabled preset\n"
      return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)

    assert units.list_enabled("system") == {"NetworkManager.service", "sshd.service"}
    assert units.list_enabled("user") == {"NetworkManager.service", "sshd.service"}
    assert seen_cmds[0] == ["systemctl", "list-unit-files", "--state=enabled", "--no-legend", "--plain"]
    assert seen_cmds[1] == ["systemctl", "--global", "list-unit-files", "--state=enabled", "--no-legend", "--plain"]

  def test_list_enabled_empty_and_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
      subprocess,
      "run",
      lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="\n  \n", stderr=""),
    )
    assert units.list_enabled() == set()

    monkeypatch.setattr(
      subprocess,
      "run",
      lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="dbus down"),
    )
    with pytest.raises(CommandError, match="dbus down"):
      units.list_enabled()

  def test_enable_and_disable_flags_and_noop_behavior(self, monkeypatch: pytest.MonkeyPatch) -> None:
    enabled_state = {"b.service"}
    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
      calls.append(cmd)
      if "list-unit-files" in cmd:
        return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(f"{u} enabled" for u in enabled_state), stderr="")
      return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)

    # Already enabled -> no systemctl enable call
    units.enable(["b.service"], scope="system", now=True)
    assert len(calls) == 1

    # System scope honors now=True; user scope suppresses --now
    units.enable(["a.service", "b.service"], scope="system", now=True)
    assert calls[-1] == ["systemctl", "enable", "--now", "a.service"]

    units.enable(["a.service"], scope="user", now=True)
    assert calls[-1] == ["systemctl", "--global", "enable", "a.service"]

    # Disable only currently enabled units
    units.disable(["c.service"], scope="system", now=True)
    assert "disable" not in calls[-1]

    units.disable(["b.service", "c.service"], scope="system", now=True)
    assert calls[-1] == ["systemctl", "disable", "--now", "b.service"]

    units.disable(["b.service"], scope="user", now=True)
    assert calls[-1] == ["systemctl", "--global", "disable", "b.service"]

    # Dry run does not invoke systemctl enable/disable subprocess
    prev_len = len(calls)
    units.enable(["a.service"], scope="system", dry_run=True)
    assert len(calls) == prev_len + 1  # only list-unit-files ran

  @given(
    declared=st.lists(st.from_regex(r"[a-z]{1,6}\.service", fullmatch=True), max_size=8),
    enabled=st.sets(st.from_regex(r"[a-z]{1,6}\.service", fullmatch=True), max_size=8),
  )
  @settings(max_examples=40)
  def test_diff_set_partition_property(self, declared: list[str], enabled: set[str]) -> None:
    mp = pytest.MonkeyPatch()
    try:
      mp.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(
          cmd, 0, stdout="\n".join(f"{u} enabled" for u in enabled), stderr=""
        ),
      )
      to_enable, to_disable = units.diff(declared, scope="system")
      assert to_enable == sorted(set(declared) - enabled)
      assert to_disable == sorted(enabled - set(declared))
      assert set(to_enable).isdisjoint(to_disable)
    finally:
      mp.undo()
