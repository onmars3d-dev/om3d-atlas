# SPDX-License-Identifier: GPL-3.0-or-later
"""Which image plays which role in a material, and what Scan notices about it."""
import bpy

from om3d_atlas import maps, packer, record
from scenes import SceneCase, add_texture, bsdf, material, plane, texture

GREY = (128, 128, 128)


class HeightThroughBump(SceneCase):
    def rock(self, normal_map):
        """A rock with a height texture on a Bump node, in front of a normal map if asked."""
        self.mat = material("Rock", D=self.image("Rock_D", GREY),
                            N=self.image("Rock_N", (200, 128, 230), "Non-Color") if normal_map else None)
        nt, normal = self.mat.node_tree, bsdf(self.mat).inputs["Normal"]
        bump = nt.nodes.new("ShaderNodeBump")
        if normal_map:
            nt.links.new(normal.links[0].from_socket, bump.inputs["Normal"])
        height = add_texture(self.mat, self.image("Rock_Height", GREY, "Non-Color"), "height")
        nt.links.new(height.outputs[0], bump.inputs["Height"])
        nt.links.new(bump.outputs[0], normal)
        found, rest = maps.discover(self.mat, maps.defaults())
        return {k: n.image.name for k, n in found.items()}, [n.image.name for n in rest]

    def test_a_height_texture_is_not_a_normal_map(self):
        self.assertEqual(self.rock(False), ({"D": "Rock_D.png"}, ["Rock_Height.png"]))

    def test_a_normal_map_behind_the_bump_is_found(self):
        self.assertEqual(self.rock(True), ({"D": "Rock_D.png", "N": "Rock_N.png"}, ["Rock_Height.png"]))

    def test_the_height_texture_is_reported_as_not_packed(self):
        self.rock(False)
        plane("Rock", self.mat)
        self.plan()
        self.assertTrue(any("not packed" in w and "Rock_Height" in w for w in self.warnings()), self.warnings())


class SeveralTexturesInOneInput(SceneCase):
    def mixed(self, factor=None, a=None, b=None):
        """A material whose Base Color is a Mix node. Returns {map key: file name}."""
        self.mat = material("Body")
        nt = self.mat.node_tree
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        colour = [s for s in mix.inputs if s.type == "RGBA"]
        for sock, name in ((mix.inputs[0], factor), *zip(colour, (a, b))):
            if name:
                nt.links.new(add_texture(self.mat, self.image(name, GREY), name).outputs[0], sock)
        nt.links.new(next(s for s in mix.outputs if s.type == "RGBA"), bsdf(self.mat).inputs["Base Color"])
        return self.found()

    def found(self):
        found, _rest = maps.discover(self.mat, maps.defaults())
        return {k: bpy.path.basename(n.image.filepath) for k, n in found.items()}

    def test_the_one_with_the_suffix_is_the_colour_map(self):
        self.assertEqual(self.mixed(factor="Body_DirtMask", a="Body_D"), {"D": "Body_D.png"})
        self.assertEqual(self.mixed(a="Rust", b="Body_BaseColor"), {"D": "Body_BaseColor.png"})

    def test_a_mask_that_mixes_two_colours_is_not_the_colour_map(self):
        self.assertEqual(self.mixed(factor="Grunge", b="Paint"), {"D": "Paint.png"})

    def test_a_texture_with_the_suffix_of_another_map_is_the_last_choice(self):
        self.assertEqual(self.mixed(a="Leaf_Opacity", b="Paint")["D"], "Paint.png")
        self.assertEqual(self.mixed(a="Leaf_Opacity")["D"], "Leaf_Opacity.png")

    def test_occlusion_from_the_orm_on_top_of_the_colour(self):
        # the ORM map feeds Base Color as well as Roughness and Metallic
        self.mixed(b="Paint")
        nt, shader = self.mat.node_tree, bsdf(self.mat)
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(add_texture(self.mat, self.image("Body_ORM", GREY, "Non-Color")).outputs[0], sep.inputs[0])
        mix = shader.inputs["Base Color"].links[0].from_node
        nt.links.new(sep.outputs[0], next(s for s in mix.inputs if s.type == "RGBA"))
        nt.links.new(sep.outputs[1], shader.inputs["Roughness"])
        nt.links.new(sep.outputs[2], shader.inputs["Metallic"])
        self.assertEqual(self.found(), {"D": "Paint.png", "ORM": "Body_ORM.png"})


