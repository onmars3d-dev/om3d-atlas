# SPDX-License-Identifier: GPL-3.0-or-later
"""What must stop Pack before it writes a single file."""
import os
import stat
from unittest import mock

import bpy

from om3d_atlas import imaging, layout, packer, record
from scenes import GREEN, RED, SceneCase, flat, material, plane, shown, texture, write_png


class ProblemCase(SceneCase):
    def problem(self, *words):
        """The one problem that holds every word."""
        said = [p for p in self.problems() if all(w in p for w in words)]
        self.assertEqual(len(said), 1, self.problems())
        return said[0]

    def refused(self):
        """Press Pack, which must fail. Returns what it said."""
        with self.assertRaises(RuntimeError) as cm:
            bpy.ops.om3d.atlas_pack()
        return str(cm.exception)

    def check_nothing_written(self):
        self.refused()
        self.assertFalse(os.path.exists(self.out), "Pack wrote something")


class MaterialNameTaken(ProblemCase):
    """The name Pack will give its atlas material is already in use."""

    def test_by_another_material(self):
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        plane("Prop", material("M_Knight_Main"), x=2)
        self.plan()
        self.problem("M_Knight_Main", "already exists")
        self.check_nothing_written()

    def test_by_the_material_being_packed(self):
        plane("Body", material("M_Knight_Body", D=self.image("Body_D", RED)))
        self.plan()
        self.assertEqual(self.problems(), [])
        self.item("M_Knight_Body").set_name = "Body"
        self.problem("M_Knight_Body", "already exists")
        self.check_nothing_written()

    def test_a_material_that_nothing_uses_does_not_block(self):
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        material("M_Knight_Main")
        self.pack()

    def test_a_linked_material_does_not_block(self):
        # names only clash within one file
        linked, = self.link("materials", material("M_Knight_Main"))
        plane("Prop", linked, x=2)
        body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.pack()
        atlas = body.material_slots[0].material
        self.assertEqual((atlas.name, atlas.library), ("M_Knight_Main", None))
        self.assertIsNotNone(linked.library)


class TwoMaterialsWithOneName(ProblemCase):
    """Blender allows it when one of them is linked. Atlas goes by the name."""

    def setUp(self):
        super().setUp()
        linked, = self.link("materials", material("Metal", D=self.image("Green_D", GREEN)))
        self.local = material("Metal", D=self.image("Red_D", RED))
        self.assertEqual((self.local.name, linked.name), ("Metal", "Metal"))
        self.red, self.green = plane("Red", self.local), plane("Green", linked, x=2)
        self.plan()

    def test_they_block(self):
        self.problem("Two materials are called Metal", "rename the local one")
        self.check_nothing_written()

    def test_with_another_name_each_keeps_its_texture(self):
        self.local.name = "Metal red"
        self.pack()
        for obj, colour in ((self.red, RED), (self.green, GREEN)):
            self.assertColour(shown(obj, texture(obj.material_slots[0].material, "D")), colour)

    def test_left_out_they_do_not_block(self):
        plane("Body", material("Body", D=self.image("Body_D", RED)), x=4)
        self.plan()
        self.item("Metal").exclude = True
        self.assertEqual(self.problems(), [])

    def test_both_linked(self):
        two = self.link("materials", material("A", D=self.image("Red_D", RED)),
                        material("B", D=self.image("Green_D", GREEN)), name="Steel")
        for i, mat in enumerate(two):
            plane(f"P{i}", mat, x=i)
        self.plan()
        self.problem("Two materials are called Steel", "make one local")


class LinkedMesh(ProblemCase):
    """What Pack changes in linked data is gone when the file closes."""

    def setUp(self):
        super().setUp()
        self.mesh, = self.link("meshes", plane("Body", material("Body", D=self.image("Body_D", RED))).data)

    def check_blocked(self, mesh):
        body = bpy.data.objects.new("Knight", mesh)
        bpy.context.scene.collection.objects.link(body)
        self.plan()
        self.problem("Linked from another file", "Knight")
        self.check_nothing_written()

    def test_a_local_object_on_a_linked_mesh(self):
        self.check_blocked(self.mesh)

    def test_a_local_object_on_a_library_override_of_the_mesh(self):
        override = self.mesh.override_create()
        if override is None:
            self.skipTest("this Blender makes no library overrides of a mesh")
        self.assertIsNone(override.library)
        self.check_blocked(override)


