"""Adversarial tests for trued.lib.manifest."""

from __future__ import annotations

import os
import string
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trued.lib import manifest
from trued.lib.errors import ConfigError
from trued.lib.layout import RepoLayout

_VALID_MODES = (
  "0400",
  "0440",
  "0444",
  "0600",
  "0640",
  "0644",
  "0660",
  "0664",
  "0666",
  "0700",
  "0750",
  "0755",
  "0770",
  "0775",
  "0777",
  "1777",
)

_SAFE_SEGMENT = st.text(
  alphabet=string.ascii_letters + string.digits + "_-.",
  min_size=1,
  max_size=8,
).filter(lambda s: s not in {".", ".."})


class TestParseManifest:
  def test_empty_manifest_returns_defaults(self) -> None:
    parsed = manifest.parse_manifest("", ("files", "home"))
    assert parsed == manifest.Manifest()

  def test_invalid_toml_raises_config_error(self) -> None:
    with pytest.raises(ConfigError, match="Failed to parse manifest TOML"):
      manifest.parse_manifest("[freeze\npaths = [", ("files", "home"))

  @pytest.mark.parametrize(
    "bad_toml",
    [
      pytest.param('config = "bad"', id="config_not_table"),
      pytest.param('freeze = "bad"', id="freeze_not_table"),
      pytest.param('ignore = "bad"', id="ignore_not_table"),
      pytest.param('modes = "bad"', id="modes_not_table"),
      pytest.param('[freeze]\npaths = "files/a"', id="freeze_paths_not_list"),
      pytest.param('[ignore]\npaths = "/*"', id="ignore_paths_not_list"),
    ],
  )
  def test_wrong_section_schema_raises_config_error(self, bad_toml: str) -> None:
    with pytest.raises(ConfigError, match="Invalid"):
      manifest.parse_manifest(bad_toml, ("files", "home"))

  @pytest.mark.parametrize(
    "bad_path",
    [
      pytest.param("", id="empty"),
      pytest.param("/etc/hosts", id="absolute"),
      pytest.param("other/etc/hosts", id="disallowed_root"),
      pytest.param("files/../home/a", id="traversal"),
      pytest.param("files/etc/*.conf", id="glob_star"),
      pytest.param("files/etc/?.conf", id="glob_question"),
      pytest.param("files/etc/[a].conf", id="glob_bracket"),
      pytest.param("files/etc/\x00a", id="null_byte"),
    ],
  )
  def test_freeze_rejects_invalid_paths(self, bad_path: str) -> None:
    toml_doc = f"[freeze]\npaths = [{bad_path!r}]".replace("'", '"')
    with pytest.raises(ConfigError):
      manifest.parse_manifest(toml_doc, ("files", "home"))

  def test_freeze_rejects_normalized_duplicates(self) -> None:
    toml_doc = '[freeze]\npaths = ["files/etc/hosts", "./files/etc/hosts"]\n'
    with pytest.raises(ConfigError, match="Duplicate entry"):
      manifest.parse_manifest(toml_doc, ("files", "home"))

  @pytest.mark.parametrize(
    ("bad_mode", "match"),
    [
      pytest.param("64", "3- or 4-digit octal", id="two_digits"),
      pytest.param("00644", "3- or 4-digit octal", id="five_digits"),
      pytest.param("0888", "3- or 4-digit octal", id="non_octal"),
      pytest.param("0000", "disallowed mode", id="disallowed_0000"),
      pytest.param("4755", "disallowed mode", id="disallowed_suid"),
      pytest.param("0641", "disallowed mode", id="disallowed_0641"),
    ],
  )
  def test_modes_rejects_invalid_octal_strings(self, bad_mode: str, match: str) -> None:
    toml_doc = f'[modes]\n"files/etc/a" = "{bad_mode}"\n'
    with pytest.raises(ConfigError, match=match):
      manifest.parse_manifest(toml_doc, ("files", "home"))

  def test_modes_pads_three_digit_modes_and_rejects_non_string(self) -> None:
    parsed = manifest.parse_manifest('[modes]\n"files/etc/a" = "600"\n"home/.ssh/id" = "0400"\n', ("files", "home"))
    assert parsed.modes == {"files/etc/a": "0600", "home/.ssh/id": "0400"}

    with pytest.raises(ConfigError, match="3- or 4-digit octal"):
      manifest.parse_manifest('[modes]\n"files/etc/a" = 600\n', ("files", "home"))

  def test_modes_rejects_normalized_duplicate_keys(self) -> None:
    toml_doc = '[modes]\n"files/etc/a" = "0600"\n"./files/etc/a" = "0644"\n'
    with pytest.raises(ConfigError, match="Duplicate entry"):
      manifest.parse_manifest(toml_doc, ("files", "home"))

  @pytest.mark.parametrize(
    "bad_glob",
    [
      pytest.param("", id="empty"),
      pytest.param("   ", id="whitespace_only"),
      pytest.param("/etc/../shadow", id="traversal"),
      pytest.param("/etc/\x00foo", id="null_byte"),
    ],
  )
  def test_ignore_rejects_invalid_globs(self, bad_glob: str) -> None:
    toml_doc = f'[ignore]\npaths = ["{bad_glob}"]\n'
    with pytest.raises(ConfigError):
      manifest.parse_manifest(toml_doc, ("files", "home"))

  def test_ignore_strips_trailing_slashes_and_detects_duplicates(self) -> None:
    parsed = manifest.parse_manifest('[ignore]\npaths = ["/boot/", "/", "*.bak"]\n', ("files", "home"))
    assert parsed.ignore == ("/boot", "/", "*.bak")

    with pytest.raises(ConfigError, match="Duplicate entry"):
      manifest.parse_manifest('[ignore]\npaths = ["/boot/", "/boot"]\n', ("files", "home"))

  @given(
    freeze_segs=st.lists(_SAFE_SEGMENT, min_size=1, max_size=3, unique=True),
    mode_val=st.sampled_from(_VALID_MODES),
  )
  @settings(max_examples=30)
  def test_parse_manifest_round_trip_property(self, freeze_segs: list[str], mode_val: str) -> None:
    freeze_paths = [f"files/{seg}" for seg in freeze_segs]
    short_mode = mode_val.removeprefix("0")
    lines = ["[freeze]", "paths = [", *[f'  "{p}",' for p in freeze_paths], "]", "[modes]"]
    lines.append(f'"{freeze_paths[0]}" = "{short_mode}"')
    parsed = manifest.parse_manifest("\n".join(lines) + "\n", ("files", "home"))
    assert parsed.freeze == tuple(freeze_paths)
    assert parsed.modes[freeze_paths[0]] == mode_val


