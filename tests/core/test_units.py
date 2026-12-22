"""Adversarial tests for trued.core.units."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest

from trued.common import errors as _err_mod
from trued.core import units as _mod

CONTRACT = SimpleNamespace(
  list_enabled=_mod.list_enabled,
  diff=_mod.diff,
  enable=_mod.enable,
  disable=_mod.disable,
  CommandError=_err_mod.CommandError,
)


def _mock_systemctl(
  monkeypatch: pytest.MonkeyPatch,
  *,
  system_out: str = "",
  user_out: str = "",
  rc: int = 0,
  raise_fnf: bool = False,
  calls: list[list[str]] | None = None,
) -> None:
  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if calls is not None:
      calls.append(cmd)
    if raise_fnf:
      raise FileNotFoundError(cmd[0])
    if "list-unit-files" in cmd:
      out = user_out if "--user" in cmd else system_out
      return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")
    return subprocess.CompletedProcess(cmd, rc, stdout="", stderr="")

  monkeypatch.setattr(subprocess, "run", fake_run)


def test_list_enabled_system_and_user_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
  calls: list[list[str]] = []
  _mock_systemctl(
    monkeypatch,
    system_out="sshd.service enabled preset\n\nNetworkManager.service enabled\n",
    user_out="pipewire.service enabled\n",
    calls=calls,
  )
  assert CONTRACT.list_enabled() == {"sshd.service", "NetworkManager.service"}
  assert CONTRACT.list_enabled(user="alice") == {"pipewire.service"}
  assert calls[0][:2] == ["systemctl", "list-unit-files"]
  assert calls[1][:4] == ["systemctl", "--user", "-M", "alice@"]


def test_list_enabled_handles_failure_and_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
  _mock_systemctl(monkeypatch, system_out="foo.service enabled\n", rc=1)
  assert CONTRACT.list_enabled() == set()

  _mock_systemctl(monkeypatch, raise_fnf=True)
  assert CONTRACT.list_enabled() == set()


def test_diff_invariants_and_input_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
  _mock_systemctl(monkeypatch, system_out="b.service enabled\na.service enabled\n")
  declared = ["c.service", "a.service", "d.service"]
  snapshot = list(declared)
  to_enable, to_disable = CONTRACT.diff(declared)
  assert declared == snapshot
  assert to_enable == ["c.service", "d.service"]
  assert to_disable == ["b.service"]
  assert set(to_enable).isdisjoint(to_disable)


def test_enable_skips_already_enabled_and_respects_now_and_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
  calls: list[list[str]] = []
  _mock_systemctl(
    monkeypatch,
    system_out="sshd.service enabled\n",
    user_out="sshd.service enabled\n",
    calls=calls,
  )

  # All already enabled -> no enable call
  CONTRACT.enable(["sshd.service"])
  assert len(calls) == 1

  # Empty declared -> no enable call
  calls.clear()
  CONTRACT.enable([])
  assert len(calls) == 1

  # Dry-run -> no enable call
  calls.clear()
  CONTRACT.enable(["docker.service", "bluetooth.service"], dry_run=True)
  assert len(calls) == 1

  # Real enable sorted, with --now and user
  calls.clear()
  CONTRACT.enable(["z.service", "a.service", "sshd.service"], user="bob", now=True)
  assert calls[-1] == ["systemctl", "--user", "-M", "bob@", "enable", "--now", "a.service", "z.service"]


def test_disable_only_disables_currently_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
  calls: list[list[str]] = []
  _mock_systemctl(monkeypatch, system_out="b.service enabled\na.service enabled\n", calls=calls)

  CONTRACT.disable(["not-enabled.service"])
  assert len(calls) == 1

  calls.clear()
  CONTRACT.disable(["b.service", "missing.service", "a.service"], dry_run=True)
  assert len(calls) == 1

  calls.clear()
  CONTRACT.disable(["b.service", "missing.service", "a.service"], now=True)
  assert calls[-1] == ["systemctl", "disable", "--now", "a.service", "b.service"]


def test_enable_and_disable_propagate_command_error(monkeypatch: pytest.MonkeyPatch) -> None:
  def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if "list-unit-files" in cmd:
      return subprocess.CompletedProcess(cmd, 0, stdout="active.service enabled\n", stderr="")
    return subprocess.CompletedProcess(cmd, 5, stdout="", stderr="unit error")

  monkeypatch.setattr(subprocess, "run", fake_run)
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.enable(["new.service"])
  with pytest.raises(CONTRACT.CommandError):
    CONTRACT.disable(["active.service"])


@pytest.mark.parametrize(
  "bad_units",
  [
    pytest.param(None, id="none"),
    pytest.param(0, id="int_zero"),
    pytest.param(-1, id="negative_one"),
    pytest.param(sys.maxsize, id="sys_maxsize"),
    pytest.param([["unhashable"]], id="nested_unhashable"),
  ],
)
def test_units_invalid_types_raise(monkeypatch: pytest.MonkeyPatch, bad_units: object) -> None:
  _mock_systemctl(monkeypatch)
  with pytest.raises(TypeError):
    CONTRACT.diff(bad_units)  # type: ignore[arg-type]
  with pytest.raises(TypeError):
    CONTRACT.enable(bad_units)  # type: ignore[arg-type]
  with pytest.raises(TypeError):
    CONTRACT.disable(bad_units)  # type: ignore[arg-type]
