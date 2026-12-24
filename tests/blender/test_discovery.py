# SPDX-License-Identifier: GPL-3.0-or-later
"""Which image plays which role in a material, and what Scan notices about it."""
import bpy

from om3d_atlas import maps
from scenes import SceneCase, add_texture, bsdf, material, plane, texture

GREY = (128, 128, 128)


class HeightThroughBump(SceneCase):
    def rock(self, normal_map):
        """A rock with a height texture on a Bump node, in front of a normal map if asked."""
        self.mat = material("Rock", D=self.image("Rock_D", GREY),
                            N=self.image("Rock_N", (200, 128, 230), "Non-Color") if normal_map else None)
        nt, normal = self.mat.node_tree, bsdf(self.mat).inputs["Normal"]
        bump = nt.nodes.new("ShaderNodeBump")
        if normal_map:
            nt.links.new(normal.links[0].from_socket, bump.inputs["Normal"])
        height = add_texture(self.mat, self.image("Rock_Height", GREY, "Non-Color"), "height")
        nt.links.new(height.outputs[0], bump.inputs["Height"])
        nt.links.new(bump.outputs[0], normal)
        found, rest = maps.discover(self.mat, maps.defaults())
        return {k: n.image.name for k, n in found.items()}, [n.image.name for n in rest]

    def test_a_height_texture_is_not_a_normal_map(self):
        self.assertEqual(self.rock(False), ({"D": "Rock_D.png"}, ["Rock_Height.png"]))

    def test_a_normal_map_behind_the_bump_is_found(self):
        self.assertEqual(self.rock(True), ({"D": "Rock_D.png", "N": "Rock_N.png"}, ["Rock_Height.png"]))

    def test_the_height_texture_is_reported_as_not_packed(self):
        self.rock(False)
        plane("Rock", self.mat)
        self.plan()
        self.assertTrue(any("not packed" in w and "Rock_Height" in w for w in self.warnings()), self.warnings())


class SeparateRoughness(SceneCase):
    """Roughness as its own texture isn't a map type Pack knows."""

    def part(self, name, x, rough=True, wired=True):
        mat = material(name, D=self.image(name + "_D", GREY))
        if rough:
            node = add_texture(mat, self.image(name + "_Rough", GREY, "Non-Color"), "rough")
            if wired:
                mat.node_tree.links.new(node.outputs[0], bsdf(mat).inputs["Roughness"])
        return plane(name, mat, x=x)

    def said(self):
        self.plan()
        self.assertEqual(self.problems(), [])
        return [w for w in self.warnings() if "will look wrong" in w]

    def test_the_warning_names_the_texture_every_object_will_get(self):
        self.part("A", 0)
        self.part("B", 2)
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        for word in ("Set Main", "all its objects", "A_Rough.png"):
            self.assertIn(word, said[0])
        self.assertNotIn("B_Rough", said[0])
        self.pack()         # and that is what happens
        self.assertEqual(texture(bpy.data.objects["B"].material_slots[0].material, "rough").image.name,
                         "A_Rough.png")

    def test_a_texture_that_is_dropped_is_named(self):
        self.part("A", 0, rough=False)
        self.part("B", 2)
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("B loses B_Rough.png", said[0])

    def test_a_texture_that_nothing_uses_does_no_harm(self):
        self.part("A", 0, wired=False)
        self.part("B", 2, rough=False)
        self.assertEqual(self.said(), [])
        self.assertTrue(any("not packed" in w for w in self.warnings()))
