# SPDX-License-Identifier: GPL-3.0-or-later
"""Source textures and colours Blender doesn't hold in the usual way."""
import os

import bpy

from scenes import BLUE, GREEN, RED, SceneCase, flat, material, plane, shown, texture, write_png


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
