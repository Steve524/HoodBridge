"""native/hoodgif.exe must make the same GIF, byte for byte, as tools/gif.py.

  python -m unittest tests.test_gif
"""
import pathlib, random, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import gif  # noqa: E402

W, H = 160, 90


class NativeMatchesPython(unittest.TestCase):
    def test_same_bytes(self):
        rng = random.Random(1)
        frames = [bytes(W * H * 3),  # flat: the longest strings
                  rng.randbytes(W * H * 3),  # noise: fills the string table and starts it over
                  bytes(v for y in range(H) for x in range(W) for v in (x, y * 2, x + y))]
        delays = [0, 7, 300]
        with tempfile.TemporaryDirectory(prefix="hoodgif é日 ") as d:
            d = pathlib.Path(d)
            (d / "frames.rgb").write_bytes(b"".join(frames))
            gif.write(d / "python.gif", frames, W, H, delays)
            python, gif.write = gif.write, None  # no silent fallback
            try:
                gif.write_raw(d / "frames.rgb", d / "native.gif", W, H, delays)
            finally:
                gif.write = python
            self.assertEqual((d / "native.gif").read_bytes(), (d / "python.gif").read_bytes())


if __name__ == "__main__":
    unittest.main()
