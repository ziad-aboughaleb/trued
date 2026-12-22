# trued

Minimal, strict, drift-aware declarative system and dotfile manager for Arch Linux.

## Installation

### Arch Linux (`PKGBUILD`)

Build and install directly from the repository:

```bash
git clone [https://github.com/ziad-aboughaleb/trued.git](https://github.com/ziad-aboughaleb/trued.git)
cd trued
makepkg -si
```

**Runtime dependencies** (from `PKGBUILD`):

- `python>=3.14`
- `python-click>=8.5.1`
- `pyalpm>=0.10.12`

**Optional dependencies** (for building `aur:` packages):

- `devtools` (clean chroot builds via `mkarchroot`, `arch-nspawn`, `makechrootpkg`)
- `git` (cloning AUR repositories)

### `uv tool`

Install directly from GitHub:

```bash
uv tool install git+[https://github.com/ziad-aboughaleb/trued.git](https://github.com/ziad-aboughaleb/trued.git)
```

### Local Development (`uv`)

```bash
uv sync
uv run trued --help
```

## Quick Start

All subcommands (except `--help` and `--version`) require root privileges (`sudo trued ...`).

| Command                                             | Description                                                                                                                           |
| :-------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------ |
| `trued init [--dry-run] <path>`                     | Create `<path>/{files,home,modules}` and register the repository in `/var/lib/trued/state.json`.                                      |
| `trued apply [--dry-run]`                           | Load modules, install native/`aur:` packages, copy `files/` to `/`, symlink `home/` to `~`, enable units, run hooks, and clean drift. |
| `trued save [--dry-run]`                            | Record new package/unit drift in `modules/99-unsorted.py`, update changed `files/` entries, and copy untracked files to `unsorted/`.  |
| `trued pull [--dry-run] [-f\|--force] <targets...>` | Copy system or home paths (and symlinks) into `files/` or `home/` with permission prefixes when non-default.                          |
| `trued cleanup [--dry-run] [--scan]`                | Remove drifted paths removed from the repo while still on disk; `--scan` also lists undeclared files and broken symlinks.             |

## Repository Layout & Prefix Conventions

```text
<repo>/
├── files/      # Copied to / (root:root, default mode 0644)
├── home/       # Symlinked into target user's ~ (copied if prefixed with ns.)
├── modules/    # Python config modules declaring PACKAGES, SYSTEM_UNITS, USER_UNITS, CHANGE_HOOKS, POST_HOOKS
└── unsorted/   # Captured untracked files from `trued save`
```

Filename prefixes in `files/` and `home/` control permissions, sync behavior, and literal names:

- **`<octal>.` (3 or 4 digits, e.g. `600.secret`, `4755.bin`):** Applies the given file mode on `apply` and is preserved on `pull`/`save`.
- **`ns.` (no-sync, e.g. `ns.local.conf`):**
  - For `save`: skips updating the repo entry from disk and skips copying matching paths into `unsorted/`.
  - For `apply`: still overwrites `files/` entries when they differ on disk; for `home/`, copies the file instead of symlinking.
- **`--.` (literal separator, e.g. `--.404.html`, `600.--.ns.conf`):** Stops prefix parsing so filenames starting with `ns.`, octal digits, or `--.` round-trip verbatim.

## Testing & Behavior Spec

Run the mirrored test suite:

```bash
uv run pytest -v --tb=short
```

See [BEHAVIOR.md](BEHAVIOR.md) for the exact behavioral contract, edge cases, and external boundaries.
