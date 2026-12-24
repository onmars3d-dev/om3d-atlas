# SPDX-License-Identifier: GPL-3.0-or-later
"""Texel density, and which faces belong to which material."""
import math
import random
import time
from types import SimpleNamespace

import bmesh
import bpy

import om3d_atlas
from om3d_atlas import density
from scenes import GREEN, RED, Layout, SceneCase, draw_step, material, plane, shown, texture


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


class IgnoredInDensity(SceneCase):
    def buttons_to_bring_back(self):
        """The settings of each such button in step 2."""
        step = draw_step(om3d_atlas.OM3D_PT_atlas_2_choose)
        return [vars(s) for name, s in zip(step.buttons, step.settings)
                if name == "om3d.atlas_td_ignore" and not s.ignore]

    def test_every_object_can_be_brought_back(self):
        names = ["Arm", "Arm, left", "Arm, right"]
        mat = material("Body", D=self.image("Body_D", RED))
        objs = [plane(n, mat, x=i * 2) for i, n in enumerate(names)]
        self.plan()
        for name in names:
            bpy.ops.om3d.atlas_td_ignore(name=name, material="Body", ignore=True)
        self.assertEqual([b["name"] for b in self.buttons_to_bring_back()], names)
        bpy.ops.om3d.atlas_scan()
        for button in self.buttons_to_bring_back():
            self.assertEqual(bpy.ops.om3d.atlas_td_ignore(**button), {"FINISHED"})
        self.assertEqual([density.is_ignored(o) for o in objs], [False] * 3)
        self.assertEqual(self.buttons_to_bring_back(), [])


class NoDensity(SceneCase):
    def test_step_6_shows_a_dash_for_a_material_with_only_hidden_objects(self):
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        plane("Belt", material("Belt", D=self.image("Belt_D", GREEN)), x=2).hide_set(True)
        self.pack()
        step = draw_step(om3d_atlas.OM3D_PT_atlas_6_results)
        self.assertEqual([t for t in step.text if t.startswith("B")], ["Belt  64  -", "Body  64  0.5 px/cm"])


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


def face_by_face(obj):
    """{slot: [world area, UV area, lowest u, lowest v, highest u, highest v]}, measured the slow
    and simple way: one face at a time, in world space."""
    out = {}
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    layer = bm.loops.layers.uv.active
    for f in bm.faces:
        uvs = [loop[layer].uv for loop in f.loops]
        twice = sum(a.x * b.y - b.x * a.y for a, b in zip(uvs, uvs[1:] + uvs[:1]))
        us, vs = [uv.x for uv in uvs], [uv.y for uv in uvs]
        slot = min(f.material_index, len(obj.material_slots) - 1)
        s = out.setdefault(slot, [0.0, 0.0, math.inf, math.inf, -math.inf, -math.inf])
        s[0] += f.calc_area()
        s[1] += abs(twice) / 2
        s[2:] = min(s[2], *us), min(s[3], *vs), max(s[4], *us), max(s[5], *vs)
    bm.free()
    return out


class MeasuredAreas(SceneCase):
    def random_mesh(self, rng, mats, faces=60):
        """Loose faces of 3 to 9 corners, bent and concave ones too, with UVs that wind both ways."""
        verts, polys, uvs = [], [], []
        for _ in range(faces):
            n, size = rng.randint(3, 9), rng.uniform(0.01, 0.3)
            polys.append(range(len(verts), len(verts) + n))
            turn = rng.choice((1, -1)) * math.tau / n
            for k in range(n):
                r = size * rng.uniform(0.3, 1.0)
                verts.append((r * math.cos(k * turn), r * math.sin(k * turn), rng.uniform(-0.05, 0.05)))
                uvs.append((0.5 + 0.5 * r * math.cos(-k * turn), 0.5 + 0.4 * r * math.sin(-k * turn)))
        me = bpy.data.meshes.new("Random")
        me.from_pydata(verts, [], polys)
        layer = me.uv_layers.new(name="UVMap")
        for loop, uv in zip(layer.data, uvs):
            loop.uv = uv
        for m in mats:
            me.materials.append(m)
        for p in me.polygons:
            p.material_index = rng.randint(0, len(mats))        # one past the last slot, too
        obj = bpy.data.objects.new("Random", me)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def test_they_are_those_of_the_faces_one_by_one(self):
        """Ngons, bent faces, and objects that are rotated, mirrored, flattened or sheared by a
        parent."""
        rng = random.Random(46)
        mats = [bpy.data.materials.new(n) for n in "ABC"]
        parent = bpy.data.objects.new("Parent", None)
        parent.scale = 1, 3, 0.5
        bpy.context.scene.collection.objects.link(parent)
        want = {}
        for scale in ((1, 1, 1), (-1, 1, 1), (2, -0.5, 3), (-2, -2, -2), (1, 0, 1), (0.01, 0.01, 0.01)):
            for sheared in (False, True):
                obj = self.random_mesh(rng, mats[:rng.randint(1, 3)])
                obj.scale = scale
                obj.rotation_euler = [rng.uniform(-3, 3) for _ in range(3)]
                obj.location = [rng.uniform(-5, 5) for _ in range(3)]
                if sheared:
                    obj.parent = parent
        bpy.context.view_layer.update()
        for obj in density.mesh_objects(bpy.context):
            for slot, values in face_by_face(obj).items():
                want[obj.name, obj.material_slots[slot].material.name] = values
        got = {(st.obj.name, name): [st.world_cm2 / 10000, st.uv_area, *st.bbox]
               for name, stats in density.gather(bpy.context, mats).items() for st in stats}
        self.assertEqual(sorted(got), sorted(want))
        for key, values in want.items():
            for a, b in zip(got[key], values):
                self.assertTrue(math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-7), (key, got[key], values))

    def test_a_heavy_mesh_does_not_go_face_by_face(self):
        mat = material("Heavy", D=self.image("Heavy_D", RED))
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=300, y_subdivisions=300)
        obj = bpy.context.object
        obj.data.materials.append(mat)

        def seconds(measure, *args):
            took = []
            for _ in range(3):
                start = time.perf_counter()
                measure(*args)
                took.append(time.perf_counter() - start)
            return min(took)
        self.assertLess(seconds(density.gather, bpy.context, [mat]) * 4, seconds(face_by_face, obj))
