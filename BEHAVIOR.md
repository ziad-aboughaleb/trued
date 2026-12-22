# trued — Behavior Specification

> Generated from: `src/trued/` (18 files), `tests/` (17 files), `pyproject.toml`, `PKGBUILD` | Coverage status: tested (`366 passed`)

## Use Cases

- **Initialize repository:** `sudo trued init [--dry-run] <path>` → creates `<path>/{files,home,modules}` (adopting existing valid or 2-of-3 partial repos) and writes resolved `repo_path` to `/var/lib/trued/state.json`.
- **Apply system & home state:** `sudo trued apply [--dry-run]` → loads modules, installs missing native/AUR packages, copies `files/` to `/`, symlinks `home/` to `~` (copying `ns.` entries), enables missing systemd/user units, runs change and post hooks, and runs drift cleanup.
- **Save system drift:** `sudo trued save [--dry-run]` → writes newly drifted packages and units to `<repo>/modules/99-unsorted.py`, updates out-of-sync `files/` entries in the repo (skipping `ns.`), and copies untracked non-ignored files into `<repo>/unsorted/` (skipping symlinks and `ns.` counterparts).
- **Pull existing files into repo:** `sudo trued pull [--dry-run] [-f|--force] <targets...>` → copies files and preserves symlinks from `/` or `~` into `<repo>/files/` or `<repo>/home/` with non-default permission prefixes.
- **Clean up drift & scan undeclared files:** `sudo trued cleanup [--dry-run] [--scan]` → removes drifted paths removed from the repo while still on disk (unless protected by ignore rules or pacman), and optionally reports undeclared files and broken symlinks.
- **Inspect CLI version or help:** `trued -v|--version` or `trued -h|--help` → prints version or help without requiring root privileges.

## Public Interface & Contract

### `trued` (`src/trued/__init__.py`)

- **Exports:** `__app_name__` (`"trued"` or distribution `Name`), `__description__` (`str | None`), `__version__` (distribution `Version` or `"0.0.0.dev0"` when package metadata is missing).

### `trued.cli`

- **Input:** `cli` (Click `StyledGroup` with `init`, `cleanup`, `save`, `pull`, `apply`); `main() -> None`.
- **Output:** `cli` dispatches subcommands; `main()` exits `1` on `TruedError` (prints error) or unexpected `Exception` (prints traceback), and propagates `SystemExit`.
- **Side effects:** Enforces `os.geteuid() == 0` for all subcommands; syncs `/var/lib/trued/state.json` before non-`init` subcommands and after every subcommand.

| Case                            | Input                                                 | Expected Behavior / Output                        | Source |
| :------------------------------ | :---------------------------------------------------- | :------------------------------------------------ | :----- |
| Help / version as non-root      | `--version`, `-h`                                     | Exit `0`, prints version or subcommand help       | `test` |
| Subcommand as non-root          | `euid != 0` with any subcommand                       | `cli` raises `PrivilegeError`; `main()` exits `1` | `test` |
| Missing/corrupt/incomplete repo | `euid == 0`, missing or bad `state.json` or repo dirs | Raises `RepoError`                                | `test` |
| Unexpected runtime error        | `Exception` raised inside `cli`                       | `main()` prints traceback to stderr and exits `1` | `test` |

### `trued.commands.init`

- **Input:** `init_cmd(path: Path, dry_run: bool = False)` via Click context.
- **Output:** Exit `0` on success; raises `RepoError` on invalid target.
- **Side effects:** Creates `files/`, `home/`, `modules/` (chowning to `SUDO_UID`/`SUDO_GID` when `euid == 0`) and calls `state.save_repo_path(root)`.

| Case                                     | Input                                           | Expected Behavior / Output                        | Source |
| :--------------------------------------- | :---------------------------------------------- | :------------------------------------------------ | :----- |
| Fresh directory                          | Non-existent or empty dir                       | Creates 3 subdirs and saves `repo_path`           | `test` |
| Existing valid or 2-of-3 repo            | All 3 dirs or 2 dirs present                    | Adopts/completes repo without overwriting files   | `test` |
| Dry-run                                  | `--dry-run` or `ctx.obj["dry_run"]`             | Creates no directories and writes no `state.json` | `test` |
| Target is file / unrelated non-empty dir | File path or `<2` matching subdirs with entries | Raises `RepoError`                                | `test` |

### `trued.commands.apply`

