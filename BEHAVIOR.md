# Behavior Specification

This document defines the observable, black-box behavioral contract for `trued`. All requirements describe external inputs, outputs, side effects, and invariants so behavioral tests remain valid across internal refactors and file reorganizations.

---

## 1. Public Entrypoints & Contracts

### 1.1 CLI Executable (`trued`)

```text
trued [GLOBAL_OPTIONS] COMMAND [ARGS]...
```

#### Global Options (must appear before `COMMAND`)

| Flag              | Type   | Default | Contract                                                                               |
| :---------------- | :----- | :------ | :------------------------------------------------------------------------------------- |
| `-u, --user TEXT` | String | `None`  | Overrides the resolved non-root target user.                                           |
| `-v, --version`   | Flag   | `False` | Prints `<app_name>, version <version>` to stdout and exits `0` without requiring root. |
| `-h, --help`      | Flag   | `False` | Prints usage and help text to stdout and exits `0` without requiring root.             |

Invoking `trued` with no subcommand prints help and exits `0` without requiring root.

#### Exit Codes

| Code | Condition                                                                                                |
| :--- | :------------------------------------------------------------------------------------------------------- |
| `0`  | Command succeeded (including `--help`, `--version`, `--dry-run`, or user-aborted confirmation).          |
| `1`  | Domain/configuration/path/command/I/O error or unexpected exception (`Error` message written to stderr). |
| `2`  | Invalid CLI syntax or unknown flags/arguments (standard Click usage error).                              |

#### Subcommands

| Command   | Arguments                                 | Flags                                                    | Summary Contract                                                                                                                      |
| :-------- | :---------------------------------------- | :------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------ |
| `init`    | `PATH` (directory path; files rejected)   | `-d, --dry-run`                                          | Initializes a new repository at `PATH` or adopts an existing valid repository, persisting `repo_path` in state.                       |
| `apply`   | —                                         | `-d, --dry-run`, `-n, --now`, `-f, --force`, `-y, --yes` | Diffs and syncs managed files, installs/removes packages, enables/disables systemd units, runs change/post hooks, and runs `cleanup`. |
| `save`    | —                                         | `-d, --dry-run`, `-m, --mode`, `-u, --unsorted`          | Copies modified non-frozen system targets back into the repo; optionally updates `[modes]` or writes `modules/99-unsorted.py`.        |
| `pull`    | `PATH` (existing non-broken-symlink path) | `-d, --dry-run`, `-f, --freeze`, `-m, --mode`            | Imports `PATH` into `files/` or `home/`; optionally adds `[freeze]` and/or `[modes]` entries in `trued.toml`.                         |
| `cleanup` | —                                         | `-d, --dry-run`, `-y, --yes`                             | Restores pacman-owned drift from archives, warns on unmanaged state drift, and deletes remaining filesystem drift.                    |

---

### 1.2 Public Python Package API

The `trued` package exports:

| Symbol                  | Type                | Contract                                                                           |
| :---------------------- | :------------------ | :--------------------------------------------------------------------------------- |
| `trued.__app_name__`    | `str`               | Distribution name (`"trued"`).                                                     |
| `trued.__version__`     | `str`               | Installed package version, or `"0.0.0.dev0"` when package metadata is unavailable. |
| `trued.__description__` | `str \| None`       | Package summary from distribution metadata, or `None` when unavailable.            |
| `trued.Context`         | Immutable dataclass | Host/repo context object passed to module `configure(ctx)` hooks.                  |

#### `trued.Context` Fields

- `app_name: str`
- `version: str`
- `repo_root: str` (normalized absolute path)
- `user: str` (resolved target non-root username)
- `hostname: str` (short hostname before first `.`, or `"unknown"`)
- `cpu_vendor: str` (`"intel"`, `"amd"`, `"arm"`, `"qualcomm"`, `"apple"`, raw vendor/implementer, or `"unknown"`)
- `gpu_vendors: tuple[str, ...]` (ordered unique DRM vendors: `"nvidia"`, `"amd"`, `"intel"`, or hex vendor ID)
- `is_laptop: bool`

---

### 1.3 Repository Layout & Manifest (`trued.toml`)

A valid repository root contains three directories: `files/`, `home/`, and `modules/`.

Path mapping between repository and system:

- `files/<rel>` maps to `/<rel>` (synced ownership: `root:root`).
- `home/<rel>` maps to `<user_home>/<rel>` (synced ownership: `<user>:<user>`).

