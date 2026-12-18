"""Extract HOOD's game scripts and data from HOOD.pck into reference/ (read-only docs).

Usage: python tools/extract_reference.py [path/to/HOOD.pck]
HOOD.pck is found through Steam (or HOOD_EXE) when no path is given.
Godot PCK v3/v4, unencrypted. Re-run after game updates. reference/ is
git-ignored: it is the game's code, for reading only. Never commit or share it.
"""
import struct, sys, pathlib, re

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import launch  # noqa: E402

if len(sys.argv) > 1:
    PCK = pathlib.Path(sys.argv[1])
else:
    exe = launch.find_hood_exe()
    if not exe:
        sys.exit("HOOD not found. Pass the path to HOOD.pck or set HOOD_EXE.")
    PCK = pathlib.Path(exe).with_suffix(".pck")
OUT = pathlib.Path(__file__).resolve().parent.parent / "reference" / "game"
WANT = re.compile(r"^res://(scripts/.*\.gd|addons/.*\.gd|data/.*\.(json|cfg|txt))$")

with PCK.open("rb") as f:
    magic, ver, maj, mi, pat, flags, base, diroff = struct.unpack("<4s5IQQ", f.read(40))
    assert magic == b"GDPC" and ver >= 3, (magic, ver)
    if flags & 1: sys.exit("PCK directory is encrypted")
    f.seek(diroff)
    count, = struct.unpack("<I", f.read(4))
    files = []
    for _ in range(count):
        n, = struct.unpack("<I", f.read(4))
        path = f.read(n).rstrip(b"\0").decode()
        off, size = struct.unpack("<QQ", f.read(16)); f.read(16)
        fflags, = struct.unpack("<I", f.read(4))
        if not path.startswith("res://"): path = "res://" + path
        files.append((path, base + off, size, fflags))
    print(f"Godot {maj}.{mi}.{pat}, {count} files")
    (OUT.parent).mkdir(parents=True, exist_ok=True)
    (OUT.parent / "pck_file_list.txt").write_text("\n".join(p for p, *_ in files), encoding="utf-8")
    n = 0
    for path, off, size, ff in files:
        if not WANT.match(path) or ff & 1: continue
        f.seek(off); data = f.read(size)
        dest = OUT / path[len("res://"):]
        dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(data); n += 1
    print(f"extracted {n} files -> {OUT}")
