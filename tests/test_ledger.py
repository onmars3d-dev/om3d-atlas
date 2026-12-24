# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the file ledger: which files Pack wrote, and which of them Revert may take away.
Plain Python, no Blender needed:

    python -m unittest discover -s tests -v

ledger.py is loaded by file path because importing the om3d_atlas package would pull in bpy.
"""
import importlib.util
import os
import shutil
import tempfile
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "om3d_atlas", "ledger.py")
_spec = importlib.util.spec_from_file_location("om3d_ledger_under_test", _PATH)
ledger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ledger)


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="om3d_ledger_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def file(self, name, data=b"pixels"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def reverted(self, name):
        return os.path.join(self.dir, "_reverted", name)


class Recording(LedgerCase):
    def test_a_recorded_file_is_listed(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        self.assertEqual(led.files(), [os.path.normpath(path)])

    def test_recording_the_same_file_twice_lists_it_once(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        led.record(path)
        self.assertEqual(len(led.files()), 1)

    def test_a_file_that_was_never_written_is_not_recorded(self):
        led = ledger.Ledger()
        led.record(os.path.join(self.dir, "missing.tga"))
        self.assertEqual(led.files(), [])

    def test_a_file_deleted_by_hand_is_no_longer_listed(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        os.remove(path)
        self.assertEqual(led.files(), [])

    def test_the_ledger_survives_being_stored_as_text(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        again = ledger.Ledger.from_text(led.to_text())
        result = again.take_away()
        self.assertEqual(result.taken, 1)
        self.assertTrue(os.path.isfile(self.reverted("T_Main_D.tga")))

    def test_two_ledgers_together_keep_the_newest_record_of_a_file(self):
        old, new = ledger.Ledger(), ledger.Ledger()
        path = self.file("T_Main_D.tga")
        old.record(path)
        old.record(self.file("T_Main_N.tga"))
        os.utime(path, (2e9, 2e9))
        new.record(path)
        for first, second in ((old, new), (new, old)):
            both = ledger.Ledger()
            both.add(first)
            both.add(second)
            self.assertEqual(sorted(os.path.basename(p) for p in both.files()), ["T_Main_D.tga", "T_Main_N.tga"])
            self.assertIn(str(os.stat(path).st_mtime_ns), both.to_text())
        self.assertEqual(both.take_away().taken, 2)

    def test_paths_can_be_stored_in_another_form(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        text = led.to_text(os.path.basename)
        self.assertNotIn(os.path.basename(self.dir), text)
        again = ledger.Ledger.from_text(text, lambda p: os.path.join(self.dir, p))
        self.assertEqual(again.take_away().taken, 1)


class TakingAway(LedgerCase):
    def test_an_unchanged_file_moves_to_the_reverted_folder(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        result = led.take_away()
        self.assertEqual((result.taken, result.kept, result.failed), (1, [], []))
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.isfile(self.reverted("T_Main_D.tga")))

    def take(self, **files):
        """Write, record and take away some files, as one Pack and Revert do."""
        led = ledger.Ledger()
        for name, data in files.items():
            led.record(self.file(name + ".tga", data))
        self.assertEqual(led.take_away().taken, len(files))

    def content(self, name):
        with open(self.reverted(name), "rb") as fh:
            return fh.read()

    def test_a_later_revert_never_replaces_a_file_in_the_reverted_folder(self):
        for data in (b"first", b"second", b"third"):
            self.take(T_Main_D=data)
        self.assertEqual([self.content(n) for n in ("T_Main_D.tga", "T_Main_D_2.tga", "T_Main_D_3.tga")],
                         [b"first", b"second", b"third"])

    def test_the_files_of_one_revert_get_the_same_number(self):
        self.take(T_Main_D=b"first")
        self.take(T_Main_D=b"second", T_Main_N=b"second")
        self.assertEqual(sorted(os.listdir(os.path.join(self.dir, "_reverted"))),
                         ["T_Main_D.tga", "T_Main_D_2.tga", "T_Main_N_2.tga"])

    def test_permanent_deletes_and_makes_no_reverted_folder(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.png")
        led.record(path)
        result = led.take_away(permanent=True)
        self.assertEqual(result.taken, 1)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.isdir(os.path.join(self.dir, "_reverted")))

    def test_a_file_changed_since_it_was_recorded_stays(self):
        for permanent in (False, True):
            with self.subTest(permanent=permanent):
                led = ledger.Ledger()
                path = self.file("T_Main_N.tga")
                led.record(path)
                with open(path, "ab") as fh:
                    fh.write(b"repainted")
                result = led.take_away(permanent=permanent)
                self.assertEqual(result.taken, 0)
                self.assertEqual(result.kept, [("T_Main_N.tga", ledger.CHANGED)])
                self.assertTrue(os.path.isfile(path))

    def test_a_file_still_in_use_stays(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        result = led.take_away(in_use=[path.upper() if os.name == "nt" else path])
        self.assertEqual(result.kept, [("T_Main_D.tga", ledger.IN_USE)])
        self.assertTrue(os.path.isfile(path))

    def test_a_file_that_is_not_a_texture_stays_even_when_recorded(self):
        led = ledger.Ledger()
        path = self.file("notes.txt")
        led.record(path)
        result = led.take_away(permanent=True)
        self.assertEqual(result.taken, 0)
        self.assertEqual(result.kept, [("notes.txt", ledger.NOT_TEXTURE)])
        self.assertTrue(os.path.isfile(path))

    def test_a_recorded_file_already_gone_is_skipped_quietly(self):
        led = ledger.Ledger()
        path = self.file("T_Main_D.tga")
        led.record(path)
        os.remove(path)
        result = led.take_away()
        self.assertEqual((result.taken, result.kept, result.failed), (0, [], []))

    def test_taking_away_empties_the_ledger(self):
        led = ledger.Ledger()
        kept = self.file("T_Main_N.tga")
        led.record(kept)
        with open(kept, "ab") as fh:
            fh.write(b"repainted")
        led.take_away()
        self.assertEqual(led.files(), [])
        self.assertEqual(ledger.Ledger.from_text(led.to_text()).files(), [])


class UntrustedText(LedgerCase):
    """The stored text can be hand-edited, come from another tool, or be damaged.
    Nothing in it may get a file removed unless size and modified time both match."""

    def test_text_that_is_not_json_gives_an_empty_ledger(self):
        for text in ("not json", "", None, "{}", "42"):
            with self.subTest(text=text):
                self.assertEqual(ledger.Ledger.from_text(text).files(), [])

    def test_a_bare_path_is_never_taken_away(self):
        import json
        victim = self.file("not_ours.png")
        led = ledger.Ledger.from_text(json.dumps([victim]))
        result = led.take_away(permanent=True)
        self.assertEqual(result.taken, 0)
        self.assertTrue(os.path.isfile(victim))

    def test_a_record_without_size_and_time_is_never_taken_away(self):
        import json
        victim = self.file("not_ours.png")
        led = ledger.Ledger.from_text(json.dumps([{"p": victim}]))
        result = led.take_away(permanent=True)
        self.assertEqual(result.taken, 0)
        self.assertTrue(os.path.isfile(victim))


if __name__ == "__main__":
    unittest.main()
