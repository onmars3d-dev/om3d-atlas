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


class SourceTextureInTheOutputFolder(SceneCase):
    """A texture the scene uses is already called what Pack is about to write."""

    def setUp(self):
        super().setUp()
        self.state.file_format = "PNG"
        self.path = write_png(os.path.join(self.out, "T_Knight_Main_D.png"), flat(RED))
        self.bytes = self.read()

    def read(self):
        with open(self.path, "rb") as fh:
            return fh.read()

    def check_blocked(self):
        self.plan()
        self.assertTrue(any("T_Knight_Main_D.png" in p and "change the prefix" in p for p in self.problems()),
                        self.problems())
        with self.assertRaises(RuntimeError):
            bpy.ops.om3d.atlas_pack()
        self.assertEqual(self.read(), self.bytes)

    def test_a_texture_being_packed_blocks_pack(self):
        plane("Body", material("Body", D=bpy.data.images.load(self.path)))
        self.check_blocked()

    def test_a_texture_another_material_uses_blocks_pack(self):
        plane("Body", material("Body", D=self.image("Body_D", BLUE)))
        plane("Wall", material("Wall", D=bpy.data.images.load(self.path)), x=2)
        bpy.ops.om3d.atlas_scan()
        self.item("Wall").exclude = True
        bpy.ops.om3d.atlas_auto_plan()
        self.check_blocked()

    def test_an_atlas_texture_used_as_a_source_blocks_pack(self):
        # the artist built a material around an atlas texture they kept
        os.remove(self.path)
        body = plane("Body", material("Body", D=self.image("Body_D", BLUE)))
        self.pack()
        self.bytes = self.read()
        atlas = texture(body.material_slots[0].material, "D").image
        plane("Wall", material("Wall", D=atlas), x=2)
        self.revert("KEEP")
        self.check_blocked()

    def test_a_tile_of_a_udim_texture_blocks_pack(self):
        self.state.suffix = "_1001"
        self.path = write_png(os.path.join(self.out, "T_Knight_Main_1001_D.png"), flat(RED))
        self.bytes = self.read()
        img = bpy.data.images.load(self.path)
        img.source = "TILED"
        img.filepath = os.path.join(self.out, "T_Knight_Main_<UDIM>_D.png")
        plane("Body", material("Body", D=img))
        self.plan()
        self.assertTrue(any("T_Knight_Main_1001_D.png" in p for p in self.problems()), self.problems())

    def test_another_prefix_packs(self):
        plane("Body", material("Body", D=bpy.data.images.load(self.path)))
        self.state.prefix = "Hero"
        self.pack()
        self.assertEqual(self.read(), self.bytes)

    def test_files_of_an_earlier_pack_do_not_block(self):
        os.remove(self.path)
        plane("Body", material("Body", D=self.image("Body_D", BLUE)))
        self.pack()
        self.revert("KEEP")
        self.pack()
