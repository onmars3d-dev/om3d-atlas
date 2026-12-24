# SPDX-License-Identifier: GPL-3.0-or-later
"""Materials that set a colour or roughness by value instead of with a texture."""
import bpy

from scenes import SceneCase, bsdf, material, plane, shown, texture

FLAT_NORMAL = (128, 128, 255)


class UntexturedValues(SceneCase):
    """A red metal bolt with only a normal map, in a set with a fully textured wall."""

    def setUp(self):
        super().setUp()
        self.bolt = material("Bolt", N=self.image("Bolt_N", FLAT_NORMAL, "Non-Color"))
        shader = bsdf(self.bolt)
        shader.inputs["Base Color"].default_value = (0.8, 0.05, 0.05, 1)
        shader.inputs["Roughness"].default_value = 0.2
        shader.inputs["Metallic"].default_value = 1.0
        self.obj = plane("Bolt", self.bolt)

    def wall(self, **maps):
        mat = material("Wall", D=self.image("Wall_D", (128, 128, 128)),
                       N=self.image("Wall_N", FLAT_NORMAL, "Non-Color"), **maps)
        return plane("Wall", mat, x=2)

    def tile(self, label):
        """What the bolt shows of an atlas map."""
        return shown(self.obj, texture(self.obj.material_slots[0].material, label))

    def test_colour_roughness_and_metallic_are_written_into_the_tile(self):
        self.wall(ORM=self.image("Wall_ORM", (255, 200, 0), "Non-Color"))
        self.pack()
        self.assertColour(self.tile("D"), (231, 63, 63))        # 0.8, 0.05, 0.05 as sRGB
        self.assertColour(self.tile("ORM"), (255, 51, 255))
        self.assertColour(self.tile("N"), FLAT_NORMAL)

    def test_emission_is_black_while_its_strength_is_zero(self):
        self.wall(E=self.image("Wall_E", (255, 255, 255)))
        bsdf(self.bolt).inputs["Emission Color"].default_value = (1, 1, 1, 1)
        bsdf(self.bolt).inputs["Emission Strength"].default_value = 0
        self.pack()
        self.assertColour(self.tile("E"), (0, 0, 0))

    def test_emission_that_is_on_is_written(self):
        self.wall(E=self.image("Wall_E", (255, 255, 255)))
        bsdf(self.bolt).inputs["Emission Color"].default_value = (0, 1, 0, 1)
        bsdf(self.bolt).inputs["Emission Strength"].default_value = 1
        self.pack()
        self.assertColour(self.tile("E"), (0, 255, 0))

    def test_an_alpha_value_is_written_into_the_opacity_tile(self):
        op = self.image("Wall_OP", (0, 0, 0), "Non-Color")
        self.wall(OP=op)
        bsdf(self.bolt).inputs["Alpha"].default_value = 0.4
        bpy.ops.om3d.atlas_scan()
        for it in self.state.items:
            it.set_name = "Both"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertColour(self.tile("OP"), (102, 102, 102))

    def test_a_value_made_by_nodes_gives_a_warning(self):
        self.wall(ORM=self.image("Wall_ORM", (255, 200, 0), "Non-Color"))
        nt = self.bolt.node_tree
        noise = nt.nodes.new("ShaderNodeTexNoise")
        nt.links.new(noise.outputs[0], bsdf(self.bolt).inputs["Roughness"])
        self.plan()
        self.assertTrue(any("Bolt: Roughness/Metallic comes from nodes" in w for w in self.warnings()),
                        self.warnings())
        self.pack()
        self.assertColour(self.tile("ORM"), (255, 128, 255))    # Fill for what can't be read

    def test_a_normal_map_node_without_a_texture_gives_no_warning(self):
        # Blender's FBX import puts one with strength 0 on every material that has no normal map
        self.wall()
        nt = self.bolt.node_tree
        node = next(n for n in nt.nodes if n.type == "NORMAL_MAP")
        picture = texture(self.bolt, "N")
        picture.image = self.image("Bolt_D", (128, 128, 128))
        nt.links.remove(node.inputs["Color"].links[0])
        nt.links.new(picture.outputs[0], bsdf(self.bolt).inputs["Base Color"])
        for strength in (0.0, 1.0):
            node.inputs["Strength"].default_value = strength
            self.plan()
            self.assertEqual(self.item("Bolt").roles, "D")
            self.assertEqual([w for w in self.warnings() if "Normal" in w], [], strength)
        self.pack()
        self.assertColour(self.tile("N"), FLAT_NORMAL)
        self.revert()
        node.inputs["Color"].default_value = (0.8, 0.5, 0.9, 1)     # leans to one side: Pack can't read that
        self.plan()
        self.assertTrue(any("Bolt: Normal comes from nodes" in w for w in self.warnings()), self.warnings())

    def test_values_that_differ_and_have_no_texture_in_the_set_give_a_warning(self):
        self.wall()
        self.plan()
        self.assertEqual(self.item("Bolt").set_name, self.item("Wall").set_name)
        said = [w for w in self.warnings() if "Roughness/Metallic" in w]
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Wall", said[0])                          # the material whose values are used

    def test_equal_values_give_no_warning(self):
        self.wall()
        for name in ("Roughness", "Metallic"):
            bsdf(self.bolt).inputs[name].default_value = (
                bsdf(bpy.data.materials["Wall"]).inputs[name].default_value)
        self.plan()
        self.assertFalse([w for w in self.warnings() if "Roughness" in w or "Emission" in w], self.warnings())

    def test_an_alpha_value_that_will_be_lost_gives_a_warning(self):
        self.wall()
        bsdf(self.bolt).inputs["Alpha"].default_value = 0.4
        self.plan()
        self.assertTrue(any("Bolt" in w and "solid" in w for w in self.warnings()), self.warnings())
