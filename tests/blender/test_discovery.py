# SPDX-License-Identifier: GPL-3.0-or-later
"""Which image plays which role in a material, and what Scan notices about it."""
import bpy

from om3d_atlas import maps
from scenes import SceneCase, add_texture, bsdf, flat, material, plane, texture, write_png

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
