# trued

Minimal, strict, drift-aware declarative system and dotfile manager for Arch Linux that keeps system files, dotfiles, packages, and systemd units in sync without leaving stale files behind.

![Version](https://img.shields.io/badge/version-0.1.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Arch%20Linux-1793d1)
![Python](https://img.shields.io/badge/python-%3E%3D3.14-3776ab)

![Demo](demo.gif)

## Quick Start

Install on Arch Linux using the included `PKGBUILD`:

```bash
git clone https://github.com/ziad-aboughaleb/trued.git
cd trued
makepkg -sri
```

Initialize a repository, pull a system config, declare a change, and preview with `--dry-run`:

```bash
sudo trued init ~/dotfiles
sudo trued pull /etc/pacman.conf
printf 'vm.swappiness = 10\n' > ~/dotfiles/files/etc/sysctl.d/99-perf.conf
sudo trued apply --dry-run
```

Expected output:

```text
  ✓ Initialized repository at /home/<user>/dotfiles.
  → pull     /etc/pacman.conf -> /home/<user>/dotfiles/files/etc/pacman.conf

Sync files
  ~ copy     /etc/sysctl.d/99-perf.conf
  · Dry run complete; no changes applied.
```

## Why This Exists

- **Ad-hoc dotfile scripts leave orphans behind vs. tracked drift cleanup:** Removing a file from your repo normally leaves it on `/` forever; `trued` tracks managed paths in `/var/lib/trued/state.json` and diffs `/` against the pacman database to restore or delete drift.
- **Rigid templating DSLs vs. plain Python modules:** Instead of custom template syntax, `modules/*.py` receive detected host facts (`hostname`, `cpu_vendor`, `gpu_vendors`, `is_laptop`) to declare packages, units, and hooks per machine.
- **Dirty host AUR builds vs. clean-chroot isolation:** Instead of building AUR packages directly on your host, `trued` builds `aur:<pkg>` targets inside `/var/lib/archbuild/trued-chroot` via `devtools`.

## Key Features

- **Atomic file syncing:** Copies regular files and symlinks via temp files, `os.fchmod()`, and `os.replace()`, enforcing `root:root` for `files/`, `<user>:<user>` for `home/`, and explicit `[modes]` overrides.
- **Native & AUR package sync:** Reads `/etc/pacman.conf` via `pyalpm` to install missing packages, remove undeclared explicit packages (`pacman -Rns`), and build `aur:<pkg>` targets in a clean chroot.
- **Systemd unit management:** Reconciles enabled state for both system units (`systemctl`) and global user units (`systemctl --global`), with optional `--now` activation for system units.
- **Drift detection & pacman restoration:** Excludes runtime, boot, identity, TLS, repo, pacman-owned, and `[ignore]` paths; restores pacman-owned drift from cached/downloaded archives and deletes leftover drift.
- **Hardware-aware Python modules:** Loads `modules/*.py` (excluding `_`-prefixed names) in sorted order with an optional `configure(ctx)` hook.
- **Single-prompt change hooks & post hooks:** Runs `CHANGE_HOOKS` when managed file/directory targets differ and runs `POST_HOOKS` on every `apply`.

## Usage & Reference

Global flags apply before the subcommand: `-u, --user <name>` (override target user), `-v, --version`, `-h, --help`.

| Command             | Flags                                                    | Purpose                                                                            |
| :------------------ | :------------------------------------------------------- | :--------------------------------------------------------------------------------- |
| `trued init <PATH>` | `-d, --dry-run`                                          | Create `files/`, `home/`, `modules/`, and `trued.toml`, or adopt an existing repo  |
| `trued apply`       | `-d, --dry-run`, `-n, --now`, `-f, --force`, `-y, --yes` | Sync files, packages, systemd units, hooks, and clean up drift                     |
| `trued save`        | `-d, --dry-run`, `-m, --mode`, `-u, --unsorted`          | Copy modified system files to repo; capture modes or unmanaged packages/units      |
| `trued pull <PATH>` | `-d, --dry-run`, `-f, --freeze`, `-m, --mode`            | Import a system file into `files/` or `home/` and optionally freeze or record mode |
| `trued cleanup`     | `-d, --dry-run`, `-y, --yes`                             | Restore pacman-owned drift and remove untracked filesystem drift                   |

Documentation:

- [Getting Started](docs/getting-started.md) — Prerequisites, installation methods, and first run
- [Configuration](docs/configuration.md) — Environment variables, `trued.toml`, and `modules/*.py`
- [Usage](docs/usage.md) — Common real-world workflows with expected output
- [Troubleshooting](docs/troubleshooting.md) — Common errors and exact fixes
- [Behavioral Specification](BEHAVIOR.md) — Black-box contracts, invariants, and test checklist

## Contributing & License

Contributions are welcome. Run the test suite and strict type checker before opening a pull request:

```bash
uv run pytest
```

Licensed under the [MIT License](LICENSE).
