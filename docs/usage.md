# Usage

All subcommands require `sudo` (except `--help` and `--version`). Omit `-y` / `--yes` to review and confirm each phase interactively.

## 1. Initialize or Adopt a Repository

Create a new repository or adopt an existing directory containing `files/`, `home/`, `modules/`, and `trued.toml`:

```bash
sudo trued init ~/dotfiles
```

Expected output (new repository):

```text
  → mkdir    /home/alice/dotfiles/files
  → mkdir    /home/alice/dotfiles/home
  → mkdir    /home/alice/dotfiles/modules
  → write    /home/alice/dotfiles/trued.toml
  ✓ Initialized repository at /home/alice/dotfiles.
```

Expected output (existing repository):

```text
  ✓ Adopted repository at /home/alice/dotfiles.
```

## 2. Pull Files with Mode & Freeze Tracking

Import system files (`/etc/...`) into `files/` and dotfiles (`~/...`) into `home/`, recording non-default permissions and locking sensitive files against `trued save` overwrites:

```bash
sudo trued pull /etc/sudoers.d/wheel --mode --freeze
sudo trued pull ~/.config/starship.toml
```

Expected output:

```text
  → pull     /etc/sudoers.d/wheel -> /home/alice/dotfiles/files/etc/sudoers.d/wheel
  → freeze   files/etc/sudoers.d/wheel
  → mode     files/etc/sudoers.d/wheel = 0440
  ✓ Added files/etc/sudoers.d/wheel to freeze.
  ✓ Saved mode 0440 for files/etc/sudoers.d/wheel.
  → pull     /home/alice/.config/starship.toml -> /home/alice/dotfiles/home/.config/starship.toml
```

## 3. Preview and Apply Declared State

Preview all pending file syncs, package installs/removals, unit changes, hooks, and drift cleanup before applying:

```bash
sudo trued apply --dry-run
sudo trued apply --now -y
```

Expected `--dry-run` output:

```text
Sync files
  ~ copy     /etc/sysctl.d/99-perf.conf

Install packages
  ~ install  neovim
  ~ install  aur:paru

Enable units
  ~ enable   sshd.service (system)

Change hooks
  ~ hook     sysctl --system
  · Dry run complete; no changes applied.
```

Notes on `apply` flags:

- `-n` / `--now`: Passes `--now` to `systemctl enable` and `systemctl disable` for **system** units (global user units always use `enable`/`disable` only).
- `-f` / `--force`: Re-syncs all managed files, re-enables all declared units, and triggers all `CHANGE_HOOKS` even when unchanged.
- `-y` / `--yes`: Skips all confirmation prompts (also forwarded to post-apply `cleanup`).

## 4. Save Live System Edits & Unmanaged Packages

Copy modified managed files from `/` and `~` back into the repo, update non-default permissions in `trued.toml`, and capture unmanaged explicit packages and enabled units into `modules/99-unsorted.py`:

```bash
sudo trued save --dry-run
sudo trued save --mode --unsorted
```

Expected output:

```text
  → save     /etc/pacman.conf -> /home/alice/dotfiles/files/etc/pacman.conf
  → mode     files/etc/sudoers.d/wheel = "0440"

Unsorted
  → pkg      htop
  → unit     bluetooth.service (system)
  → write    /home/alice/dotfiles/modules/99-unsorted.py
  ✓ Saved 1 file(s).
```

Frozen paths in `[freeze].paths` are skipped during file copy, though mode mismatch warnings still appear.

## 5. Audit and Clean Up Filesystem Drift

Find untracked files on `/` (excluding runtime directories, `/home`, pacman-owned files, core OS/boot/TLS paths, repo files, and `[ignore].paths`) plus previously managed paths removed from the repo:

```bash
sudo trued cleanup --dry-run
sudo trued cleanup
```

Expected `--dry-run` output:

```text
Restore from pacman
  ~ restore  /etc/nanorc

Delete drift
  ~ delete   /etc/obsolete.conf
  · Dry run complete; no changes applied.
```

Pacman-owned drift is extracted from `/var/cache/pacman/pkg/` (or downloaded with `pacman -Sw --noconfirm` if absent from the cache). Unmanaged paths that are neither pacman-owned nor in live drift are printed under `Unmanaged paths (remove manually)` and never deleted.
