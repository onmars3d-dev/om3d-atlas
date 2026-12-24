# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack must never take over or overwrite something the artist made."""
import bpy

from scenes import BLUE, GREEN, RED, SceneCase, material, plane, shown, texture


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
