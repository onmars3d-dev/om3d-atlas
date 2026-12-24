# SPDX-License-Identifier: GPL-3.0-or-later
"""Materials of one set that glow with different strengths. The set has one Emission Strength,
so the difference has to be in the texture."""
import bpy
import numpy as np

from om3d_atlas import compose
from scenes import SceneCase, bsdf, material, plane, shown, texture


def light(obj):
    """The light *obj* sends out: its emission texture in linear values times the strength."""
    mat = obj.material_slots[0].material
    seen = np.array([[shown(obj, texture(mat, "E"))]], np.float32)
    return compose.srgb_to_linear(seen)[0, 0, :3] * strength(mat).default_value


def strength(mat):
    return bsdf(mat).inputs["Emission Strength"]


class EmissionStrength(SceneCase):
    def glowing(self, name, power, x=0, colour=None, picture=None):
        """A plane with a dark base colour and either an emission colour or an emission texture."""
        mat = material(name, D=self.image(name + "_D", (20, 20, 22)),
                       E=self.image(name + "_E", picture) if picture else None)
        if colour:
            bsdf(mat).inputs["Emission Color"].default_value = (*colour, 1)
        strength(mat).default_value = power
        return plane(name, mat, x=x)

    def assertLight(self, obj, want):
        got = light(obj)
        self.assertLess(float(np.abs(got - want).max()), 0.02 * max(1.0, max(want)), f"{got} is not {want}")

    def linear(self, colour):
        return compose.srgb_to_linear(np.array([[[c / 255 for c in colour] + [1]]], np.float32))[0, 0, :3]

    def test_every_material_keeps_its_own_strength(self):
        screen = self.glowing("Screen", 0.3, picture=(230, 230, 230))
        lamp = self.glowing("Lamp", 1.0, x=2, colour=(0.1, 0.6, 1.0))
        self.pack()
        self.assertEqual(self.item("Screen").set_name, self.item("Lamp").set_name)
        self.assertLight(screen, self.linear((230, 230, 230)) * 0.3)
        self.assertLight(lamp, np.array((0.1, 0.6, 1.0)))

    def test_a_strength_above_1(self):
        screen = self.glowing("Screen", 5.0, picture=(230, 120, 60))
        lamp = self.glowing("Lamp", 1.0, x=2, picture=(60, 230, 230))
        self.pack()
        self.assertLight(screen, self.linear((230, 120, 60)) * 5.0)
        self.assertLight(lamp, self.linear((60, 230, 230)))

    def test_with_one_strength_the_texture_stays_as_it_is(self):
        screen = self.glowing("Screen", 2.0, picture=(230, 120, 60))
        self.glowing("Lamp", 2.0, x=2, picture=(60, 230, 230))
        self.pack()
        mat = screen.material_slots[0].material
        self.assertEqual(strength(mat).default_value, 2.0)
        self.assertColour(shown(screen, texture(mat, "E")), (230, 120, 60), places=1e-5)

    def test_a_texture_that_is_switched_off_stays_dark(self):
        screen = self.glowing("Screen", 0.0, picture=(230, 230, 230))
        lamp = self.glowing("Lamp", 1.0, x=2, colour=(0.1, 0.6, 1.0))
        self.pack()
        self.assertLight(screen, np.zeros(3))
        self.assertLight(lamp, np.array((0.1, 0.6, 1.0)))

    def test_black_does_not_count(self):
        # strength 10 on a black colour gives no light, and must not cost the screen its range
        screen = self.glowing("Screen", 1.0, picture=(230, 120, 60))
        self.glowing("Case", 10.0, x=2, colour=(0, 0, 0))
        self.pack()
        self.assertEqual(strength(screen.material_slots[0].material).default_value, 1.0)
        self.assertLight(screen, self.linear((230, 120, 60)))

    def test_a_strength_made_by_nodes_gives_a_warning(self):
        self.glowing("Screen", 1.0, picture=(230, 120, 60))
        lamp = self.glowing("Lamp", 1.0, x=2, colour=(0.1, 0.6, 1.0))
        nt = lamp.material_slots[0].material.node_tree
        nt.links.new(nt.nodes.new("ShaderNodeTexNoise").outputs[0], strength(lamp.material_slots[0].material))
        self.plan()
        said = [w for w in self.warnings() if "Emission Strength" in w]
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Lamp", said[0])
        self.pack()
        self.assertLight(lamp, np.array((0.1, 0.6, 1.0)))       # counted as 1
        self.assertFalse(strength(lamp.material_slots[0].material).is_linked)

    def test_a_material_alone_in_its_set_keeps_the_nodes_on_its_strength(self):
        lamp = self.glowing("Lamp", 1.0, picture=(60, 230, 230))
        nt = lamp.material_slots[0].material.node_tree
        nt.links.new(nt.nodes.new("ShaderNodeTexNoise").outputs[0], strength(lamp.material_slots[0].material))
        self.plan()
        self.assertEqual([w for w in self.warnings() if "Emission Strength" in w], [])
        self.pack()
        self.assertTrue(strength(lamp.material_slots[0].material).is_linked)

    def test_different_strengths_without_a_texture_give_a_warning(self):
        # no texture means no emission sheet, so there is nothing to dim: all get one strength
        self.glowing("Screen", 5.0, colour=(1, 1, 1))
        lamp = self.glowing("Lamp", 1.0, x=2, colour=(1, 1, 1))
        self.plan()
        self.assertTrue(any("Emission differs" in w for w in self.warnings()), self.warnings())
        strength(lamp.material_slots[0].material).default_value = 5.0
        self.plan()
        self.assertEqual([w for w in self.warnings() if "Emission" in w], [])
        nt = lamp.material_slots[0].material.node_tree
        wire = nt.links.new(nt.nodes.new("ShaderNodeTexNoise").outputs[0], strength(lamp.material_slots[0].material))
        self.plan()
        self.assertTrue(any("Emission differs" in w for w in self.warnings()), self.warnings())
        nt.links.remove(wire)
        for obj in ("Screen", "Lamp"):              # black gives no light, whatever the strength
            mat = bpy.data.materials[obj]
            bsdf(mat).inputs["Emission Color"].default_value = (0, 0, 0, 1)
            strength(mat).default_value = len(obj)
        self.plan()
        self.assertEqual([w for w in self.warnings() if "Emission" in w], [])
