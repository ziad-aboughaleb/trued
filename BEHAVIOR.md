# trued — Behavior Specification

> Generated from: `src/trued/` (18 files), `tests/` (17 files), `pyproject.toml`, `PKGBUILD` | Coverage status: tested (`367 passed`)

## Use Cases

- **Initialize repository:** `sudo trued init [--dry-run] <path>` → creates `<path>/{files,home,modules}` (adopting existing valid or 2-of-3 partial repos) and writes resolved `repo_path` to `/var/lib/trued/state.json`.
- **Apply system & home state (strict):** `sudo trued apply [--dry-run] [-y|--yes]` → loads modules, computes package/unit deltas, prompts for confirmation (unless `--dry-run` or `-y/--yes`), installs missing native/AUR packages, removes undeclared explicitly installed packages, copies `files/` to `/`, symlinks `home/` to `~` (copying `ns.` entries), enables missing systemd/user units, disables undeclared enabled units, runs change and post hooks, and runs drift cleanup.
- **Save system drift:** `sudo trued save [--dry-run]` → merges newly drifted packages and units into `<repo>/modules/99-unsorted.py` (via `ast`), updates out-of-sync `files/` entries in the repo (skipping `ns.`), and copies untracked non-ignored files into `<repo>/unsorted/` (skipping symlinks and `ns.` counterparts).
- **Pull existing files into repo:** `sudo trued pull [--dry-run] [-f|--force] <targets...>` → copies files and preserves symlinks from `/` or `~` into `<repo>/files/` or `<repo>/home/` with non-default permission prefixes.
- **Clean up drift & scan undeclared files:** `sudo trued cleanup [--dry-run] [--scan]` → removes drifted paths removed from the repo while still on disk (unless protected by ignore rules or pacman), and optionally reports undeclared files and broken symlinks.
- **Inspect CLI version or help:** `trued -v|--version` or `trued -h|--help` → prints version or help without requiring root privileges.

## Public Interface & Contract

### `trued.commands.apply`

- **Input:** `apply_cmd(dry_run: bool = False, yes: bool = False)` requiring `ctx.obj["layout"]`.
- **Output:** Exit `0`; logs `ui.warn` for any per-file `OSError` without aborting remaining steps.
- **Side effects:** Computes package (`list_missing`, `list_extra`) and unit (`units.diff`) deltas up front; shows summary and requires `ui.confirm(..., default=False)` unless `--dry-run` or `-y/--yes`. Installs missing packages, removes undeclared explicit packages via `pacman -Rns --noconfirm`, copies `files/` to `/` (`0:0`, requested or default `0644` mode), symlinks `home/` to `~` (or copies `ns.` entries) owned by target user, enables declared system/user units and disables undeclared enabled units, runs `change_hooks` and `post_hooks`, invokes `cleanup_cmd`.

| Case                                | Input                                                 | Expected Behavior / Output                                        | Source |
| :---------------------------------- | :---------------------------------------------------- | :---------------------------------------------------------------- | :----- |
| Standard `files/` & `home/` entries | Regular files, mode prefixes, symlinks                | `files/` copied with mode; `home/` symlinked (`ns.` copied)       | `test` |
| `ns.` file modified on disk         | `ns.` entry in `files/` or `home/` differs on disk    | Overwrites disk target back to repo copy                          | `test` |
| Unchanged `home/` symlink           | Symlink already points to `repo/home/...`             | Skipped; `CHANGE_HOOKS` for that path do not run                  | `test` |
| Confirmation gate                   | Pending package or unit deltas without `-y`/`--yes`   | Prints summary and prompts via `ui.confirm()`; aborts if declined | `new`  |
| Undeclared packages & units         | Explicit packages or enabled units not in `modules/`  | Removed via `packages.remove()` / disabled via `units.disable()`  | `new`  |
| Dry-run                             | `--dry-run`                                           | Zero disk writes, symlinks, installs, removals, enables, or hooks | `test` |
| Per-file `OSError`                  | Target path conflict (e.g. directory at symlink path) | Records warning and continues applying remaining items            | `test` |

### `trued.core.packages`

- **`CHROOT_DIR` / `AUR_URL`:** `/var/lib/archbuild/trued-chroot`, `https://aur.archlinux.org/{pkg}.git`.
- **`split_packages(packages)`:** Splits into sorted deduplicated `(native, aur)` lists stripping single `aur:` prefix without mutating input. (`test`)
- **`list_installed()` / `list_missing(declared)` / `list_extra(declared)`:** Queries `pacman -Qqen` and `pacman -Qqem` (returning `set()` on failure/missing binary, prefixing foreign packages with `aur:`); `list_missing` returns sorted `(missing_native, missing_aur)`; `list_extra` returns sorted undeclared explicit package names without `aur:` prefix. (`test` / `new`)
- **`install(packages, *, chroot_dir=CHROOT_DIR, user=None, dry_run=False)`:** Validates `aur:` package names (`^[a-zA-Z0-9_][a-zA-Z0-9@._+-]*$` and no `..`) raising `CommandError` on invalid names; installs missing native packages via `pacman -S --needed --noconfirm`; creates/updates chroot via `mkarchroot`/`arch-nspawn`, clones AUR repo, builds via `makechrootpkg`, installs non-`.sig` `.pkg.tar.*` via `pacman -U` (raising `CommandError` if no artifact built); skipped when `dry_run=True` or nothing missing. (`test`)
- **`remove(packages, *, dry_run=False)`:** Strips `aur:` prefix, removes undeclared explicitly installed packages via `pacman -Rns --noconfirm`; skipped when `dry_run=True` or empty. (`new`)

## Gaps, Ambiguities & Conflicts

- **[Untested]** `cleanup_cmd --scan` against live `/` (unit-tested via `cleanup_filesystem(..., root=tmp_path)`).
- **[Untested]** `apply_cmd` with real root `os.chown`/`os.lchown` syscalls (`chown`/`lchown` stubbed in tests).
- **[Untested]** `apply_cmd` confirmation gate (`-y/--yes`), `packages.list_extra()`, `packages.remove()`, and strict `units.disable()` calls in `apply_cmd`.
- **[Untested]** `packages.install()` when `shutil.chown` raises `LookupError`/`PermissionError` for an unknown user, and live `mkarchroot`/`makechrootpkg`/`pacman` runs.
- **[Untested]** `init_cmd` with non-integer `SUDO_UID`/`SUDO_GID` under `euid == 0`.
- **[Untested]** `RepoLayout` default user resolution when `SUDO_USER` overrides `USER`.
- **[Untested]** `units.disable()` with a non-`None` `user` parameter.
- **[Untested]** `runner.run()` with `timeout=float("nan")` on a slow subprocess (Python `subprocess.run` does not enforce `NaN` timeouts).
- **[Ambiguity — `PKGBUILD`]** `pyproject.toml` pins `uv_build>=0.13.14,<0.14.0`, whereas Arch Linux repositories currently ship `python-uv-build 0.14.0-1`; `sha256sums=('SKIP')` in `PKGBUILD` must be updated once tag `v0.1.0` is published.
