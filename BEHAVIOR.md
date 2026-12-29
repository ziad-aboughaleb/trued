# Runtime Behavior & Reference

This document details exact runtime rules, path resolution, confirmation flows, and edge cases in `trued`.

## User & Privilege Resolution

- Every subcommand requires EUID `0` (`sudo`), except `--help`/`-h` and `--version`/`-v`.
- Target non-root user resolution order:
  1. `-u` / `--user` CLI flag
  2. `trued.toml` → `[config].default_user` (skipped during `init`)
  3. `SUDO_USER` environment variable
  4. Effective user (`root` fails with `ConfigError`)
- State is persisted at `/var/lib/trued/state.json` containing `repo_path`, `files`, `home`, and `drift`.
- Every command except `init` calls `state.sync_state()` before running. Any previously tracked path removed from the repo that still exists on disk moves into `state.drift`.

## Repository Layout & Path Mapping

Required directories: `files/`, `home/`, and `modules/`.

- `files/<path>` ↔ `/<path>` (synced ownership: `root:root`)
- `home/<path>` ↔ `<user_home>/<path>` (synced ownership: `<user>:<user>`)
- Files pulled or saved into the repo are chowned to `<user>:<user>`.

## Command Semantics

### `init <PATH>`

- If `PATH` already contains `files/`, `home/`, `modules/`, and `trued.toml`, `init` adopts it by writing `/var/lib/trued/state.json`.
- If `PATH` is non-empty and matches fewer than 2 required directories, `init` fails with `ConfigError`.
- Otherwise creates required directories, writes the default `trued.toml` if missing, sets ownership to `<user>:<user>`, and saves state.

### `apply`

- **File diffing:** Compares all regular files and symlinks in `files/` and `home/` against their system targets. Missing targets, symlinks on the system side, or differing file bytes are queued for sync.
- **File copy:** Uses temp file + `os.fchmod()` (preserving source mode) + `os.replace()`. Existing symlinks at the system target are unlinked first. Explicit `[modes]` overrides are applied after copy.
- **Change hooks:**
  - Unmanaged hook targets (not present in the repo) are ignored and never trigger.
  - Directory hook targets are diffed recursively file-by-file against the repo tree.
  - With `--force`, all declared `CHANGE_HOOKS` commands are queued even if unchanged.
  - Change hooks share a single confirmation prompt with file sync when `file_pairs` is non-empty:
    `Sync N file(s) and run M change hook(s)?`
    Declining file sync skips those change hooks.
- **Packages:**
  - Registers sync databases from `/etc/pacman.conf` via `pyalpm`.
  - Explicitly installed packages (`PKG_REASON_EXPLICIT`) not present in any sync DB are prefixed with `aur:`.
  - Missing native packages install via `pacman -S --needed --noconfirm`.
  - Missing `aur:` packages verify `git`, `mkarchroot`, `arch-nspawn`, and `makechrootpkg` exist in `PATH`, ensure `/var/lib/archbuild/trued-chroot`, build via `makechrootpkg -c -r` (with `SUDO_USER` set to the resolved target user), and install via `pacman -U --needed --noconfirm`.
  - Extra packages remove via `pacman -Rns --noconfirm`.
- **Units:**
  - System units use `systemctl`; user units use `systemctl --global`.
  - `--now` / `-n` applies only to `scope="system"` units.
  - With `--force`, all declared units are queued for enable even if already enabled.
- **Post hooks:** Run unconditionally on every `trued apply` (after its own confirmation prompt unless `-y/--yes` is passed).
- **Failure isolation:** Hook failures (`CommandError`) are logged via `ui.error()` and do not abort remaining hooks or `state.sync_state()`.
- **Drift cleanup:** After applying changes, re-syncs state into memory (`obj["state"] = state.sync_state(repo_layout)`) and invokes `cleanup` with the same `--dry-run` and `--yes` flags to remove any newly created drift. Skipped if `has_changes` is false or `--dry-run` is set.

### `save`

- Iterates managed files/symlinks in `files/` and `home/`.
- Skips missing system paths and broken symlinks with a warning.
- Frozen paths (`[freeze].paths`) are never overwritten in the repo, though mode warnings still run.
- `--mode` / `-m` updates `[modes]` in place if the system mode differs from the manifest or is not `0644`/`0755`.
- `--unsorted` / `-u` writes unmanaged packages (preserving `aur:` prefixes) and unmanaged system/user units into `modules/99-unsorted.py`.

### `pull <PATH>`

- Fails if `PATH` does not exist or is a broken symlink.
- Copies with `preserve_symlinks=False` (dereferences symlinks) and chowns the repo copy to `<user>:<user>`.
- Warns if the file has a non-default mode (`!= 0644` for files, `!= 0755` for dirs) and is not in `[modes]` unless `--mode` is passed.
- `--freeze` / `-f` inserts the repo-relative path into `[freeze].paths` while preserving comments.

### `cleanup`

- **Live drift:** Scans `/` excluding runtime dirs (`/usr/share/mime`, `/root`, `/proc`, `/sys`, `/dev`, `/run`, `/tmp`, `/var`, `/mnt`, `/srv`, `/media`, `/.snapshots`), the repo root, and `/home`. Subtracts pacman-owned files, built-in system/boot/TLS/cache exclusions, repo-managed files, and `[ignore].paths`.
- **State drift:** Checks paths recorded in `state.drift` (including `/home` paths):
  - If owned by a pacman package → queued for **restore** from `/var/cache/pacman/pkg/` (or downloaded with `pacman -Sw --noconfirm` if missing).
  - If still detected in live drift → queued for **delete**.
  - Otherwise → shown as **warn** (unmanaged; remove manually).
- Paths queued for restore or warn are never deleted.
- Empty parent directories that are also in `to_delete` are removed bottom-up while stopping at `/`, `repo_root`, and `user_home`.
- Requires an initial confirmation for the overall summary, followed by per-phase confirmation (restore, then delete) unless `-y/--yes` is set.

## Exit Codes & Errors

All `trued` errors inherit from `TruedError` (`exit_code = 1`):

- `ConfigError` — Invalid layout, manifest, user, state file, or module execution failure.
- `PathError` — Null bytes, `..` traversal, relative/absolute mismatch, or root deletion guard.
- `CommandError` — Missing tools, invalid AUR name, or non-zero subprocess exit.
- `SystemIOError` — Filesystem read/write/copy/metadata/delete failures.
