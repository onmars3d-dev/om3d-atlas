# SPDX-License-Identifier: GPL-3.0-or-later
"""Packed projects that get copied, moved or saved under another name."""
import os
import shutil

import bpy

from om3d_atlas import record
from scenes import RED, SceneCase, material, plane, texture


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
