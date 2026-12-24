# SPDX-License-Identifier: GPL-3.0-or-later
"""Transparency: wherever it is stored, it must still be there after Pack."""
import os

import addon_utils
import bpy

from om3d_atlas import maps
from scenes import RED, SceneCase, add_texture, bsdf, flat, material, plane, shown, texture, write_png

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
