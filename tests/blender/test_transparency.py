# SPDX-License-Identifier: GPL-3.0-or-later
"""Transparency: wherever it is stored, it must still be there after Pack."""
import os
from types import SimpleNamespace
from unittest import mock

import addon_utils
import bpy
import numpy as np

import om3d_atlas
from om3d_atlas import imaging, maps, packer
from scenes import (RED, Layout, SceneCase, add_texture, bsdf, flat, material, plane, shown, texture,
                    write_png)

CLEAR, SOLID = (0.25, 0.5), (0.75, 0.5)     # (u, v) on the two halves of a half-clear texture


def half_clear(colour):
    """RGBA pixels, the left half fully transparent."""
    a = flat((*colour, 255))
    a[:, :32, 3] = 0
    return a


class TransparencyCase(SceneCase):
    def alpha(self, obj, where):
        """The alpha *obj*'s atlas material gives at a point of its quad."""
        sock = bsdf(obj.material_slots[0].material).inputs["Alpha"]
        if not sock.is_linked:
            return sock.default_value
        link = sock.links[0]
        self.assertEqual(link.from_node.type, "TEX_IMAGE")
        rgba = shown(obj, link.from_node, *where)
        return float(rgba[3] if link.from_socket.name == "Alpha" else rgba[0])

    def assertTransparent(self, obj):
        self.assertLess(self.alpha(obj, CLEAR), 0.05)
        self.assertGreater(self.alpha(obj, SOLID), 0.95)