- **Input:** `apply_cmd(dry_run: bool = False)` requiring `ctx.obj["layout"]`.
- **Output:** Exit `0`; logs `ui.warn` for any per-file `OSError` without aborting remaining steps.
- **Side effects:** Installs packages, copies `files/` to `/` (`0:0`, requested or default `0644` mode), symlinks `home/` to `~` (or copies `ns.` entries) owned by target user, enables system/user units, runs `change_hooks` and `post_hooks`, invokes `cleanup_cmd`.

| Case                                | Input                                                 | Expected Behavior / Output                                   | Source |
| :---------------------------------- | :---------------------------------------------------- | :----------------------------------------------------------- | :----- |
| Standard `files/` & `home/` entries | Regular files, mode prefixes, symlinks                | `files/` copied with mode; `home/` symlinked (`ns.` copied)  | `test` |
| `ns.` file modified on disk         | `ns.` entry in `files/` or `home/` differs on disk    | Overwrites disk target back to repo copy                     | `test` |
| Unchanged `home/` symlink           | Symlink already points to `repo/home/...`             | Skipped; `CHANGE_HOOKS` for that path do not run             | `test` |
| Dry-run                             | `--dry-run`                                           | Zero disk writes, symlinks, installs, unit enables, or hooks | `test` |
| Per-file `OSError`                  | Target path conflict (e.g. directory at symlink path) | Records warning and continues applying remaining items       | `test` |

### `trued.commands.save`

- **Input:** `save_cmd(dry_run: bool = False)` requiring `ctx.obj["layout"]`.
- **Output:** Exit `0`; logs summary counts and per-file `OSError` warnings.
- **Side effects:** Writes `<repo>/modules/99-unsorted.py` when package/unit drift exists, updates differing non-`ns.` entries in `files/`, and copies untracked non-symlink, non-ignored files into `<repo>/unsorted/`.

| Case                                         | Input                                                                       | Expected Behavior / Output                                                                                     | Source |
| :------------------------------------------- | :-------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------- | :----- |
| Package/unit/file drift                      | Extra packages (`aur:` prefixed), units, modified `files/`, untracked files | Merges new drift into existing `99-unsorted.py` (via `ast`), updates `files/`, copies untracked to `unsorted/` | `test` |
| Escaped systemd unit name                    | `mnt-my\x2ddrive.mount`                                                     | JSON-escaped in `99-unsorted.py`; reloads with literal `\x2d`                                                  | `test` |
| `ns.` counterpart in `files/` or `unsorted/` | `ns.secret.conf` in `files/` or `unsorted/`                                 | Skipped in both repo update and `unsorted/` capture                                                            | `test` |
| Custom `home_path` outside `/home/`          | `fast_scan("/")` encounters `layout.home_path`                              | Skipped via `ignore_exact` and `files_dir` guard without `ValueError`                                          | `test` |
| Dry-run                                      | `--dry-run`                                                                 | Does not create `99-unsorted.py` or `unsorted/` or update `files/`                                             | `test` |
| Incremental drift                            | `99-unsorted.py` already exists with prior sections                         | Unions new drift with existing `PACKAGES`, `SYSTEM_UNITS`, and `USER_UNITS` without overwriting                | `test` |

### `trued.commands.pull`

- **Input:** `pull_cmd(targets: tuple[Path, ...], dry_run: bool = False, force: bool = False)` requiring `ctx.obj["layout"]`.
- **Output:** Exit `0`; logs pulled count and per-target warnings.
- **Side effects:** Copies files and recreates symlinks (without dereferencing target symlinks) into `files/` or `home/` via `layout.system_to_repo()`.

| Case                                  | Input                                            | Expected Behavior / Output                                                        | Source |
| :------------------------------------ | :----------------------------------------------- | :-------------------------------------------------------------------------------- | :----- |
| Files, modes, symlinks, dirs          | `0600` file, `0644` dotfile, broken symlink, dir | Copied/linked to repo with mode prefix (e.g. `600.name`); dir scanned recursively | `test` |
| Existing repo entry                   | Destination exists without/with `--force`        | Skipped without `--force`; overwritten with `--force`                             | `test` |
| Dry-run                               | `--dry-run`                                      | Logs planned actions without writing to repo                                      | `test` |
| Missing path / bare `/` or `~` / FIFO | Nonexistent path, `home_path`, `os.mkfifo` path  | Warns and continues processing valid targets (`exit_code == 0`)                   | `test` |

