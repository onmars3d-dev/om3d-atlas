# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview Colors and the button that puts everything back."""
import bpy

import om3d_atlas as addon
from om3d_atlas import packer
from scenes import RED, Context, Layout, SceneCase, material, plane


def shading(screen):
    """[(shading, colour in Solid)] of the 3D views in a screen."""
    views = [a.spaces.active.shading for a in bpy.data.screens[screen].areas if a.type == "VIEW_3D"]
    return [(v.type, v.color_type) for v in views]


def set_shading(screen, *modes):
    views = [a.spaces.active.shading for a in bpy.data.screens[screen].areas if a.type == "VIEW_3D"]
    for view, (kind, colour) in zip(views, modes):
        view.type, view.color_type = kind, colour


class PreviewColors(SceneCase):
    """Blender's Animation workspace has two 3D views, Layout has one."""

    BEFORE = [("WIREFRAME", "TEXTURE"), ("RENDERED", "RANDOM")]
    PREVIEW = [("SOLID", "OBJECT")] * 2

    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.body.color = (0.1, 0.2, 0.3, 1.0)
        self.plan()
        self.context = Context()
        self.context.screen = bpy.data.screens["Animation"]
        set_shading("Animation", *self.BEFORE)
        set_shading("Layout", ("WIREFRAME", "MATERIAL"))

    def test_only_the_views_of_this_workspace_change(self):
        self.assertEqual(packer.preview_colors(self.context), 1)
        self.assertEqual(shading("Animation"), self.PREVIEW)
        self.assertEqual(shading("Layout"), [("WIREFRAME", "MATERIAL")])

    def test_the_button_puts_the_views_and_the_colours_back(self):
        packer.preview_colors(self.context)
        packer.preview_restore(self.context)
        self.assertEqual(shading("Animation"), self.BEFORE)
        self.assertEqual([round(c, 3) for c in self.body.color], [0.1, 0.2, 0.3, 1.0])
        self.assertFalse(self.state.preview_on)

    def test_also_from_another_workspace(self):
        packer.preview_colors(self.context)
        self.context.screen = bpy.data.screens["Layout"]
        packer.preview_restore(self.context)
        self.assertEqual(shading("Animation"), self.BEFORE)
        self.assertEqual(shading("Layout"), [("WIREFRAME", "MATERIAL")])

    def test_after_pressing_preview_colors_twice(self):
        packer.preview_colors(self.context)
        set_shading("Animation", ("MATERIAL", "OBJECT"))        # looked at the material in between
        packer.preview_colors(self.context)
        self.assertEqual(shading("Animation"), self.PREVIEW)
        packer.preview_restore(self.context)
        self.assertEqual(shading("Animation"), [("MATERIAL", "TEXTURE"), ("RENDERED", "RANDOM")])

    def test_a_view_you_changed_meanwhile_keeps_your_choice(self):
        packer.preview_colors(self.context)
        set_shading("Animation", ("MATERIAL", "OBJECT"), ("SOLID", "VERTEX"))
        packer.preview_restore(self.context)
        self.assertEqual(shading("Animation"), [("MATERIAL", "TEXTURE"), ("SOLID", "VERTEX")])

    def test_after_undo(self):
        # undo takes the object colours back, but never touches the views
        bpy.ops.ed.undo_push(message="before")
        packer.preview_colors(self.context)
        bpy.ops.ed.undo_push(message="Preview Colors")
        bpy.ops.ed.undo()
        self.assertEqual(shading("Animation"), self.PREVIEW)
        packer.preview_restore(self.context)
        self.assertEqual(shading("Animation"), self.BEFORE)

    def test_without_a_preview_it_switches_to_material_preview(self):
        packer.preview_restore(self.context)
        self.assertEqual([kind for kind, _colour in shading("Animation")], ["MATERIAL"] * 2)
        self.assertEqual(shading("Layout"), [("WIREFRAME", "MATERIAL")])

    def test_the_button_says_what_it_will_do(self):
        def button():
            layout = Layout()
            addon._preview_row(layout, self.state)
            return [text for text in ("Material Preview", "Restore View") if text in layout.text]

        self.assertEqual(button(), ["Material Preview"])
        packer.preview_colors(self.context)
        self.assertEqual(button(), ["Restore View"])
        packer.preview_restore(self.context)
        self.assertEqual(button(), ["Material Preview"])

    def maximise(self, area=None):
        """Ctrl+Space over a 3D view, and again to go back. Blender moves the view to another
        screen meanwhile."""
        window = bpy.context.window_manager.windows[0]
        area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.screen.screen_full_area()
        self.context.screen = window.screen

    def test_a_view_that_is_maximised_afterwards(self):
        self.context.screen = bpy.data.screens["Layout"]
        packer.preview_colors(self.context)
        self.maximise()
        self.addCleanup(self.maximise)
        packer.preview_restore(self.context)
        self.assertEqual(shading(self.context.screen.name), [("WIREFRAME", "MATERIAL")])

    def test_a_view_that_was_maximised_before(self):
        self.context.screen = bpy.data.screens["Layout"]
        self.maximise()
        packer.preview_colors(self.context)
        self.assertEqual(shading(self.context.screen.name), [("SOLID", "OBJECT")])
        self.maximise()
        packer.preview_restore(self.context)
        self.assertEqual(shading("Layout"), [("WIREFRAME", "MATERIAL")])

    def test_revert_puts_the_views_back_too(self):
        packer.preview_colors(self.context)
        self.pack()
        self.revert()
        self.assertEqual(shading("Animation"), self.BEFORE)

    def test_revert_without_a_preview_leaves_the_views_alone(self):
        self.pack()
        self.revert()
        self.assertEqual(shading("Animation"), self.BEFORE)
