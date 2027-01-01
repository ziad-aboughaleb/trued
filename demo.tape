Output demo.gif

Require python3

Set Shell "bash"
Set FontSize 17
Set FontFamily "JetBrainsMono Nerd Font Mono"
Set Width 1200
Set Height 700
Set Padding 24
Set WindowBar Colorful
Set WindowBarSize 36
Set BorderRadius 10
Set Theme "Catppuccin Mocha"
Set TypingSpeed 45ms
Set Framerate 24

Hide
Type@1ms `export DEMO="/tmp/trued-demo" TRUED_REPO_SRC="$PWD/src"`
Enter
Type@1ms `rm -rf "$DEMO" && mkdir -p "$DEMO"/{bin,home/dotfiles/{files/etc/sysctl.d,home/.config,modules},sysroot/{etc,home/"$USER"/.config},var/lib/trued}`
Enter
Type@1ms `printf '[options]\nParallelDownloads = 5\nColor\n' > "$DEMO/sysroot/etc/pacman.conf"`
Enter
Type@1ms `printf '# legacy\n' > "$DEMO/sysroot/etc/obsolete.conf"`
Enter
Type@1ms `printf 'add_newline = false\n' > "$DEMO/home/dotfiles/home/.config/starship.toml"`
Enter
Type@1ms `printf 'vm.swappiness = 10\n' > "$DEMO/home/dotfiles/files/etc/sysctl.d/99-perf.conf"`
Enter
Type@1ms `printf '[config]\n' > "$DEMO/home/dotfiles/trued.toml"`
Enter
Type@1ms `cat <<'EOF' > "$DEMO/home/dotfiles/modules/00-base.py"`
Enter
Type@1ms `PACKAGES = ["neovim", "ripgrep", "aur:paru"]`
Enter
Type@1ms `SYSTEM_UNITS = ["sshd.service"]`
Enter
Type@1ms `CHANGE_HOOKS = {"files/etc/sysctl.d": ["sysctl --system"]}`
Enter
Type@1ms ``
Enter
Type@1ms `def configure(ctx):`
Enter
Type@1ms `    if ctx.is_laptop:`
Enter
Type@1ms `        PACKAGES.append("tlp")`
Enter
Type@1ms `        SYSTEM_UNITS.append("tlp.service")`
Enter
Type@1ms `EOF`
Enter
Type@1ms `printf '["ripgrep"]\n' > "$DEMO/pkgs.json"`
Enter
Type@1ms `printf '{"system": ["sshd.service"], "user": []}\n' > "$DEMO/units.json"`
Enter
Type@1ms `printf '#!/bin/sh\nexec "$@"\n' > "$DEMO/bin/sudo" && chmod +x "$DEMO/bin/sudo"`
Enter
Type@1ms `cat <<'EOF' > "$DEMO/bin/trued"`
Enter
Type@1ms `#!/usr/bin/env python3`
Enter
Type@1ms `import getpass, json, os, sys`
Enter
Type@1ms `src = os.environ.get("TRUED_REPO_SRC", "")`
Enter
Type@1ms `if os.path.isdir(src): sys.path.insert(0, src)`
Enter
Type@1ms `DEMO = os.environ["DEMO"]`
Enter
Type@1ms `SYSROOT = f"{DEMO}/sysroot"`
Enter
Type@1ms `USER = getpass.getuser()`
Enter
Type@1ms `REAL_HOME = f"/home/{USER}"`
Enter
Type@1ms `os.geteuid = lambda: 0`
Enter
Type@1ms `os.environ["SUDO_USER"] = USER`
Enter
Type@1ms `import trued.lib.state as st, trued.lib.layout as ly, trued.lib.fs as fs`
Enter
Type@1ms `import trued.lib.packages as pk, trued.lib.units as un, trued.lib.drift as dr`
Enter
Type@1ms `import trued.lib.hooks as hk, trued.lib.system as sy, trued.lib.ui.console as uc`
Enter
Type@1ms `st.STATE_DIR = f"{DEMO}/var/lib/trued"`
Enter
Type@1ms `st.STATE_FILE = f"{st.STATE_DIR}/state.json"`
Enter
Type@1ms `_orig_from_user = ly.RepoLayout.from_user.__func__`
Enter
Type@1ms `@classmethod`
Enter
Type@1ms `def _from_user(cls, root, user):`
Enter
Type@1ms `    return cls(root=root, user=user, user_home=f"{SYSROOT}/home/{user}")`
Enter
Type@1ms `ly.RepoLayout.from_user = _from_user`
Enter
Type@1ms `_orig_to_sys = ly.RepoLayout.to_system_path`
Enter
Type@1ms `def _to_sys(self, rp):`
Enter
Type@1ms `    p = _orig_to_sys(self, rp)`
Enter
Type@1ms `    return p if p.startswith(SYSROOT) else f"{SYSROOT}{p}"`
Enter
Type@1ms `ly.RepoLayout.to_system_path = _to_sys`
Enter
Type@1ms `_orig_to_repo = ly.RepoLayout.to_repo_path`
Enter
Type@1ms `def _to_repo(self, sp):`
Enter
Type@1ms `    return _orig_to_repo(self, sp.removeprefix(SYSROOT) or "/")`
Enter
Type@1ms `ly.RepoLayout.to_repo_path = _to_repo`
Enter
Type@1ms `_orig_set_meta = fs.set_metadata`
Enter
Type@1ms `fs.set_metadata = lambda p, mode=None, owner=None, group=None, recursive=False: _orig_set_meta(p, mode=mode, recursive=recursive)`
Enter
Type@1ms `def _clean(s):`
Enter
Type@1ms `    return s.replace(SYSROOT, "").replace(f"{DEMO}/home", REAL_HOME)`
Enter
Type@1ms `_orig_step, _orig_ok, _orig_warn = uc.step, uc.ok, uc.warn`
Enter
Type@1ms `uc.step = lambda v, t, dry_run=False: _orig_step(v, _clean(t), dry_run=dry_run)`
Enter
Type@1ms `uc.ok = lambda m: _orig_ok(_clean(m))`
Enter
Type@1ms `uc.warn = lambda m: _orig_warn(_clean(m))`
Enter
Type@1ms `sy.detect_facts = lambda: sy.SystemFacts("archlinux", "demo", "intel", ("intel",), True)`
Enter
Type@1ms `pk.list_installed = lambda root="/", dbpath="": set(json.load(open(f"{DEMO}/pkgs.json")))`
Enter
Type@1ms `pk.install = lambda pkgs, **kw: json.dump(sorted(pk.list_installed() | set(pkgs)), open(f"{DEMO}/pkgs.json", "w"))`
Enter
Type@1ms `pk.remove = lambda pkgs, **kw: None`
Enter
Type@1ms `un.list_enabled = lambda scope="system": set(json.load(open(f"{DEMO}/units.json")).get(scope, []))`
Enter
Type@1ms `def _enable(units, scope="system", **kw):`
Enter
Type@1ms `    d = json.load(open(f"{DEMO}/units.json"))`
Enter
Type@1ms `    d[scope] = sorted(set(d.get(scope, [])) | set(units))`
Enter
Type@1ms `    json.dump(d, open(f"{DEMO}/units.json", "w"))`
Enter
Type@1ms `un.enable = _enable`
Enter
Type@1ms `un.disable = lambda *a, **kw: None`
Enter
Type@1ms `dr.get_pacman_managed = lambda root="/", dbpath="": set()`
Enter
Type@1ms `def _get_drift(layout, patterns=(), include_home=False):`
Enter
Type@1ms `    tree = fs.get_system_tree(SYSROOT, exclude=[] if include_home else [f"{SYSROOT}/home"])`
Enter
Type@1ms `    managed = {layout.to_system_path(p) for base in layout.managed if os.path.isdir(base) for p in fs.get_system_tree(base)}`
Enter
Type@1ms `    return tuple(sorted(p for p in tree - managed if os.path.isfile(p) and not p.endswith("/pacman.conf")))`
Enter
Type@1ms `dr.get_drift = _get_drift`
Enter
Type@1ms `hk.run_hooks = lambda cmds, dry_run=False: []`
Enter
Type@1ms `if len(sys.argv) >= 3 and sys.argv[1] == "pull" and sys.argv[2].startswith("/"):`
Enter
Type@1ms `    sys.argv[2] = f"{SYSROOT}{sys.argv[2]}"`
Enter
Type@1ms `from trued.cli import main`
Enter
Type@1ms `main()`
Enter
Type@1ms `EOF`
Enter
Type@1ms `chmod +x "$DEMO/bin/trued"`
Enter
Type@1ms `export PATH="$DEMO/bin:$PATH" HOME="$DEMO/home"`
Enter
Type@1ms `export PS1='\[\e[1;36m\]~/dotfiles\[\e[0m\] \[\e[32m\]❯\[\e[0m\] '`
Enter
Type@1ms `cd ~/dotfiles && clear`
Enter
Sleep 500ms
Show

Sleep 500ms
Type "sudo trued init ~/dotfiles"
Enter
Sleep 1.4s

Type "cat modules/00-base.py"
Enter
Sleep 2.0s

Type "sudo trued pull /etc/pacman.conf"
Enter
Sleep 1.5s

Type "sudo trued apply --dry-run"
Enter
Sleep 2.0s

Type "sudo trued apply -y"
Enter
Sleep 2.0s

Hide
Type@1ms `rm -rf "$DEMO"`
Enter
Sleep 200ms
