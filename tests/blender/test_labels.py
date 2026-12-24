# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts that have to fit the sidebar at its normal width."""
import unittest

import bpy

import om3d_atlas
from om3d_atlas import notes, planner
from scenes import RED, SceneCase, flat, material, plane


class TileDropdown(SceneCase):
    def test_the_size_comes_first(self):
        # the closed dropdown only has room for a few letters
        plane("A", [material("Paint", D=self.image("Paint_D", flat(RED)))])
        self.plan()
        item = self.item("Paint")
        size = planner.size_label(item.tile)
        for note in ("", "fill", "budget"):
            item.plan_note = note
            label = om3d_atlas._tile_items(item, bpy.context)[0][1]
            self.assertTrue(label.startswith(size + " "), label)
            self.assertIn("auto", label.lower())


class LongNotes(unittest.TestCase):
    """Blender cuts a label that is wider than the sidebar, so a long note takes several lines."""
    TEXT = "Cloth: texture not packed (not a known map type): Cloth_R.png"

    def test_lines_break_between_words_and_lose_nothing(self):
        for room in (12, 20, 33, 60):
            lines = notes.lines(self.TEXT, room, len)
            self.assertEqual(" ".join(lines), self.TEXT)
            self.assertLessEqual(max(map(len, lines)), room)

    def test_a_note_that_fits_is_one_line(self):
        self.assertEqual(notes.lines(self.TEXT, 61, len), [self.TEXT])

    def test_a_word_that_is_too_long_gets_a_line_of_its_own(self):
        self.assertEqual(notes.lines("In T_Knight_Straps_Belts_ORM.tga there", 12, len),
                         ["In", "T_Knight_Straps_Belts_ORM.tga", "there"])
