# SPDX-License-Identifier: GPL-3.0-or-later
"""Source textures and colours Blender doesn't hold in the usual way."""
import os
import unittest

import bpy
import mathutils
import numpy as np

from scenes import BLUE, GREEN, RED, SceneCase, add_texture, bsdf, flat, material, plane, shown, texture, write_png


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


class ColourSpaceOfTheSource(SceneCase):
    """The values of an 8-bit texture are copied as they are. With another Color Space than the
    atlas texture has, they stand for another colour."""

    def said(self):
        self.plan()
        return [w for w in self.warnings() if "Color Space" in w]

    def test_one_that_differs_gives_a_warning(self):
        normal = self.image("Body_N", (128, 128, 255), "sRGB")
        colour = self.image("Body_D", (128, 90, 60), "Non-Color")
        plane("Body", material("Body", D=colour, N=normal, ORM=self.image("Body_ORM", (255, 128, 0), "Non-Color")))
        said, = self.said()
        self.assertIn("Body_D.png, Body_N.png", said)
        self.assertNotIn("ORM", said)
        colour.colorspace_settings.name = "sRGB"
        normal.colorspace_settings.name = "Non-Color"
        self.assertEqual(self.said(), [])

    def test_a_16_bit_texture_is_converted(self):
        pixels = np.full((64, 64, 3), 30000, np.uint16)
        plane("Body", material("Body", D=self.image("Body_D", pixels, "Non-Color")))
        self.assertEqual(self.said(), [])

    def test_opacity_in_the_alpha_has_no_colour_space(self):
        opacity = self.image("Leaf_OP", (255, 255, 255, 60))
        mat = material("Leaf", D=self.image("Leaf_D", (128, 90, 60)), OP=opacity)
        mat.node_tree.links.new(texture(mat, "OP").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        plane("Leaf", mat)
        self.assertEqual(self.said(), [])


class SmoothnessInTheAlpha(SceneCase):
    """Textures made for Unity keep the smoothness in the alpha of the metallic or the colour map.
    A set without transparency has to keep that alpha, or everything in it turns into a mirror."""

    def crate(self, name, colour, smooth, x=0, metallic=False, into="Roughness"):
        """metallic: the smoothness is in the metallic map, not in the colour map."""
        mat = material(name, D=self.image(name + "_D", (*colour, 255 if metallic else smooth)))
        nt, node = mat.node_tree, texture(mat, "D")
        if metallic:
            node = add_texture(mat, self.image(name + "_MS", (255, 0, 0, smooth), "Non-Color"), "MS")
            split = nt.nodes.new("ShaderNodeSeparateColor")
            nt.links.new(node.outputs["Color"], split.inputs[0])
            nt.links.new(split.outputs[0], bsdf(mat).inputs["Metallic"])
        invert = nt.nodes.new("ShaderNodeInvert")
        nt.links.new(node.outputs["Alpha"], invert.inputs["Color"])
        nt.links.new(invert.outputs[0], bsdf(mat).inputs[into])
        return plane(name, mat, x=x)

    def packed_node(self, obj, label):
        return texture(obj.material_slots[0].material, label)

    def test_every_material_keeps_its_own(self):
        for metallic, label, colours in ((False, "D", (RED, GREEN)), (True, "MS", ((255, 0, 0), (255, 0, 0)))):
            with self.subTest(label=label):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.use_scene()
                crates = [self.crate("A", RED, 64, 0, metallic), self.crate("B", GREEN, 192, 2, metallic)]
                self.pack()
                for obj, colour, smooth in zip(crates, colours, (64, 192)):
                    self.assertColour(shown(obj, self.packed_node(obj, label)), (*colour, smooth))
                if metallic:        # the alpha of the colour map does nothing
                    self.assertEqual(self.packed_node(crates[0], "D").image.depth, 24)

    def test_the_alpha_does_not_darken_the_colour(self):
        """Blender multiplies the colour by the alpha in a node that doesn't use the Alpha output."""
        a = self.crate("A", RED, 64)
        nt = a.material_slots[0].material.node_tree
        spare = add_texture(a.material_slots[0].material, texture(a.material_slots[0].material, "D").image, "alpha")
        nt.links.new(spare.outputs["Alpha"], next(n for n in nt.nodes if n.type == "INVERT").inputs["Color"])
        self.pack()
        self.assertEqual(self.packed_node(a, "D").image.alpha_mode, "CHANNEL_PACKED")
        self.assertColour(shown(a, self.packed_node(a, "alpha")), (*RED, 64))

    def test_a_mask_for_the_base_colour_itself(self):
        a = self.crate("A", RED, 64)
        mat = a.material_slots[0].material
        nt = mat.node_tree
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        node = texture(mat, "D")
        nt.links.new(node.outputs["Color"], next(s for s in mix.inputs if s.type == "RGBA"))
        nt.links.new(node.outputs["Alpha"], mix.inputs[0])
        nt.links.new(next(s for s in mix.outputs if s.type == "RGBA"), bsdf(mat).inputs["Base Color"])
        nt.nodes.remove(next(n for n in nt.nodes if n.type == "INVERT"))
        self.pack()
        self.assertColour(shown(a, self.packed_node(a, "D")), (*RED, 64))

    def test_an_alpha_that_only_the_alpha_input_reads_is_dropped(self):
        a = self.crate("A", RED, 254, into="Alpha")
        self.pack()
        self.assertEqual(self.packed_node(a, "D").image.depth, 24)
