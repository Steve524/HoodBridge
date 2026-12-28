"""A small animated GIF writer.

  write_raw(raw_path, path, width, height, delays_cs)   a file of frames, fast
  write(path, rgb_frames, width, height, delays_cs)     standard library only
  write_workshop(raw_path, path, width, height, delays_cs, max_bytes)   good-looking

write_raw runs native/hoodgif.exe (Blood, source beside it) and falls back to
write when that can't run. Both make the same bytes. Each frame is raw RGB
bytes (width * height * 3). Colors go to a fixed 6x7x6 palette (252 colors, no
dithering): fast in pure Python and fine for watching what the game did.
"""
import pathlib, struct, subprocess, sys

NATIVE = pathlib.Path(__file__).resolve().parent.parent / "native" / "hoodgif.exe"

_R = bytes((v * 6 // 256) * 42 for v in range(256))
_G = bytes((v * 7 // 256) * 6 for v in range(256))
_B = bytes(v * 6 // 256 for v in range(256))
PALETTE = b"".join(bytes((r * 255 // 5, g * 255 // 6, b * 255 // 5)) for r in range(6) for g in range(7) for b in range(6))
PALETTE += bytes(3 * (256 - len(PALETTE) // 3))


def quantize(rgb):
    """Palette indexes for raw RGB. The three channel indexes add up to at most
    251, so adding them as one big integer never carries between pixels."""
    n = len(rgb) // 3
    r, g, b = (int.from_bytes(rgb[i::3].translate(t), "little") for i, t in ((0, _R), (1, _G), (2, _B)))
    return (r + g + b).to_bytes(n, "little")


def lzw(data, min_size=8):
    """GIF's variable-width LZW. The decoder adds each table entry one code
    later than the encoder, hence the width bump at 2**size + 1."""
    clear, end = 1 << min_size, (1 << min_size) + 1
    out = bytearray()
    acc = bits = 0
    size, next_code, table = min_size + 1, end + 1, {}

    def emit(code):
        nonlocal acc, bits
        acc |= code << bits
        bits += size
        while bits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            bits -= 8

    emit(clear)
    prefix = data[0]
    for byte in memoryview(data)[1:]:
        key = (prefix << 8) | byte
        code = table.get(key)
        if code is not None:
            prefix = code
            continue
        emit(prefix)
        if next_code < 4096:
            table[key] = next_code
            next_code += 1
            if next_code == (1 << size) + 1 and size < 12:
                size += 1
        else:
            emit(clear)
            table.clear()
            size, next_code = min_size + 1, end + 1
        prefix = byte
    emit(prefix)
    if next_code == 1 << size and size < 12:
        size += 1  # the decoder just added its last entry
    emit(end)
    if bits:
        out.append(acc & 0xFF)
    return bytes(out)


def write(path, frames, width, height, delays_cs):
    with open(path, "wb") as f:
        f.write(b"GIF89a" + struct.pack("<HHBBB", width, height, 0xF7, 0, 0) + PALETTE)
        f.write(b"!\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00")  # loop forever
        for rgb, delay in zip(frames, delays_cs):
            f.write(b"!\xf9\x04\x00" + struct.pack("<H", max(2, delay)) + b"\x00\x00")
            f.write(b"," + struct.pack("<HHHHB", 0, 0, width, height, 0) + b"\x08")
            data = lzw(quantize(rgb))
            for i in range(0, len(data), 255):
                chunk = data[i:i + 255]
                f.write(bytes((len(chunk),)) + chunk)
            f.write(b"\x00")
        f.write(b";")


def _native(raw, path, width, height, delays_cs, *more):
    """Runs hoodgif.exe and returns what it prints. RuntimeError says why it couldn't."""
    raw, path = pathlib.Path(raw), pathlib.Path(path)
    try:
        # Names, not paths: the folder may hold characters outside the code page.
        r = subprocess.run([str(NATIVE), raw.name, path.name, str(width), str(height), ",".join(map(str, delays_cs)), *map(str, more)],
                           cwd=raw.parent, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as e:
        raise RuntimeError(f"{NATIVE.name} can't run: {e}")
    if r.returncode:
        raise RuntimeError(f"{NATIVE.name} failed: {(r.stderr.strip().splitlines() or [r.returncode])[0]}")
    return r.stdout


def write_workshop(raw, path, width, height, delays_cs, max_bytes):
    """The best-looking GIF under max_bytes, with colors picked for the clip. It
    may be smaller or drop frames to fit: returns (width, height, frames). Needs
    hoodgif.exe; there is no Python version."""
    return tuple(map(int, _native(raw, path, width, height, delays_cs, max_bytes).split()))


def write_raw(raw, path, width, height, delays_cs):
    """GIF from a file of raw RGB frames in the folder of path."""
    try:
        _native(raw, path, width, height, delays_cs)
        return
    except RuntimeError as e:
        print(f"[hoodbridge] {e}. Encoding in Python", file=sys.stderr, flush=True)
    raw = pathlib.Path(raw)
    size = width * height * 3
    blob = raw.read_bytes()
    write(path, (blob[i:i + size] for i in range(0, len(blob), size)), width, height, delays_cs)