class TexturesAddedAfterAScan(SceneCase):
    """Scan leaves a material without textures out. The artist didn't ask for that."""

    def setUp(self):
        super().setUp()
        plane("Body", material("Body", D=self.image("Body_D", GREY)))
        self.belt = plane("Belt", material("Belt"), x=2)
        self.plan()
        self.assertTrue(self.item("Belt").exclude)

    def add_the_texture(self):
        mat = self.belt.material_slots[0].material
        mat.node_tree.links.new(add_texture(mat, self.image("Belt_D", GREY)).outputs[0],
                                bsdf(mat).inputs["Base Color"])

    def test_it_is_packed_from_then_on(self):
        self.add_the_texture()
        self.pack()
        self.assertTrue(record.is_atlas_material(self.belt.material_slots[0].material))

    def test_pack_does_not_go_on_without_it(self):
        self.add_the_texture()
        with self.assertRaisesRegex(RuntimeError, "Belt: no set"):
            bpy.ops.om3d.atlas_pack()

    def test_one_that_the_artist_left_out_stays_out(self):
        self.add_the_texture()
        self.plan()
        self.item("Belt").exclude = True
        self.plan()
        self.assertTrue(self.item("Belt").exclude)


class DeletedAfterAScan(SceneCase):
    def test_the_list_does_not_keep_the_material_in_the_file(self):
        plane("Body", material("Body", D=self.image("Body_D", GREY), E=self.image("Body_E", GREY)))
        belt = plane("Belt", material("Belt", D=self.image("Belt_D", GREY)), x=2)
        self.plan()
        bpy.data.meshes.remove(belt.data)       # takes the object with it
        bpy.data.orphans_purge(do_recursive=True)
        bpy.context.view_layer.update()
        self.assertEqual([m.name for m in bpy.data.materials], ["Body"])
        self.assertEqual([i.name for i in bpy.data.images], ["Body_D.png", "Body_E.png"])
        # the panel shows the old list until the next scan
        self.assertEqual([it.name for it in self.state.items], ["Belt", "Body"])
        self.warnings()
        self.problems()
        packer.refresh_density(bpy.context, {"Belt", "Body"})
        self.pack()
        self.assertEqual([it.name for it in self.state.items], ["Body"])


class SeparateRoughness(SceneCase):
    """Roughness as its own texture isn't a map type Pack knows."""

    def part(self, name, x, rough=True, wired=True, **extra):
        mat = material(name, D=self.image(name + "_D", GREY), **extra)
        if rough:
            node = add_texture(mat, self.image(name + "_Rough", GREY, "Non-Color"), "rough")
            if wired:
                mat.node_tree.links.new(node.outputs[0], bsdf(mat).inputs["Roughness"])
        return plane(name, mat, x=x)

    def said(self):
        self.plan()
        self.assertEqual(self.problems(), [])
        return [w for w in self.warnings() if "will look wrong" in w]

    def test_the_warning_names_the_texture_every_object_will_get(self):
        self.part("A", 0)
        self.part("B", 2)
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        for word in ("Set Main", "all its objects", "A_Rough.png"):
            self.assertIn(word, said[0])
        self.assertNotIn("B_Rough", said[0])
        self.pack()         # and that is what happens
        self.assertEqual(texture(bpy.data.objects["B"].material_slots[0].material, "rough").image.name,
                         "A_Rough.png")

    def test_a_texture_that_is_dropped_is_named(self):
        self.part("A", 0, rough=False)
        self.part("B", 2)
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("B loses B_Rough.png", said[0])

    def data(self, name):
        return self.image(name, (128, 128, 255), "Non-Color")

    def test_a_texture_that_the_orm_map_of_another_part_replaces(self):
        # the atlas material is a copy of A, but its roughness comes from the ORM atlas
        self.part("A", 0, N=self.data("A_N"))
        self.part("B", 2, rough=False, ORM=self.data("B_ORM"))
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("A loses A_Rough.png", said[0])
        self.assertNotIn("all its objects", said[0])
        self.pack()         # and that is what happens
        rough = bsdf(bpy.data.objects["A"].material_slots[0].material).inputs["Roughness"]
        self.assertEqual(rough.links[0].from_node.type, "SEPARATE_COLOR")

    def test_a_height_that_the_normal_map_of_another_part_replaces(self):
        mat = self.part("A", 0, rough=False, ORM=self.data("A_ORM")).material_slots[0].material
        bump = mat.node_tree.nodes.new("ShaderNodeBump")
        mat.node_tree.links.new(add_texture(mat, self.data("A_Height")).outputs[0], bump.inputs["Height"])
        mat.node_tree.links.new(bump.outputs[0], bsdf(mat).inputs["Normal"])
        self.part("B", 2, rough=False, N=self.data("B_N"))
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("A loses A_Height.png", said[0])

    def test_a_texture_that_also_shows_somewhere_else_stays(self):
        mat = self.part("A", 0, N=self.data("A_N")).material_slots[0].material
        mat.node_tree.links.new(texture(mat, "rough").outputs[0], bsdf(mat).inputs["Specular IOR Level"])
        self.part("B", 2, rough=False, ORM=self.data("B_ORM"))
        said = self.said()
        self.assertEqual(len(said), 1, self.warnings())
        self.assertIn("all its objects will use A_Rough.png", said[0])

    def test_a_texture_that_nothing_uses_does_no_harm(self):
        self.part("A", 0, wired=False)
        self.part("B", 2, rough=False)
        self.assertEqual(self.said(), [])
        self.assertTrue(any("not packed" in w for w in self.warnings()))