Manifest (`<repo_root>/trued.toml`) TOML schema (all sections optional; missing file equals empty defaults):

| Section    | Key            | Value Type  | Validation Rules                                                                                                                                                                                                                    |
| :--------- | :------------- | :---------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[config]` | `default_user` | `str`       | Non-root username used if `-u/--user` is omitted.                                                                                                                                                                                   |
| `[freeze]` | `paths`        | `list[str]` | Repo-relative paths starting with `files/` or `home/`; no `*`, `?`, `[]`; no `..`; no duplicates.                                                                                                                                   |
| `[modes]`  | `<path>`       | `str`       | Key follows `[freeze]` path rules (no duplicates). Value is a 3- or 4-digit octal string zero-padded to 4 digits and must be in `{0400, 0440, 0444, 0600, 0640, 0644, 0660, 0664, 0666, 0700, 0750, 0755, 0770, 0775, 0777, 1777}`. |
| `[ignore]` | `paths`        | `list[str]` | Non-empty strings without null bytes or `..` segments; no duplicates; trailing `/` stripped (`/` preserved).                                                                                                                        |

---

### 1.4 User Modules (`modules/*.py`)

Every `.py` file under `modules/` (recursive, sorted lexicographically by path, skipping any file or directory whose path component begins with `_`) is loaded without writing `.pyc` bytecode:

- If `configure` is callable, `configure(ctx)` is invoked first.
- `PACKAGES`, `SYSTEM_UNITS`, `USER_UNITS`, `POST_HOOKS`: optional `list`, `tuple`, or `set` (never a bare `str` or `bytes`) of non-empty strings (whitespace-stripped).
- `CHANGE_HOOKS`: optional `dict[str, list|tuple|set[str]]` with non-empty string keys and non-empty string command entries.

---

### 1.5 Persistent State (`/var/lib/trued/state.json`)

JSON object containing:

- `repo_path`: normalized absolute path to the active repository root.
- `files`: sorted list of system paths currently declared under `files/`.
- `home`: sorted list of system paths currently declared under `home/`.
- `drift`: sorted list of previously tracked system paths removed from the repo that still exist on disk.

---

## 2. Core Invariants

1. **Root & Non-Root User Gate:** Every subcommand (`init`, `apply`, `save`, `pull`, `cleanup`) must fail with exit code `1` if `EUID != 0` or if the resolved target user is `"root"` or does not exist in the system user database. User precedence is `-u/--user` > `[config].default_user` (skipped for `init`) > `SUDO_USER` > effective UID username.
2. **Symlink-Safe Path Normalization:** Path validation normalizes `.` and redundant slashes without resolving symlinks (`realpath` is never used to bypass repo/system boundaries). Null bytes (`\x00`) and `..` path segments are always rejected.
3. **Root Deletion Guard:** Deleting `/` (or any path whose parent equals itself) is always rejected with an error.
4. **Atomic File Replacement:** Writing text files, `trued.toml`, state JSON, and syncing regular files must write to a temporary sibling file, apply mode, and atomically rename over the destination. Failed writes clean up temporary files and leave the target untouched.
5. **Ownership Enforcement:**
   - System files synced from `files/` are owned by `root:root`.
   - User dotfiles synced from `home/` are owned by `<user>:<user>`.
   - Directories/files created or updated inside the repository (`init`, `pull`, `save`, default `trued.toml`, `99-unsorted.py`) are owned by `<user>:<user>`.
6. **Freeze Protection:** Paths listed in `[freeze].paths` are never overwritten in the repository by `trued save`.
7. **Idempotency & No-Op Behavior:**
   - Running `apply` when all files match byte-for-byte (and are not symlinks on disk when regular in repo), all declared packages and units match system state, and no `CHANGE_HOOKS`/`POST_HOOKS` are pending prints `System is up to date.` and performs no writes or cleanup.
   - Running `init` on an already valid repository adopts it without overwriting existing files or `trued.toml`.
   - `pull --freeze` on an already frozen path does not add a duplicate entry to `trued.toml`.
8. **Deterministic Ordering & Deduplication:**
   - Modules load in sorted path order.
   - Pending packages, units, and drift paths are processed in deterministic sorted order (drift deletion is ordered deepest path first: `(path.count("/"), path)` reversed).
   - `CHANGE_HOOKS` commands are deduplicated while preserving first-seen order.
9. **Drift Protection Guarantees:**
   - Live drift scans never include `/home` (unless checking recorded `state.drift` paths), runtime exclusions (`/usr/share/mime`, `/root`, `/proc`, `/sys`, `/dev`, `/run`, `/tmp`, `/var`, `/mnt`, `/srv`, `/media`, `/.snapshots`), the repository root, pacman-owned files, built-in bootloader/kernel/identity/systemd/TLS/cache exclusions, repo-managed files, or `[ignore].paths`.
   - Paths queued for pacman restoration or unmanaged warnings are never deleted during `cleanup`.
   - Parent directories are pruned bottom-up only when empty, present in the deletion set, and not equal to `/`, `repo_root`, or `<user_home>`.
10. **TTY Color & Prompt Safety:**
    - ANSI color codes are emitted only when the output stream is a TTY, `NO_COLOR` is absent from the environment, and `TERM != "dumb"`.
    - Confirmation prompts default to `False` (declined) and emit a warning when stdin is not a TTY.

---

## 3. State Transitions & Side Effects

### 3.1 Pre-Command State Sync (`apply`, `save`, `pull`, `cleanup`)

Before executing any command other than `init`:

1. Reads `/var/lib/trued/state.json` and verifies `files/`, `home/`, `modules/` exist at `repo_path`.
2. Scans current regular files and symlinks in `files/` and `home/`.
3. Any path previously recorded in `files`, `home`, or `drift` that is no longer declared in the repo **and** still exists (`lexists`) on disk is moved into `drift`. Paths no longer on disk are dropped from `drift`.
4. Persists `/var/lib/trued/state.json` only if `files`, `home`, or `drift` changed.

### 3.2 `init <PATH>`

- **Valid existing repo** (`files/`, `home/`, `modules/`, `trued.toml` all present): writes/updates `/var/lib/trued/state.json` with `repo_path = PATH` and syncs tracked files.
- **New or partial (`>= 2` required dirs) repo**: creates missing `files/`, `home/`, `modules/` owned by `<user>:<user>`, writes default `trued.toml` if absent (owned by `<user>:<user>`), sets `<user>:<user>` ownership on `PATH`, and persists `/var/lib/trued/state.json`.
- **`--dry-run`**: previews `mkdir`, `write`, and `save` steps; creates or modifies nothing on disk.

### 3.3 `pull <PATH>`

- Copies `PATH` into `files/` or `home/` (dereferencing symlinks), sets ownership to `<user>:<user>` recursively (including newly created intermediate repo directories).
- With `--freeze`: appends repo-relative path to `[freeze].paths` in `trued.toml` while preserving existing TOML comments.
- With `--mode`: inserts or updates `"<repo-relative-path>" = "<4-digit-octal>"` in `[modes]` in `trued.toml`.
- Re-syncs `/var/lib/trued/state.json`.
- **`--dry-run`**: prints planned `pull`/`freeze`/`mode` steps and mode warnings without modifying repo, manifest, or state.

### 3.4 `save`

- Copies non-frozen system files whose regular content differs from the repo copy into the repo (dereferencing symlinks, setting `<user>:<user>` ownership).
- With `-m, --mode`: updates `[modes]` in `trued.toml` when the system mode differs from `[modes]` or is neither `0644` nor `0755`. Without `-m`, emits warnings on mismatches or non-default modes.
- With `-u, --unsorted`: writes unmanaged explicit packages (preserving `aur:` prefixes) and unmanaged enabled system/user units to `modules/99-unsorted.py` (owned by `<user>:<user>`).
- Re-syncs `/var/lib/trued/state.json`.
- **`--dry-run`**: previews file saves, mode updates, and unsorted packages/units without modifying repo, manifest, modules, or state.

### 3.5 `apply`

1. Detects host facts and loads `modules/*.py`.
2. Computes file diffs (missing targets, symlinks on disk, or byte-differing files; all managed pairs if `--force`), missing native/AUR packages, extra explicit packages, unit diffs (all declared units enabled if `--force`), pending `CHANGE_HOOKS` (all declared change hooks if `--force`; unmanaged targets ignored; directories diffed recursively), and `POST_HOOKS`.
3. If `--dry-run`, prints planned headings/steps and exits `0` without applying or running `cleanup`.
4. Interactive confirmation sequence (bypassed by `-y, --yes`):
   - **Files & Change Hooks:** When files differ, prompts once for `Sync N file(s) and run M change hook(s)?` (or `Sync N file(s)?` if no change hooks). Unlinks any symlink at the target before atomic copy, applies `[modes]` override if configured, and sets `root:root` (`files/`) or `<user>:<user>` (`home/`). Declining file sync skips those change hooks; if no files differed but change hooks are pending, prompts separately for change hooks.
   - **Packages:** Prompts to install missing native (`pacman -S --needed --noconfirm`) and AUR packages (ensures `/var/lib/archbuild/trued-chroot` via `mkarchroot` / `arch-nspawn -Syu`, clones `https://aur.archlinux.org/<pkg>.git`, builds via `makechrootpkg -c -r` with `SUDO_USER=<user>`, installs via `pacman -U --needed --noconfirm`). Prompts separately to remove extra explicit packages (`pacman -Rns --noconfirm`).
   - **Systemd Units:** Prompts separately to enable system units, enable user units (`systemctl --global`), disable system units, and disable user units. `--now` applies only to `scope="system"` units.
   - **Hooks:** Executes `CHANGE_HOOKS` (if files were synced or standalone confirmation accepted) and `POST_HOOKS` (with separate confirmation) sequentially via `sh -c <cmd>`. Hook failures are printed to stderr and do not abort remaining hooks or state sync.
5. Re-syncs `/var/lib/trued/state.json` and immediately invokes `cleanup` with the same `--dry-run` and `--yes` flags.

### 3.6 `cleanup`

1. Collects live drift on `/` (excluding `/home` and protected trees) and classifies `state.drift` paths into:
   - **Restore:** paths owned by a pacman package in `/var/lib/pacman`.
   - **Delete:** live drift paths plus `state.drift` paths found in drift check (including `/home`).
   - **Warn:** remaining `state.drift` paths neither owned by pacman nor in drift check.
2. If `--dry-run`, prints plan and exits `0`.
3. If only warnings exist (no restore or delete), prints warnings and exits `0`.
4. Prompts for overall confirmation (`Restore X and delete Y path(s)?`), then per-phase confirmation for restore (extracting from `/var/cache/pacman/pkg/` or fetching via `pacman -Sw --noconfirm` first) and delete (deleting files/symlinks/empty dirs and pruning empty parent dirs in `to_delete`).
5. Re-syncs `/var/lib/trued/state.json` if any path was restored or deleted.

---

## 4. Edge Cases & Failure Modes

| Scenario                                                                                                                                         | Observable Behavior                                                                                                 |
| :----------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------ |
| Non-root user runs any subcommand                                                                                                                | Fails with exit `1` (`Permission denied: trued requires root. Run with sudo.`).                                     |
| `init` targets an existing regular file                                                                                                          | Fails with exit `1` (`Invalid repository path: ... is not a directory.`).                                           |
| `init` targets a non-empty directory with `< 2` of `{files, home, modules}`                                                                      | Fails with exit `1` (`Invalid repository path: ... is not empty.`).                                                 |
| `pull` targets a non-existent path or broken symlink                                                                                             | Fails with exit `1` (`Pull failed: ... does not exist` or `is a broken symlink`).                                   |
| `save` encounters a missing system path or broken symlink                                                                                        | Emits warning to stderr and skips that file without failing.                                                        |
| `save` encounters a frozen path whose system mode differs                                                                                        | Skips file content copy; emits mode mismatch warning (or updates `[modes]` if `-m`).                                |
| `trued.toml` is missing                                                                                                                          | Treated as empty configuration, freeze, ignore, and mode tables.                                                    |
| `trued.toml` has invalid TOML, non-table section, invalid path, disallowed mode, glob in `[freeze]`/`[modes]`, `..` in `[ignore]`, or duplicates | Fails with exit `1` before making system changes.                                                                   |
| `/var/lib/trued/state.json` missing or lacks `repo_path` on non-`init` commands                                                                  | Warns and fails with exit `1` (`Repository not initialized: no state found.`).                                      |
| `/var/lib/trued/state.json` contains malformed JSON or non-object JSON                                                                           | Fails with exit `1`.                                                                                                |
| User module raises an exception or defines invalid attribute types (e.g., `PACKAGES = "vim"`)                                                    | Fails with exit `1` identifying the offending module path.                                                          |
| System target is a symlink while repo entry is a regular file                                                                                    | `apply` detects mismatch, unlinks system symlink, and writes regular file atomically.                               |
| `aur:<pkg>` declared without `git` or `devtools` (`mkarchroot`, `arch-nspawn`, `makechrootpkg`)                                                  | Fails with exit `1` listing missing packages (`git`, `devtools`).                                                   |
| `aur:<pkg>` has invalid characters or `..`                                                                                                       | Fails with exit `1` (`Invalid AUR package name`).                                                                   |
| AUR build produces no `.pkg.tar.*` artifact                                                                                                      | Fails with exit `1` (`AUR build failed: no package archive produced`).                                              |
| Pacman restore target not owned by any local package, or archive/member missing                                                                  | Fails with exit `1` (`Restore failed: ...`).                                                                        |
| Non-interactive stdin without `-y/--yes` when confirmation needed                                                                                | Warns `Skipped prompt in non-interactive session`, declines prompt, makes no changes for that phase, and exits `0`. |
| `CHANGE_HOOKS` or `POST_HOOKS` command returns non-zero exit code                                                                                | Prints error to stderr, continues remaining hooks, syncs state, and proceeds to cleanup.                            |

---

## 5. Mockable External Boundaries

Behavioral tests should isolate only these system edges rather than internal helpers:

| Boundary                          | External Interface / Resource                                                                                                                                      |
| :-------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Process Identity & User DB**    | Effective UID (`geteuid`), `SUDO_USER`, passwd/group databases (`/etc/passwd`, `/etc/group`).                                                                      |
| **Filesystem**                    | Root `/`, user home `<user_home>`, repository root, `/var/lib/trued/state.json`, `/var/cache/pacman/pkg/`.                                                         |
| **Host Hardware Probes**          | Hostname, `/etc/machine-id` / `/var/lib/dbus/machine-id`, `/proc/cpuinfo`, `/sys/class/drm`, DMI chassis type, `/sys/class/power_supply`, `/proc/acpi/button/lid`. |
| **Pacman Database & Sync Config** | `/etc/pacman.conf` and `/var/lib/pacman` (local & sync package databases).                                                                                         |
| **Subprocess Execution**          | External binaries: `pacman`, `git`, `mkarchroot`, `arch-nspawn`, `makechrootpkg`, `systemctl`, and `sh -c <hook>`.                                                 |
| **Terminal & TTY**                | `stdin.isatty()`, `stdout.isatty()`, `stderr.isatty()`, `NO_COLOR`, `TERM`, interactive prompt input stream.                                                       |

---

## 6. Behavioral Test Checklist

### CLI Authentication, Help, & User Resolution

1. **Given** `EUID != 0`, **When** running `trued --help` or `trued -v`, **Then** exit code is `0` and help/version text is printed.
2. **Given** `EUID != 0`, **When** running any subcommand (`init`, `apply`, `save`, `pull`, `cleanup`) even with `-v` elsewhere in argv, **Then** command exits `1` with root-required error.
3. **Given** `EUID == 0` with no `-u`, no `[config].default_user`, and `SUDO_USER` unset or `"root"`, **When** running any subcommand, **Then** command exits `1` rejecting `root`.
4. **Given** `-u alice`, `[config].default_user = "bob"`, and `SUDO_USER=charlie`, **When** running a non-`init` subcommand, **Then** target user resolves to `alice` (`-u` > `default_user` > `SUDO_USER`).
5. **Given** a non-existent username in `-u` or `default_user`, **When** running any subcommand, **Then** command exits `1` reporting user does not exist.

### Repository Initialization (`init`)

6. **Given** an empty or non-existent directory, **When** running `trued init <PATH>`, **Then** `files/`, `home/`, `modules/`, and default `trued.toml` are created owned by `<user>:<user>`, and `/var/lib/trued/state.json` records `repo_path`.
7. **Given** an existing directory already containing `files/`, `home/`, `modules/`, and `trued.toml`, **When** running `trued init <PATH>`, **Then** existing files are preserved and state records `repo_path`.
8. **Given** a non-empty directory missing 2 or more required directories, **When** running `trued init <PATH>`, **Then** command exits `1` without modifying the directory.
9. **Given** `trued init --dry-run <PATH>`, **When** executed on a new path, **Then** exit code is `0` and no directories, manifest, or state file are created.

### Manifest Validation & Updates

10. **Given** missing `trued.toml`, **When** running `save`, `pull`, `apply`, or `cleanup`, **Then** empty defaults are used without error.
11. **Given** invalid TOML, globs (`*`, `?`, `[]`) or `..` in `[freeze]`/`[modes]`, paths outside `files/`/`home/`, duplicate entries, or disallowed mode strings (e.g., `"07777"`, `"0123"`), **When** loading the repository, **Then** command exits `1`.
12. **Given** a 3-digit allowed mode (e.g., `"600"`), **When** parsed and synced, **Then** it normalizes to `"0600"` and applies mode `0o600`.
13. **Given** `trued.toml` with comments inside `[freeze]`, **When** `pull --freeze` adds a new path, **Then** comments remain intact and duplicate freezing is avoided.

### Pulling & Saving (`pull`, `save`)

14. **Given** a symlink on disk pointing to a regular file, **When** running `trued pull <PATH>`, **Then** the dereferenced file content is copied into `files/` or `home/` owned by `<user>:<user>`.
15. **Given** a broken symlink or missing path, **When** running `trued pull <PATH>`, **Then** command exits `1`.
16. **Given** a file with non-default mode (`0600`), **When** running `trued pull <PATH>` without `--mode`, **Then** a warning is emitted to stderr; with `--mode`, `[modes]` is updated in `trued.toml`.
17. **Given** a frozen file edited on disk, **When** running `trued save`, **Then** the repo copy is not overwritten; non-frozen modified files are copied back to the repo.
18. **Given** a broken symlink on disk matching a repo path, **When** running `trued save`, **Then** a warning is emitted and the repo copy is preserved.
19. **Given** unmanaged explicit packages (including AUR) and unmanaged enabled units, **When** running `trued save --unsorted`, **Then** `modules/99-unsorted.py` is written with `PACKAGES`, `SYSTEM_UNITS`, and `USER_UNITS` preserving `aur:` prefixes.

### Applying State (`apply`)

20. **Given** matching files, packages, units, and no hooks, **When** running `trued apply`, **Then** stdout reports `System is up to date.` and `cleanup` is not invoked.
21. **Given** modified `files/` and `home/` entries plus `[modes]` overrides, **When** running `trued apply -y`, **Then** `files/` targets become `root:root` with manifest modes and `home/` targets become `<user>:<user>`.
22. **Given** a symlink at a system target path and a regular file in the repo, **When** running `trued apply -y`, **Then** the symlink is unlinked and replaced with the regular file (not written through the symlink).
23. **Given** `CHANGE_HOOKS` targeting a repo directory and a file inside it differs on disk, **When** user declines the file-sync confirmation prompt, **Then** neither files nor those change hooks run; when accepted, files sync and change hooks run.
24. **Given** `CHANGE_HOOKS` targeting an unmanaged path not in the repo, **When** running `trued apply`, **Then** that hook never triggers unless `--force` is passed.
25. **Given** failing `CHANGE_HOOKS` or `POST_HOOKS`, **When** running `trued apply -y`, **Then** errors are logged per failed hook, remaining hooks still run, and state is still synced.
26. **Given** `apply --now` with both system and user units to enable/disable, **When** executed, **Then** `--now` is passed only to `systemctl` (system), never `systemctl --global` (user).
27. **Given** `aur:<pkg>` missing from the system and missing `devtools` or `git`, **When** running `trued apply -y` and confirming package install, **Then** command exits `1` listing missing AUR dependencies.

### State Tracking & Drift Cleanup (`cleanup`)

28. **Given** a previously tracked file deleted from the repo while still present on disk, **When** any non-`init` command runs, **Then** the path moves from `files`/`home` to `drift` in `/var/lib/trued/state.json`.
29. **Given** a `state.drift` path owned by a pacman package, **When** running `trued cleanup -y`, **Then** the path is restored from cached/downloaded package archive and never deleted.
30. **Given** a `state.drift` path in `/home` that is not pacman-owned and detected in drift check, **When** running `trued cleanup -y`, **Then** the path is deleted.
31. **Given** a `state.drift` path that is neither pacman-owned nor detected in drift check (e.g., excluded by `[ignore]` or system rules), **When** running `trued cleanup -y`, **Then** it is listed as a manual warning and never deleted.
32. **Given** nested untracked directories in `/` not owned by pacman, repo, system exclusions, or `[ignore]`, **When** running `trued cleanup -y`, **Then** files and emptied parent directories in the delete set are removed bottom-up without deleting `/`, `repo_root`, or `<user_home>`.
33. **Given** non-interactive stdin without `-y`, **When** running `trued apply` or `trued cleanup` with pending changes, **Then** prompts warn and decline without modifying the system.
