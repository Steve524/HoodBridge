import pathlib
import json
import tempfile
import unittest

from hypothesis import given, strategies as st

from tools import install, launch


class InstallSafetyTests(unittest.TestCase):
    @given(st.one_of(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", min_size=1, max_size=40),
        st.sampled_from(["..", "../keep.txt", "a\\\\b", "NUL", "CON", "COM1", "LPT9", "é"]),
    ))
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
                reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
                safe = (all(c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in mod_id)
                        and mod_id.casefold() not in reserved)
                if safe:
                    self.assertEqual(install.install_mod(src), mod_id)
                else:
                    with self.assertRaises(ValueError):
                        install.install_mod(src)
                self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            finally:
                install.USERDATA, install.MODS_CFG = old

    def test_non_string_ids_do_not_fall_back_to_source_name(self):
        for raw_id in (False, 0, [], {}):
            with tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                src = root / "src"
                src.mkdir()
                (src / "mod.json").write_text(json.dumps({"id": raw_id}), encoding="utf-8")
                userdata = root / "userdata"
                (userdata / "mods").mkdir(parents=True)
                old = install.USERDATA, install.MODS_CFG
                install.USERDATA, install.MODS_CFG = userdata, userdata / "mods.cfg"
                try:
                    with self.assertRaises(ValueError):
                        install.install_mod(src)
                finally:
                    install.USERDATA, install.MODS_CFG = old

    def test_non_object_manifest_and_symlink_destination_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            src.mkdir()
            userdata = root / "userdata"
            mods = userdata / "mods"
            mods.mkdir(parents=True)
            old = install.USERDATA, install.MODS_CFG
            install.USERDATA, install.MODS_CFG = userdata, userdata / "mods.cfg"
            try:
                (src / "mod.json").write_text("[]", encoding="utf-8")
                with self.assertRaises(ValueError):
                    install.install_mod(src)
                (src / "mod.json").write_text(json.dumps({"id": "safe"}), encoding="utf-8")
                outside = root / "outside"
                outside.mkdir()
                try:
                    (mods / "safe").symlink_to(outside, target_is_directory=True)
                except OSError:
                    self.skipTest("creating directory symlinks requires Windows developer mode")
                with self.assertRaises(ValueError):
                    install.install_mod(src)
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
