# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack must never take over or overwrite something the artist made."""
import os
from types import SimpleNamespace

import bpy

import om3d_atlas
from om3d_atlas import packer, record
from scenes import (BLUE, GREEN, RED, Context, SceneCase, flat, material, plane, shown, texture,
                    write_png)


class ImageWithTheAtlasName(SceneCase):
    """One of the artist's own images is called T_Knight_Main_D, the name Pack will use."""

    def check(self, own):
        body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        wall_mat = material("Wall", D=own)
        wall = plane("Wall", wall_mat, x=2)
        path = own.filepath
        self.plan()
        self.item("Wall").exclude = True
        bpy.ops.om3d.atlas_auto_plan()
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertColour(shown(body, texture(body.material_slots[0].material, "D")), RED)
        self.assertColour(shown(wall, texture(wall_mat, "D")), GREEN)
        self.revert("MOVE")
        self.assertEqual(texture(wall_mat, "D").image, own)
        self.assertEqual(own.filepath, path)
        self.assertColour(shown(wall, texture(wall_mat, "D")), GREEN)

    def test_a_file_on_disk_is_left_alone(self):
        own = self.image("wall_src", GREEN)
        own.name = "T_Knight_Main_D"
        self.check(own)

    def test_an_image_packed_in_the_blend_is_left_alone(self):
        own = self.image("wall_src", GREEN)
        own.name = "T_Knight_Main_D"
        own.pack()
        self.check(own)

    def test_packing_again_reuses_the_atlas_image(self):
        plane("Body", material("Body", D=self.image("Body_D", BLUE)))
        for _ in range(3):
            self.pack()
            self.revert("DELETE")
        self.pack()
        self.assertEqual([i.name for i in bpy.data.images if i.name.startswith("T_")], ["T_Knight_Main_D"])


class LayoutImageOnDisk(SceneCase):
    """The artist's own Knight_Layout.png sits in the output folder."""

    def setUp(self):
        super().setUp()
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.plan()
        self.own = write_png(os.path.join(self.out, "Knight_Layout.png"), flat(GREEN))

    def press_layout_image(self):
        """Press the button. Returns the questions it asked. (Drawing needs a window, so in
        the background it stops after that.)"""
        context = Context()
        button = SimpleNamespace(report=lambda *a: None, execute=lambda c: {"FINISHED"})
        om3d_atlas.OM3D_OT_atlas_layout_image.invoke(button, context, None)
        return context.asked

    def test_the_pack_question_counts_it(self):
        planned = packer.planned_files(bpy.context, with_layout=True)
        self.assertIn(os.path.normpath(self.own), [os.path.normpath(p) for p in planned])

    def test_nothing_planned_means_no_layout_file(self):
        self.item("Body").exclude = True
        self.assertEqual(packer.planned_files(bpy.context, with_layout=True), [])

    def test_the_layout_button_asks_before_replacing_it(self):
        asked = self.press_layout_image()
        self.assertEqual(len(asked), 1)
        self.assertIn("Knight_Layout.png", asked[0]["message"])

    def test_the_layout_button_does_not_ask_about_its_own_file(self):
        self.state.layout_path = self.own
        self.assertEqual(self.press_layout_image(), [])

    def test_the_layout_button_does_not_ask_about_a_file_pack_wrote(self):
        record.file_written(bpy.context.scene, self.own)
        self.assertEqual(self.press_layout_image(), [])

    def test_the_layout_button_does_not_ask_when_there_is_no_file(self):
        os.remove(self.own)
        self.assertEqual(self.press_layout_image(), [])
