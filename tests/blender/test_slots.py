# SPDX-License-Identifier: GPL-3.0-or-later
"""Material slots that change while the scene is packed. An object can then have the atlas material
in several slots, so artists tidy them up, and Blender itself merges them in a join."""
import json
import os

import bpy
import numpy as np

from om3d_atlas import packer, record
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

    def finer(self):
        """Four faces for each material."""
        self.revert()
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide()
        bpy.ops.object.mode_set(mode="OBJECT")
        self.before, self.parts = self.look(self.obj), faces(self.obj)
        self.assertEqual(sorted(self.parts), ["Arm"] * 4 + ["Buckle"] * 4 + ["Cloak"] * 4)
        self.pack()

    def remove_double_slots(self, *numbers):
        """They all show the same atlas material after Pack."""
        for index in numbers:
            for poly in self.obj.data.polygons:
                if poly.material_index == index:
                    poly.material_index = 0
            self.obj.active_material_index = index
            bpy.ops.object.material_slot_remove()

    def test_a_slot_added_after_others_were_removed_stays(self):
        """It has the number of one that is gone. Its faces tell: they are only some of those of an old material."""
        for gone in ((2,), (2, 1)):
            for part in ("Arm", "Buckle", "Cloak"):
                with self.subTest(gone=gone, part=part):
                    self.setUp()
                    self.finer()
                    want = list(self.parts)
                    want[want.index(part)] = "Decal"
                    self.remove_double_slots(*gone)
                    self.obj.data.materials.append(bpy.data.materials.new("Decal"))
                    self.obj.data.polygons[want.index("Decal")].material_index = 3 - len(gone)
                    self.revert()
                    self.assertEqual([s[0] for s in slots(self.obj)], ["Arm", "Buckle", "Cloak", "Decal"])
                    self.assertEqual(faces(self.obj), want)

    def test_a_slot_added_after_one_was_removed_stays_without_faces_too(self):
        self.remove_double_slots(2)
        self.obj.data.materials.append(bpy.data.materials.new("Decal"))
        self.revert()
        self.assertEqual([s[0] for s in slots(self.obj)], ["Arm", "Buckle", "Cloak", "Decal"])
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Cloak"])

    def test_a_slot_added_after_the_unused_ones_were_removed_stays(self):
        self.finer()
        self.revert()
        for poly in self.obj.data.polygons:
            if poly.material_index == 2:
                poly.material_index = 0
        before, parts = slots(self.obj), faces(self.obj)
        self.assertEqual(sorted(set(parts)), ["Arm", "Buckle"])
        self.pack()
        active(self.obj)
        bpy.ops.object.material_slot_remove_unused()
        self.assertEqual(len(self.obj.material_slots), 2)
        self.obj.data.materials.append(bpy.data.materials.new("Patch"))
        patched = parts.index("Arm")
        self.obj.data.polygons[patched].material_index = 2
        self.revert()
        self.assertEqual(slots(self.obj), before + [("Patch", "DATA")])
        self.assertEqual(faces(self.obj), ["Patch" if i == patched else part for i, part in enumerate(parts)])

    def test_a_new_material_on_all_faces_of_an_old_one_counts_as_a_swap_when_slots_were_removed(self):
        """A slot from Pack that got another material looks the same."""
        self.finer()
        self.remove_double_slots(2, 1)
        self.obj.data.materials.append(bpy.data.materials.new("Decal"))
        for poly, part in zip(self.obj.data.polygons, self.parts):
            poly.material_index = int(part == "Buckle")
        result = packer.revert(bpy.context, "KEEP")
        self.assertEqual(self.look(self.obj), self.before)
        self.assertEqual(result["taken_off"], ["Decal"])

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

    def test_another_material_put_in_a_slot_is_replaced_again_whatever_else_changed(self):
        def clay(index):
            self.obj.material_slots[index].material = bpy.data.materials.new("Clay")

        def in_the_only_slot():
            self.remove_double_slots(2, 1)
            clay(0)

        def after_one_was_removed():
            self.remove_double_slots(2)
            clay(1)

        def after_one_was_removed_with_its_faces():         # Blender gives them to the slot before it
            self.obj.active_material_index = 2
            bpy.ops.object.material_slot_remove()
            clay(1)

        def and_one_more_face_in_it():
            clay(1)
            self.obj.data.polygons[self.parts.index("Arm")].material_index = 1

        def after_a_slot_was_moved():
            self.obj.active_material_index = 2
            bpy.ops.object.material_slot_move(direction="UP")
            clay(1)

        for change in (in_the_only_slot, after_one_was_removed, after_one_was_removed_with_its_faces,
                       and_one_more_face_in_it, after_a_slot_was_moved):
            with self.subTest(change.__name__):
                self.setUp()
                self.finer()
                change()
                self.assertIn("Clay", faces(self.obj))
                self.revert()
                self.assertEqual(self.look(self.obj), self.before)

    def test_another_material_in_a_slot_is_replaced_again_when_some_of_its_faces_went_to_a_new_slot(self):
        """No slot was removed, so this is still the one from Pack."""
        self.finer()
        self.obj.material_slots[1].material = bpy.data.materials.new("Clay")
        self.obj.data.materials.append(bpy.data.materials.new("Rope"))
        roped = [i for i, part in enumerate(self.parts) if part == "Buckle"][:2]
        for i in roped:
            self.obj.data.polygons[i].material_index = 3
        self.revert()
        self.assertEqual(slots(self.obj), self.before[0] + [("Rope", "DATA")])
        self.assertEqual(faces(self.obj), ["Rope" if i in roped else part for i, part in enumerate(self.parts)])

    def test_another_material_in_one_of_two_slots_that_had_the_same_is_replaced_again(self):
        self.revert()
        self.obj.data.materials[2] = self.mats[1]
        self.before = self.look(self.obj)
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Buckle"])
        self.pack()
        self.obj.material_slots[2].material = bpy.data.materials.new("Clay")
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)

    def test_a_material_that_revert_takes_off_stays_in_the_file(self):
        """Blender drops one without users when it saves. The rope is still on another object."""
        clay, rope = bpy.data.materials.new("Clay"), bpy.data.materials.new("Rope")
        plane("Other", [rope], x=5)
        self.obj.material_slots[0].material, self.obj.material_slots[2].material = clay, rope
        result = packer.revert(bpy.context, "KEEP")
        self.assertEqual(self.look(self.obj), self.before)
        self.assertEqual((clay.use_fake_user, rope.use_fake_user, result["taken_off"]), (True, False, ["Clay"]))
        self.assertEqual([m.name for m in bpy.data.materials if m.use_fake_user], ["Clay"])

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

    def test_remesh_makes_new_faces(self):
        """They have no mark, so they keep what they show now. The slots come back all the same."""
        for name, settings in (("SOLIDIFY", {"thickness": 0.4}), ("REMESH", {"mode": "VOXEL", "voxel_size": 0.2})):
            modifier = self.obj.modifiers.new(name, name)
            for key, value in settings.items():
                setattr(modifier, key, value)
            bpy.ops.object.modifier_apply(modifier=name)
        self.assertNotIn(record._MARKS, self.obj.data.attributes)
        self.assertEqual({p.material_index for p in self.obj.data.polygons}, {0})
        self.obj.active_material_index = 2
        bpy.ops.object.material_slot_remove()
        self.revert()
        self.assertEqual(slots(self.obj), self.before[0])
        self.assertEqual(set(faces(self.obj)), {"Arm"})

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

    def test_a_material_out_of_sight_on_the_mesh(self):
        """It is under one that the object holds itself, and stays there until a join puts that one
        on the mesh in its place."""
        self.revert()
        hidden = bpy.data.materials.new("Hidden")
        self.obj.material_slots[0].link = "OBJECT"
        self.obj.material_slots[0].material = self.mats[0]
        self.obj.data.materials[0] = hidden
        before = slots(self.obj)
        self.pack()
        active(self.obj)
        self.obj.active_material_index = 2
        bpy.ops.object.material_slot_remove()
        self.revert()
        self.assertEqual((slots(self.obj), faces(self.obj)), (before, ["Arm", "Buckle", "Cloak"]))
        self.assertEqual(self.obj.data.materials[0], hidden)
        self.pack()
        active(self.obj, plane("Rope", bpy.data.materials.new("Rope"), x=5))
        bpy.ops.object.join()
        self.assertEqual({link for _mat, link in slots(self.obj)}, {"DATA"})
        self.revert()
        self.assertEqual(slots(self.obj), before + [("Rope", "DATA")])
        self.assertEqual(faces(self.obj), ["Arm", "Buckle", "Cloak", "Rope"])
        self.assertEqual(self.obj.data.materials[0], self.mats[0])

    def test_a_material_out_of_sight_that_shows_up_when_a_slot_moves(self):
        """Another object has that mesh too. The move takes the material on the mesh along for both, but
        the one on the object only for the object you do it on."""
        self.revert()
        twin = self.obj.copy()
        bpy.context.scene.collection.objects.link(twin)
        for obj in (self.obj, twin):
            obj.material_slots[2].link = "OBJECT"
            obj.material_slots[2].material = self.mats[0]
        before = [(slots(obj), faces(obj)) for obj in (self.obj, twin)]
        self.assertEqual(before[0][1], ["Arm", "Buckle", "Arm"])
        self.pack()
        active(twin)
        twin.active_material_index = 2
        bpy.ops.object.material_slot_move(direction="UP")
        self.assertIn("Cloak", [s[0] for s in slots(self.obj)])
        self.revert()
        self.assertEqual([(slots(obj), faces(obj)) for obj in (self.obj, twin)], before)

    def test_a_material_out_of_sight_on_the_object(self):
        """The slot shows the one on the mesh. The artist can switch it to the other one."""
        hidden = bpy.data.materials.new("Hidden")
        self.obj.material_slots[0].link = "OBJECT"
        self.obj.material_slots[0].material = hidden
        self.obj.material_slots[0].link = "DATA"
        self.revert()
        self.assertEqual(self.look(self.obj), self.before)
        self.obj.material_slots[0].link = "OBJECT"
        self.assertEqual(self.obj.material_slots[0].material, hidden)

    def test_an_empty_slot_on_the_object_was_moved(self):
        self.revert()
        for i, mat in enumerate((self.mats[0], None)):
            self.obj.material_slots[i].link = "OBJECT"
            self.obj.material_slots[i].material = mat
        before = slots(self.obj)
        self.pack()
        active(self.obj)
        self.obj.active_material_index = 0
        bpy.ops.object.material_slot_move(direction="DOWN")
        self.revert()
        self.assertEqual((slots(self.obj), faces(self.obj)), (before, ["Arm", None, "Cloak"]))

    def test_converted_to_a_point_cloud(self):
        if "POINTCLOUD" not in bpy.ops.object.convert.get_rna_type().properties["target"].enum_items:
            self.skipTest("this Blender converts no mesh to a point cloud")
        bpy.ops.object.convert(target="POINTCLOUD")
        self.assertEqual(self.obj.type, "POINTCLOUD")
        self.revert()
        self.assertEqual(slots(self.obj), self.before[0])

    def test_packed_with_an_older_version(self):
        """It didn't mark the faces, and made no note about the mesh or the links. 0.4.5 noted the names
        of the materials. The slot of one that it can't find stays as it is."""
        for names in (None, ["Arm", "not there any more", "Cloak"]):
            with self.subTest(names=names):
                self.setUp()
                self.obj.data.attributes.remove(self.obj.data.attributes[record._MARKS])
                del self.obj.data[record._NUMBERS], self.obj.data[record._SLOTS]
                note = self.obj[record._SLOTS]
                del note["mesh"], note["links"]
                if names:
                    self.obj[record._SLOTS] = json.dumps(names)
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

    def test_one_that_was_packed_in_another_file(self):
        """Every Pack gives its materials numbers. Those of two files must not mean two things."""
        path = os.path.join(self.dir, "parts.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        for into, want in (("Horse", ["Mane", "Saddle", "Arm", "Cloak"]), ("A", ["Arm", "Cloak", "Mane", "Saddle"])):
            with self.subTest(into=into):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.use_scene()
                self.state.prefix = "Horse"
                plane("Horse", [material(n, D=self.image(n + "_D", GREEN)) for n in ("Mane", "Saddle")])
                self.pack()
                with bpy.data.libraries.load(path) as (_there, here):
                    here.objects = ["A"]
                bpy.context.scene.collection.objects.link(here.objects[0])
                active(bpy.data.objects[into], *bpy.data.objects)
                bpy.ops.object.join()
                self.revert()
                self.assertEqual(faces(bpy.data.objects[into]), want)
                self.assertEqual([mat for mat, _link in slots(bpy.data.objects[into])], want)


class AnotherMeshWhilePacked(SceneCase):
    """Link Object Data gives an object the mesh of another one. The materials of a mesh go with the
    mesh, and those that an object holds itself stay on the object."""

    def setUp(self):
        super().setUp()
        self.leather, skin, cloth, rubber = (material(n, D=self.image(n + "_D", c)) for n, c in (
            ("Leather", RED), ("Skin", GREEN), ("Cloth", BLUE), ("Rubber", (200, 200, 30))))
        self.glove, self.arm = plane("Glove", self.leather), plane("Arm", [skin, cloth])
        self.boot = plane("Boot", rubber)
        self.rock = plane("Rock", [bpy.data.materials.new(n) for n in ("Stone", "Moss")])     # not packed

    def give_mesh(self, source, to):
        active(source, to)
        self.assertEqual(bpy.ops.object.make_links_data(type="OBDATA"), {"FINISHED"})
        self.assertEqual(to.data, source.data)

    def remove_first_slot(self, obj):
        active(obj)
        obj.active_material_index = 0
        bpy.ops.object.material_slot_remove()

    def separate(self, obj):
        active(obj)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="LOOSE")
        bpy.ops.object.mode_set(mode="OBJECT")
        return bpy.data.objects[obj.name + ".001"]

    def check(self, **want):
        """want: the slots of objects after Revert, "D" for one on the mesh and "O" on the object."""
        self.revert()
        for name, there in want.items():
            obj = getattr(self, name)
            self.assertEqual([f"{link[0]} {mat}" for mat, link in slots(obj)], there, name)
            self.assertEqual(faces(obj), [mat[2:] for mat in there], name)
            self.assertEqual([*obj.keys(), *obj.data.keys()], [], name)
        self.assertEqual([m.name for m in bpy.data.materials if m.name.startswith("M_")], [])

    def test_that_of_another_packed_object(self):
        for name in ("A glove", "Z glove"):         # Revert takes the objects by name
            with self.subTest(name=name):
                self.setUp()
                self.glove.name = name
                self.pack()
                self.give_mesh(self.arm, self.glove)
                self.check(glove=["D Skin", "D Cloth"], arm=["D Skin", "D Cloth"], boot=["D Rubber"])

    def test_that_of_an_object_that_is_not_packed(self):
        self.pack()
        self.give_mesh(self.rock, self.glove)
        self.check(glove=["D Stone", "D Moss"], rock=["D Stone", "D Moss"], arm=["D Skin", "D Cloth"])

    def test_an_atlas_material_that_was_put_on_that_one_by_hand_stays(self):
        self.pack()
        atlas = self.glove.material_slots[0].material
        self.rock.material_slots[0].material = atlas
        self.give_mesh(self.rock, self.glove)
        self.rock.data.materials.append(None)
        self.glove.material_slots[2].link = "OBJECT"
        self.glove.material_slots[2].material = atlas
        self.revert()
        on_mesh = [("M_Knight_Main", "DATA"), ("Moss", "DATA")]
        self.assertEqual(slots(self.glove), on_mesh + [("M_Knight_Main", "OBJECT")])
        self.assertEqual(slots(self.rock), on_mesh + [(None, "DATA")])

    def test_with_a_material_on_the_object_itself(self):
        for source, second in (("arm", "D Cloth"), ("rock", "D Moss")):
            with self.subTest(source=source):
                self.setUp()
                self.glove.material_slots[0].link = "OBJECT"
                self.glove.material_slots[0].material = self.leather
                self.pack()
                self.give_mesh(getattr(self, source), self.glove)
                self.check(glove=["O Leather", second], arm=["D Skin", "D Cloth"], rock=["D Stone", "D Moss"])

    def test_with_a_material_on_the_object_itself_and_a_slot_removed(self):
        self.glove.data.materials.append(None)
        self.glove.material_slots[1].link = "OBJECT"
        self.glove.material_slots[1].material = bpy.data.materials.new("Velvet")
        self.pack()
        self.remove_first_slot(self.glove)
        self.give_mesh(self.arm, self.glove)
        self.check(glove=["D Skin", "O Velvet"], arm=["D Skin", "D Cloth"])

    def test_by_an_object_that_an_older_version_packed(self):
        """Its note doesn't say that it held the leather itself. The slot still does."""
        for version in ("0.4.5", "later"):
            with self.subTest(version=version):
                self.setUp()
                self.glove.material_slots[0].link = "OBJECT"
                self.glove.material_slots[0].material = self.leather
                self.pack()
                later = {"count": 1, "0": self.leather}
                self.glove[record._SLOTS] = json.dumps(["Leather"]) if version == "0.4.5" else later
                self.give_mesh(self.arm, self.glove)
                self.check(glove=["O Leather", "D Cloth"], arm=["D Skin", "D Cloth"])

    def test_after_a_join_put_the_material_of_the_object_on_the_mesh(self):
        self.glove.material_slots[0].link = "OBJECT"
        self.glove.material_slots[0].material = self.leather
        self.pack()
        active(self.glove, self.boot)
        bpy.ops.object.join()
        self.give_mesh(self.arm, self.glove)
        self.check(glove=["D Skin", "D Cloth"], arm=["D Skin", "D Cloth"])

    def test_that_of_one_packed_in_another_file(self):
        """Its mesh had the same name there. The join put the leather on the mesh the glove had."""
        self.pack()
        path = os.path.join(self.dir, "gloves.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        self.setUp()
        self.glove.material_slots[0].link = "OBJECT"
        self.glove.material_slots[0].material = self.leather
        self.pack()
        active(self.glove, self.boot)
        bpy.ops.object.join()
        with bpy.data.libraries.load(path) as (_there, here):
            here.objects = ["Glove"]
        bpy.context.scene.collection.objects.link(here.objects[0])
        self.give_mesh(here.objects[0], self.glove)
        self.check(glove=["D Leather.001"])

    def test_a_mesh_that_got_the_materials_of_its_object_in_a_join(self):
        """The arm held them itself, one that is packed and one that isn't, and its mesh had none.
        The rock shows what is on the mesh."""
        self.arm.data.materials[1] = bpy.data.materials.new("Velvet")
        for i, slot in enumerate(self.arm.material_slots):
            mat, slot.link = slot.material, "OBJECT"
            slot.material, self.arm.data.materials[i] = mat, None
        self.pack()
        active(self.arm, self.boot)
        bpy.ops.object.join()
        self.assertEqual({link for _, link in slots(self.arm)}, {"DATA"})
        self.give_mesh(self.arm, self.rock)
        self.check(arm=["O Skin", "O Velvet", "D Rubber"], rock=["D Skin", "D Velvet", "D Rubber"])

    def test_a_packed_object_that_got_such_a_mesh(self):
        """Revert takes it first, and its own note doesn't have the material that the arm held."""
        self.glove.name = "A glove"
        slot = self.arm.material_slots[0]
        skin, slot.link = slot.material, "OBJECT"
        slot.material, self.arm.data.materials[0] = skin, None
        self.pack()
        active(self.arm, self.boot)
        bpy.ops.object.join()
        self.give_mesh(self.arm, self.glove)
        self.check(glove=["D Skin", "D Cloth", "D Rubber"], arm=["O Skin", "D Cloth", "D Rubber"])

    def test_a_material_put_on_the_object_after_that_stays(self):
        self.pack()
        self.give_mesh(self.rock, self.glove)
        self.glove.material_slots[0].link = "OBJECT"
        self.glove.material_slots[0].material = bpy.data.materials.new("Decal")
        self.check(glove=["O Decal", "D Moss"], rock=["D Stone", "D Moss"])

    def test_the_object_it_came_from_was_deleted_and_a_slot_removed(self):
        for to in ("glove", "rock"):                # one that is packed, and one that isn't
            with self.subTest(to=to):
                self.setUp()
                self.pack()
                self.give_mesh(self.arm, getattr(self, to))
                bpy.data.objects.remove(self.arm)
                self.remove_first_slot(getattr(self, to))
                self.check(**{to: ["D Skin", "D Cloth"]})

    def test_a_copy_of_its_own_that_was_joined(self):
        self.pack()
        self.give_mesh(self.arm, self.glove)
        active(self.glove)
        bpy.ops.object.make_single_user(object=True, obdata=True)
        self.assertNotEqual(self.glove.data, self.arm.data)
        active(self.glove, self.boot)
        bpy.ops.object.join()
        self.check(glove=["D Skin", "D Cloth", "D Rubber"], arm=["D Skin", "D Cloth"])

    def test_one_that_is_not_packed_was_separated(self):
        """The pieces lose the switch to the material on the object, but not the material."""
        self.glove.data.materials.append(None)
        self.glove.material_slots[1].link = "OBJECT"
        self.glove.material_slots[1].material = self.leather
        self.pack()
        self.give_mesh(self.rock, self.glove)
        active(self.glove)
        bpy.ops.object.make_single_user(object=True, obdata=True)
        piece = self.separate(self.glove)
        self.assertEqual(slots(piece), [("Stone", "DATA"), ("Moss", "DATA")])
        self.check(rock=["D Stone", "D Moss"])
        self.assertEqual(slots(self.glove), [("Stone", "DATA"), ("Leather", "OBJECT")])
        self.assertEqual(slots(piece), [("Stone", "DATA"), ("Moss", "DATA")])

    def test_a_piece_with_all_its_materials_on_the_object(self):
        """Separate gives every slot of the pieces the switch of the active slot."""
        slot = self.arm.material_slots[0]
        skin, slot.link = slot.material, "OBJECT"
        slot.material = skin
        self.pack()
        piece = self.separate(self.arm)
        self.assertEqual(slots(piece)[1], ("M_Knight_Main", "OBJECT"))
        self.give_mesh(self.rock, piece)
        self.check(rock=["D Stone", "D Moss"])
        self.assertEqual(slots(piece), [("Skin", "OBJECT"), ("Cloth", "OBJECT")])
