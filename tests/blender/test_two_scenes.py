# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack in one scene, Revert in another. Revert puts the whole file back, so it must also
deal with the files and the results of the scene that packed."""
import os
from types import SimpleNamespace

import bpy

import om3d_atlas
from om3d_atlas import record
from scenes import RED, Context, Layout, SceneCase, material, plane


class RevertFromAnotherScene(SceneCase):
    def setUp(self):
        super().setUp()
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.pack()
        self.packed_in = bpy.context.scene
        self.atlas = os.path.join(self.out, "T_Knight_Main_D.tga")
        bpy.context.window.scene = bpy.data.scenes.new("Other")

    def dialog(self, action):
        """The text of the Revert dialog, opened in the current scene."""
        op = SimpleNamespace(layout=Layout(), file_action=action)
        om3d_atlas.OM3D_OT_atlas_revert.draw(op, Context())
        return op.layout.text

    def test_the_dialog_lists_the_files(self):
        for action in ("MOVE", "DELETE", "KEEP"):
            self.assertIn("T_Knight_Main_D.tga", self.dialog(action))

    def test_the_files_are_moved(self):
        self.revert("MOVE")
        self.assertEqual(os.listdir(self.out), ["_reverted"])

    def test_the_files_are_deleted(self):
        self.revert("DELETE")
        self.assertEqual(os.listdir(self.out), [])

    def test_the_scene_that_packed_forgets_its_results(self):
        state = self.packed_in.om3d_atlas
        state.layout_path = os.path.join(self.out, "Knight_Layout.png")     # not on disk
        state.preview_on = True
        self.assertTrue(state.results and state.last_report)
        self.revert("MOVE")
        self.assertEqual((len(state.results), state.last_report, state.layout_path, state.preview_on),
                         (0, "", "", False))

    def test_keep_leaves_the_files_and_forgets_them(self):
        self.revert("KEEP")
        self.assertTrue(os.path.isfile(self.atlas))
        self.assertEqual(record.files(self.packed_in), [])

    def test_a_copy_of_the_packed_scene_does_not_list_the_files_twice(self):
        self.packed_in.copy()
        self.assertEqual(self.dialog("MOVE").count("T_Knight_Main_D.tga"), 1)
        self.revert("MOVE")
        self.assertEqual(os.listdir(os.path.join(self.out, "_reverted")), ["T_Knight_Main_D.tga"])

    def test_a_scene_from_another_packed_blend_makes_the_dialog_start_on_keep(self):
        path = os.path.join(self.dir, "horse.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        self.assertEqual(record.other_blend(), "")
        theirs = bpy.data.scenes.new("Zebra")
        theirs["om3d_atlas_blend"] = os.path.join(self.dir, "zebra.blend")
        self.assertEqual(record.other_blend(), "zebra.blend")

    def test_a_new_pack_forgets_the_files_an_earlier_one_left_in_another_scene(self):
        # the packed object is deleted, so the first scene still has a list but nothing to revert
        bpy.data.objects.remove(bpy.data.objects["Body"])
        self.use_scene()
        self.state.prefix = "Horse"
        plane("Leg", material("Leg", D=self.image("Leg_D", RED)))
        self.pack()
        self.revert("DELETE")
        self.assertEqual(os.listdir(self.out), ["T_Knight_Main_D.tga"])