class AlphaOutputOfASecondNode(TransparencyCase):
    """Alpha comes from the Alpha output of an image node that isn't the Base Color node."""

    def leaf(self, second):
        mat = material("Leaf", D=self.image("Leaf_D", half_clear((220, 210, 200))))
        node = add_texture(mat, second or texture(mat, "D").image, "second")
        mat.node_tree.links.new(node.outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        return plane("Leaf", mat)

    def check(self, obj):
        self.pack()
        self.assertTrue(self.item("Leaf").masked)
        self.assertAlmostEqual(self.item("Leaf").op_transparent, 50.0, delta=1.0)
        self.assertTransparent(obj)

    def test_the_base_colour_image_in_two_nodes(self):
        obj = self.leaf(None)
        self.check(obj)
        self.assertEqual(self.item("Leaf").roles_raw, "D")
        self.assertFalse(any("not packed" in w for w in self.warnings()), self.warnings())

    def test_every_node_with_a_packed_image_gets_the_atlas(self):
        obj = self.leaf(None)
        self.pack()
        mat = obj.material_slots[0].material
        self.assertEqual(texture(mat, "second").image, texture(mat, "D").image)

    def test_an_opacity_texture_that_keeps_it_in_its_alpha(self):
        self.check(self.leaf(self.image("Leaf_Opacity", half_clear((255, 255, 255)), "Non-Color")))
        self.assertEqual(self.item("Leaf").roles_raw, "D,OP")

    def test_the_order_of_the_map_types_does_not_matter(self):
        obj = self.leaf(None)
        types = maps.defaults()
        found, rest = maps.discover(obj.material_slots[0].material, types[::-1])
        self.assertEqual((list(found), rest), (["D"], []))

    def test_a_leaf_through_fbx(self):
        mat = material("Leaf", D=self.image("Leaf_D", half_clear((220, 210, 200))))
        mat.node_tree.links.new(texture(mat, "D").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        plane("Leaf", mat)
        path = os.path.join(self.dir, "leaf.fbx")
        addon_utils.enable("io_scene_fbx")
        bpy.ops.export_scene.fbx(filepath=path, path_mode="ABSOLUTE")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        addon_utils.enable("io_scene_fbx")
        self.use_scene()
        bpy.ops.import_scene.fbx(filepath=path)
        self.check(next(o for o in bpy.data.objects if o.type == "MESH"))

    def test_an_opacity_map_read_by_colour_still_works(self):
        op = flat((255, 255, 255))
        op[:, :32] = 0
        obj = plane("Leaf", material("Leaf", D=self.image("Leaf_D", RED),
                                     OP=self.image("Leaf_OP", op, "Non-Color")))
        self.check(obj)


class AlphaInAnotherMap(TransparencyCase):
    """Alpha reads the alpha channel of a texture that Pack uses for something else."""

    def leaf(self, wired=True):
        orm = self.image("Leaf_ORM", half_clear((255, 200, 0)), "Non-Color")
        mat = material("Leaf", D=self.image("Leaf_D", RED), ORM=orm)
        if wired:
            mat.node_tree.links.new(texture(mat, "ORM").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        plane("Leaf", mat)
        self.plan()
        return [w for w in self.warnings() if "solid" in w]

    def test_it_gives_a_warning(self):
        said = self.leaf()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Leaf", said[0])

    def test_no_warning_when_alpha_does_not_read_it(self):
        self.assertEqual(self.leaf(wired=False), [])

    def test_no_warning_for_an_opacity_map_or_base_colour_that_is_solid_anyway(self):
        op = self.image("A_OP", (255, 255, 255), "Non-Color")
        plane("A", material("A", D=self.image("A_D", RED), OP=op))
        mat = material("B", D=self.image("B_D", (*RED, 255)))
        mat.node_tree.links.new(texture(mat, "D").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        plane("B", mat, x=2)
        self.plan()
        self.assertEqual([w for w in self.warnings() if "solid" in w], [])


class TransparentBsdf(TransparencyCase):
    """Hair and glass made with a Mix Shader and a Transparent BSDF, the way it was done before
    the Principled BSDF had an Alpha input. Pack doesn't read that."""

    def card(self, name="Hair", factor=None, wired=True, x=0.0, **maps):
        """factor: (image or map label, output) for the Mix Shader, or None for a plain value."""
        mat = material(name, D=self.image(name + "_D", half_clear((200, 180, 60))), **maps)
        nt = mat.node_tree
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
        nt.links.new(bsdf(mat).outputs[0], mix.inputs[2])
        if factor:
            source, output = factor
            node = texture(mat, source) if isinstance(source, str) else add_texture(mat, source)
            nt.links.new(node.outputs[output], mix.inputs[0])
        if wired:
            nt.links.new(mix.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
        return plane(name, mat, x=x)

    def body(self):
        normal = self.image("Body_N", (128, 128, 255), "Non-Color")
        return plane("Body", material("Body", D=self.image("Body_D", RED), N=normal), x=2)

    def said(self):
        self.plan()
        return [w for w in self.warnings() if "Transparent BSDF" in w]

    def check_lost(self):
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Hair", said[0])
        self.assertIn("solid", said[0])

    def test_the_alpha_of_the_colour_texture_comes_out_solid(self):
        card = self.card(factor=("D", "Alpha"))
        self.check_lost()
        self.pack()                                     # and it does
        node = texture(card.material_slots[0].material, "D")
        self.assertEqual(shown(card, node, *CLEAR)[3], 1.0)

    def test_the_same_through_a_second_node_with_that_texture(self):
        mat = self.card().material_slots[0].material
        twin = add_texture(mat, texture(mat, "D").image)
        mix = next(n for n in mat.node_tree.nodes if n.type == "MIX_SHADER")
        mat.node_tree.links.new(twin.outputs["Alpha"], mix.inputs[0])
        self.check_lost()

    def test_a_plain_value_survives_when_the_material_has_a_set_of_its_own(self):
        self.card()
        self.assertEqual(self.said(), [])

    def test_a_plain_value_is_lost_next_to_a_material_with_more_maps(self):
        self.body()
        self.card()
        self.check_lost()

    def test_a_plain_value_spreads_when_the_others_have_fewer_maps(self):
        self.body()
        self.card("Glass", N=self.image("Glass_N", (128, 128, 255), "Non-Color"),
                  ORM=self.image("Glass_ORM", (255, 20, 0), "Non-Color"))
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("all its objects", said[0])
        self.assertIn("Glass", said[0])

    def test_an_opacity_map_is_packed_and_gets_no_warning(self):
        grey = half_clear((255, 255, 255))
        grey[:, :32] = 0
        self.card(factor=(self.image("Hair_OP", grey[..., :3], "Non-Color"), "Color"))
        self.assertEqual(self.said(), [])
        self.assertTrue(self.item("Hair").masked)

    def test_hair_next_to_such_an_opacity_map_is_not_transparent_twice(self):
        # the Mix Shader reads the opacity sheet, which has the hair's alpha in it already
        opacity = self.image("Cape_OP", half_clear((255, 255, 255))[..., 3:], "Non-Color")
        self.card("Cape", factor=(opacity, "Color"), N=self.image("Cape_N", (128, 128, 255), "Non-Color"))
        hair = material("Hair", D=self.image("Hair_D", half_clear((120, 60, 20))))
        hair.node_tree.links.new(texture(hair, "D").outputs["Alpha"], bsdf(hair).inputs["Alpha"])
        hair = plane("Hair", hair, x=2)
        self.pack()
        atlas = hair.material_slots[0].material
        mix = next(n for n in atlas.node_tree.nodes if n.type == "MIX_SHADER")
        self.assertColour(shown(hair, mix.inputs[0].links[0].from_node, *CLEAR)[:3], (0, 0, 0))
        self.assertFalse(bsdf(atlas).inputs["Alpha"].is_linked)
        self.assertEqual(bsdf(atlas).inputs["Alpha"].default_value, 1.0)

    def test_hair_next_to_a_mix_with_the_colour_texture_is_not_transparent_twice(self):
        # the atlas material is a copy of the Leaf, whose Mix Shader reads the base colour's alpha
        self.card("Leaf", factor=("D", "Alpha"), N=self.image("Leaf_N", (128, 128, 255), "Non-Color"))
        hair = material("Hair", D=self.image("Hair_D", half_clear((120, 60, 20))))
        hair.node_tree.links.new(texture(hair, "D").outputs["Alpha"], bsdf(hair).inputs["Alpha"])
        hair = plane("Hair", hair, x=2)
        self.plan()
        for it in self.state.items:
            it.set_name = "Both"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        atlas = hair.material_slots[0].material
        self.assertLess(shown(hair, texture(atlas, "D"), *CLEAR)[3], 0.05)
        self.assertFalse(bsdf(atlas).inputs["Alpha"].is_linked)

    def test_a_transparent_bsdf_that_does_not_reach_the_output_does_not_count(self):
        self.card(factor=("D", "Alpha"), wired=False)
        self.assertEqual(self.said(), [])


class IgnoredOpacityMap(TransparencyCase):
    """An opacity map that is almost solid, or forced opaque, isn't packed. The atlas material
    must not go on reading the old texture, which has nothing to do with the atlas UVs."""

    def cape(self):
        """The most maps, so the atlas material is a copy of this one."""
        grey = half_clear((255, 255, 255))
        grey[:, :32] = 0
        self.op = self.image("Cape_OP", grey[..., :3], "Non-Color")
        mat = material("Cape", D=self.image("Cape_D", RED), OP=self.op,
                       ORM=self.image("Cape_ORM", (255, 200, 0), "Non-Color"))
        return plane("Cape", mat, x=3)

    def pack_with_cape_opaque(self, cape):
        self.plan()
        self.item("Cape").op_mode = "OPAQUE"
        for it in self.state.items:
            it.set_name = "Main"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        mat = cape.material_slots[0].material
        self.assertEqual([n.name for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image == self.op], [])
        return mat

    def test_on_the_alpha_input(self):
        cape = self.cape()
        self.pack_with_cape_opaque(cape)
        self.assertEqual(self.alpha(cape, CLEAR), 1.0)

    def test_on_a_mix_shader(self):
        cape = self.cape()
        nt = cape.material_slots[0].material.node_tree
        shader, mix = bsdf(cape.material_slots[0].material), nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(shader.inputs["Alpha"].links[0].from_socket, mix.inputs[0])
        nt.links.remove(shader.inputs["Alpha"].links[0])
        nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
        nt.links.new(shader.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
        mat = self.pack_with_cape_opaque(cape)
        mix = next(n for n in mat.node_tree.nodes if n.type == "MIX_SHADER")
        self.assertEqual(mix.inputs[0].links[0].from_socket.default_value, 1.0)      # all Principled

    def test_next_to_a_hair_card_that_keeps_its_transparency(self):
        cape = self.cape()
        mat = material("Hair", D=self.image("Hair_D", half_clear((200, 180, 60))))
        mat.node_tree.links.new(texture(mat, "D").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        hair = plane("Hair", mat)
        self.pack_with_cape_opaque(cape)
        self.assertTransparent(hair)
        self.assertEqual(self.alpha(cape, CLEAR), 1.0)


class EvenlyTranslucent(TransparencyCase):
    """A visor that is 60 % opaque all over: no pixel is more see-through than solid."""

    def visor(self, value, in_the_colour=False):
        if in_the_colour:
            mat = material("Visor", D=self.image("Visor_D", (*RED, value)))
            mat.node_tree.links.new(texture(mat, "D").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        else:
            mat = material("Visor", D=self.image("Visor_D", RED), OP=self.image("Visor_OP", [value] * 3, "Non-Color"))
        obj = plane("Visor", mat)
        self.pack()
        return obj

    def test_it_stays_that_way(self):
        for in_the_colour in (False, True):
            with self.subTest(in_the_colour=in_the_colour):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.use_scene()
                obj = self.visor(153, in_the_colour)
                self.assertTrue(self.item("Visor").masked)
                self.assertAlmostEqual(self.item("Visor").op_transparent, 100.0)
                self.assertAlmostEqual(self.alpha(obj, SOLID), 0.6, places=2)
                self.revert("DELETE")

    def test_an_almost_white_map_is_solid(self):
        obj = self.visor(250)                           # noise from a compressed or painted map
        self.assertFalse(self.item("Visor").masked)
        self.assertEqual(self.alpha(obj, SOLID), 1.0)


class UnpluggedOpacityMap(TransparencyCase):
    """An opacity texture left in the node tree without being plugged in. The material doesn't show it."""

    def body(self, **maps):
        self.mat = material("Body", D=self.image("Body_D", half_clear(RED)), **maps)
        add_texture(self.mat, self.image("Body_OP", half_clear((255, 255, 255))[..., 3:], "Non-Color"), "OP")
        return plane("Body", self.mat)

    def cape(self):
        opacity = self.image("Cape_OP", half_clear((255, 255, 255))[..., 3:], "Non-Color")
        return plane("Cape", material("Cape", D=self.image("Cape_D", RED), OP=opacity), x=2)

    def test_the_material_stays_solid(self):
        body, cape = self.body(N=self.image("Body_N", (128, 128, 255), "Non-Color")), self.cape()
        self.pack()
        self.assertFalse(self.item("Body").masked)
        self.assertEqual(self.item("Body").op_note, "OP map ignored: not plugged in")
        self.assertNotEqual(self.item("Body").set_name, self.item("Cape").set_name)
        self.assertEqual(self.alpha(body, CLEAR), 1.0)
        self.assertTransparent(cape)

    def test_set_to_masked_it_is_packed(self):
        body, _cape = self.body(), self.cape()
        self.plan()
        self.item("Body").op_mode = "MASKED"
        self.assertTrue(self.item("Body").masked)
        self.pack()
        self.assertEqual(self.item("Body").roles, "D,OP")
        self.assertTransparent(body)

    def test_the_alpha_of_the_colour_texture_counts_instead(self):
        for mode in ("AUTO", "MASKED"):
            with self.subTest(opacity=mode):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.use_scene()
                body = self.body()
                texture(self.mat, "OP").image = self.image("Solid_OP", (255, 255, 255), "Non-Color")
                self.mat.node_tree.links.new(texture(self.mat, "D").outputs["Alpha"], bsdf(self.mat).inputs["Alpha"])
                self.plan()
                self.item("Body").op_mode = mode
                self.pack()
                self.assertTrue(self.item("Body").masked)
                self.assertEqual(self.item("Body").roles, "D")
                self.assertTransparent(body)
                self.revert("DELETE")

    def test_an_alpha_from_another_map_is_still_reported(self):
        self.body(ORM=self.image("Body_ORM", half_clear((255, 200, 0)), "Non-Color"))
        self.mat.node_tree.links.new(texture(self.mat, "ORM").outputs["Alpha"], bsdf(self.mat).inputs["Alpha"])
        self.plan()
        self.assertTrue(any("comes out solid" in w for w in self.warnings()), self.warnings())


class RenamedOpacityMap(TransparencyCase):
    """In the preferences the opacity map is called A instead of OP, as some studios do."""

    def setUp(self):
        super().setUp()
        types = maps.defaults()
        next(t for t in types if t.key == "OP").key = "A"
        patch = mock.patch.object(packer, "map_types", lambda context: types)
        patch.start()
        self.addCleanup(patch.stop)

    def leaf(self, mode="AUTO"):
        grey = half_clear((255, 255, 255))
        grey[:, :32] = 0
        mat = material("Leaf", D=self.image("Leaf_D", RED), OP=self.image("Leaf_OP", grey[..., :3], "Non-Color"))
        obj = plane("Leaf", mat)
        self.plan()
        self.item("Leaf").op_mode = mode
        return obj

    def test_a_leaf_stays_transparent(self):
        obj = self.leaf()
        self.assertTrue(self.item("Leaf").masked)
        self.assertAlmostEqual(self.item("Leaf").op_transparent, 50.0, delta=1.0)
        self.pack()
        self.assertTransparent(obj)
        self.assertEqual(sorted(os.listdir(self.out)), ["T_Knight_Masked_A.tga", "T_Knight_Masked_D.tga"])

    def test_forced_opaque_it_is_left_out(self):
        obj = self.leaf("OPAQUE")
        self.pack()
        self.assertEqual(self.alpha(obj, CLEAR), 1.0)
        self.assertEqual(os.listdir(self.out), ["T_Knight_Main_D.tga"])

    def test_an_alpha_that_comes_from_another_map_is_reported(self):
        orm = self.image("Leaf_ORM", half_clear((255, 200, 0)), "Non-Color")
        mat = material("Leaf", D=self.image("Leaf_D", RED), ORM=orm)
        mat.node_tree.links.new(texture(mat, "ORM").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        plane("Leaf", mat)
        self.plan()
        self.assertTrue(any("comes out solid" in w for w in self.warnings()), self.warnings())

    def test_the_names_in_step_3_come_from_the_table(self):
        self.leaf()
        packer.map_types(None)[0].key = "Col"
        shown_text = Layout()
        step = SimpleNamespace(gate=lambda context: (shown_text, self.state, True))
        om3d_atlas.OM3D_PT_atlas_3_name.draw(step, bpy.context)
        self.assertIn("T_Knight_Masked_Col.tga", shown_text.text)


class HairNextToACape(TransparencyCase):
    """One masked set holds alpha stored in Base Color and a separate opacity map."""

    def setUp(self):
        super().setUp()
        hair = material("Hair", D=self.image("Hair_D", half_clear((120, 60, 20))))
        hair.node_tree.links.new(texture(hair, "D").outputs["Alpha"], bsdf(hair).inputs["Alpha"])
        op = flat((255, 255, 255))
        op[:, 32:] = 0          # the other half, so the two can't be mixed up
        cape = material("Cape", D=self.image("Cape_D", RED), OP=self.image("Cape_OP", op, "Non-Color"))
        self.hair, self.cape = plane("Hair", hair), plane("Cape", cape, x=2)

    def test_both_stay_transparent(self):
        self.pack()
        self.assertEqual(self.item("Hair").set_name, self.item("Cape").set_name)
        self.assertTransparent(self.hair)
        self.assertLess(self.alpha(self.cape, SOLID), 0.05)
        self.assertGreater(self.alpha(self.cape, CLEAR), 0.95)

    def test_both_stay_transparent_when_the_alpha_comes_from_a_second_node(self):
        mat = self.hair.material_slots[0].material
        second = add_texture(mat, texture(mat, "D").image)
        mat.node_tree.links.new(second.outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        self.test_both_stay_transparent()

    def test_the_colour_of_the_hair_does_not_get_darker(self):
        # Blender multiplies a colour by its alpha when only the Color output is used. The
        # opacity sheet has the alpha now, so the colour sheet does without
        self.pack()
        node = texture(self.hair.material_slots[0].material, "D")
        self.assertFalse(node.outputs["Alpha"].is_linked)
        self.assertColour(shown(self.hair, node, *CLEAR), (120, 60, 20, 255))
        self.revert()
        self.item("Cape").exclude = True
        self.pack()
        node = texture(self.hair.material_slots[0].material, "D")
        self.assertTrue(node.outputs["Alpha"].is_linked)
        self.assertColour(shown(self.hair, node, *CLEAR), (120, 60, 20, 0))

    def test_it_is_not_transparent_twice_next_to_a_mix_with_the_colour_texture(self):
        # the atlas material is a copy of the Leaf: its Mix Shader reads the base colour's alpha,
        # and the opacity sheet of the Cape goes to the Alpha input
        leaf = self.hair.material_slots[0].material.copy()
        leaf.name, nt = "Leaf", leaf.node_tree
        shader, mix = bsdf(leaf), nt.nodes.new("ShaderNodeMixShader")
        nt.links.remove(shader.inputs["Alpha"].links[0])
        nt.links.new(texture(leaf, "D").outputs["Alpha"], mix.inputs[0])
        nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
        nt.links.new(shader.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
        add_texture(leaf, self.image("Leaf_N", (128, 128, 255), "Non-Color"))        # the most maps
        add_texture(leaf, self.image("Leaf_ORM", (255, 128, 0), "Non-Color"))
        plane("Leaf", leaf, x=4)
        self.plan()
        for it in self.state.items:
            it.set_name = "Both"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        atlas = self.hair.material_slots[0].material
        self.assertTransparent(self.hair)
        self.assertEqual(shown(self.hair, texture(atlas, "D"), *CLEAR)[3], 1.0)

    def test_both_stay_transparent_when_the_template_has_its_opacity_map_unplugged(self):
        leaf = material("Leaf", D=self.image("Leaf_D", RED), N=self.image("Leaf_N", (128, 128, 255), "Non-Color"),
                        ORM=self.image("Leaf_ORM", (255, 200, 0), "Non-Color"))
        add_texture(leaf, texture(self.cape.material_slots[0].material, "OP").image, "OP")
        leaf = plane("Leaf", leaf, x=4)
        self.plan()
        for it in self.state.items:
            it.set_name = "Both"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertTransparent(self.hair)
        self.assertLess(self.alpha(self.cape, SOLID), 0.05)
        self.assertGreater(self.alpha(leaf, SOLID), 0.95)       # as it was

    def test_a_card_forced_opaque_stays_solid(self):
        self.plan()
        self.item("Hair").op_mode = "OPAQUE"
        for it in self.state.items:
            it.set_name = "Both"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertGreater(self.alpha(self.hair, CLEAR), 0.95)


class EditedOpacityMap(TransparencyCase):
    def test_a_map_that_was_edited_and_reloaded_is_read_again(self):
        op = self.image("Leaf_OP", (255, 255, 255), "Non-Color")
        leaf = plane("Leaf", material("Leaf", D=self.image("Leaf_D", RED), OP=op))
        self.plan()
        self.assertFalse(self.item("Leaf").masked)
        pixels = flat((255, 255, 255))
        pixels[:, :32] = 0
        write_png(bpy.path.abspath(op.filepath), pixels)
        op.reload()
        bpy.ops.om3d.atlas_scan()
        self.assertAlmostEqual(self.item("Leaf").op_transparent, 50.0, delta=1.0)
        self.pack()
        self.assertTransparent(leaf)


class PackedAgainWhileItIsOpen(TransparencyCase):
    """The atlas texture of the first Pack is still open in an Image Editor, so the next Pack uses
    that image again. Whether the first one had an alpha must not matter."""

    def pack_twice(self, first, then):
        """first, then: whether the hair's Alpha is plugged in."""
        mat = material("Hair", D=self.image("Hair_D", half_clear((200, 180, 60))))
        nt, sock = mat.node_tree, bsdf(mat).inputs["Alpha"]
        self.hair = plane("Hair", mat)
        for wired in (first, then):
            if wired:
                nt.links.new(texture(mat, "D").outputs["Alpha"], sock)
            elif sock.is_linked:
                nt.links.remove(sock.links[0])
            bpy.ops.om3d.atlas_scan()
            self.item("Hair").set_name = "Main"         # Scan keeps it, so both write the same file
            self.assertEqual(self.item("Hair").masked, wired)
            self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
            atlas = texture(self.hair.material_slots[0].material, "D").image
            if wired is first:
                editor = next(a.spaces.active for s in bpy.data.screens for a in s.areas
                              if a.type == "IMAGE_EDITOR")
                editor.image = atlas
                atlas.use_extra_user = True             # done by the editor itself when there is a window
                self.revert("KEEP")
        self.assertEqual(editor.image, atlas)           # still the one that is open
        self.assertEqual([i.name for i in bpy.data.images if i.name.startswith("T_")], ["T_Knight_Main_D"])
        return bpy.data.images.load(os.path.join(self.out, "T_Knight_Main_D.tga"), check_existing=False)

    def test_hair_that_is_transparent_now(self):
        on_disk = self.pack_twice(False, True)
        self.assertEqual(on_disk.depth, 32)
        self.assertTransparent(self.hair)

    def test_hair_that_is_solid_now(self):
        self.assertEqual(self.pack_twice(True, False).depth, 24)


class ChangedSetting(TransparencyCase):
    """Large opacity maps take a while to read, so only Scan, Pack and Revert do it."""

    def leaf(self, pixels):
        """Saved in a project of its own, scanned, with the same names every time."""
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.use_scene()
        folder = os.path.join(self.dir, f"project{len(os.listdir(self.dir))}")
        path = write_png(os.path.join(folder, "Leaf_OP.png"), pixels)
        blend = os.path.join(folder, "leaf.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        op = bpy.data.images.load(path)
        op.filepath = "//Leaf_OP.png"
        plane("Leaf", material("Leaf", OP=op))
        self.plan()
        bpy.ops.wm.save_mainfile()
        return blend

    def test_it_does_not_read_the_textures_again(self):
        self.leaf(half_clear((255, 255, 255))[..., 3:])
        with mock.patch.object(imaging, "load_source", wraps=imaging.load_source) as read:
            self.item("Leaf").op_mode = "OPAQUE"
            self.assertFalse(self.item("Leaf").masked)
            self.item("Leaf").op_mode = "AUTO"
            self.state.include_hidden = True
            self.assertTrue(self.item("Leaf").masked)
            self.assertEqual(read.call_count, 0)
            bpy.ops.om3d.atlas_scan()
            self.assertEqual(read.call_count, 1)

    def test_it_does_not_take_another_project_for_this_one(self):
        clear, solid = self.leaf(half_clear((255, 255, 255))[..., 3:]), self.leaf(flat((255,)))
        bpy.ops.wm.open_mainfile(filepath=solid)
        bpy.ops.om3d.atlas_scan()
        bpy.ops.wm.open_mainfile(filepath=clear)
        self.state = bpy.context.scene.om3d_atlas
        self.state.include_hidden = True
        self.assertAlmostEqual(self.item("Leaf").op_transparent, 50.0, delta=1.0)


class SixteenBitWithAlpha(TransparencyCase):
    """Blender multiplies the colour of a 16-bit texture by its alpha when it loads one."""

    HAIR = (0.8, 0.6, 0.4)

    def file(self, name, dtype=np.uint16, colour=HAIR):
        """Half transparent on the left, fully transparent on the right, one colour all over."""
        a = np.empty((64, 64, 4))
        a[:] = (*colour, 0.5)
        a[:, 32:, 3] = 0
        return write_png(os.path.join(self.dir, "src", name + ".png"),
                         np.round(a * np.iinfo(dtype).max).astype(dtype))

    def check(self, image, tile=(0, 0), clear=HAIR):
        """What goes into the sheet for the two halves of the image."""
        self.assertEqual(image.size[:], (64, 64))
        a, channels = imaging.load_source(image, tile, as_srgb=True)
        self.assertEqual(channels, 4)
        np.testing.assert_allclose(a[32, 16], (*self.HAIR, 0.5), atol=0.01)
        np.testing.assert_allclose(a[32, 48], (*clear, 0.0), atol=0.01)

    def test_the_colour_is_the_one_in_the_file(self):
        for dtype in (np.uint8, np.uint16):
            for mode in ("STRAIGHT", "CHANNEL_PACKED"):
                with self.subTest(dtype=dtype.__name__, mode=mode):
                    image = bpy.data.images.load(self.file(dtype.__name__, dtype))
                    image.alpha_mode = mode
                    self.check(image)
                    self.assertEqual(image.alpha_mode, mode)
        self.assertEqual(len(bpy.data.images), 4, "a helper image was left behind")

    def test_an_image_packed_in_the_blend(self):
        image = bpy.data.images.load(self.file("packed"))
        image.pack()
        os.remove(image.filepath)
        self.check(image)

    def test_a_udim_tile(self):
        self.file("Hair_D.1002")
        image = bpy.data.images.load(self.file("Hair_D.1001"))
        image.source = "TILED"
        image.filepath = os.path.join(self.dir, "src", "Hair_D.<UDIM>.png")
        self.check(image, tile=(1, 0))

    def test_an_image_that_was_edited_in_blender(self):
        # it can't be read again, and the colour where alpha is 0 is gone
        image = bpy.data.images.load(self.file("edited"))
        image.pixels[0] = 0.0
        self.assertTrue(image.is_dirty)
        self.check(image, clear=(0, 0, 0))

    def test_an_image_whose_file_is_gone(self):
        image = bpy.data.images.load(self.file("gone"))
        image.pixels[0]             # Blender still holds it
        os.remove(image.filepath)
        self.check(image, clear=(0, 0, 0))

    def test_a_premultiplied_file(self):
        image = bpy.data.images.load(self.file("premul", colour=[c / 2 for c in self.HAIR]))
        image.alpha_mode = "PREMUL"
        self.check(image, clear=[c / 2 for c in self.HAIR])

    def test_a_hair_card_through_pack(self):
        mat = material("Hair", D=bpy.data.images.load(self.file("Hair_D")))
        mat.node_tree.links.new(texture(mat, "D").outputs["Alpha"], bsdf(mat).inputs["Alpha"])
        card = plane("Hair", mat)
        self.pack()
        node = texture(card.material_slots[0].material, "D")
        for u, alpha in ((0.25, 0.5), (0.75, 0.0)):
            np.testing.assert_allclose(shown(card, node, u), (*self.HAIR, alpha), atol=0.01)
