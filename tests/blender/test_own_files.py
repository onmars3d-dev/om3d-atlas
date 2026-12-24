# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack must never take over or overwrite something the artist made."""
import os
from types import SimpleNamespace

import bpy

import om3d_atlas
from om3d_atlas import packer, record
from scenes import (BLUE, GREEN, RED, Context, SceneCase, add_texture, bsdf, flat, material, plane, shown,
                    texture, write_png)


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

    def test_a_copy_of_an_atlas_image_with_a_file_of_its_own_is_left_alone(self):
        body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.pack()
        own = texture(body.material_slots[0].material, "D").image.copy()
        own.name = "My version"
        own.filepath = write_png(os.path.join(self.dir, "src", "mine.png"), flat(GREEN))
        path = own.filepath
        wall_mat = material("Wall", D=own)
        wall = plane("Wall", wall_mat, x=2)
        self.revert("KEEP")
        self.plan()
        self.item("Wall").exclude = True
        self.assertEqual(self.problems(), [])
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        self.assertEqual(own.filepath, path)
        self.assertColour(shown(wall, texture(wall_mat, "D")), GREEN)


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

    def kept_atlas(self, use):
        """Pack, let use(atlas material, atlas image) put the texture to work elsewhere, Revert with
        Keep, and give Body a new colour texture."""
        os.remove(self.path)
        body = plane("Body", material("Body", D=self.image("Body_D", BLUE)))
        self.pack()
        self.bytes = self.read()
        atlas = body.material_slots[0].material
        use(atlas, texture(atlas, "D").image)
        self.revert("KEEP")
        texture(body.material_slots[0].material, "D").image = self.image("New_D", RED)

    def test_a_kept_atlas_texture_on_an_excluded_material_blocks_pack(self):
        self.kept_atlas(lambda mat, image: plane("Wall", material("Wall", D=image), x=2))
        bpy.ops.om3d.atlas_scan()
        self.item("Wall").exclude = True
        self.check_blocked()

    def test_a_kept_atlas_material_on_another_object_blocks_pack(self):
        self.kept_atlas(lambda mat, image: plane("Wall", mat.copy(), x=2))
        self.check_blocked()

    def test_a_kept_atlas_texture_in_an_image_editor_does_not_block(self):
        def show(mat, image):
            editor = next(a.spaces.active for s in bpy.data.screens for a in s.areas
                          if a.type == "IMAGE_EDITOR")
            editor.image = image
            image.use_fake_user = True      # in a window the editor itself counts as a user
        self.kept_atlas(show)
        self.pack()

    def test_an_atlas_material_a_failed_pack_left_behind_does_not_block(self):
        def leave(mat, image):
            left = mat.copy()       # nothing uses it
            self.assertEqual(left.users, 0)
        self.kept_atlas(leave)
        self.pack()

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


class PackQuestion(SceneCase):
    """What the Pack button asks before anything is written."""

    def press_pack(self):
        context, said = Context(), []
        button = SimpleNamespace(report=lambda kind, text: said.append((kind, text)))
        result = om3d_atlas.OM3D_OT_atlas_pack.invoke(button, context, None)
        return result, context.asked, said

    def test_a_map_added_after_the_scan_is_counted(self):
        mat = material("Body", D=self.image("Body_D", RED))
        plane("Body", mat)
        self.plan()
        self.state.file_format = "PNG"
        write_png(os.path.join(self.out, "T_Knight_Main_N.png"), flat(GREEN))
        nt = mat.node_tree
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(add_texture(mat, self.image("Body_N", (128, 128, 255), "Non-Color")).outputs[0],
                     nm.inputs["Color"])
        nt.links.new(nm.outputs[0], bsdf(mat).inputs["Normal"])
        _result, asked, _said = self.press_pack()
        self.assertEqual(len(asked), 1)
        self.assertIn("1 of 2 files already exist", asked[0]["message"])

    def test_a_problem_found_by_the_new_scan_is_reported_instead(self):
        body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.plan()
        body.data.uv_layers.remove(body.data.uv_layers[0])
        result, asked, said = self.press_pack()
        self.assertEqual((result, asked), ({"CANCELLED"}, []))
        self.assertIn("No UV map", said[0][1])
