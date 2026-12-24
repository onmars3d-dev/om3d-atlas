# SPDX-License-Identifier: GPL-3.0-or-later
"""What Revert cleans up in the .blend and on disk, and what it leaves alone."""
import os

import bpy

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
