# SPDX-License-Identifier: GPL-3.0-or-later
"""Packing one collection instead of the whole scene."""
import bpy

import om3d_atlas as addon
from om3d_atlas import packer, record
from scenes import BLUE, GREEN, RED, SceneCase, material, plane, shown, texture


class OneCollection(SceneCase):
    """A hero, with the belt in a collection of its own inside it, and a scene around them."""

    def setUp(self):
        super().setUp()
        self.skin = material("Skin", D=self.image("Skin_D", RED))
        self.hero = self.collection("Hero", bpy.context.scene.collection)
        self.body = plane("Body", self.skin)
        self.belt = plane("Belt", material("Belt", D=self.image("Belt_D", GREEN)), x=2)
        self.rock = plane("Rock", self.skin, x=4)       # not in it, but with a material of the hero
        self.prop = plane("Prop", material("Prop", D=self.image("Prop_D", BLUE)), x=6)
        self.move(self.body, self.hero)
        self.move(self.belt, self.collection("Gear", self.hero))

    def collection(self, name, parent):
        new = bpy.data.collections.new(name)
        parent.children.link(new)
        return new

    def move(self, obj, collection):
        for old in obj.users_collection:
            old.objects.unlink(obj)
        collection.objects.link(obj)

    def packed(self):
        return sorted(o.name for o in record.packed_objects())

    def materials(self):
        return [it.name for it in self.state.items]

    def test_empty_means_the_whole_scene(self):
        self.pack()
        self.assertEqual(self.packed(), ["Belt", "Body", "Prop", "Rock"])

    def test_only_its_objects_are_packed_and_reverted(self):
        self.state.collection = self.hero
        self.pack()
        self.assertEqual(self.materials(), ["Belt", "Skin"])
        self.assertEqual(self.packed(), ["Belt", "Body"])
        for obj, colour in ((self.body, RED), (self.belt, GREEN)):
            self.assertColour(shown(obj, texture(obj.material_slots[0].material, "D")), colour)
        self.assertEqual(self.rock.material_slots[0].material, self.skin)
        self.assertEqual(self.rock.data.uv_layers.keys(), ["UVMap"])
        self.revert()
        self.assertEqual(self.body.material_slots[0].material, self.skin)
        self.assertEqual(self.body.data.uv_layers.keys(), ["UVMap"])
        self.assertEqual(self.packed(), [])

    def test_the_density_is_that_of_its_objects(self):
        self.rock.scale = 10, 10, 10
        bpy.context.view_layer.update()
        self.plan()
        self.assertEqual(self.item("Skin").worst_obj, "Rock")
        self.state.collection = self.hero
        self.assertEqual((self.item("Skin").worst_obj, self.item("Skin").object_count), ("Body", 1))

    def test_picking_one_scans_again_and_keeps_the_plan(self):
        self.plan()
        self.item("Skin").set_name = "Hero"
        self.state.collection = self.hero
        self.assertEqual({it.name: it.set_name for it in self.state.items}, {"Belt": "Main", "Skin": "Hero"})
        self.state.collection = None
        self.assertEqual(self.materials(), ["Belt", "Prop", "Skin"])

    def test_an_object_elsewhere_that_shares_a_mesh_is_packed_too(self):
        twin = bpy.data.objects.new("Twin", self.body.data)
        bpy.context.scene.collection.objects.link(twin)
        self.state.collection = self.hero
        self.pack()
        self.assertEqual(self.packed(), ["Belt", "Body", "Twin"])
        self.assertColour(shown(twin, texture(twin.material_slots[0].material, "D")), RED)
        self.revert()
        self.assertEqual(twin.material_slots[0].material, self.skin)
        # with a material of its own it can't follow the UVs of the mesh
        twin.material_slots[0].link = "OBJECT"
        twin.material_slots[0].material = self.prop.material_slots[0].material
        self.assertTrue(any("Body" in p and "Twin" in p for p in self.problems()), self.problems())

    def test_show_only_packed_objects_hides_the_rest(self):
        self.state.collection = self.hero
        self.plan()
        self.state.isolate = True
        hidden = [o.name for o in (self.body, self.belt, self.rock, self.prop) if o.hide_get()]
        self.assertEqual(hidden, ["Rock", "Prop"])
        self.state.isolate = False
        self.assertFalse(self.rock.hide_get())

    def test_preview_colors_shows_the_rest_grey(self):
        self.state.collection = self.hero
        self.plan()
        for when in ("before Pack", "after Pack"):
            with self.subTest(when):
                self.assertEqual(packer.preview_colors(bpy.context), 2)
                for obj, grey in ((self.body, False), (self.belt, False), (self.rock, True), (self.prop, True)):
                    is_grey = all(abs(a - b) < 1e-4 for a, b in zip(obj.color, packer.OTHER))
                    self.assertEqual(is_grey, grey, obj.name)
                packer.preview_restore(bpy.context)
            if when == "before Pack":
                self.pack()

    def test_when_it_is_deleted_pack_does_not_take_the_whole_scene(self):
        self.state.collection = self.hero
        self.plan()
        self.assertEqual(self.problems(), [])
        for obj in (self.body, self.belt):
            self.move(obj, bpy.context.scene.collection)
        bpy.data.collections.remove(self.hero)
        self.assertIsNone(self.state.collection)
        with self.assertRaisesRegex(RuntimeError, "Prop: no set"):
            bpy.ops.om3d.atlas_pack()

    def test_only_the_collections_of_this_scene_are_offered(self):
        other = bpy.data.scenes.new("Other")
        elsewhere = self.collection("Elsewhere", other.collection)
        offered = [c.name for c in bpy.data.collections if addon._in_this_scene(self.state, c)]
        self.assertEqual(sorted(offered), ["Gear", "Hero"])
        self.assertTrue(addon._in_this_scene(other.om3d_atlas, elsewhere))
