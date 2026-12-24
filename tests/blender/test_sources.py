# SPDX-License-Identifier: GPL-3.0-or-later
"""Source textures and colours Blender doesn't hold in the usual way."""
import os
import unittest

import bpy
import mathutils
import numpy as np

from scenes import BLUE, GREEN, RED, SceneCase, bsdf, flat, material, plane, shown, texture, write_png


class UdimInTheBlend(SceneCase):
    """File > External Data > Pack Resources keeps every tile of a UDIM texture in the .blend."""

    def setUp(self):
        super().setUp()
        self.files = [write_png(os.path.join(self.dir, "src", f"Suit_D.{n}.png"), flat(colour))
                      for n, colour in ((1001, RED), (1002, GREEN))]
        image = bpy.data.images.load(self.files[0])
        image.source = "TILED"
        image.filepath = os.path.join(self.dir, "src", "Suit_D.<UDIM>.png")
        if len(image.tiles) < 2:
            image.tiles.new(1002)
        image.reload()
        image.pack()
        self.assertEqual(sorted(p.tile_number for p in image.packed_files), [1001, 1002])
        self.suit = plane("Suit", material("Suit", D=image))
        self.move_uvs(1)

    def move_uvs(self, tiles):
        for loop in self.suit.data.uv_layers[0].data:
            loop.uv.x += tiles

    def assertPacks(self, colour):
        before = set(bpy.data.images)
        self.pack()
        self.assertColour(shown(self.suit, texture(self.suit.material_slots[0].material, "D")), colour)
        self.assertEqual(len(set(bpy.data.images) - before), 1, "a helper image was left behind")

    def test_the_tile_in_the_blend_is_the_one_that_shows(self):
        write_png(self.files[1], flat(BLUE))        # the file changed later
        self.assertPacks(GREEN)

    def test_the_files_can_be_gone(self):
        for path in self.files:
            os.remove(path)
        self.assertPacks(GREEN)

    def test_a_tile_that_does_not_exist_still_blocks(self):
        self.move_uvs(1)
        self.plan()
        self.assertTrue(any("1003" in p for p in self.problems()), self.problems())


@unittest.skipIf(bpy.app.version < (5, 0, 0), "Blender 4.5 has one working space")
class OtherWorkingSpace(SceneCase):
    """A .blend that works in ACEScg. The atlas textures are sRGB files all the same."""

    def setUp(self):
        super().setUp()
        bpy.ops.wm.set_working_color_space(working_space="ACEScg", convert_colors=False)
        self.wall = plane("Wall", material("Wall", D=self.image("Wall_D", (128, 90, 60))), x=2)

    def tile(self, obj):
        return shown(obj, texture(obj.material_slots[0].material, "D"))

    def test_an_8_bit_texture(self):
        self.pack()
        self.assertColour(self.tile(self.wall), (128, 90, 60), places=0.005)

    def test_a_16_bit_texture(self):
        pixels = np.full((64, 64, 3), (60 * 257, 160 * 257, 70 * 257), np.uint16)
        body = plane("Body", material("Body", D=self.image("Body_D", pixels)))
        self.pack()
        self.assertColour(self.tile(body), (60, 160, 70), places=0.005)

    def test_a_colour_set_on_the_material(self):
        bolt = plane("Bolt", material("Bolt", N=self.image("Bolt_N", (128, 128, 255), "Non-Color")))
        bsdf(bolt.material_slots[0].material).inputs["Base Color"].default_value = (0.4, 0.3, 0.2, 1)
        self.pack()
        want = mathutils.Color((0.4, 0.3, 0.2)).from_scene_linear_to_srgb()
        self.assertColour(self.tile(bolt), [c * 255 for c in want], places=0.005)
