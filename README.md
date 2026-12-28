# trued

![Version](https://img.shields.io/badge/version-0.1.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Arch%20Linux-1793d1)
![Python](https://img.shields.io/badge/python-%3E%3D3.14-3776ab)

Minimal, strict, drift-aware declarative system and dotfile manager for Arch Linux.

`trued` tracks system files (`files/`), user dotfiles (`home/`), packages (native pacman and clean-chroot AUR), systemd units (system and global user), and hooks via plain Python modules and a single `trued.toml` manifest.

## Key Features

- **Atomic file syncing:** Copies files via temp files, `os.fchmod()`, and `os.replace()` while enforcing ownership (`root:root` for `files/`, `<user>:<user>` for `home/`) and explicit `[modes]` overrides.
- **Native & AUR package management:** Reads `/etc/pacman.conf` via `pyalpm` to diff explicitly installed packages, prefixes non-sync packages with `aur:`, and builds AUR packages in a clean chroot (`/var/lib/archbuild/trued-chroot`).
- **Systemd unit sync:** Manages `systemctl` (system) and `systemctl --global` (user) enabled states declaratively.
- **Drift detection & safe cleanup:** Compares `/` against pacman's local DB, built-in system/runtime exclusions, repo files, and `[ignore]` globs. Restores pacman-owned drifted files from package archives and deletes remaining drift.
- **Hardware-aware Python modules:** Executes `modules/*.py` in sorted order, passing host facts (`hostname`, `cpu_vendor`, `gpu_vendors`, `is_laptop`) to optional `configure(ctx)` hooks.
- **Single-prompt change hooks:** Evaluates `CHANGE_HOOKS` recursively on directories, ignores unmanaged targets, and ties execution directly to the file-sync confirmation prompt.

## Prerequisites

- **Arch Linux** with `pacman` and `systemd`
- **Python >= 3.14**
- **Runtime dependencies:** `python-click>=8.5.1`, `pyalpm>=0.10.12`, `python-zstandard>=0.26.0`
- **Optional (for `aur:` packages):** `git`, `devtools` (`mkarchroot`, `arch-nspawn`, `makechrootpkg`)

## Installation

From the repository root using `PKGBUILD`:

```bash
makepkg -sri
```

For local development:

```bash
pip install --no-build-isolation --no-deps -e .
```

## Quickstart

All commands require root (`sudo`).

```bash
# 1. Initialize a new repository (or adopt an existing one)
sudo trued init ~/dotfiles

# 2. Pull a system file or dotfile into the repo
sudo trued pull /etc/pacman.conf
sudo trued pull /etc/sudoers.d/wheel --mode --freeze

# 3. Preview and apply declared state
sudo trued apply --dry-run
sudo trued apply

# 4. Sync modified system files back into the repo
sudo trued save
sudo trued save --unsorted  # capture unmanaged packages/units to modules/99-unsorted.py

# 5. Preview and remove filesystem drift
sudo trued cleanup --dry-run
sudo trued cleanup
```

## Commands & Flags

Global flags (available before the subcommand):

| Flag                | Description                                                                    |
| :------------------ | :----------------------------------------------------------------------------- |
| `-u, --user <name>` | Override target non-root user (precedence: flag > `trued.toml` > `SUDO_USER`). |
| `-v, --version`     | Show version and exit.                                                         |
| `-h, --help`        | Show help message and exit.                                                    |

Subcommands:

| Command       | Flags                                                    | Behavior                                                                                                               |
| :------------ | :------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------- |
| `init <PATH>` | `-d, --dry-run`                                          | Create `files/`, `home/`, `modules/`, and `trued.toml`, or adopt a valid existing repo.                                |
| `apply`       | `-d, --dry-run`, `-n, --now`, `-f, --force`, `-y, --yes` | Sync files/modes/ownership, install/remove packages, enable/disable units, and run hooks.                              |
| `save`        | `-d, --dry-run`, `-m, --mode`, `-u, --unsorted`          | Copy modified managed files from system to repo; optionally update `[modes]` or write `modules/99-unsorted.py`.        |
| `pull <PATH>` | `-d, --dry-run`, `-f, --freeze`, `-m, --mode`            | Copy a system file into `files/` or `home/` and optionally add it to `[freeze]` or `[modes]`.                          |
| `cleanup`     | `-d, --dry-run`, `-y, --yes`                             | Restore pacman-owned drift from cached/downloaded archives, warn on unmanaged state paths, and delete remaining drift. |

See [`docs/BEHAVIOR.md`](docs/BEHAVIOR.md) for exact runtime rules, confirmation flow, and edge cases.

## Configuration

### `trued.toml`

All sections are optional. Paths in `[freeze]` and `[modes]` must be repo-relative, start with `files/` or `home/`, and contain no globs (`*`, `?`, `[]`) or `..`.

| Section    | Key            | Format / Rules                                                                                                                                                        |
| :--------- | :------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[config]` | `default_user` | Non-root username string (overrides `SUDO_USER`; overridden by `-u/--user`).                                                                                          |
| `[freeze]` | `paths`        | List of repo-relative paths skipped by `trued save`.                                                                                                                  |
| `[modes]`  | `<path>`       | Explicit 3- or 4-digit octal string (`0400`, `0440`, `0444`, `0600`, `0640`, `0644`, `0660`, `0664`, `0666`, `0700`, `0750`, `0755`, `0770`, `0775`, `0777`, `1777`). |
| `[ignore]` | `paths`        | Absolute `fnmatch` glob patterns excluded from drift detection (no `..`, no duplicates).                                                                              |

### User Modules (`modules/*.py`)

Files ending in `.py` (excluding names starting with `_`) are loaded in sorted order. Each module may define:

- `PACKAGES: list[str]` — Native pacman package names or `aur:<pkg>`.
- `SYSTEM_UNITS: list[str]` — System-scoped systemd units.
- `USER_UNITS: list[str]` — Global user-scoped systemd units (`systemctl --global`).
- `CHANGE_HOOKS: dict[str, list[str]]` — Map of file or directory targets to shell commands run when targets differ.
- `POST_HOOKS: list[str]` — Shell commands run unconditionally on `trued apply`.
- `configure(ctx: trued.Context) -> None` — Optional hook receiving `app_name`, `version`, `repo_root`, `user`, `hostname`, `cpu_vendor`, `gpu_vendors`, and `is_laptop`.

## Project Structure

```text
trued/
├── PKGBUILD                   # Arch Linux package recipe
├── pyproject.toml             # Package metadata, dependencies, pytest/mypy config
└── src/trued/
    ├── cli.py                 # Root Click group, privilege/user resolution, state check
    ├── commands/              # Command orchestrators (init, apply, save, pull, cleanup)
    ├── defaults/trued.toml    # Default manifest template
    └── lib/                   # Silent core libraries (drift, fs, hooks, layout, manifest,
                               # modules, packages, pacman, paths, runner, state, system, ui, units)
```

## Development & Testing

```bash
# Run test suite
pytest

# Verify package build & checks
makepkg -sri
```

## License

[MIT](LICENSE) © 2026 Ziad Aboughaleb
