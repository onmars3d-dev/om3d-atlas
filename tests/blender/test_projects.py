# SPDX-License-Identifier: GPL-3.0-or-later
"""Packed projects that get copied, moved or saved under another name."""
import os
import shutil
from types import SimpleNamespace

import bpy

import om3d_atlas
from om3d_atlas import record
from scenes import RED, Context, SceneCase, material, plane, texture


class ProjectCase(SceneCase):
    def setUp(self):
        super().setUp()
        self.a, self.b = os.path.join(self.dir, "ProjA"), os.path.join(self.dir, "ProjB")
        os.makedirs(self.a)
        self.save(self.a, "knight.blend")
        self.out = "//Textures/Atlas"
        self.use_scene()
        plane("Body", material("Body", D=self.image("Body_D", RED)))

    def save(self, *path):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(*path))

    def open(self, *path):
        bpy.ops.wm.open_mainfile(filepath=os.path.join(*path))
        self.state = bpy.context.scene.om3d_atlas

    def atlas_file(self, folder):
        return os.path.join(folder, "Textures", "Atlas", "T_Knight_Main_D.tga")

    def atlas_image(self):
        return texture(bpy.data.objects["Body"].material_slots[0].material, "D").image


class CopiedProject(ProjectCase):
    def copy_and_revert(self, action):
        self.pack()
        self.save(self.a, "knight.blend")
        shutil.copytree(self.a, self.b)
        self.open(self.b, "knight.blend")
        self.revert(action)
        self.assertTrue(os.path.isfile(self.atlas_file(self.a)), "the original project lost its texture")
        self.assertFalse(os.path.isfile(self.atlas_file(self.b)), "the copy kept its texture")

    def test_delete_in_the_copy_leaves_the_original_alone(self):
        self.copy_and_revert("DELETE")

    def test_move_in_the_copy_leaves_the_original_alone(self):
        self.copy_and_revert("MOVE")

    def test_a_copy_without_its_textures_takes_nothing(self):
        self.pack()
        self.save(self.a, "knight.blend")
        shutil.copytree(self.a, self.b)
        shutil.rmtree(os.path.join(self.b, "Textures"))
        self.open(self.b, "knight.blend")
        self.assertEqual(record.files(bpy.context.scene), [])
        self.revert("DELETE")
        self.assertTrue(os.path.isfile(self.atlas_file(self.a)))


class MovedProject(ProjectCase):
    def test_the_atlas_textures_still_load_after_a_move(self):
        self.pack()
        self.assertEqual(self.atlas_image().filepath.replace("\\", "/"), "//Textures/Atlas/T_Knight_Main_D.tga")
        self.save(self.a, "knight.blend")
        os.rename(self.a, self.b)
        self.open(self.b, "knight.blend")
        self.assertEqual(tuple(self.atlas_image().size), (64, 64))

    def test_a_full_output_path_stays_a_full_path(self):
        self.state.output_dir = os.path.join(self.dir, "Shared")
        self.pack()
        self.assertTrue(os.path.isabs(self.atlas_image().filepath), self.atlas_image().filepath)
        self.save(self.a, "knight.blend")
        self.open(self.a, "knight.blend")
        self.revert("DELETE")
        self.assertEqual(os.listdir(os.path.join(self.dir, "Shared")), [])


    def test_revert_finds_a_shared_folder_after_the_blend_moved(self):
        shared = os.path.join(self.dir, "Shared")
        self.state.output_dir = shared
        self.pack()
        self.save(self.a, "knight.blend")
        deeper = os.path.join(self.dir, "Work", "Knight")
        os.makedirs(os.path.dirname(deeper))
        os.rename(self.a, deeper)
        self.open(deeper, "knight.blend")
        self.assertEqual(record.files(bpy.context.scene), [os.path.join(shared, "T_Knight_Main_D.tga")])
        self.revert("DELETE")
        self.assertEqual(os.listdir(shared), [])

    def test_a_folder_next_to_the_project_follows_it(self):
        self.state.output_dir = "//../Textures"
        self.pack()
        self.save(self.a, "knight.blend")
        moved = os.path.join(self.dir, "Moved")
        os.makedirs(moved)
        for name in ("ProjA", "Textures"):
            os.rename(os.path.join(self.dir, name), os.path.join(moved, name))
        self.open(moved, "ProjA", "knight.blend")
        self.assertEqual(record.files(bpy.context.scene),
                         [os.path.join(moved, "Textures", "T_Knight_Main_D.tga")])

    def test_a_copy_packed_with_a_full_path_inside_the_project_takes_its_own(self):
        self.state.output_dir = os.path.join(self.a, "Textures", "Atlas")
        self.pack()
        self.save(self.a, "knight.blend")
        shutil.copytree(self.a, self.b)
        self.open(self.b, "knight.blend")
        self.assertEqual(record.files(bpy.context.scene), [self.atlas_file(self.b)])


class SavedUnderAnotherName(ProjectCase):
    """What the Revert dialog starts on. Another .blend may still use the packed files."""

    def setUp(self):
        super().setUp()
        om3d_atlas.OM3D_OT_atlas_revert.last_choice = "MOVE"
        self.pack()
        self.save(self.a, "knight.blend")

    def dialog_starts_on(self, given=None):
        dialog = SimpleNamespace(file_action=given or "MOVE",
                                 properties=SimpleNamespace(is_property_set=lambda name: given is not None))
        om3d_atlas.OM3D_OT_atlas_revert.invoke(dialog, Context(), None)
        return dialog.file_action

    def test_the_same_file_moves(self):
        self.open(self.a, "knight.blend")
        self.assertEqual(self.dialog_starts_on(), "MOVE")
        self.assertEqual(record.other_blend(bpy.context.scene), "")

    def test_a_new_version_keeps_and_names_the_older_file(self):
        self.save(self.a, "knight_v2.blend")
        self.assertEqual(self.dialog_starts_on(), "KEEP")
        self.assertEqual(record.other_blend(bpy.context.scene), "knight.blend")

    def test_a_choice_made_on_purpose_is_respected(self):
        self.save(self.a, "knight_v2.blend")
        self.assertEqual(self.dialog_starts_on(given="DELETE"), "DELETE")

    def test_a_copied_project_owns_its_files(self):
        shutil.copytree(self.a, self.b)
        self.open(self.b, "knight.blend")
        self.assertEqual(self.dialog_starts_on(), "MOVE")

    def test_the_same_name_in_another_folder_sharing_the_textures_keeps(self):
        self.revert("DELETE")
        self.state.output_dir = os.path.join(self.dir, "Shared")
        self.pack()
        os.makedirs(self.b)
        self.save(self.b, "knight.blend")
        self.assertEqual(self.dialog_starts_on(), "KEEP")

    def test_keeping_for_an_older_file_is_not_remembered_as_the_choice(self):
        self.save(self.a, "knight_v2.blend")
        self.revert("KEEP")
        self.pack()
        self.assertEqual(self.dialog_starts_on(), "MOVE")

    def test_the_last_choice_is_remembered(self):
        self.revert("DELETE")
        self.pack()
        self.assertEqual(self.dialog_starts_on(), "DELETE")
