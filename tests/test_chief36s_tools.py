"""Regression tests for Chief36S Tools. Stdlib unittest only.

Run from the repo root:  python3 -m unittest discover -s tests
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "chief36s_tools", os.path.join(ROOT, "chief36s_tools.py"))
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        self.card = os.path.join(self.tmp.name, "card")
        for folder in ("gba", "psx", "psp"):
            os.makedirs(os.path.join(self.card, folder))
        tools.find_card = lambda: [(self.card, ["gba", "psx", "psp"])]

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    def write(self, rel, data=b"x"):
        path = os.path.join(self.card, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path


class ConfigTests(TempHome):
    def test_corrupt_config_shows_setup(self):
        with open(tools.config_path(), "w") as f:
            f.write("{not json")
        self.assertIsNone(tools.load_config())

    def test_unknown_os_and_wrong_types(self):
        with open(tools.config_path(), "w") as f:
            json.dump({"os": "windows", "favorites": "nope"}, f)
        self.assertIsNone(tools.load_config())
        with open(tools.config_path(), "w") as f:
            json.dump({"os": "darkos", "favorites": ["A", "A", ""],
                       "recent": ["B", "B"],
                       "settings": {"confirm_destructive": "yes"}}, f)
        config = tools.load_config()
        self.assertEqual(config["favorites"], ["A"])
        self.assertEqual(config["recent"], ["B"])
        self.assertTrue(config["settings"]["confirm_destructive"])

    def test_atomic_write_and_import_caps(self):
        tools.save_config("andr36oid")
        self.assertFalse(os.path.exists(tools.config_path() + ".tmp"))
        evil = os.path.join(self.tmp.name, "evil.json")
        with open(evil, "w") as f:
            json.dump({"favorites": ["x" * 500] * 500,
                       "settings": {"log_autosave": True}}, f)
        config = tools.import_settings(evil, lambda *a: None)
        self.assertLessEqual(len(config["favorites"]), 200)
        self.assertLessEqual(len(config["favorites"][0]), 100)
        # partial settings import keeps the other setting
        self.assertTrue(config["settings"]["confirm_destructive"])
        self.assertTrue(config["settings"]["log_autosave"])


class CardToolTests(TempHome):
    def test_wrong_folder_ignores_gamelist_and_saves(self):
        for folder in ("gba", "psx"):
            self.write(f"{folder}/gamelist.xml", b"<gameList/>")
            self.write(f"{folder}/game.sav")
        self.write("gba/Pokemon.gba")
        problems = tools.wrong_folder_check(lambda *a: None)
        self.assertEqual(problems, [])

    def test_duplicate_cover_shared_by_two_games_survives(self):
        self.write("gba/Game One.gba")
        self.write("gba/Game Two.gba")
        cover = b"\x89PNG" + b"same-cover" * 100
        self.write("gba/images/Game One.png", cover)
        self.write("gba/images/Game Two.png", cover)
        tools.get_index = lambda name: {}
        done, missed = tools.process_folder(self.card, "gba")
        self.assertTrue(os.path.isfile(
            os.path.join(self.card, "gba/images/Game Two.png")))

    def test_remove_duplicates_keeps_bin_cue_and_empty(self):
        self.write("psx/Game.bin", b"same")
        self.write("psx/Game.cue", b'FILE "Game.bin" BINARY')
        self.write("psx/Other.bin", b"same")
        self.write("gba/Empty1.gba", b"")
        self.write("gba/Empty2.gba", b"")
        self.write("gba/A.gba", b"dup")
        self.write("gba/B.gba", b"dup")
        tools.remove_duplicates(lambda *a: None)
        self.assertTrue(os.path.isfile(os.path.join(self.card, "psx/Other.bin")))
        self.assertTrue(os.path.isfile(os.path.join(self.card, "gba/Empty2.gba")))
        self.assertFalse(os.path.exists(os.path.join(self.card, "gba/B.gba")))

    def test_sort_skips_ambiguous_iso(self):
        downloads = os.path.join(self.tmp.name, "Downloads")
        os.makedirs(downloads)
        for name in ("PSP Game.iso", "Game.gba", "PS1 Game.bin",
                     "PS1 Game.cue"):
            with open(os.path.join(downloads, name), "wb") as f:
                f.write(b"x")
        tools.sort_roms(lambda *a: None)
        self.assertTrue(os.path.isfile(os.path.join(self.card, "gba/Game.gba")))
        self.assertTrue(os.path.isfile(os.path.join(self.card, "psx/PS1 Game.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.card, "psx/PSP Game.iso")))

    def test_fix_names_updates_cue_and_state(self):
        self.write("psx/0123 - Crash Game (USA).bin", b"x")
        self.write("psx/0123 - Crash Game (USA).cue",
                   b'FILE "0123 - Crash Game (USA).bin" BINARY')
        self.write("psx/0123 - Crash Game (USA).state", b"s")
        tools.fix_names(True, lambda *a: None)
        cue = os.path.join(self.card, "psx/Crash Game.cue")
        self.assertTrue(os.path.isfile(cue))
        with open(cue) as f:
            self.assertIn("Crash Game.bin", f.read())
        self.assertTrue(os.path.isfile(
            os.path.join(self.card, "psx/Crash Game.state")))

    def test_pretty_name_keeps_acronyms(self):
        self.assertEqual(tools.pretty_name("FIFA Street 2"), "FIFA Street 2")
        self.assertEqual(tools.pretty_name("1986 - Pokemon Emerald"),
                         "Pokemon Emerald")

    def test_find_game_symbol_query(self):
        self.write("gba/Pokemon.gba")
        self.assertEqual(tools.find_game("!!!", lambda *a: None), [])

    def test_backup_unique_same_minute(self):
        self.write("gba/Pokemon.gba")
        tools.backup_card(lambda *a: None)
        tools.backup_card(lambda *a: None)
        docs = os.path.join(self.tmp.name, "Documents")
        backups = [n for n in os.listdir(docs) if n.startswith("Chief36S-backup")]
        self.assertEqual(len(backups), 2)

    def test_install_zip_slip_and_ambiguous(self):
        downloads = os.path.join(self.tmp.name, "Downloads")
        os.makedirs(downloads)
        with zipfile.ZipFile(os.path.join(downloads, "evil.zip"), "w") as z:
            z.writestr("../escape.gba", b"x")
            z.writestr("Good.gba", b"x")
        tools.run_boxarts = lambda only, log: None
        tools.install_new_games(lambda *a: None)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp.name, "escape.gba")))

    def test_rename_case_only_and_reserved(self):
        path = self.write("gba/pokemon.gba")
        plan = tools.rename_one_game(path, "Pokemon", lambda *a: None)
        self.assertTrue(plan)
        self.assertTrue(os.path.isfile(os.path.join(self.card, "gba/Pokemon.gba")))
        with self.assertRaises(ValueError):
            tools.plan_rename(os.path.join(self.card, "gba/Pokemon.gba"), "CON")
        with self.assertRaises(ValueError):
            tools.plan_rename(os.path.join(self.card, "gba/Pokemon.gba"), "name.")

    def test_clear_cache_refuses_symlink(self):
        target = os.path.join(self.tmp.name, "real-cache")
        os.makedirs(target)
        with open(os.path.join(target, "keep.txt"), "w") as f:
            f.write("keep")
        link = os.path.join(self.tmp.name, ".chief-boxarts-cache")
        os.symlink(target, link)
        old = tools.CACHE
        tools.CACHE = link
        try:
            self.assertEqual(tools.clear_cover_cache(lambda *a: None), 0)
        finally:
            tools.CACHE = old
        self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))

    def test_folder_path_case(self):
        os.makedirs(os.path.join(self.card, "GBC"))
        self.assertTrue(tools.folder_path(self.card, "gbc").endswith("GBC"))


class AdbTests(unittest.TestCase):
    def test_device_parsing(self):
        class Result:
            stdout = ("List of devices attached\n"
                      "abc123\tdevice\n"
                      "def456\tunauthorized\n")
        tools._adb_run = lambda adb, args, timeout=30: Result()
        ready, other = tools._adb_device_state("adb")
        self.assertEqual(ready, ["abc123"])
        self.assertEqual(other, ["unauthorized"])

    def test_multiple_devices_refused(self):
        class Result:
            stdout = ("List of devices attached\n"
                      "a\tdevice\nb\tdevice\n")
        tools.find_adb = lambda: "adb"
        tools._adb_run = lambda adb, args, timeout=30: Result()
        self.assertIsNone(tools.adb_ready(lambda *a: None))


if __name__ == "__main__":
    unittest.main()