### `trued.commands.cleanup`

- **Input:** `CleanupReport` (frozen dataclass: `removed_files`, `removed_symlinks`, `removed_drifts`, `ignored_drifts`, `errors`); `cleanup_filesystem(layout, *, root=Path("/"), state_managed=frozenset(), state_drift=frozenset(), scan=False, dry_run=False) -> CleanupReport`; `cleanup_cmd(dry_run=False, scan=False)`.
- **Output:** `CleanupReport` with tuples of `Path` and `(Path, str)`.
- **Side effects:** Unlinks non-ignored drifted paths (unless `dry_run=True`); `scan=True` is read-only and reports undeclared files and broken symlinks.

| Case                                | Input                                                      | Expected Behavior / Output                                                        | Source |
| :---------------------------------- | :--------------------------------------------------------- | :-------------------------------------------------------------------------------- | :----- |
| Empty ignore patterns               | `get_ignore_patterns()` returns `()`                       | Raises `CleanupError` before touching filesystem                                  | `test` |
| Protected / managed drifts          | Drift under `/tmp/...`, pacman-managed, or `state_managed` | Preserved on disk; returned in `ignored_drifts`                                   | `test` |
| Unprotected drift / directory drift | Writable drift file & dir (`dry_run=False`)                | File unlinked into `removed_drifts`; dir `IsADirectoryError` recorded in `errors` | `test` |
| `scan=True` with 0 or N drifts      | `state_drift=set()` or `{d1, d2}`                          | Scans `root` exactly once; no duplicate entries                                   | `test` |
| Dry-run                             | `dry_run=True`                                             | Leaves files on disk; reports candidate `removed_drifts`                          | `test` |

### `trued.common.errors`

- **Interface:** `TruedError(Exception)` (`exit_code: int = 1`), with subclasses `RepoError`, `ModuleError`, `CommandError`, `StateError`, `CleanupError`, `PrivilegeError`.
- **Behavior:** Disjoint sibling subclasses under `TruedError`; preserve arbitrary `.args` payloads (`None`, `0`, `-1`, `sys.maxsize`, `inf`, `NaN`, nested/unhashable values) without mutating inputs. (`test`)

### `trued.common.ignores`

- **`get_ignore_patterns() -> tuple[str, ...]`:** Deterministic tuple of compiled-valid regexes protecting root dotfiles (`/.snapshots`), OS directories (`/home`, `/var`, `/bin`, `/usr` except `/usr/local`, etc.), `/etc/pacman.conf`, `gnupg`, `*mirrorlist-backup`, identity/security files (`passwd`, `shadow`, `sudoers`, `ssh`, `ssl`), network/boot/systemd files, and `*.pacnew` / `*.pacsave`. (`test`)
- **`get_pacman_managed(root: str = "/", dbpath: str = "/var/lib/pacman") -> set[str]`:** Opens `pyalpm.Handle(root, dbpath).get_localdb().pkgcache`, excludes entries ending with `/`, prepends `/`, deduplicates into a `set[str]`. Propagates `pyalpm.error` / `TypeError` on invalid dbpath or types. (`test`)

### `trued.common.paths`

- **Constants & types:** `DEFAULT_FILE_MODE = 0o644`, `DEFAULT_DIR_MODE = 0o755`, frozen `PathMeta(mode: int | None = None, no_sync: bool = False)`, frozen `RepoLayout(root: Path, user: str = ...)`.
- **`RepoLayout` methods:** `missing() -> list[Path]`, `validate_repo() -> Self`, `repo_to_system(repo_path: Path) -> tuple[Path, PathMeta]`, `system_to_repo(system_path: Path) -> Path`.
- **`fast_scan(root="/", ignore_exact=None, ignore_patterns=None) -> Iterator[Path]`:** Non-following recursive scan yielding files and symlinks (including broken/directory symlinks without descending into symlinked dirs).

