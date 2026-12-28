"""The GIF encoders: native/hoodgif.exe and tools/gif.py.

  python -m unittest tests.test_gif
"""
import pathlib, random, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import gif  # noqa: E402

W, H = 160, 90


def unlzw(data):
    """A strict decoder: every code, the end code too, at the width the spec says."""
    bits, at, size, out = int.from_bytes(data, "little"), 0, 9, bytearray()
    table, prev = None, None
    while True:
        assert at + size <= len(data) * 8, "ends before the end code"
        code = bits >> at & (1 << size) - 1
        at += size
        if code == 256:
            table, prev, size = [bytes((i,)) for i in range(256)] + [b"", b""], None, 9
            continue
        if code == 257:
            return bytes(out)
        word = table[code] if code < len(table) else prev + prev[:1]
        if prev is not None and len(table) < 4096:
            table.append(prev + word[:1])
        if len(table) == 1 << size and size < 12:
            size += 1
        out += word
        prev = word


def read_gif(blob):
    """(width, height, palette, [(delay, keep index or None, indexes)])"""
    width, height = (int.from_bytes(blob[i:i + 2], "little") for i in (6, 8))
    at, frames = 13 + 768 + 19, []
    while blob[at] != 0x3B:
        keep = blob[at + 6] if blob[at + 3] & 1 else None
        delay = int.from_bytes(blob[at + 4:at + 6], "little")
        at, data = at + 8 + 11, bytearray()
        while blob[at]:
            data += blob[at + 1:at + 1 + blob[at]]
            at += 1 + blob[at]
        at += 1
        frames.append((delay, keep, unlzw(data)))
    return width, height, blob[13:13 + 768], frames


class Gif(unittest.TestCase):
    def test_native_matches_python(self):
        rng = random.Random(1)
        frames = [bytes(W * H * 3),  # flat: the longest strings
                  rng.randbytes(W * H * 3),  # noise: fills the string table and starts it over
                  bytes(v for y in range(H) for x in range(W) for v in (x, y * 2, x + y))]
        delays = [0, 7, 300]
        with tempfile.TemporaryDirectory(prefix="hoodgif é日 ") as d:
            d = pathlib.Path(d)
            (d / "frames.rgb").write_bytes(b"".join(frames))
            gif.write(d / "python.gif", frames, W, H, delays)
            gif._native(d / "frames.rgb", d / "native.gif", W, H, delays)
            blob = (d / "native.gif").read_bytes()
            self.assertEqual(blob, (d / "python.gif").read_bytes())
            self.assertEqual([f[2] for f in read_gif(blob)[3]], [gif.quantize(f) for f in frames])

    def test_end_code_width(self):
        # This length ends just as the decoder's codes get one bit wider, with no
        # padding left to hide an end code that is one bit short.
        data = random.Random(2).randbytes(20000)[:8669]
        self.assertEqual(unlzw(gif.lzw(data)), data)

    def test_workshop_fits_and_looks_right(self):
        def scene(t):  # a still gradient with a red square crossing it
            return bytes(v for y in range(H) for x in range(W)
                         for v in ((200, 20, 20) if 30 < y < 50 and t * 9 < x < t * 9 + 20 else (x // 2, 60 + y, 90)))
        frames = [scene(t) for t in range(12)]
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "frames.rgb").write_bytes(b"".join(frames))
            for limit in (7_000, 1_000_000):
                w, h, n = gif.write_workshop(d / "frames.rgb", d / "out.gif", W, H, [5] * 12, limit)
                blob = (d / "out.gif").read_bytes()
                self.assertLessEqual(len(blob), limit)
                width, height, palette, shown = read_gif(blob)
                self.assertEqual((width, height, len(shown), sum(f[0] for f in shown)), (w, h, n, 60))
                self.assertEqual(n < 12, limit == 7_000)  # the small limit costs frames
            with self.assertRaisesRegex(RuntimeError, "fewer seconds"):
                gif.write_workshop(d / "frames.rgb", d / "out.gif", W, H, [5] * 12, 2_000)
            # Any width stays whole when it fits, not only 400 + 16n.
            (d / "frames.rgb").write_bytes(bytes(415 * 20 * 3))
            self.assertEqual(gif.write_workshop(d / "frames.rgb", d / "out.gif", 415, 20, [5], 1_000_000), (415, 20, 1))
        screen = bytearray(W * H)
        for want, (_, keep, px) in zip(frames, shown):
            screen = bytearray(s if p == keep else p for s, p in zip(screen, px))
            got = b"".join(palette[i * 3:i * 3 + 3] for i in screen)
            self.assertLess(max(abs(a - b) for a, b in zip(want, got)), 40)


if __name__ == "__main__":
    unittest.main()
