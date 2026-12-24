# SPDX-License-Identifier: GPL-3.0-or-later
"""Texel density, and which faces belong to which material."""
from types import SimpleNamespace

import bpy

import om3d_atlas
from scenes import GREEN, RED, Layout, SceneCase, material, plane, shown, texture


class FacesPastTheLastSlot(SceneCase):
    """Imported and scripted meshes can have faces whose material index has no slot. Blender
    draws them with the material of the last slot."""

    def setUp(self):
        super().setUp()
        body, trim = (material(n, D=self.image(n + "_D", c)) for n, c in (("Body", RED), ("Trim", GREEN)))
        self.obj = plane("Body", [body, trim, trim])
        self.faces = self.obj.data.polygons
        for loop in list(self.obj.data.uv_layers[0].data)[8:]:      # the third quad is less dense
            loop.uv = (loop.uv[0] * 0.5, loop.uv[1] * 0.5)

    def use_index(self, index):
        self.obj.data.materials.pop()                   # two slots are left: 0 and 1
        self.faces[2].material_index = index
        self.plan()

    def test_they_count_in_the_density_of_the_last_slot(self):
        self.use_index(1)
        want = self.item("Trim").td_src
        self.faces[2].material_index = 7
        self.plan()
        self.assertAlmostEqual(self.item("Trim").td_src, want, places=5)
        self.assertLess(want, self.item("Body").td_src - 0.05)

    def test_they_move_to_the_tile_of_the_last_slot(self):
        self.use_index(7)
        self.pack()
        node = texture(self.obj.material_slots[1].material, "D")
        self.assertColour(shown(self.obj, node, slot=7), GREEN)
        self.assertColour(shown(self.obj, node, slot=1), GREEN)
        self.assertColour(shown(self.obj, node, slot=0), RED)


class BelowTheTarget(SceneCase):
    """Step 4 says why a material is below the density target."""

    def setUp(self):
        super().setUp()
        # 1 m wide with a 512 px texture: 5 px/cm at most
        plane("Body", material("Body", D=self.image("Body_D", RED, size=512)))
        self.plan()

    def said(self):
        layout = Layout()
        step = SimpleNamespace(gate=lambda context: (layout, self.state, True))
        om3d_atlas.OM3D_PT_atlas_4_plan.draw(step, bpy.context)
        return [t for t in layout.text if t.startswith("Below target")]

    def test_a_texture_that_is_too_small(self):
        self.state.target_td = 10
        self.assertEqual(self.said(), ["Below target even at the largest tile"])

    def test_a_small_tile_picked_by_hand(self):
        self.state.target_td = 4
        self.assertEqual(self.said(), [])
        self.item("Body").override = "256"
        self.assertEqual(self.said(), ["Below target at this tile size"])
