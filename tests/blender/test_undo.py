# SPDX-License-Identifier: GPL-3.0-or-later
"""The material list is part of the scene, so the buttons that fill it have to add an undo step.
Without one, Ctrl+Z after the next change goes back to before the list was made."""
import bpy

from scenes import GREEN, RED, SceneCase, material, plane

CLICK = ("EXEC_DEFAULT", True)      # like a click on the button: adds the undo step


class UndoSteps(SceneCase):
    def setUp(self):
        super().setUp()
        for x, (name, colour) in enumerate((("Body", RED), ("Head", GREEN))):
            plane(name, material(name, D=self.image(name + "_D", colour)), x=2 * x)
        bpy.ops.ed.undo_push(message="Scene")

    def names(self):
        return [it.name for it in bpy.context.scene.om3d_atlas.items]

    def test_undoing_auto_plan_keeps_the_scanned_materials(self):
        bpy.ops.om3d.atlas_scan(*CLICK)
        self.assertEqual(self.names(), ["Body", "Head"])
        bpy.ops.om3d.atlas_auto_plan(*CLICK)
        bpy.ops.ed.undo()
        self.assertEqual(self.names(), ["Body", "Head"])

    def test_undoing_a_change_in_the_scene_keeps_them_too(self):
        bpy.ops.om3d.atlas_scan(*CLICK)
        bpy.data.objects["Body"].location.x = 5
        bpy.ops.ed.undo_push(message="Move")
        bpy.ops.ed.undo()
        self.assertEqual(self.names(), ["Body", "Head"])
        self.assertEqual(bpy.data.objects["Body"].location.x, 0)
