# SPDX-License-Identifier: GPL-3.0-or-later
"""UV maps: none may be lost by Pack and Revert, and the one the textures use is the one packed."""
import bmesh
import bpy
import numpy as np

from scenes import BLUE, RED, SceneCase, add_texture, bsdf, flat, material, pixel, plane, shown, texture


def uv_maps(mesh):
    """{name: coordinates} of every UV map."""
    out = {}
    for layer in mesh.uv_layers:
        a = np.empty(len(layer.data) * 2, np.float32)
        layer.data.foreach_get("uv", a)
        out[layer.name] = [round(float(x), 4) for x in a]
    return out


def add_uv_map(mesh, name, scale):
    """A new UV map with the first one's coordinates, scaled so each map can be told apart."""
    a = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers[0].data.foreach_get("uv", a)
    layer = mesh.uv_layers.new(name=name)
    layer.data.foreach_set("uv", a * scale)


class ExistingAtlasUV(SceneCase):
    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)), uv_map="AtlasUV")

    def test_eight_uv_maps_with_one_called_atlasuv_block_pack(self):
        me = self.body.data
        for i in range(7):
            add_uv_map(me, f"UV{i}", 0.1 * (i + 1))
        before = uv_maps(me)
        self.plan()
        self.assertTrue(any("8 UV maps" in p and "Body" in p for p in self.problems()), self.problems())
        with self.assertRaises(RuntimeError):
            bpy.ops.om3d.atlas_pack()
        self.assertEqual(uv_maps(me), before)

    def test_seven_uv_maps_come_back(self):
        me = self.body.data
        for i in range(6):
            add_uv_map(me, f"UV{i}", 0.1 * (i + 1))
        self.check_round_trip()

    def test_a_mesh_packed_before_keeps_its_older_maps(self):
        for i, name in enumerate(("AtlasUV_prev", "AtlasUV_prev2", "UVMap")):
            add_uv_map(self.body.data, name, 0.1 * (i + 1))
        self.check_round_trip()

    def test_it_is_on_for_render_again_when_it_is_not_the_first(self):
        me = self.body.data
        me.uv_layers["AtlasUV"].name = "UVMap"
        add_uv_map(me, "AtlasUV", 0.5)
        me.uv_layers["AtlasUV"].active_render = True
        me.uv_layers.active = me.uv_layers["AtlasUV"]
        self.check_round_trip()
        self.assertEqual([l.name for l in me.uv_layers if l.active_render], ["AtlasUV"])
        self.assertEqual(me.uv_layers.active.name, "AtlasUV")

    def check_round_trip(self):
        me = self.body.data
        before = uv_maps(me)
        self.pack()
        self.assertEqual(len(me.uv_layers), len(before) + 1)
        self.revert()
        self.assertEqual(uv_maps(me), before)
        self.assertEqual(list(uv_maps(me)), list(before))


class UvEditorState(SceneCase):
    """What the artist set up in the UV editor comes back with Revert."""

    def setUp(self):
        super().setUp()
        self.body = plane("Body", material("Body", D=self.image("Body_D", RED)))
        self.me = self.body.data
        add_uv_map(self.me, "Second", 0.5)

    def pins(self):
        out = {}
        for layer in self.me.uv_layers:
            a = np.empty(len(layer.data), bool)
            layer.data.foreach_get("pin_uv", a)
            out[layer.name] = a.tolist()
        return out

    def maps_on(self):
        """The maps that are active, on for render and on for cloning."""
        return (self.me.uv_layers.active.name, [l.name for l in self.me.uv_layers if l.active_render],
                [l.name for l in self.me.uv_layers if l.active_clone])

    def test_pinned_uvs(self):
        before = {"UVMap": [True, False, True, False], "Second": [False, True, False, False]}
        bm = bmesh.new()
        bm.from_mesh(self.me)
        for name, pinned in before.items():
            layer = bm.loops.layers.uv[name]
            for loop, pin in zip(next(iter(bm.faces)).loops, pinned):
                loop[layer].pin_uv = pin
        bm.to_mesh(self.me)
        bm.free()
        self.assertEqual(self.pins(), before)
        self.pack()
        packed = self.pins()
        self.assertEqual(packed.pop("AtlasUV"), [False] * 4)
        self.assertEqual(packed, before)
        self.revert()
        self.assertEqual(self.pins(), before)

    def check_round_trip(self):
        before = self.maps_on()
        self.pack()
        self.assertEqual(self.maps_on()[:2], ("AtlasUV", ["AtlasUV"]))
        self.revert()
        self.assertEqual(self.maps_on(), before)

    def test_the_map_you_were_editing_and_the_clone_map(self):
        self.me.uv_layers.active = self.me.uv_layers["Second"]
        self.me.uv_layers["Second"].active_clone = True
        self.check_round_trip()

    def test_a_map_called_atlasuv_that_you_were_editing(self):
        self.me.uv_layers["Second"].name = "AtlasUV"
        self.me.uv_layers.active = self.me.uv_layers["AtlasUV"]
        self.me.uv_layers["AtlasUV"].active_clone = True
        self.check_round_trip()


