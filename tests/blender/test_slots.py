# SPDX-License-Identifier: GPL-3.0-or-later
"""Material slots that change while the scene is packed. An object can then have the atlas material
in several slots, so artists tidy them up, and Blender itself merges them in a join."""
import os

import bpy
import numpy as np

from om3d_atlas import record
from scenes import BLUE, GREEN, RED, SceneCase, material, plane, shown, texture


def active(*objs):
    """Select objects. The first one is the active one."""
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def slots(obj):
    return [(s.material and s.material.name, s.link) for s in obj.material_slots]


def faces(obj):
    """The material of every face, as Blender draws it."""
    names, last = [s[0] for s in slots(obj)], len(obj.material_slots) - 1
    return [names[min(p.material_index, last)] for p in obj.data.polygons]


class SlotsChangedWhilePacked(SceneCase):
    def setUp(self):
        super().setUp()
        self.make()
        self.pack()
        active(self.obj)

    def make(self):
        """A quad for each of three materials. The buckle has no texture, so it isn't packed."""
        self.mats = [material("Arm", D=self.image("Arm_D", RED)), bpy.data.materials.new("Buckle"),
                     material("Cloak", D=self.image("Cloak_D", BLUE))]
        self.obj = plane("Knight", self.mats)
        self.before = self.look(self.obj)

    def look(self, obj):
        """Everything Revert has to give back."""
        mesh = obj.data
        uv = np.empty(len(mesh.loops) * 2, np.float32)
        mesh.uv_layers[0].data.foreach_get("uv", uv)
        layers = sorted(a.name for a in mesh.attributes if "select" not in a.name)      # Edit Mode adds those
        return (slots(obj), [p.material_index for p in mesh.polygons], [l.name for l in mesh.uv_layers],
                uv.tolist(), layers, sorted(mesh.keys()), sorted(obj.keys()))

    def test_nothing_changed(self):
        self.assertEqual([m.startswith("M_") for m in faces(self.obj)], [True, False, True])
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)

    def test_a_slot_was_removed(self):
        for index in range(3):
            with self.subTest(index=index):
                self.setUp()
                self.obj.active_material_index = index
                bpy.ops.object.material_slot_remove()
                self.assertEqual(len(self.obj.material_slots), 2)
                self.revert()
                self.assertEqual(self.look(self.obj), self.before)

    def test_a_slot_was_removed_and_a_face_has_an_index_past_the_last_slot(self):
        self.revert()
        self.obj.data.polygons[1].material_index = 9        # Blender draws it with the last slot, the cloak
        self.pack()
        for _ in range(2):
            self.obj.active_material_index = 0
            bpy.ops.object.material_slot_remove()
        self.revert()
        self.assertEqual(faces(self.obj), ["Arm", "Cloak", "Cloak"])
        self.assertEqual(slots(self.obj), self.before[0])

    def test_all_slots_were_removed(self):
        for _ in range(3):
            bpy.ops.object.material_slot_remove()
        self.assertEqual(len(self.obj.material_slots), 0)
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)

    def test_a_slot_was_moved(self):
        self.obj.active_material_index = 1
        bpy.ops.object.material_slot_move(direction="UP")
        self.assertEqual(slots(self.obj)[0][0], "Buckle")
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)

    def test_after_edit_mode_saving_and_opening(self):
        self.obj.active_material_index = 0
        bpy.ops.object.material_slot_remove()
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.object.mode_set(mode="OBJECT")
        path = os.path.join(self.dir, "knight.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.revert()
        self.assertEqual(self.look(bpy.data.objects["Knight"]), self.before)

    def test_separated_by_material(self):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="MATERIAL")
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(len(record.packed_objects()), 3)
        self.revert()
        got = {tuple(faces(o)): o.data.vertices[0].co.x for o in bpy.data.objects}
        self.assertEqual(got, {("Arm",): 0.0, ("Buckle",): 1.0, ("Cloak",): 2.0})

    def test_an_object_that_is_not_packed_was_joined_to_it(self):
        # Blender merges the two slots with the atlas material and puts Rope in the place of one
        rope = plane("Rope", [bpy.data.materials.new("Rope"), None], x=5)
        active(self.obj, rope)
        bpy.ops.object.join()
        self.assertEqual(faces(self.obj)[3:], ["Rope", None])
        self.revert()
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Cloak", "Rope", None])
        self.assertEqual(slots(self.obj)[:3], self.before[0])
        self.assertEqual(len(self.obj.material_slots), 5)

    def test_a_slot_added_since_pack_stays(self):
        self.obj.data.materials.append(bpy.data.materials.new("Decal"))
        self.obj.data.materials.append(bpy.data.materials.new("Empty"))
        self.obj.data.polygons[2].material_index = 3
        self.obj.active_material_index = 0
        self.revert()
        self.assertEqual([s[0] for s in slots(self.obj)], ["Arm", "Buckle", "Cloak", "Decal", "Empty"])
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Decal"])

    def test_a_material_in_a_slot_that_was_empty_stays(self):
        self.revert()
        self.obj.data.materials.append(None)
        self.obj.data.polygons[2].material_index = 3
        self.pack()
        self.obj.material_slots[3].material = bpy.data.materials.new("Decal")
        self.revert()
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Decal"])

    def test_another_material_put_in_a_slot_is_replaced_again(self):
        self.obj.material_slots[0].material = bpy.data.materials.new("Clay")
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)

    def test_faces_made_since_pack(self):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide()                                    # 4 faces from each
        bpy.ops.mesh.primitive_plane_add()                          # one that belongs to nothing
        bpy.ops.object.mode_set(mode="OBJECT")
        self.obj.active_material_index = 0
        bpy.ops.object.material_slot_remove()
        self.revert()
        self.assertEqual(slots(self.obj), self.before[0])
        got = {(int(p.center.x), m) for p, m in zip(self.obj.data.polygons, faces(self.obj)) if p.area < 0.5}
        self.assertEqual(got, {(0, "Arm"), (1, "Buckle"), (2, "Cloak")})

    def test_a_shared_mesh_with_a_slot_of_its_own(self):
        self.revert()
        twin = bpy.data.objects.new("Twin", self.obj.data)
        bpy.context.scene.collection.objects.link(twin)
        twin.material_slots[1].link = "OBJECT"
        twin.material_slots[1].material = bpy.data.materials.new("Brass")
        before = [self.look(o) for o in (self.obj, twin)]
        self.assertEqual(before[1][0], [("Arm", "DATA"), ("Brass", "OBJECT"), ("Cloak", "DATA")])
        self.pack()
        active(self.obj)
        self.obj.active_material_index = 0
        bpy.ops.object.material_slot_remove()
        self.assertEqual(len(twin.material_slots), 2)
        self.revert()
        self.assertEqual([self.look(o) for o in (self.obj, twin)], before)

    def atlas_materials(self):
        return [m.name for m in bpy.data.materials if m.name.startswith("M_")]

    def test_slots_that_hold_their_material_on_the_object(self):
        """The mesh has a material under such a slot, and the object one under the others. Blender
        moves them along, and they must not keep the atlas material."""
        self.revert()
        self.obj.material_slots[0].link = "OBJECT"
        self.obj.material_slots[0].material = self.mats[0]
        before = slots(self.obj)
        self.assertEqual(before[0], ("Arm", "OBJECT"))
        for direction, index in (("DOWN", 0), ("UP", 2)):
            with self.subTest(direction=direction):
                self.pack()
                active(self.obj)
                self.obj.active_material_index = index
                bpy.ops.object.material_slot_move(direction=direction)
                self.revert()
                self.assertEqual((slots(self.obj), faces(self.obj)), (before, ["Arm", "Buckle", "Cloak"]))
                self.assertEqual(self.atlas_materials(), [])
        self.pack()
        active(self.obj)
        self.obj.active_material_index = 0
        bpy.ops.object.material_slot_move(direction="DOWN")
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="LOOSE")         # the pieces lose the switch, but not the material
        bpy.ops.object.mode_set(mode="OBJECT")
        self.revert()
        self.assertEqual([slots(o) for o in bpy.data.objects], [before] * 3)
        self.assertEqual(self.atlas_materials(), [])

    def test_a_user_that_blender_counts_twice(self):
        """Separate by Material counts a material that is on the object once too often."""
        self.revert()
        self.obj.material_slots[0].link = "OBJECT"
        self.obj.material_slots[0].material = self.mats[0]
        self.pack()
        active(self.obj)
        for _ in range(2):
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.separate(type="MATERIAL")
            bpy.ops.object.mode_set(mode="OBJECT")
        self.revert()
        self.assertEqual(sorted(faces(o)[0] for o in bpy.data.objects), ["Arm", "Buckle", "Cloak"])
        self.assertEqual(self.atlas_materials(), [])

    def test_packed_with_a_build_that_did_not_mark_the_faces(self):
        self.revert()
        self.pack()
        self.obj.data.attributes.remove(self.obj.data.attributes[record._MARKS])
        del self.obj.data[record._NUMBERS]
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)


