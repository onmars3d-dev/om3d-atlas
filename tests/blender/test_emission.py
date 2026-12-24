# SPDX-License-Identifier: GPL-3.0-or-later
"""Materials of one set that glow with different strengths. The set has one Emission Strength,
so the difference has to be in the texture."""
import bpy
import numpy as np

from om3d_atlas import compose
from scenes import SceneCase, add_texture, bsdf, material, plane, shown, texture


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


class ColourTextureThatGlows(SceneCase):
    """A screen, lava or an unlit look: the colour texture feeds Emission too. One image node counts
    as one map. With a second node for Emission it is two, and Pack writes an emission texture."""

    def screen(self, name="Screen", x=0, power=5.0, nodes=1):
        """A plane with one picture for its colour and its light, from one image node or from two."""
        mat = material(name, D=self.image(name + "_D", (230, 120, 60)))
        node = texture(mat, "D")
        if nodes == 2:
            node = add_texture(mat, node.image, "E")
        mat.node_tree.links.new(node.outputs["Color"], bsdf(mat).inputs["Emission Color"])
        strength(mat).default_value = power
        return plane(name, mat, x=x)

    def body(self, name="Body", x=2, **maps):
        return plane(name, material(name, D=self.image(name + "_D", (30, 200, 30)), **maps), x=x)

    def light(self, obj):
        """The light *obj* sends out, whatever feeds its Emission."""
        mat = obj.material_slots[0].material
        sock = bsdf(mat).inputs["Emission Color"]
        colour = np.array(sock.default_value)[:3]
        if sock.is_linked:
            seen = np.array([[shown(obj, sock.links[0].from_node)]], np.float32)
            colour = compose.srgb_to_linear(seen)[0, 0, :3]
        return colour * strength(mat).default_value

    def said(self):
        return [w for w in self.warnings() if "Emission" in w or "differently" in w]

    def test_from_one_node_gives_a_warning_that_names_the_material(self):
        # which of the two the atlas material is copied from depends on their names
        for name in ("AScreen", "ZScreen"):
            for lamp in (False, True):          # with an emission texture in the set, and without
                with self.subTest(name=name, lamp=lamp):
                    self.setUp()
                    self.screen(name)
                    self.body()
                    if lamp:
                        obj = self.body("Lamp", x=4, E=self.image("Lamp_E", (60, 230, 230)))
                        strength(obj.material_slots[0].material).default_value = 1.0
                    self.plan()
                    self.assertEqual(len(self.state.sets), 1)
                    self.assertEqual(len(self.said()), 1, self.warnings())
                    self.assertIn(f"{name}: Emission", self.said()[0])
                    self.assertIn("image node of its own", self.said()[0])

    def test_with_a_node_of_its_own_every_material_keeps_its_light(self):
        for name in ("AScreen", "ZScreen"):
            with self.subTest(name=name):
                self.setUp()
                screen, body = self.screen(name, nodes=2), self.body()
                want = self.light(screen)
                self.pack()
                self.assertEqual(len(self.state.sets), 1)
                self.assertLess(float(np.abs(self.light(screen) - want).max()), 0.05)
                self.assertEqual(self.light(body).max(), 0.0)
                self.revert()
                self.assertEqual(self.said(), [])

    def test_no_warning_when_nothing_changes(self):
        self.screen("Alone")
        self.plan()
        self.assertEqual(self.said(), [], "alone in its set")
        same = self.screen("Same", x=2)
        want = self.light(same)
        self.plan()
        self.assertEqual(self.said(), [], "both glow the same way")
        self.pack()
        self.assertLess(float(np.abs(self.light(same) - want).max()), 0.05)
        self.revert()
        mat = same.material_slots[0].material
        strength(mat).default_value = 2.0
        self.plan()
        self.assertEqual(len(self.said()), 2, self.warnings())      # one line for each
        for name in ("Alone", "Same"):
            strength(bpy.data.materials[name]).default_value = 0.0
        self.body(x=4)
        self.plan()
        self.assertEqual(self.said(), [], "switched off")

    def test_a_bump_made_from_the_colour_texture_gives_a_warning(self):
        cloth = self.body("Cloth", x=0).material_slots[0].material
        bump = cloth.node_tree.nodes.new("ShaderNodeBump")
        cloth.node_tree.links.new(texture(cloth, "D").outputs["Color"], bump.inputs["Height"])
        cloth.node_tree.links.new(bump.outputs["Normal"], bsdf(cloth).inputs["Normal"])
        self.body()
        self.plan()
        said = [w for w in self.warnings() if "Normal" in w]
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Normal differs", said[0])
        self.body("Skin", x=4, N=self.image("Skin_N", (128, 128, 255), "Non-Color"))
        self.plan()
        said = [w for w in self.warnings() if "Normal" in w]
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("Cloth: Normal comes from the texture of another map", said[0])
