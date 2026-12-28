import pathlib
import json
import tempfile
import unittest

from hypothesis import given, strategies as st

from tools import install, launch


class InstallSafetyTests(unittest.TestCase):
    @given(st.text(min_size=1, max_size=40))
    def test_mod_id_is_a_single_safe_segment(self, mod_id):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "mod.json").write_text(json.dumps({"id": mod_id}), encoding="utf-8")
            userdata = root / "userdata"
            mods = userdata / "mods"
            mods.mkdir(parents=True)
            sentinel = userdata / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            old = install.USERDATA, install.MODS_CFG
            install.USERDATA, install.MODS_CFG = userdata, userdata / "mods.cfg"
            try:
                safe = all(c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in mod_id)
                if safe:
                    self.assertEqual(install.install_mod(src), mod_id)
                else:
                    with self.assertRaises(ValueError):
                        install.install_mod(src)
                self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            finally:
                install.USERDATA, install.MODS_CFG = old


class SettingsSafetyTests(unittest.TestCase):
    def test_nested_windowed_boots_restore_only_after_last_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            old = launch.SETTINGS, launch.BACKUP, launch._windowed_users
            launch.SETTINGS, launch.BACKUP, launch._windowed_users = root / "settings.cfg", root / "backup", 0
            launch.SETTINGS.write_text("fullscreen=true\n", encoding="utf-8")
            try:
                launch.force_windowed()
                launch.force_windowed()
                self.assertIn("fullscreen=false", launch.SETTINGS.read_text(encoding="utf-8"))
                launch.restore_settings()
                self.assertIn("fullscreen=false", launch.SETTINGS.read_text(encoding="utf-8"))
                launch.restore_settings()
                self.assertIn("fullscreen=true", launch.SETTINGS.read_text(encoding="utf-8"))
            finally:
                launch.SETTINGS, launch.BACKUP, launch._windowed_users = old


if __name__ == "__main__":
    unittest.main()
