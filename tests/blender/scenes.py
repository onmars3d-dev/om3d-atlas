# SPDX-License-Identifier: GPL-3.0-or-later
"""Small scenes for the Blender tests. Everything is built here, no private files needed."""
import os
import shutil
import struct
import tempfile
import unittest
import zlib
from types import SimpleNamespace

import bpy
import numpy as np

import om3d_atlas
from om3d_atlas import packer

RED, GREEN, BLUE = (200, 30, 30), (30, 200, 30), (30, 30, 200)


def write_png(path, arr):
    """Write (h, w, channels) uint8 or uint16 values to a PNG exactly. Row 0 is the bottom, as
    in Blender."""
    a = np.asarray(arr)[::-1]
    a = a.astype(">u2" if a.dtype == np.uint16 else np.uint8)
    h, w, c = a.shape
    data = b"".join(b"\0" + row.tobytes() for row in a)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n"
                 + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8 * a.itemsize, {1: 0, 3: 2, 4: 6}[c], 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(data, 1)) + chunk(b"IEND", b""))
    return path


def flat(colour, size=64):
    a = np.zeros((size, size, len(colour)), np.uint8)
    a[:] = colour
    return a


def bsdf(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def add_texture(mat, image, label=""):
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    if label:
        node.name = node.label = label
    return node


def texture(mat, label):
    """The image node called *label*, in an original material or the atlas copy of it."""
    return next((n for n in mat.node_tree.nodes
                 if n.type == "TEX_IMAGE" and label in (n.name, n.label)), None)


def material(name, D=None, ORM=None, N=None, OP=None, E=None):
    """A Principled material with each image wired the usual way."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt, shader = mat.node_tree, bsdf(mat)
    if D:
        nt.links.new(add_texture(mat, D, "D").outputs["Color"], shader.inputs["Base Color"])
    if ORM:
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(add_texture(mat, ORM, "ORM").outputs["Color"], sep.inputs[0])
        nt.links.new(sep.outputs[1], shader.inputs["Roughness"])
        nt.links.new(sep.outputs[2], shader.inputs["Metallic"])
    if N:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(add_texture(mat, N, "N").outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], shader.inputs["Normal"])
    if OP:
        nt.links.new(add_texture(mat, OP, "OP").outputs["Color"], shader.inputs["Alpha"])
    if E:
        nt.links.new(add_texture(mat, E, "E").outputs["Color"], shader.inputs["Emission Color"])
    return mat


def plane(name, mats, uv_map="UVMap", x=0.0):
    """A 1 m quad with 0-1 UVs. With several materials it gets one quad per material."""
    mats = mats if isinstance(mats, (list, tuple)) else [mats]
    verts, faces = [], []
    for i in range(len(mats)):
        k = len(verts)
        verts += [(x + i, 0, 0), (x + i + 1, 0, 0), (x + i + 1, 1, 0), (x + i, 1, 0)]
        faces.append((k, k + 1, k + 2, k + 3))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    layer = me.uv_layers.new(name=uv_map)
    for i, loop in enumerate(layer.data):
        loop.uv = ((0, 0), (1, 0), (1, 1), (0, 1))[i % 4]
    for i, m in enumerate(mats):
        me.materials.append(m)
        me.polygons[i].material_index = i
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def pixel(image, u, v):
    w, h = image.size
    a = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[min(int(v * h), h - 1), min(int(u * w), w - 1)]


def shown(obj, node, u=0.5, v=0.5, slot=0):
    """What an image node shows on *obj*'s quad with that material slot, at (u, v) of the quad."""
    layer = next(l for l in obj.data.uv_layers if l.active_render)
    poly = next(p for p in obj.data.polygons if p.material_index == slot)
    a, c = (np.array(layer.data[poly.loop_start + i].uv) for i in (0, 2))
    return pixel(node.image, *(a + (c - a) * (u, v)))


class Context:
    """bpy.context with a window manager that notes the dialog instead of opening it."""

    def __init__(self):
        self.window_manager = self
        self.asked = []             # the keyword arguments of every dialog

    def __getattr__(self, name):
        return getattr(bpy.context, name)

    def invoke_confirm(self, op, event, **kw):
        self.asked.append(kw)
        return {"RUNNING_MODAL"}

    def invoke_props_dialog(self, op, **kw):
        self.asked.append(kw)
        return {"RUNNING_MODAL"}


class Layout:
    """Stands in for the layout of a panel or dialog and notes the text and buttons it would show."""

    def __init__(self):
        self.text = []
        self.buttons = []           # names of the operators
        self.settings = []          # and what each is set to

    def label(self, text="", **kw):
        self.text.append(text)

    def operator(self, name, text="", **kw):
        self.buttons.append(name)
        self.settings.append(SimpleNamespace())
        if text:
            self.text.append(text)
        return self.settings[-1]

    def __getattr__(self, name):        # box, column, row, prop... : all the same layout
        return lambda *args, **kw: self


def draw_step(panel):
    """What the panel of a step shows now, as a Layout."""
    step = SimpleNamespace(layout=Layout())
    step.gate = lambda *args, **kw: om3d_atlas._AtlasStep.gate(step, *args, **kw)
    panel.draw(step, bpy.context)
    return step.layout


class SceneCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.dir = tempfile.mkdtemp(prefix="om3d_atlas_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.out = os.path.join(self.dir, "Textures", "Atlas")
        self.use_scene()

    def use_scene(self):
        self.state = bpy.context.scene.om3d_atlas
        self.state.prefix = "Knight"
        self.state.output_dir = self.out
        self.state.target_td = 0.1

    def image(self, name, pixels, space="sRGB", size=64):
        """A PNG on disk, loaded. pixels: one colour, or a (h, w, channels) array."""
        arr = pixels if hasattr(pixels, "shape") else flat(pixels, size)
        img = bpy.data.images.load(write_png(os.path.join(self.dir, "src", name + ".png"), arr))
        img.colorspace_settings.name = space
        return img

    def plan(self):
        bpy.ops.om3d.atlas_scan()
        bpy.ops.om3d.atlas_auto_plan()

    def problems(self):
        return packer.problems(bpy.context)

    def warnings(self):
        return packer.warnings(bpy.context)

    def pack(self):
        self.plan()
        self.assertEqual(self.problems(), [])
        self.assertEqual(bpy.ops.om3d.atlas_pack(), {"FINISHED"})

    def revert(self, action="KEEP"):
        self.assertEqual(bpy.ops.om3d.atlas_revert(file_action=action), {"FINISHED"})

    def item(self, name):
        return self.state.items[name]

    def link(self, kind, *ids, name=""):
        """Write each datablock to a library of its own, under *name* if given, clear the scene
        and link them back in."""
        libraries = []
        for n, i in enumerate(ids):
            was, i.name = i.name, name or i.name
            libraries.append((i.name, os.path.join(self.dir, f"library{n}.blend")))
            bpy.data.libraries.write(libraries[n][1], {i}, fake_user=True)
            i.name = was
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.use_scene()
        linked = []
        for name, path in libraries:
            with bpy.data.libraries.load(path, link=True) as (_there, here):
                setattr(here, kind, [name])
            linked += getattr(here, kind)
        return linked

    def assertColour(self, got, want, places=0.02):
        """got: pixel values. want: 0-255 values, as given to image()."""
        want = [c / 255.0 for c in want]
        self.assertTrue(all(abs(float(g) - w) <= places for g, w in zip(got, want)),
                        f"{[round(float(g), 3) for g in got]} is not {[round(w, 3) for w in want]}")