class SetNamesThatDifferOnlyByCase(ProblemCase):
    """On Windows T_Knight_Body_D and T_Knight_body_D are one file."""

    def setUp(self):
        super().setUp()
        plane("A", material("A", D=self.image("A_D", RED)))
        plane("B", material("B", D=self.image("B_D", GREEN)), x=2)
        self.plan()
        self.item("A").set_name = "Body"

    def test_two_spellings_block(self):
        self.item("B").set_name = "body"
        self.problem("Body", "body", "rename one")
        self.check_nothing_written()

    def test_one_spelling_does_not(self):
        self.item("B").set_name = "Body "       # a space at the end is dropped anyway
        self.assertEqual(self.problems(), [])

    def test_an_excluded_material_does_not_count(self):
        self.item("B").set_name = "body"
        self.item("B").exclude = True
        self.assertEqual(self.problems(), [])


class OutputFolder(ProblemCase):
    """These tests only ask, they never pack: a bad path would be written somewhere else."""

    def setUp(self):
        super().setUp()
        plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.plan()

    def check(self, paths, *words):
        for path in paths:
            with self.subTest(path=path):
                self.state.output_dir = path
                if words:
                    self.problem(*words)
                    self.assertEqual(layout.image_path(self.state), "")
                else:
                    self.assertEqual(self.problems(), [])
                    self.assertTrue(layout.image_path(self.state))

    def test_a_path_that_starts_nowhere_blocks(self):
        paths = ["Textures/Atlas", "Atlas", " //Textures"]
        if os.name == "nt":
            paths += ["/Textures/Atlas", "\\Textures", "C:Textures"]
        self.check(paths, "Output", "full path")

    def test_no_folder_blocks(self):
        self.check(["", "  "], "Set an output folder")

    def test_a_full_path_is_fine(self):
        self.check([self.out] + (["\\\\server\\share\\Atlas"] if os.name == "nt" else []))

    def test_a_path_next_to_the_blend_needs_a_saved_file(self):
        self.check(["//Textures/Atlas"], "Save the .blend first")
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(self.dir, "knight.blend"))
        self.check(["//Textures/Atlas", "//..\\Textures", "//"])


class PackThatCannotFinish(ProblemCase):
    def setUp(self):
        super().setUp()
        self.state.file_format = "PNG"
        for i, name in enumerate(("Body", "Prop")):
            plane(name, material(name, D=self.image(name + "_D", RED),
                                 N=self.image(name + "_N", (128, 128, 255), "Non-Color")), x=i)
        self.plan()

    def test_a_folder_that_cannot_be_made(self):
        blocker = os.path.join(self.dir, "notes.txt")
        open(blocker, "w").close()
        self.state.output_dir = os.path.join(blocker, "Atlas")
        said = self.refused()
        self.assertIn("output folder", said)
        self.assertNotIn("Revert", said)

    def test_a_texture_that_cannot_be_replaced(self):
        locked = write_png(os.path.join(self.out, "T_Knight_Main_N.png"), flat(GREEN))
        os.chmod(locked, stat.S_IREAD)
        self.addCleanup(os.chmod, locked, stat.S_IWRITE)
        said = self.refused()
        self.assertIn("T_Knight_Main_N.png", said)
        self.assertNotIn("Revert", said)
        self.assertEqual(os.listdir(self.out), ["T_Knight_Main_N.png"])

    def test_a_stop_before_any_object_was_changed(self):
        save = imaging.save

        def full_disk(name, *args, **kw):
            if name.endswith("_N"):
                raise RuntimeError("Error: Could not write image: No space left on device")
            return save(name, *args, **kw)
        with mock.patch.object(imaging, "save", full_disk):
            said = self.refused()
        self.assertIn("No space left", said)
        self.assertIn("No object was changed", said)
        self.assertIn("T_Knight_Main_D.png", said)
        self.assertNotIn("Revert", said)            # there is no Revert button either
        self.assertEqual(record.packed_objects(), [])
        self.pack()

    def test_a_stop_after_an_object_was_changed(self):
        write = packer._write_atlas_uv

        def second_fails(mesh, xform):
            if mesh.name == "Prop":
                raise ValueError("stopped")
            write(mesh, xform)
        before = [o.material_slots[0].material for o in bpy.data.objects]
        with mock.patch.object(packer, "_write_atlas_uv", second_fails):
            self.assertIn("Click Revert", self.refused())
        self.assertEqual(len(self.state.results), 0)
        self.revert()
        self.assertEqual([o.material_slots[0].material for o in bpy.data.objects], before)