class NamedUvMap(SceneCase):
    """The textures read UV map "Bake" through a UV Map node, but "Lightmap" is the one
    switched on for render."""

    def setUp(self):
        super().setUp()
        halves = flat(RED)
        halves[:, 32:] = BLUE
        self.mat = material("Body", D=self.image("Body_D", halves))
        self.body = plane("Body", self.mat, uv_map="Lightmap")
        add_uv_map(self.body.data, "Bake", 1.0)
        for layer, shift in (("Lightmap", 0.1), ("Bake", 0.6)):     # red half, blue half
            for loop in self.body.data.uv_layers[layer].data:
                loop.uv = (loop.uv[0] * 0.3 + shift, loop.uv[1] * 0.3)

    def read_with(self, name, through=None):
        """Wire a UV Map node to the colour texture, optionally through another node."""
        nt = self.mat.node_tree
        out = nt.nodes.new("ShaderNodeUVMap")
        out.uv_map = name
        out = out.outputs[0]
        if through:
            node = nt.nodes.new(through)
            nt.links.new(out, node.inputs["Vector"] if "Vector" in node.inputs else node.inputs[0])
            out = node.outputs[0]
        nt.links.new(out, texture(self.mat, "D").inputs["Vector"])

    def read_with_attribute(self, name, kind="GEOMETRY"):
        node = self.mat.node_tree.nodes.new("ShaderNodeAttribute")
        node.attribute_type, node.attribute_name = kind, name
        self.mat.node_tree.links.new(node.outputs["Vector"], texture(self.mat, "D").inputs["Vector"])

    def check_blocked(self):
        self.plan()
        said = " ".join(self.problems())
        for word in ("Body", "'Bake'", "'Lightmap'", "camera icon"):
            self.assertIn(word, said)

    def test_reading_another_uv_map_blocks_pack(self):
        self.read_with("Bake")
        self.check_blocked()

    def test_it_is_seen_through_a_mapping_node_or_a_reroute(self):
        for through in ("ShaderNodeMapping", "NodeReroute"):
            with self.subTest(through=through):
                self.read_with("Bake", through)
                self.check_blocked()

    def test_a_map_picked_with_an_attribute_node_blocks_too(self):
        self.read_with_attribute("Bake")
        self.check_blocked()

    def test_an_attribute_node_that_reads_the_render_map_or_no_uv_map_is_fine(self):
        for name, kind in (("Lightmap", "GEOMETRY"), ("Bake", "OBJECT"), ("weights", "GEOMETRY")):
            with self.subTest(name=name, kind=kind):
                self.read_with_attribute(name, kind)
                self.plan()
                self.assertEqual(self.problems(), [])

    def test_textures_that_read_different_maps_get_no_advice_to_switch(self):
        # the colour reads whatever is on for render, the other texture always reads "Bake"
        other = add_texture(self.mat, self.image("Body_N", (128, 128, 255), "Non-Color"), "N")
        nt = self.mat.node_tree
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(other.outputs[0], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], bsdf(self.mat).inputs["Normal"])
        out = nt.nodes.new("ShaderNodeUVMap")
        out.uv_map = "Bake"
        nt.links.new(out.outputs[0], other.inputs["Vector"])
        self.plan()
        said = " ".join(self.problems())
        self.assertIn("Bake, Lightmap", said)
        self.assertIn("can only move one", said)
        self.assertNotIn("camera icon", said)       # that would change what the colour reads

    def test_a_texture_that_nothing_uses_does_not_count(self):
        self.read_with("Bake")
        add_texture(self.mat, self.image("Body_N", (128, 128, 255), "Non-Color"))
        self.check_blocked()

    def test_nodes_wired_in_a_loop_do_not_hang_the_scan(self):
        nt = self.mat.node_tree
        a, b = (nt.nodes.new("ShaderNodeMapping") for _ in range(2))
        nt.links.new(a.outputs[0], b.inputs["Vector"])
        nt.links.new(b.outputs[0], a.inputs["Vector"])
        nt.links.new(b.outputs[0], texture(self.mat, "D").inputs["Vector"])
        self.plan()
        self.assertEqual(self.problems(), [])

    def test_with_that_map_on_for_render_it_packs_with_the_right_colour(self):
        self.read_with("Bake")
        self.body.data.uv_layers["Bake"].active_render = True
        self.pack()
        self.assertColour(shown(self.body, texture(self.body.material_slots[0].material, "D")), BLUE)

    def test_a_name_the_mesh_does_not_have_does_not_block(self):
        self.read_with("Gone")
        self.pack()