| Case                            | Input                                                                       | Expected Behavior / Output                                                               | Source |
| :------------------------------ | :-------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------- | :----- |
| Prefix parsing                  | `ns.`, `0600.`, `4755.`, `ns.0640.`, `0600.0644.`, `800.`, `ns.`            | Strips valid tokens (last mode wins); leaves `800.` and `ns.` as literal names           | `test` |
| Literal `--.` escaping          | `404.html`, `ns.conf`, `--.foo` (`0o644` or `0o600`)                        | `system_to_repo` adds `--.` (after mode prefix); `repo_to_system` round-trips exact name | `test` |
| Invalid repo/system paths       | `..`, outside root, `modules/`, `/`, `home_path`, `//etc/foo`, unknown user | Raises `RepoError`                                                                       | `test` |
| `fast_scan` ignores & file root | `ignore_exact`, generator `ignore_patterns`, missing or regular-file `root` | Monotonically prunes subtrees; missing or regular-file `root` yields `[]`                | `test` |

### `trued.common.runner`

- **`run(cmd, *, dry_run=False, capture=False, check=True, cwd=None, env=None, timeout=None) -> CompletedProcess[str]`**

| Case                        | Input                                                                                                           | Expected Behavior / Output                                               | Source |
| :-------------------------- | :-------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------- | :----- |
| Empty command               | `[]`, `()`, `[""]` (with or without `dry_run=True`)                                                             | Raises `CommandError`                                                    | `test` |
| Dry-run                     | `dry_run=True` with arbitrary command                                                                           | Logs `shlex.join(cmd)` and returns `returncode=0` without executing      | `test` |
| OS / exit failures          | Non-zero exit (`check=True`), `FileNotFoundError`, `PermissionError`, `TimeoutExpired`, `OSError`, `timeout=-1` | Wrapped as `CommandError` (includes captured output when `capture=True`) | `test` |
| Non-zero with `check=False` | Failing command, `check=False`                                                                                  | Returns `CompletedProcess` with actual `returncode`                      | `test` |

### `trued.common.system`

- **`SystemFacts`:** Frozen dataclass `(hostname: str, cpu_vendor: str, gpu_vendors: tuple[str, ...], is_laptop: bool)`.
- **`detect_facts() -> SystemFacts`:** Reads hostname, `/proc/cpuinfo` (`amd`, `intel`, ARM implementers `arm`/`qualcomm`/`apple`, or `unknown`), `/sys/class/drm/cardN/device/vendor` (`nvidia`, `amd`, `intel`, or lowercase hex), and chassis/battery files (`is_laptop`); falls back cleanly on missing/non-UTF-8 files. (`test`)

### `trued.common.ui`

- **`paint(text, style, *, stream=None)`:** Wraps in ANSI SGR codes only when `stream.isatty()` is true, `"NO_COLOR" not in os.environ`, and `TERM != "dumb"`. (`test`)
- **Output helpers:** `heading`, `info`, `ok`, `step` write to stdout; `warn`, `error`, `trace` write to stderr. (`test`)
- **`confirm(question, *, default=False) -> bool`:** Always returns `False` when `not sys.stdin.isatty()`; interactively accepts `y`/`yes`/`n`/`no`/empty (default) and returns `False` on `EOFError`/`KeyboardInterrupt`. (`test`)
- **Click styling:** `StyledArgument`, `StyledCommand`, `StyledGroup` align ANSI-styled help sections and convert plain `click.Command` instances added via `add_command`. (`test`)

### `trued.core.hooks`

- **`detect_changed(layout) -> set[Path]`:** Scans `files_dir` and `home_dir`; skips `meta.no_sync`; excludes `home/` symlinks whose `readlink() == repo_path`; returns paths missing on disk or differing in content/symlink/type. (`test`)
- **`run_change_hooks(change_hooks, changed_paths, *, dry_run=False)` / `run_post_hooks(post_hooks, *, dry_run=False)`:** Strips, skips empty commands, deduplicates preserving declaration order, does not mutate inputs, runs via `sh -c` unless `dry_run=True`, propagates `CommandError`. (`test`)

### `trued.core.modules`

- **`ModuleConfig`:** Dataclass holding `packages`, `system_units`, `user_units`, `change_hooks`, `post_hooks`.
- **`load_modules(layout, facts) -> ModuleConfig`:** Loads sorted `.py` files under `modules/` (skipping `_`-prefixed paths, non-`.py`, and broken symlinks), injects `__app_name__`, `__version__`, `__repo_root__`, `__user__`, `__hostname__`, `__cpu_vendor__`, `__gpu_vendors__`, `__is_laptop__`, blocks `import`, validates list/tuple/set of non-empty strings and `CHANGE_HOOKS` dict schema, raises `RepoError` if `modules_dir` missing and `ModuleError` on invalid module code/schema. (`test`)

### `trued.core.packages`

