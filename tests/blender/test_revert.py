# SPDX-License-Identifier: GPL-3.0-or-later
"""What Revert cleans up in the .blend and on disk, and what it leaves alone."""
import os

import bpy
import numpy as np

from om3d_atlas import layout, record
from scenes import GREEN, RED, SceneCase, material, plane, texture


class AtlasImagesInTheBlend(SceneCase):
    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.plan()

    def atlas_images(self):
        return [i.name for i in bpy.data.images if i.name.startswith("T_")]

    def test_they_go_when_the_set_name_has_a_comma(self):
        self.item("Body").set_name = "Head, Hands"
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertEqual(self.atlas_images(), ["T_Knight_Head, Hands_D"])
        self.revert("MOVE")
        self.assertEqual(self.atlas_images(), [])
        self.assertEqual(os.listdir(self.out), ["_reverted"])

    def test_one_that_the_artist_put_to_use_stays(self):
        self.pack()
        image = texture(self.body.material_slots[0].material, "D").image
        plane("Wall", material("Wall", D=image), x=2)
        self.revert("MOVE")
        self.assertEqual(self.atlas_images(), ["T_Knight_Main_D"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "T_Knight_Main_D.tga")))

    def test_a_linked_one_stays(self):
        self.pack()
        linked, = self.link("images", texture(self.body.material_slots[0].material, "D").image)
        self.assertEqual(linked.users, 0)
        plane("Body", material("Body", D=self.image("Body_D", GREEN)))
        self.state.prefix = "Hero"
        self.pack()
        self.revert()
        self.assertEqual([i for i in bpy.data.images if i.library], [linked])


class OpenInAnImageEditor(SceneCase):
    """Blender counts an image that is open in an editor as used. Revert shouldn't."""

    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.pack()
        self.atlas = texture(self.body.material_slots[0].material, "D").image
        self.editor = next(a.spaces.active for s in bpy.data.screens for a in s.areas if a.type == "IMAGE_EDITOR")

    def show(self, image):
        self.editor.image = image
        image.use_extra_user = True         # done by the editor itself when there is a window
        self.assertGreater(image.users, 0)

    def test_the_atlas_texture_moves_and_the_editor_is_empty(self):
        self.show(self.atlas)
        self.revert("MOVE")
        self.assertEqual(os.listdir(self.out), ["_reverted"])
        self.assertIsNone(self.editor.image)

    def test_one_with_painting_that_is_not_saved_stays(self):
        self.show(self.atlas)
        self.atlas.pixels[0] = 0.25
        self.assertTrue(self.atlas.is_dirty)
        self.revert("MOVE")
        self.assertEqual(self.editor.image, self.atlas)
        self.assertAlmostEqual(self.atlas.pixels[0], 0.25, places=2)
        self.assertEqual(os.listdir(self.out), ["T_Knight_Main_D.tga"])

    def test_with_keep_it_stays_open(self):
        self.show(self.atlas)
        self.revert("KEEP")
        self.assertEqual(self.editor.image, self.atlas)

    def test_the_layout_image_that_the_button_drew_again(self):
        for _ in range(2):                  # Pack draws it, and then the button
            self.show(layout.save(bpy.context, np.ones((8, 8, 4), np.float32)))
        self.assertEqual(len(record.files()), 2)
        self.revert("MOVE")
        self.assertEqual(os.listdir(self.out), ["_reverted"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "_reverted"))),
                         ["Knight_Layout.png", "T_Knight_Main_D.tga"])

    def test_an_image_with_a_fake_user_stays(self):
        self.show(self.atlas)
        self.atlas.use_fake_user = True
        self.revert("MOVE")
        self.assertEqual(self.editor.image, self.atlas)
        self.assertEqual(os.listdir(self.out), ["T_Knight_Main_D.tga"])

    def test_a_layout_drawn_before_pack_is_not_a_packed_file(self):
        self.revert("DELETE")
        layout.save(bpy.context, np.ones((8, 8, 4), np.float32))
        self.assertEqual(record.files(), [])


class DeletedWhilePacked(SceneCase):
    """Blender keeps the mesh of a deleted object until the file is closed. The same goes for the
    mesh of an object that was joined to another. They must not keep the atlas in use."""

    def setUp(self):
        super().setUp()
        self.body, self.boot = (plane(n, material(n, D=self.image(n + "_D", c)), x=x)
                                for n, c, x in (("Body", RED, 0), ("Boot", GREEN, 2)))
        self.pack()

    def select(self, *objs):
        for o in bpy.context.view_layer.objects:
            o.select_set(o in objs)
        bpy.context.view_layer.objects.active = objs[0]

    def check_that_revert_takes_everything(self):
        self.assertTrue([me for me in bpy.data.meshes if not me.users])
        self.revert("MOVE")
        self.assertEqual([m.name for m in bpy.data.materials if m.name.startswith("M_")], [])
        self.assertEqual(os.listdir(self.out), ["_reverted"])
        self.pack()

    def test_an_object_that_was_deleted(self):
        self.select(self.boot)
        bpy.ops.object.delete()
        self.check_that_revert_takes_everything()

    def test_an_object_that_was_joined_to_another(self):
        self.select(self.body, self.boot)
        bpy.ops.object.join()
        self.check_that_revert_takes_everything()

    def test_the_mesh_itself_is_put_back(self):
        mesh = self.boot.data
        self.select(self.boot)
        bpy.ops.object.delete()
        self.revert()
        boot = bpy.data.objects.new("Boot", mesh)
        self.assertEqual(boot.material_slots[0].material.name, "Boot")
        self.assertEqual([l.name for l in mesh.uv_layers], ["UVMap"])

    def test_after_deleting_all_of_them_the_next_pack_can_use_the_names(self):
        self.select(self.body, self.boot)
        bpy.ops.object.delete()
        plane("Hat", material("Hat", D=self.image("Hat_D", GREEN)))
        self.pack()
        self.assertEqual(sorted(os.listdir(self.out)), ["T_Knight_Main_D.tga"])
