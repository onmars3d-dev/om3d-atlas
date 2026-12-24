# SPDX-License-Identifier: GPL-3.0-or-later
"""The atlas material is a copy of one material of the set. Its nodes and shader settings go to all of
them, and step 5 says so when the others are set up differently."""
import bpy

from scenes import BLUE, GREEN, RED, SceneCase, add_texture, bsdf, material, plane, texture

FLAT = (128, 128, 255)


class Setups(SceneCase):
    """The body has the most maps, so the atlas material is a copy of it."""

    def setUp(self):
        super().setUp()
        self.body = self.make("Body", D=RED, N=FLAT, ORM=(255, 200, 0))
        self.cape = self.make("Cape", x=2, D=GREEN)

    def make(self, name, x=0, **maps):
        images = {k: self.image(f"{name}_{k}", c, "sRGB" if k in "DE" else "Non-Color") for k, c in maps.items()}
        mat = material(name, **images)
        plane(name, mat, x=x)
        return mat

    def between(self, mat, key, idname, output=0, **settings):
        """Put a node between a map's texture and what it feeds. settings: of the node, or values of
        inputs by number (i6=...)."""
        nt, tex = mat.node_tree, texture(mat, key)
        node = nt.nodes.new(idname)
        for name, value in settings.items():
            if name[0] == "i" and name[1:].isdigit():
                node.inputs[int(name[1:])].default_value = value
            else:
                setattr(node, name, value)
        fed = [l.to_socket for l in tex.outputs["Color"].links]
        for sock in fed:
            nt.links.new(node.outputs[output], sock)
        used = [s for s in node.inputs if s.enabled]
        nt.links.new(tex.outputs["Color"], next((s for s in used if s.type == "RGBA"), used[0]))
        return node

    def tint(self, mat, colour):
        """Multiply by a colour, the way artists tint a texture."""
        return self.between(mat, "D", "ShaderNodeMix", output=2, data_type="RGBA", blend_type="MULTIPLY",
                            i0=1.0, i7=(*colour, 1))

    def said(self, one_set=True):
        bpy.ops.om3d.atlas_scan()
        for it in self.state.items:
            it.set_name = "Main" if one_set else it.name
        return [w for w in self.warnings() if "set up" in w or "are lost" in w]

    def assertSaid(self, *labels, on="Cape"):
        self.assertEqual(self.said(), [f"Set Main: {', '.join(labels)} set up differently on {on}, "
                                       "all get what Body has"])

    # -- silent ------------------------------------------------------------

    def test_the_usual_wiring_says_nothing(self):
        for key in ("N", "ORM", "E", "D"):              # every map once on a material that has it alone
            self.make("Only " + key, **{key: BLUE if key in "DE" else FLAT})
        self.assertEqual(self.said(), [])

    def test_a_set_of_its_own_says_nothing(self):
        self.tint(self.body, (0, 0, 1))
        self.assertEqual(self.said(one_set=False), [])

    def test_the_same_nodes_on_all_say_nothing(self):
        group = bpy.data.node_groups.new("DX_to_GL_Normal", "ShaderNodeTree")
        group.interface.new_socket("Color", in_out="INPUT", socket_type="NodeSocketColor")
        group.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
        coat = self.make("Coat", x=4, D=BLUE, N=FLAT)
        for mat, tree in ((self.body, group), (coat, group.copy())):        # .001: appended twice
            self.between(mat, "N", "ShaderNodeGroup", node_tree=tree)
        for mat in (self.body, self.cape, coat):
            self.tint(mat, (0.2, 0.2, 1))
        self.assertEqual(self.said(), [])               # the cape has no normal map to flip

    def test_what_does_not_show_says_nothing(self):
        for mat, value in ((self.body, 0.1), (self.cape, 0.9)):
            inputs = bsdf(mat).inputs
            for name in ("Coat Roughness", "Sheen Roughness", "Subsurface Scale", "Anisotropic Rotation"):
                inputs[name].default_value = value      # of a layer that is off
            inputs["IOR"].default_value = 1.45 if mat == self.body else 1.5     # old and new default
        lone = self.cape.node_tree.nodes.new("ShaderNodeHueSaturation")
        lone.inputs["Saturation"].default_value = 0
        self.assertEqual(self.said(), [])

    def test_a_glow_of_one_material_says_nothing_about_the_dark_ones(self):
        nt = self.body.node_tree
        nt.links.new(add_texture(self.body, self.image("Body_E", GREEN), "E").outputs[0], bsdf(self.body).inputs["Emission Color"])
        bsdf(self.body).inputs["Emission Strength"].default_value = 1
        self.between(self.body, "E", "ShaderNodeGamma")
        self.assertEqual(self.said(), [])

    def test_nodes_in_a_loop(self):
        nt = self.body.node_tree
        a = self.tint(self.body, (0, 0, 1))
        b = nt.nodes.new("ShaderNodeGamma")
        nt.links.new(a.outputs[2], b.inputs[0])
        nt.links.new(b.outputs[0], a.inputs[0])
        self.assertSaid("Base Color")

    # -- the nodes of the body go to the cape ------------------------------

    def test_a_tint(self):
        self.tint(self.body, (0.1, 0.1, 1))
        self.assertSaid("Base Color")
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        atlas = bpy.data.objects["Cape"].material_slots[0].material
        self.assertTrue(any(n.type == "MIX" for n in atlas.node_tree.nodes))    # it's true

    def test_a_tint_in_another_colour(self):
        self.tint(self.body, (0.1, 0.1, 1))
        self.tint(self.cape, (1, 0.1, 0.1))
        self.assertSaid("Base Color")

    def test_a_curve_or_ramp_with_other_points(self):
        for idname in ("ShaderNodeRGBCurve", "ShaderNodeValToRGB"):
            with self.subTest(node=idname):
                nodes = [self.between(mat, "D", idname) for mat in (self.body, self.cape)]
                self.assertEqual(self.said(), [])
                if idname == "ShaderNodeRGBCurve":
                    nodes[0].mapping.curves[3].points.new(0.5, 0.9)
                else:
                    nodes[0].color_ramp.elements[0].color = (1, 0, 0, 1)
                self.assertSaid("Base Color")
                for mat, node in zip((self.body, self.cape), nodes):
                    mat.node_tree.nodes.remove(node)
                    mat.node_tree.links.new(texture(mat, "D").outputs[0], bsdf(mat).inputs["Base Color"])

    def test_another_channel_order(self):
        coat = self.make("Coat", x=4, ORM=(255, 200, 0))
        sep = next(n for n in self.body.node_tree.nodes if n.type == "SEPARATE_COLOR")
        self.body.node_tree.links.new(sep.outputs[0], bsdf(self.body).inputs["Roughness"])      # R instead of G
        self.assertEqual(coat.name, "Coat")
        self.assertSaid("Roughness/Metallic", on="Cape, Coat")

    def test_a_procedural_bump_behind_the_normal_map(self):
        nt, shader = self.body.node_tree, bsdf(self.body)
        bump = nt.nodes.new("ShaderNodeBump")
        nt.links.new(nt.nodes.new("ShaderNodeTexNoise").outputs[0], bump.inputs["Height"])
        nt.links.new(shader.inputs["Normal"].links[0].from_socket, bump.inputs["Normal"])
        nt.links.new(bump.outputs[0], shader.inputs["Normal"])
        self.assertSaid("Normal")

    # -- and its settings --------------------------------------------------

    def test_settings_of_the_shader(self):
        inputs = bsdf(self.body).inputs
        inputs["Transmission Weight"].default_value = 1.0
        inputs["Coat Weight"].default_value = 0.5
        self.assertSaid("Transmission", "Coat")

    def test_settings_of_the_material(self):
        self.cape.use_backface_culling = True
        self.assertSaid("Backface Culling")

    def test_another_shader(self):
        nt = self.cape.node_tree
        glow = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(texture(self.cape, "D").outputs[0], glow.inputs[0])
        nt.links.new(glow.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
        self.assertSaid("Shader")

    # -- a map the body doesn't have is plugged in the usual way -----------

    def test_nodes_on_a_map_that_only_the_others_have(self):
        glow = self.make("Glow", x=4, D=BLUE, E=GREEN)
        bsdf(glow).inputs["Emission Strength"].default_value = 1
        self.assertEqual(self.said(), [])
        self.between(glow, "E", "ShaderNodeHueSaturation", i1=0.2)
        self.assertEqual(self.said(), ["Glow: nodes and settings on Emission are lost in this set"])

    # -- an input without a texture anywhere in the set --------------------

    def test_the_same_nodes_instead_of_a_texture(self):
        coat = self.make("Coat", x=4, D=BLUE)
        noise = []
        for mat in (self.cape, coat):
            nt = mat.node_tree
            noise.append(nt.nodes.new("ShaderNodeTexNoise"))
            nt.links.new(noise[-1].outputs[0], bsdf(mat).inputs["Roughness"])
            nt.links.new(noise[-1].outputs[1], bsdf(mat).inputs["Emission Color"])
            bsdf(mat).inputs["Emission Strength"].default_value = 2

        def differs():
            self.said()
            self.item("Body").exclude = True
            return [w.split(":")[1].split()[0] for w in self.warnings() if "differs" in w]
        self.assertEqual(differs(), [])                 # they all keep the noise they had
        bsdf(coat).inputs["Emission Strength"].default_value = 4
        self.assertEqual(differs(), ["Emission"])
        noise[0].inputs["Scale"].default_value = 50
        self.assertEqual(differs(), ["Roughness/Metallic", "Emission"])

    # -- masked sets -------------------------------------------------------

    def test_where_transparency_comes_from_makes_no_difference(self):
        nt = self.body.node_tree
        opacity = self.image("Body_OP", (128, 128, 128), "Non-Color")
        nt.links.new(add_texture(self.body, opacity, "OP").outputs[0], bsdf(self.body).inputs["Alpha"])
        texture(self.cape, "D").image = self.image("Cape_RGBA_D", (*GREEN, 128))
        self.cape.node_tree.links.new(texture(self.cape, "D").outputs["Alpha"], bsdf(self.cape).inputs["Alpha"])
        self.assertEqual(self.said(), [])
        self.assertTrue(self.item("Cape").masked)
        invert = self.between(self.body, "OP", "ShaderNodeInvert")
        self.assertSaid("Alpha")
        invert.mute = True
        self.assertEqual(self.said(), [])

    def alpha(self, mat, hard=False):
        """Plug in the alpha of the colour texture, through a Math node that gives it a hard edge or not."""
        nt = mat.node_tree
        texture(mat, "D").image = self.image(mat.name + "_RGBA_D", (*GREEN, 128))
        source = texture(mat, "D").outputs["Alpha"]
        if hard:
            cut = nt.nodes.new("ShaderNodeMath")
            cut.operation = "GREATER_THAN"
            nt.links.new(source, cut.inputs[0])
            source = cut.outputs[0]
        nt.links.new(source, bsdf(mat).inputs["Alpha"])

    def test_a_hard_edge_on_transparency(self):
        for on_body, on_cape, says in ((False, False, False), (True, False, True), (True, True, False), (False, True, True)):
            with self.subTest(body=on_body, cape=on_cape):
                self.alpha(self.body, on_body)
                self.alpha(self.cape, on_cape)
                self.assertEqual(self.said(), ["Set Main: Alpha set up differently on Cape, all get what Body has"] * says)

    def test_a_hard_edge_next_to_an_opacity_map(self):
        # that one is plugged straight into Alpha, for the whole set
        self.alpha(self.body, hard=True)
        opacity = add_texture(self.cape, self.image("Cape_OP", (128, 128, 128), "Non-Color"), "OP")
        self.cape.node_tree.links.new(opacity.outputs[0], bsdf(self.cape).inputs["Alpha"])
        self.assertEqual(self.said(), ["Body: nodes and settings on Alpha are lost in this set"])
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})
        atlas = bpy.data.objects["Body"].material_slots[0].material
        self.assertEqual(bsdf(atlas).inputs["Alpha"].links[0].from_node.type, "TEX_IMAGE")      # it's true

    def test_a_material_without_a_principled_shader(self):
        lava = self.make("Lava", x=4, D=BLUE)
        nt = lava.node_tree
        nt.nodes.remove(bsdf(lava))
        glow = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(texture(lava, "D").outputs[0], glow.inputs[0])
        nt.links.new(glow.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0])
        self.assertSaid("Shader", on="Lava")
        for it in self.state.items:
            it.set_name = "Main" if it.name != "Body" else "Other"
        self.assertEqual([w for w in self.warnings() if "set up" in w],
                         ["Set Main: Shader set up differently on Lava, all get what Cape has"])
