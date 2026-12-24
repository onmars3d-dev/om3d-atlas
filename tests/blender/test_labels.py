# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts that have to fit the sidebar at its normal width."""
import bpy

import om3d_atlas
from om3d_atlas import planner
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
