# SPDX-License-Identifier: GPL-3.0-or-later
"""Textures that are in the node tree without being plugged in. Atlas finds them by their file name."""
import bpy

from scenes import BLUE, GREEN, RED, SceneCase, add_texture, bsdf, material, plane, shown, texture

ROUGH, SHINY = (255, 200, 0), (255, 60, 255)            # two colours for each kind of map
LEFT, UP = (37, 128, 218), (128, 218, 218)              # normals keep a length of 1
COLOURS = {"D": (RED, BLUE), "ORM": (ROUGH, SHINY), "N": (LEFT, UP), "E": (GREEN, BLUE)}
INPUT = {"D": "Base Color", "ORM": "Roughness", "N": "Normal", "E": "Emission Color"}


class Unplugged(SceneCase):
    def picture(self, name, colour):
        return self.image(name, colour, "sRGB" if name.endswith(("_D", "_E")) else "Non-Color")

    def body(self, plugged, loose="", emission=(0, 0, 0)):
        """In two parts of each colour pair the body has the first, the cape the second."""
        return self.make("Body", 0, plugged, loose, emission)

    def cape(self, plugged, loose="", emission=(0, 0, 0)):
        return self.make("Cape", 1, plugged, loose, emission)

    def make(self, name, n, plugged, loose, emission):
        images = {k: self.picture(f"{name}_{k}", COLOURS[k][n]) for k in (plugged + " " + loose).split()}
        mat = material(name, **{k: images[k] for k in plugged.split()})
        for key in loose.split():
            add_texture(mat, images[key], key)
        bsdf(mat).inputs["Emission Color"].default_value = (*emission, 1)
        bsdf(mat).inputs["Emission Strength"].default_value = 1.0
        return plane(name, mat, x=2 * n)

    def one_set(self):
        bpy.ops.om3d.atlas_scan()
        for it in self.state.items:
            it.set_name = "Main"

    def pack_in_one_set(self):
        self.one_set()
        self.assertEqual(self.problems(), [])
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})

    def input(self, obj, key):
        return bsdf(obj.material_slots[0].material).inputs[INPUT[key]]

    def assertShows(self, obj, key, colour):
        """The shader's input for that map gets the atlas texture, and *obj* has this colour there."""
        sock = self.input(obj, key)
        while sock.is_linked and sock.links[0].from_node.type != "TEX_IMAGE":   # Normal Map, Separate Color
            sock = sock.links[0].from_node.inputs["Color"]
        self.assertTrue(sock.is_linked, f"{key} is not plugged in")
        self.assertColour(shown(obj, sock.links[0].from_node), colour)

    def assertInTheAtlas(self, obj, key, colour):
        self.assertColour(shown(obj, texture(obj.material_slots[0].material, key)), colour)


class OnTheTemplate(Unplugged):
    """The atlas material is a copy of the material with the most maps, here the body."""

    def test_the_others_keep_that_map(self):
        for key in COLOURS:
            with self.subTest(map=key):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.use_scene()
                body = self.body(" ".join(k for k in COLOURS if k != key), loose=key)
                cape = self.cape(key)
                self.pack_in_one_set()
                self.assertEqual(self.item("Body").roles.count(",") + 1, len(COLOURS))
                for obj, n in ((body, 0), (cape, 1)):
                    self.assertShows(obj, key, COLOURS[key][n])
                self.revert("DELETE")

    def test_it_takes_the_place_of_a_texture_that_is_not_packed(self):
        # the body's roughness texture is no known map; its unplugged ORM gets plugged in for the cape
        body = self.body("D N", loose="ORM")
        nt = body.material_slots[0].material.node_tree
        rough = add_texture(body.material_slots[0].material, self.picture("Body_Roughness", ROUGH))
        nt.links.new(rough.outputs["Color"], self.input(body, "ORM"))
        cape = self.cape("D ORM")
        self.one_set()
        self.assertIn("Set Main will look wrong: Body loses Body_Roughness.png", self.warnings())
        self.pack_in_one_set()
        self.assertShows(cape, "ORM", SHINY)

    def test_one_that_nobody_has_plugged_in_stays_unplugged(self):
        body = self.body("D", loose="N")
        self.cape("D")
        self.pack_in_one_set()
        self.assertFalse(self.input(body, "N").is_linked)
        self.assertInTheAtlas(body, "N", LEFT)

    def test_a_material_of_its_own_stays_as_it_is(self):
        body = self.body("D", loose="N ORM E")
        self.pack_in_one_set()
        for key in ("N", "ORM", "E"):
            self.assertFalse(self.input(body, key).is_linked, key)
            self.assertInTheAtlas(body, key, COLOURS[key][0])


class Warning(Unplugged):
    """A texture that wasn't plugged in shows after Pack when the rest of the set has that map plugged in."""

    def said(self):
        self.one_set()
        return [w for w in self.warnings() if "plugged in" in w]

    def test_it_names_the_material_and_the_map(self):
        self.body("D N ORM", loose="E")
        self.cape("D E", loose="N ORM")
        self.assertEqual(sorted(self.said()),
                         [f"{name}: the {key} texture isn't plugged in, but it will show after Pack"
                          for name, key in (("Body", "E"), ("Cape", "N"), ("Cape", "ORM"))])

    def test_not_when_nothing_changes(self):
        self.body("D", loose="N")
        self.assertEqual(self.said(), [])               # the only one in its set
        self.cape("D", loose="N")
        self.assertEqual(self.said(), [])               # stays unplugged

    def test_not_for_a_glow_that_is_switched_off(self):
        self.body("D E")
        bsdf(self.cape("D", loose="E").material_slots[0].material).inputs["Emission Strength"].default_value = 0
        self.assertEqual(self.said(), [])


class OnAnotherMaterial(Unplugged):
    """The atlas material is a copy of the body, which doesn't have that map."""

    def test_one_that_nobody_has_plugged_in_stays_unplugged(self):
        body, cape = self.body("D ORM"), self.cape("D", loose="N")
        self.pack_in_one_set()
        self.assertFalse(self.input(body, "N").is_linked)
        self.assertInTheAtlas(cape, "N", UP)

    def test_emission_stays_the_same(self):
        body = self.body("D ORM", emission=(0.5, 0, 0))
        self.cape("D", loose="E", emission=(0.5, 0, 0))
        self.one_set()
        self.assertEqual([w for w in self.warnings() if "Emission" in w], [])
        self.pack_in_one_set()
        sock = self.input(body, "E")
        self.assertFalse(sock.is_linked)
        self.assertEqual(tuple(sock.default_value)[:3], (0.5, 0, 0))

    def test_values_that_differ_give_a_warning(self):
        # both show a plain colour, the texture isn't plugged in: one of the two colours is lost
        self.body("N", loose="D")
        cape = self.cape("N")
        self.input(cape, "D").default_value = (1, 0, 0, 1)
        self.one_set()
        self.assertEqual([w for w in self.warnings() if "Base Color" in w],
                         ["Set Main: Base Color differs and has no texture, all get the one of Body"])
        self.input(cape, "D").default_value = self.input(bpy.data.objects["Body"], "D").default_value
        self.one_set()
        self.assertEqual([w for w in self.warnings() if "Base Color" in w], [])