class ModifiersThatMoveUvs(SceneCase):
    """A modifier gets the UVs that Pack moved into a tile, so one that flips or shifts them can
    end up in the tile next to it. The warning has to match what really happens."""

    def drawn(self, obj):
        """The colour in the middle of every face, modifiers included."""
        shape = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = shape.to_mesh()
        uv = next(l for l in me.uv_layers if l.active_render).uv
        image = texture(obj.material_slots[0].material, "D").image
        colours = [pixel(image, *(np.mean([uv[i].vector[:] for i in p.loop_indices], axis=0) % 1))
                   for p in me.polygons]
        shape.to_mesh_clear()
        return np.array(colours)

    def check(self, kind, warned, neighbour=True, **settings):
        with self.subTest(kind=kind, neighbour=neighbour, **settings):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            self.use_scene()
            ramp = np.zeros((64, 64, 3), np.uint8)      # another colour at every spot
            ramp[..., 0], ramp[..., 1] = np.arange(64) * 4, np.arange(64)[:, None] * 4
            body = plane("Body", material("Body", D=self.image("Body_D", ramp)))
            for loop in body.data.uv_layers[0].data:
                loop.uv = loop.uv[0] * 0.3 + 0.1, loop.uv[1] * 0.3 + 0.1
            if neighbour:
                plane("Belt", material("Belt", D=self.image("Belt_D", BLUE)), x=5)
            m = body.modifiers.new(kind, kind)
            if kind == "UV_PROJECT":
                m.projectors[0].object = bpy.data.objects.new("Projector", None)
            for name, value in settings.items():
                setattr(m, name, value)
            self.plan()
            said = [w for w in self.warnings() if "changes UVs" in w and "Body" in w]
            before = self.drawn(body)
            self.pack()
            changed = np.abs(self.drawn(body) - before).max() > 0.1
            self.assertEqual((bool(said), bool(changed)), (warned, warned), said)

    def test_a_mirror_that_flips_uvs(self):
        self.check("MIRROR", True, use_mirror_u=True)
        self.check("MIRROR", True, use_mirror_v=True)
        self.check("MIRROR", True, use_mirror_v=True, show_viewport=True, show_render=False)

    def test_a_flip_inside_a_sheet_of_its_own_is_fine(self):
        self.check("MIRROR", False, neighbour=False, use_mirror_u=True)

    def test_a_shift_by_part_of_a_tile(self):
        self.check("MIRROR", True, offset_u=0.25)
        self.check("ARRAY", True, count=3, offset_v=0.25)

    def test_a_shift_by_whole_tiles_is_fine(self):
        self.check("MIRROR", False, offset_u=1.0)
        self.check("ARRAY", False, count=3, offset_v=-1.0)

    def test_uv_warp_and_uv_project(self):
        self.check("UV_WARP", True, uv_layer="UVMap", offset=(0.25, 0.0))
        self.check("UV_WARP", True, neighbour=False, uv_layer="UVMap", offset=(0.25, 0.0))
        self.check("UV_PROJECT", True, uv_layer="UVMap")

    def test_modifiers_that_leave_uvs_alone(self):
        self.check("MIRROR", False)
        self.check("ARRAY", False, count=3)
        self.check("SUBSURF", False)
        self.check("MIRROR", False, use_mirror_u=True, show_viewport=False, show_render=False)
