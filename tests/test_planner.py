# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for tile sizing. Plain Python, no Blender needed:

    python -m unittest discover -s tests -v

planner.py is loaded by file path because importing the om3d_atlas package would pull in bpy.
"""
import importlib.util
import os
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "om3d_atlas", "planner.py")
_spec = importlib.util.spec_from_file_location("om3d_planner_under_test", _PATH)
planner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(planner)


def tile(source, inset, **settings):
    entry = planner.Entry("Mat", ["D"], source, 1000.0)
    return planner.size_tile(entry, planner.Settings(inset=inset, target=0.001, **settings))


class TinyTextures(unittest.TestCase):
    def test_the_padding_never_fills_the_tile(self):
        for inset in (0, 1, 8, 32, 64):
            for source in (1, 2, 4, 8, 16, 17, 32, 64, 100, 128):
                for max_size in (2048, 4096, 8192):
                    with self.subTest(source=source, inset=inset, max_size=max_size):
                        size = tile(source, inset, max_size=max_size)
                        self.assertGreaterEqual(size - 2 * inset, size / 2)
                        self.assertEqual(size & (size - 1), 0, "not a power of two")

    def test_a_tile_is_not_larger_than_a_source_that_has_room_for_the_padding(self):
        self.assertEqual(tile(64, 8), 64)
        self.assertEqual(tile(16, 0), 16)
        self.assertEqual(tile(256, 64), 256)

    def test_a_16_px_swatch_at_the_default_padding(self):
        self.assertEqual(tile(16, 8), 32)


if __name__ == "__main__":
    unittest.main()
