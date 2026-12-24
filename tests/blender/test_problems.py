# SPDX-License-Identifier: GPL-3.0-or-later
"""What must stop Pack before it writes a single file."""
import os

import bpy

from scenes import GREEN, RED, SceneCase, material, plane


class ProblemCase(SceneCase):
    def problem(self, *words):
        """The one problem that holds every word."""
        said = [p for p in self.problems() if all(w in p for w in words)]
        self.assertEqual(len(said), 1, self.problems())
        return said[0]

    def check_nothing_written(self):
        with self.assertRaises(RuntimeError):
            bpy.ops.om3d.atlas_pack()
        self.assertFalse(os.path.exists(self.out), "Pack wrote something")

    def link(self, kind, *ids):
        """Write datablocks to a library, clear the scene and link them back in."""
        names, path = [i.name for i in ids], os.path.join(self.dir, "library.blend")
        bpy.data.libraries.write(path, set(ids), fake_user=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.use_scene()
        with bpy.data.libraries.load(path, link=True) as (_there, here):
            setattr(here, kind, names)
        return getattr(here, kind)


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