- **`CHROOT_DIR` / `AUR_URL`:** `/var/lib/archbuild/trued-chroot`, `https://aur.archlinux.org/{pkg}.git`.
- **`split_packages(packages)`:** Splits into sorted deduplicated `(native, aur)` lists stripping single `aur:` prefix without mutating input. (`test`)
- **`list_installed()` / `list_missing(declared)`:** Queries `pacman -Qqen` and `pacman -Qqem` (returning `set()` on failure/missing binary); computes sorted `(missing_native, missing_aur)`. (`test`)
- **`install(packages, *, chroot_dir=CHROOT_DIR, user=None, dry_run=False)`:** Validates `aur:` package names (`^[a-zA-Z0-9_][a-zA-Z0-9@._+-]*$` and no `..`) raising `CommandError` on invalid names; installs missing native packages via `pacman -S --needed --noconfirm`; creates/updates chroot via `mkarchroot`/`arch-nspawn`, clones AUR repo, builds via `makechrootpkg`, installs non-`.sig` `.pkg.tar.*` via `pacman -U` (raising `CommandError` if no artifact built); skipped when `dry_run=True` or nothing missing. (`test`)

### `trued.core.state`

- **`STATE_DIR` / `STATE_FILE`:** `/var/lib/trued`, `/var/lib/trued/state.json`.
- **`save_repo_path(root)` / `load_repo_path()` / `load_managed_files()` / `sync_managed_files(layout)`:** Atomically writes JSON (`repo_path`, `files`, `home`, `drift`), raises `StateError` on invalid JSON/non-dict and `RepoError` on uninitialized/missing `files_dir`, moves removed-from-repo paths still existing on disk into `drift`, removes them from `drift` when deleted or re-declared, and prunes unexpected entries inside `STATE_DIR`. (`test`)

### `trued.core.units`

- **`list_enabled(user=None)` / `diff(declared, user=None)` / `enable(...)` / `disable(...)`:** Queries `systemctl [ --user -M <user>@ ] list-unit-files --state=enabled --no-legend --plain` (returning `set()` on failure), computes sorted `(to_enable, to_disable)`, enables/disables only delta units (supporting `now=True` and `dry_run=True`), and propagates `CommandError` on mutating command failure. (`test`)

## External Dependencies & State

- **Env vars:** `SUDO_USER`, `USER` (default target user in `RepoLayout`), `SUDO_UID`, `SUDO_GID` (chown ownership in `init`), `HOME` (fallback home when `user == ""`), `NO_COLOR`, `TERM` (ANSI color gating in `ui`).
- **Filesystem paths:** `/var/lib/trued/state.json`, `/var/lib/archbuild/trued-chroot`, `/var/lib/pacman` (via `pyalpm.Handle`), `/proc/cpuinfo`, `/sys/class/drm`, `/sys/class/dmi/id/chassis_type`, `/sys/class/power_supply`, `<repo>/{files,home,modules,unsorted}`.
- **External commands:** `pacman`, `systemctl`, `git`, `mkarchroot`, `arch-nspawn`, `makechrootpkg`, `sh`.

## Gaps, Ambiguities & Conflicts

- **[Untested]** `cleanup_cmd --scan` against live `/` (unit-tested via `cleanup_filesystem(..., root=tmp_path)`).
- **[Untested]** `apply_cmd` with real root `os.chown`/`os.lchown` syscalls (`chown`/`lchown` stubbed in tests).
- **[Untested]** `packages.install()` when `shutil.chown` raises `LookupError`/`PermissionError` for an unknown user, and live `mkarchroot`/`makechrootpkg`/`pacman` runs.
- **[Untested]** `init_cmd` with non-integer `SUDO_UID`/`SUDO_GID` under `euid == 0`.
- **[Untested]** `RepoLayout` default user resolution when `SUDO_USER` overrides `USER`.
- **[Untested]** `units.disable()` with a non-`None` `user` parameter.
- **[Untested]** `runner.run()` with `timeout=float("nan")` on a slow subprocess (Python `subprocess.run` does not enforce `NaN` timeouts).
- **[Ambiguity — `PKGBUILD`]** `pyproject.toml` pins `uv_build>=0.13.14,<0.14.0`, whereas Arch Linux repositories currently ship `python-uv-build 0.14.0-1`; `sha256sums=('SKIP')` in `PKGBUILD` must be updated once tag `v0.1.0` is published.