class JoinedWhilePacked(SceneCase):
    """Fewer materials is what an atlas is for, so joining the parts is the next step."""

    def setUp(self):
        super().setUp()
        arm, cloak, boot = (material(n, D=self.image(n + "_D", c)) for n, c in
                            (("Arm", RED), ("Cloak", BLUE), ("Boot", GREEN)))
        self.a = plane("A", [arm, cloak])
        self.b = plane("B", [bpy.data.materials.new("Buckle"), boot, arm, None], x=5)
        self.pack()

    def check(self, into, want):
        active(into, self.b if into == self.a else self.a)
        bpy.ops.object.join()
        self.assertEqual([o.name for o in record.packed_objects()], [into.name])
        self.revert()
        self.assertEqual(faces(into), want)
        for i, name in enumerate(want):
            if name not in {"Buckle", None}:
                index = into.data.polygons[i].material_index
                node = texture(into.material_slots[index].material, "D")
                self.assertColour(shown(into, node, slot=index), {"Arm": RED, "Cloak": BLUE, "Boot": GREEN}[name])

    def test_every_face_gets_its_own_material_back(self):
        self.check(self.a, ["Arm", "Cloak", "Buckle", "Boot", "Arm", None])

    def test_the_other_way_around(self):
        self.check(self.b, ["Buckle", "Boot", "Arm", None, "Arm", "Cloak"])
