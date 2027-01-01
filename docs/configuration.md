# Configuration

`trued` is configured through CLI flags, environment variables, `trued.toml`, and Python modules under `modules/`.

## Environment Variables

| Variable    | Effect                                                                                                                                 | Default                 |
| :---------- | :------------------------------------------------------------------------------------------------------------------------------------- | :---------------------- |
| `SUDO_USER` | Fallback target non-root user when `-u/--user` and `[config].default_user` are unset; also passed to `makechrootpkg` during AUR builds | Unset                   |
| `NO_COLOR`  | Disables ANSI colors when set to any value (even on a TTY)                                                                             | Unset                   |
| `TERM`      | Setting `TERM=dumb` disables ANSI colors                                                                                               | Inherited from terminal |

## Target User Resolution

Every subcommand runs as root (`EUID == 0`) and resolves one non-root target user (`<user>`) for `home/` path mapping and repo file ownership in this precedence order:

1. `-u` / `--user <name>` CLI option (must precede the subcommand)
2. `[config].default_user` in `trued.toml` (not read during `init`)
3. `SUDO_USER` environment variable
4. Effective user (`root` is rejected with `ConfigError`)

## Manifest (`trued.toml`)

All sections in `trued.toml` are optional and default to empty. If `trued.toml` is missing, empty defaults are used.

| Section    | Key                    | Type            | Rules & Defaults                                                                                                                                            |
| :--------- | :--------------------- | :-------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[config]` | `default_user`         | String          | Default: unset. Non-root username used when `-u/--user` is omitted.                                                                                         |
| `[freeze]` | `paths`                | List of strings | Default: `[]`. Repo-relative paths starting with `files/` or `home/`. No globs (`*`, `?`, `[]`), no `..`, no duplicates. Skipped by `trued save`.           |
| `[modes]`  | `<repo-relative-path>` | String          | Default: `{}`. Repo-relative path starting with `files/` or `home/` (no globs, no `..`, no duplicates). 3- or 4-digit octal string zero-padded to 4 digits. |
| `[ignore]` | `paths`                | List of strings | Default: `[]`. `fnmatch` glob patterns excluded from drift detection. No `..`, no duplicates; trailing `/` is stripped; `~` is expanded when matching.      |

### Allowed `[modes]` Values

Only these 16 octal permissions are accepted:

```text
0400  0440  0444
0600  0640  0644  0660  0664  0666
0700  0750  0755  0770  0775  0777
1777
```

Three-digit strings such as `"600"` are automatically zero-padded to `"0600"`.

### Minimal `trued.toml` Example

```toml
[config]
default_user = "alice"

[freeze]
paths = [
  "files/etc/fstab",
]

[modes]
"home/.ssh/config" = "0600"
"files/usr/local/bin/backup.sh" = "0755"

[ignore]
paths = [
  "/etc/custom-cache/*",
  "*.pacnew",
]
```

## Python Modules (`modules/*.py`)

All `.py` files under `modules/` (discovered recursively in sorted path order, skipping any file or directory whose name starts with `_`) are executed without writing `.pyc` bytecode.

### Supported Module Attributes

| Attribute / Function | Signature / Type                         | Purpose                                                                                    |
| :------------------- | :--------------------------------------- | :----------------------------------------------------------------------------------------- |
| `configure(ctx)`     | `Callable[[trued.Context], None]`        | Optional hook invoked before reading attributes; can mutate module lists/dicts dynamically |
| `PACKAGES`           | `Sequence[str]` (`list`, `tuple`, `set`) | Native pacman package names or `aur:<pkg>`                                                 |
| `SYSTEM_UNITS`       | `Sequence[str]`                          | System-scoped systemd unit names (`systemctl`)                                             |
| `USER_UNITS`         | `Sequence[str]`                          | Global user-scoped systemd unit names (`systemctl --global`)                               |
| `CHANGE_HOOKS`       | `dict[str, Sequence[str]]`               | Maps a file or directory target to shell commands run when targets differ                  |
| `POST_HOOKS`         | `Sequence[str]`                          | Shell commands run unconditionally on every `trued apply`                                  |

### `trued.Context` Fields

| Field             | Type              | Value                                                                                        |
| :---------------- | :---------------- | :------------------------------------------------------------------------------------------- |
| `ctx.app_name`    | `str`             | `"trued"`                                                                                    |
| `ctx.version`     | `str`             | Installed package version (e.g., `"0.1.0"`)                                                  |
| `ctx.repo_root`   | `str`             | Normalized absolute path to repository root                                                  |
| `ctx.user`        | `str`             | Resolved target non-root username                                                            |
| `ctx.hostname`    | `str`             | Short host name (`socket.gethostname()` split on first `.`, or `"unknown"`)                  |
| `ctx.cpu_vendor`  | `str`             | `"intel"`, `"amd"`, `"arm"`, `"qualcomm"`, `"apple"`, raw implementer/vendor, or `"unknown"` |
| `ctx.gpu_vendors` | `tuple[str, ...]` | Deduplicated DRM card vendors (`"nvidia"`, `"amd"`, `"intel"`, or hex PCI vendor ID)         |
| `ctx.is_laptop`   | `bool`            | Detected from DMI chassis type, `/proc/acpi/button/lid`, or non-device `BAT*` power supplies |

### Minimal `modules/00-base.py` Example

```python
PACKAGES = [
  "neovim",
  "ripgrep",
  "aur:paru",
]

SYSTEM_UNITS = [
  "sshd.service",
]

USER_UNITS = [
  "pipewire-pulse.service",
]

CHANGE_HOOKS = {
  "files/etc/sysctl.d": ["sysctl --system"],
}

POST_HOOKS = []


def configure(ctx):
  if ctx.is_laptop:
    PACKAGES.append("tlp")
    SYSTEM_UNITS.append("tlp.service")
```
