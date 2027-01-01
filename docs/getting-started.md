# Getting Started

## Prerequisites

| Requirement      | Version / Details                                       | Purpose                                                 |
| :--------------- | :------------------------------------------------------ | :------------------------------------------------------ |
| Operating System | Arch Linux (`pacman`, `systemd`)                        | Native package, archive restore, and unit management    |
| Python           | `>= 3.14`                                               | Runtime interpreter                                     |
| `click`          | `>= 8.5.1`                                              | CLI argument parsing and styled console output          |
| `pyalpm`         | `>= 0.10.12`                                            | Reading `/etc/pacman.conf` and `/var/lib/pacman`        |
| `zstandard`      | `>= 0.26.0`                                             | Extracting `.pkg.tar.zst` archives during drift restore |
| `git`            | Optional                                                | Cloning `aur:<pkg>` repositories                        |
| `devtools`       | Optional (`mkarchroot`, `arch-nspawn`, `makechrootpkg`) | Building `aur:<pkg>` packages in a clean chroot         |

## Installation

### Option 1: Arch Package (`PKGBUILD`, Recommended)

```bash
git clone https://github.com/ziad-aboughaleb/trued.git
cd trued
makepkg -sri
```

### Option 2: Editable Local Install

```bash
git clone https://github.com/ziad-aboughaleb/trued.git
cd trued
pip install --no-build-isolation --no-deps -e .
```

### Option 3: Development Environment (`uv`)

```bash
git clone https://github.com/ziad-aboughaleb/trued.git
cd trued
uv sync
```

## First Run

All subcommands require root (`sudo`) so `trued` can read `/var/lib/pacman`, write `/var/lib/trued/state.json`, and manage files under `/` and `<user_home>`.

### 1. Initialize a repository

```bash
sudo trued init ~/dotfiles
```

This creates:

```text
~/dotfiles/
├── files/       # System files mapped to /<path> (synced as root:root)
├── home/        # Dotfiles mapped to ~/<path> (synced as <user>:<user>)
├── modules/     # Python configuration modules (*.py)
└── trued.toml   # Manifest for [config], [freeze], [modes], and [ignore]
```

And writes state tracking to `/var/lib/trued/state.json`.

### 2. Import an existing file

```bash
sudo trued pull /etc/pacman.conf
sudo trued pull ~/.bashrc
```

### 3. Preview without modifying the system

```bash
sudo trued apply --dry-run
```

## Verification

Confirm the installed binary and check that your repository layout and state are healthy:

```bash
trued --version
sudo trued apply --dry-run
```

Expected output for a newly initialized, unmodified repository:

```text
trued, version 0.1.0
  ✓ System is up to date.
```

If running from a development checkout, run the test suite:

```bash
uv run pytest
```