class TestManifestDiskOps:
  def test_load_missing_manifest_returns_empty(self, fake_repo: RepoLayout) -> None:
    assert manifest.load_manifest(fake_repo) == manifest.Manifest()

  def test_create_default_manifest_is_valid_and_idempotent(
    self, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    path = manifest.create_default_manifest(fake_repo)
    assert os.path.isfile(path)
    parsed = manifest.load_manifest(fake_repo)
    assert parsed == manifest.Manifest()

    # Does not overwrite customized manifest
    Path(path).write_text('[config]\ndefault_user = "alice"\n', encoding="utf-8")
    manifest.create_default_manifest(fake_repo)
    assert manifest.load_manifest(fake_repo).config == {"default_user": "alice"}

  def test_update_manifest_inserts_into_default_template_and_is_idempotent(
    self, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    manifest.update_manifest(
      fake_repo,
      freeze_path="files/etc/fstab",
      mode_entry=("home/.ssh/id_ed25519", "600"),
    )
    loaded = manifest.load_manifest(fake_repo)
    assert loaded.freeze == ("files/etc/fstab",)
    assert loaded.modes == {"home/.ssh/id_ed25519": "0600"}

    # Updating freeze with same path does not duplicate; updating mode replaces in-place
    manifest.update_manifest(
      fake_repo,
      freeze_path="files/etc/fstab",
      mode_entry=("home/.ssh/id_ed25519", "0400"),
    )
    loaded2 = manifest.load_manifest(fake_repo)
    assert loaded2.freeze == ("files/etc/fstab",)
    assert loaded2.modes == {"home/.ssh/id_ed25519": "0400"}

  def test_update_manifest_handles_missing_sections_and_missing_trailing_comma(
    self, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    Path(fake_repo.manifest).write_text(
      '[freeze]\npaths = [\n  "files/a" # inline comment\n]\n',
      encoding="utf-8",
    )
    manifest.update_manifest(
      fake_repo,
      freeze_path="home/.bashrc",
      mode_entry=("files/a", "0644"),
    )
    loaded = manifest.load_manifest(fake_repo)
    assert loaded.freeze == ("files/a", "home/.bashrc")
    assert loaded.modes == {"files/a": "0644"}

  def test_update_manifest_with_single_quoted_mode_key_remains_valid_toml(
    self, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    Path(fake_repo.manifest).write_text(
      "[modes]\n'files/etc/shadow' = \"0640\"\n",
      encoding="utf-8",
    )
    manifest.update_manifest(fake_repo, mode_entry=("files/etc/shadow", "0600"))
    loaded = manifest.load_manifest(fake_repo)
    assert loaded.modes == {"files/etc/shadow": "0600"}

  def test_update_manifest_with_section_inline_comment_remains_valid_toml(
    self, fake_repo: RepoLayout, mock_system_identity: None
  ) -> None:
    Path(fake_repo.manifest).write_text(
      '[freeze] # locked files\npaths = ["files/a"]\n',
      encoding="utf-8",
    )
    manifest.update_manifest(fake_repo, freeze_path="files/b")
    loaded = manifest.load_manifest(fake_repo)
    assert loaded.freeze == ("files/a", "files/b")
