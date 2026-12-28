"""Install HoodBridge on this PC.

  python tools/install.py [--gabs] [--exe PATH]

1. Copies mod/hood_bridge into HOOD's mods folder (%APPDATA%/Godot/app_userdata/HOOD/mods).
2. Turns it on and records the player's consent for its current files in mods.cfg
   (the game asks once for mods that use the network; this answers for you).
3. Prints the MCP config for hood_mcp.py.
4. With --gabs: also writes gabs/config.json, a GABS config dir with the "hood"
   game, for `gabs server --configDir <repo>/gabs`.
Re-run after every change to the mod: any file change needs consent again.
"""
import hashlib, json, os, re, shutil, sys, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import launch  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOD_SRC = ROOT / "mod" / "hood_bridge"
USERDATA = launch.USERDATA
MOD_DEST = USERDATA / "mods" / "hood_bridge"
MODS_CFG = USERDATA / "mods.cfg"
GABS_DIR = ROOT / "gabs"
GAME_ARGS = ["--no-workshop", "--no-intro"]


def mod_sha(folder):
    """The SHA-256 HOOD keeps consent under (HoodModGuard.scan_dir): sorted paths + bytes."""
    h = hashlib.sha256()
    for rel in sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()):
        h.update(rel.encode())
        h.update((folder / rel).read_bytes())
    return h.hexdigest()


def cfg_set(path, section, key, value):
    """Sets one key in a Godot ConfigFile as text, leaving the rest alone."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    head = f"[{section}]"
    start = next((n for n, l in enumerate(lines) if l.strip() == head), None)
    if start is None:
        lines += (["", head, ""] if lines else [head, ""]) + [f"{key}={value}"]
    else:
        end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("[")), len(lines))
        for n in range(start + 1, end):
            if lines[n].split("=", 1)[0] == key:
                lines[n] = f"{key}={value}"
                break
        else:
            at = end
            while at > start + 1 and lines[at - 1].strip() == "":
                at -= 1
            lines.insert(at, f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def install_mod(src):
    """Copies a mod folder into HOOD's mods folder, enables it and records consent
    for its files. Returns the mod id (mod.json "id", else the folder name)."""
    src = pathlib.Path(src).resolve()
    manifest = src / "mod.json"
    if not manifest.is_file():
        raise FileNotFoundError(f"no mod.json in {src}")
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(manifest_data, dict):
        raise ValueError("mod.json must contain an object")
    raw_id = manifest_data.get("id")
    mod_id = src.name if raw_id is None else raw_id
    reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    if (not isinstance(mod_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", mod_id)
            or mod_id.casefold() in reserved):
        raise ValueError(f"invalid mod id: {mod_id!r}")
    mods_dir = (USERDATA / "mods").resolve()
    dest = mods_dir / mod_id
    if dest.parent.resolve() != mods_dir or dest.is_symlink():
        raise ValueError(f"invalid mod destination: {dest}")
    if dest.resolve() != src:  # a mod developed in place is already there
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
    cfg_set(MODS_CFG, "mods", mod_id, "true")
    cfg_set(MODS_CFG, "consent", mod_id, f'"{mod_sha(dest)}"')
    return mod_id


def gabs_config(exe):
    launch = [str(ROOT / "tools" / "launch.py"), "--exe", exe]
    def profile(desc, extra):
        return {"description": desc, "args": launch + extra + GAME_ARGS}
    taskkill = r"C:\Windows\System32\taskkill.exe"
    return {
        "version": "1.0",
        # HOOD boots for a while before the bridge answers (it loads the world first).
        "timeouts": {"startup": {"gabpConnectSeconds": 120}},
        "games": {
            "hood": {
                "id": "hood",
                "name": "HOOD",
                "launchMode": "DirectPath",
                "target": sys.executable,
                "workingDir": str(ROOT),
                "stopProcessName": "HOOD.exe",
                # GABS's own stop signals the launcher (python, no window), which can't
                # close; stop the game itself. The launcher exits with it.
                "lifecycle": {
                    "stop": {"command": taskkill, "args": ["/IM", "HOOD.exe"], "timeoutSeconds": 15},
                    "kill": {"command": taskkill, "args": ["/F", "/IM", "HOOD.exe"], "timeoutSeconds": 15},
                },
                "defaultProfile": "solo",
                "profiles": {
                    "solo": profile("Hidden window, straight into a solo world that never saves", ["--solo", "--no-save"]),
                    "solo-visible": profile("Visible window, solo world that never saves", ["--visible", "--solo", "--no-save"]),
                    "menu": profile("Hidden window, stays on the title screen", []),
                },
            }
        },
    }


def main(argv):
    exe = argv[argv.index("--exe") + 1] if "--exe" in argv else launch.find_hood_exe()
    if not USERDATA.exists():
        sys.exit(f"{USERDATA} not found. Start HOOD once, then run this again.")
    install_mod(MOD_SRC)
    print(f"copied mod -> {MOD_DEST}")
    print(f"enabled and approved in {MODS_CFG}")
    print(f"HOOD.exe: {exe or 'NOT FOUND (set HOOD_EXE to its path)'}")
    server = {"command": sys.executable, "args": [str(ROOT / "hood_mcp.py")]}
    print("\nMCP server config (Claude Code .mcp.json / Cursor .cursor/mcp.json):")
    print(json.dumps({"mcpServers": {"hood": server}}, indent=2))
    print(f"\nOr: claude mcp add hood -- \"{sys.executable}\" \"{ROOT / 'hood_mcp.py'}\"")
    if "--gabs" in argv:
        if not exe:
            sys.exit("--gabs needs HOOD.exe: pass --exe or set HOOD_EXE.")
        GABS_DIR.mkdir(exist_ok=True)
        (GABS_DIR / "config.json").write_text(json.dumps(gabs_config(exe), indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {GABS_DIR / 'config.json'}")


if __name__ == "__main__":
    main(sys.argv[1:])
