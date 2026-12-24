# SPDX-License-Identifier: GPL-3.0-or-later
"""UV maps: none may be lost by Pack and Revert, and the one the textures use is the one packed."""
import bpy
import numpy as np

from scenes import RED, SceneCase, material, plane


def uv_maps(mesh):
    """{name: coordinates} of every UV map."""
    out = {}
    for layer in mesh.uv_layers:
        a = np.empty(len(layer.data) * 2, np.float32)
        layer.data.foreach_get("uv", a)
        out[layer.name] = [round(float(x), 4) for x in a]
    return out


def add_uv_map(mesh, name, scale):
    """A new UV map with the first one's coordinates, scaled so each map can be told apart."""
    a = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers[0].data.foreach_get("uv", a)
    layer = mesh.uv_layers.new(name=name)
    layer.data.foreach_set("uv", a * scale)


class ExistingAtlasUV(SceneCase):
    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)), uv_map="AtlasUV")

    def test_eight_uv_maps_with_one_called_atlasuv_block_pack(self):
        me = self.body.data
        for i in range(7):
            add_uv_map(me, f"UV{i}", 0.1 * (i + 1))
        before = uv_maps(me)
        self.plan()
        self.assertTrue(any("8 UV maps" in p and "Body" in p for p in self.problems()), self.problems())
        with self.assertRaises(RuntimeError):
            bpy.ops.om3d.atlas_pack()
        self.assertEqual(uv_maps(me), before)

    def test_seven_uv_maps_come_back(self):
        me = self.body.data
        for i in range(6):
            add_uv_map(me, f"UV{i}", 0.1 * (i + 1))
        self.check_round_trip()

    def test_a_mesh_packed_before_keeps_its_older_maps(self):
        for i, name in enumerate(("AtlasUV_prev", "AtlasUV_prev2", "UVMap")):
            add_uv_map(self.body.data, name, 0.1 * (i + 1))
        self.check_round_trip()

    def check_round_trip(self):
        me = self.body.data
        before = uv_maps(me)
        self.pack()
        self.assertEqual(len(me.uv_layers), len(before) + 1)
        self.revert()
        self.assertEqual(uv_maps(me), before)
        self.assertEqual(list(uv_maps(me)), list(before))
