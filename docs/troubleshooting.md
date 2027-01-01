# Troubleshooting

## Privilege & User Resolution Errors

| Error / Symptom                                                        | Cause                                                                                                | Fix                                                                                                                     |
| :--------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------- |
| `Permission denied: trued requires root. Run with sudo.`               | Subcommand invoked with `EUID != 0`                                                                  | Run with `sudo trued <command>`                                                                                         |
| `Cannot resolve non-root user: none specified. Pass -u/--user <name>.` | Running as `root` directly (e.g., `su -`) with no `SUDO_USER`, `[config].default_user`, or `-u` flag | Pass `-u <username>` before the subcommand (`sudo trued -u alice apply`) or set `[config].default_user` in `trued.toml` |
| `Invalid target user: <name> does not exist.`                          | User passed via `-u`, `[config].default_user`, or `SUDO_USER` is missing from `/etc/passwd`          | Specify an existing non-root local user                                                                                 |

## Repository & State Errors

| Error / Symptom                                       | Cause                                                                                                          | Fix                                                                           |
| :---------------------------------------------------- | :------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------- |
| `Repository not initialized: no state found.`         | `/var/lib/trued/state.json` is missing or lacks `repo_path`                                                    | Run `sudo trued init <path-to-repo>`                                          |
| `Invalid repository: incomplete layout at <path>.`    | One or more of `files/`, `home/`, or `modules/` is missing under the tracked `repo_path`                       | Restore missing directories or re-run `sudo trued init <path>`                |
| `Invalid repository path: <path> is not empty.`       | `trued init` targeted an existing non-empty directory containing fewer than 2 of `files/`, `home/`, `modules/` | Use an empty directory or create the missing layout directories first         |
| `Failed to read state file /var/lib/trued/state.json` | State file contains invalid JSON or a non-object JSON value                                                    | Fix or remove `/var/lib/trued/state.json` and re-run `sudo trued init <path>` |

## Manifest & Module Errors

| Error / Symptom                                                 | Cause                                                                                       | Fix                                                                                                                                                  |
| :-------------------------------------------------------------- | :------------------------------------------------------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Invalid manifest path: ... must start with ('files', 'home').` | Entry in `[freeze].paths` or `[modes]` is absolute or outside `files/` and `home/`          | Use a repo-relative path like `"files/etc/fstab"` or `"home/.ssh/config"`                                                                            |
| `Invalid manifest path: glob characters disallowed in ...`      | `*`, `?`, or `[]` used in `[freeze]` or `[modes]`                                           | Use exact literal paths in `[freeze]`/`[modes]`; globs belong in `[ignore].paths`                                                                    |
| `Invalid mode for '...': disallowed mode '...'`                 | Mode is not one of the 16 allowed octal strings                                             | Use an allowed mode (`0400`, `0440`, `0444`, `0600`, `0640`, `0644`, `0660`, `0664`, `0666`, `0700`, `0750`, `0755`, `0770`, `0775`, `0777`, `1777`) |
| `Invalid module <rel>: ... must be a list, tuple, or set.`      | `PACKAGES`, `SYSTEM_UNITS`, `USER_UNITS`, or `POST_HOOKS` assigned a string or non-sequence | Wrap values in a list, e.g., `PACKAGES = ["neovim"]`                                                                                                 |
| `Module execution failed (<rel>): ...`                          | Unhandled Python exception while importing a module in `modules/`                           | Fix the Python error in `modules/<rel>`                                                                                                              |

## Pull, Save, & Confirmation Warnings

| Message                                                                            | Cause                                                                             | Fix                                                                                             |
| :--------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------- |
| `Pull failed: <path> does not exist.` / `Pull failed: <path> is a broken symlink.` | `trued pull` targeted a missing path or dangling symlink                          | Verify the target exists and resolves to a valid file or directory                              |
| `Skipped broken symlink: <path>.`                                                  | Managed target on the system is a broken symlink during `trued save`              | Repair the symlink on disk or run `sudo trued apply` to replace it from the repo                |
| `Mode mismatch on <path>: system XXXX, manifest YYYY.`                             | System permissions differ from `[modes]` during `trued save`                      | Run `sudo trued save -m` to update `trued.toml`, or `sudo trued apply` to enforce manifest mode |
| `Non-default mode XXXX on <path>; add ... to [modes] or pass --mode.`              | File mode is neither `0644` (file) nor `0755` (dir) and is missing from `[modes]` | Re-run `pull` or `save` with `-m`/`--mode`, or add the entry under `[modes]` in `trued.toml`    |
| `Skipped prompt in non-interactive session: ...`                                   | Running `apply` or `cleanup` without a TTY and without `-y`/`--yes`               | Pass `-y` / `--yes` when running non-interactively                                              |

## Package, AUR, & Restore Failures

| Error                                                         | Cause                                                                                    | Fix                                                                               |
| :------------------------------------------------------------ | :--------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------- |
| `Missing AUR build dependencies: ... Run: sudo pacman -S ...` | `aur:<pkg>` declared without `git` or `devtools` installed                               | Install missing tools: `sudo pacman -S git devtools`                              |
| `Invalid AUR package name: ...`                               | Package after `aur:` contains `..` or invalid characters                                 | Use a valid Arch package name matching `^[a-zA-Z0-9_][a-zA-Z0-9@._+-]*$`          |
| `AUR build failed: no package archive produced for '<pkg>'.`  | `makechrootpkg` exited 0 without producing a `.pkg.tar.*` file                           | Check the AUR `PKGBUILD` and build output                                         |
| `Restore failed: no pacman package owns <path>.`              | Path in `state.drift` is no longer owned by any package in `/var/lib/pacman`             | Remove the path manually or check `pacman -Qo <path>`                             |
| `Restore failed: cached archive missing for <pkg>-<ver>.`     | Local package version is unavailable in `/var/cache/pacman/pkg/` even after `pacman -Sw` | Ensure the mirror has the installed version or upgrade the system (`pacman -Syu`) |
