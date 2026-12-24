# SPDX-License-Identifier: GPL-3.0-or-later
"""Objects that share a packed mesh but that the current view layer doesn't show."""
import bpy

from om3d_atlas import record
from scenes import GREEN, RED, SceneCase, material, plane


class SharedMeshElsewhere(SceneCase):
    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.twin = bpy.data.objects.new("Twin", self.body.data)

    def put_in_excluded_collection(self):
        hidden = bpy.data.collections.new("Hidden")
        bpy.context.scene.collection.children.link(hidden)
        hidden.objects.link(self.twin)
        bpy.context.view_layer.layer_collection.children["Hidden"].exclude = True

    def put_in_other_scene(self):
        bpy.data.scenes.new("Two").collection.objects.link(self.twin)

    def give_own_material(self):
        slot = self.twin.material_slots[0]
        slot.link = "OBJECT"
        slot.material = material("Alt", D=self.image("Alt_D", GREEN))

    def check_blocked(self):
        self.give_own_material()
        self.plan()
        said = [p for p in self.problems() if "shared" in p]
        self.assertEqual(len(said), 1, self.problems())
        self.assertIn("Body", said[0])
        self.assertIn("Twin", said[0])
        with self.assertRaises(RuntimeError):
            bpy.ops.om3d.atlas_pack()
        self.assertEqual([l.name for l in self.body.data.uv_layers], ["UVMap"])

    def test_own_material_in_an_excluded_collection_blocks_pack(self):
        self.put_in_excluded_collection()
        self.check_blocked()

    def test_own_material_in_another_scene_blocks_pack(self):
        self.put_in_other_scene()
        self.check_blocked()

    def test_the_same_material_in_another_scene_packs_and_reverts(self):
        self.put_in_other_scene()
        slot = self.twin.material_slots[0]      # same material, but in the object's own slot
        slot.link = "OBJECT"
        slot.material = self.body.material_slots[0].material
        self.pack()
        self.assertEqual(sorted(o.name for o in record.packed_objects()), ["Body", "Twin"])
        self.assertTrue(record.is_atlas_material(slot.material))
        self.revert()
        self.assertEqual((slot.link, slot.material.name), ("OBJECT", "Body"))

    def test_an_object_that_is_in_no_scene_does_not_block(self):
        self.give_own_material()
        self.pack()
