# SPDX-License-Identifier: GPL-3.0-or-later
"""Map types and texture discovery.

A map type is a row in the add-on preferences (key, suffixes, colorspace,
fill colour, is-normal, shader socket). Discovery finds which image in a
material plays which role: node tree first, filename suffix as fallback.
"""
import os

import bpy
import numpy as np

from . import imaging

# key, suffixes, colorspace, fill RGBA, is_normal, socket
DEFAULT_TYPES = (
    ("D", "_D,_BaseColor,_Albedo,_Diffuse,_Color", "sRGB", (0.0, 0.0, 0.0, 1.0), False, "BASE"),
    ("ORM", "_ORM,_OcclusionRoughnessMetallic", "Non-Color", (1.0, 0.5, 0.0, 1.0), False, "ORM"),
    ("N", "_N,_Normal,_NRM", "Non-Color", (0.5, 0.5, 1.0, 1.0), True, "NORMAL"),
    ("OP", "_OP,_Opacity,_Alpha", "Non-Color", (1.0, 1.0, 1.0, 1.0), False, "ALPHA"),
    ("E", "_E,_Emissive,_Emission", "sRGB", (0.0, 0.0, 0.0, 1.0), False, "EMISSION"),
)

SOCKETS = {
    "BASE": ("Base Color",),
    "ORM": ("Roughness", "Metallic"),
    "NORMAL": ("Normal",),
    "ALPHA": ("Alpha",),
    "EMISSION": ("Emission Color", "Emission"),
}


# How a map is named in messages about a material's values.
LABELS = {"BASE": "Base Color", "ORM": "Roughness/Metallic", "NORMAL": "Normal",
          "ALPHA": "Alpha", "EMISSION": "Emission"}


class MapType:
    __slots__ = ("key", "suffixes", "colorspace", "fill", "is_normal", "socket")

    def __init__(self, key, suffixes, colorspace, fill, is_normal, socket):
        self.key = key
        self.suffixes = [s.strip() for s in suffixes.split(",") if s.strip()]
        self.colorspace = colorspace
        self.fill = tuple(fill)
        self.is_normal = is_normal
        self.socket = socket


def defaults():
    return [MapType(*row) for row in DEFAULT_TYPES]


def from_prefs(prefs):
    """MapType list from the preferences table (defaults when empty or missing)."""
    if prefs is None or not len(prefs.map_types):
        return defaults()
    return [MapType(r.key, r.suffixes, r.colorspace, r.fill, r.is_normal, r.socket)
            for r in prefs.map_types if r.key]


def _output(nt):
    outs = [n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"]
    return next((n for n in outs if n.is_active_output), outs[0] if outs else None)


def _principled(nt):
    out = _output(nt)
    bsdf = [n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"]
    if out and out.inputs["Surface"].is_linked:
        n = out.inputs["Surface"].links[0].from_node
        if n.type == "BSDF_PRINCIPLED":
            return n
    return bsdf[0] if bsdf else None


def _upstream_images(socket, depth=0, through_separate=False, seen=None):
    """Yield (image_node, passed_through_separate, name of the output used) feeding *socket*."""
    if seen is None:
        seen = set()
    if depth > 12:
        return
    for link in socket.links:
        node = link.from_node
        if node.as_pointer() in seen:
            continue
        seen.add(node.as_pointer())
        if node.type == "TEX_IMAGE":
            if node.image:
                yield node, through_separate, link.from_socket.name
            continue
        sep = through_separate or node.type in {"SEPARATE_COLOR", "SEPRGB", "SEPARATE_RGB"}
        # a Bump node's height is no normal map; a normal map can sit behind it
        inputs = [node.inputs["Normal"]] if node.type == "BUMP" else node.inputs
        for inp in sorted(inputs, key=lambda s: s.name in {"Factor", "Fac"}):   # a mask comes last
            if inp.is_linked:
                yield from _upstream_images(inp, depth + 1, sep, seen)


def _stem(image):
    name = os.path.basename(bpy.path.abspath(image.filepath)) if image.filepath else image.name
    return os.path.splitext(name)[0]


def discover(material, types):
    """Return ({key: image_node}, [unclassified image nodes])."""
    found = {}
    if not material or not getattr(material, "use_nodes", True) or not material.node_tree:
        return found, []
    nt = material.node_tree
    images = [n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image]
    bsdf = _principled(nt)
    by_suffix = sorted(((s.lower(), t) for t in types for s in t.suffixes),
                       key=lambda x: -len(x[0]))

    def named(node):
        """The map type that the file name of the node's image stands for, or None."""
        stem = _stem(node.image).lower()
        return next((t for s, t in by_suffix if stem.endswith(s)), None)

    used = set()
    base = None         # the base colour image; found first, whatever the order of the table
    if bsdf:
        for t in sorted(types, key=lambda t: t.socket != "BASE"):
            if t.key in found or t.socket not in SOCKETS:
                continue
            feeding = []
            for sock in (bsdf.inputs.get(n) for n in SOCKETS[t.socket]):
                for node, via_sep, output in _upstream_images(sock) if sock else ():
                    if t.socket == "ORM" and not via_sep:
                        continue
                    if node.as_pointer() in used:
                        continue
                    if t.socket == "ALPHA" and output == "Alpha" and node.image == base:
                        continue    # the base colour's own alpha in a second node: base_alpha_node
                    feeding.append(node)
            if not feeding:
                continue
            # of several, the first one named like this map, else the first not named like another
            node = min(feeding, key=lambda n: (named(n) is not t, named(n) is not None))
            if t.socket == "BASE":
                base = node.image
            found[t.key] = node
            used.add(node.as_pointer())
    # suffix fallback for anything the node pass missed
    rest = []
    for node in images:
        if node.as_pointer() in used or any(n.image == node.image for n in found.values()):
            continue
        hit = named(node)
        if hit and hit.key not in found:
            found[hit.key] = node
            used.add(node.as_pointer())
        else:
            rest.append(node)
    return found, rest


def _alpha_socket(material):
    bsdf = _principled(material.node_tree)
    return bsdf.inputs.get("Alpha") if bsdf else None


def opacity_channel(material, node):
    """The channel of an opacity map that the shader's Alpha reads: 3 when the node's Alpha
    output is used, 0 (red) when its Color is."""
    sock = _alpha_socket(material)
    if sock is not None and any(n == node and output == "Alpha" for n, _, output in _upstream_images(sock)):
        return 3
    return 0


def base_alpha_node(material, found, types):
    """The base colour image node when that image's alpha drives the shader's Alpha (hair
    cards, lashes), or None. The link may come from a second node with the same image, which
    is what Blender's FBX importer builds. A separate opacity map wins, if it is plugged in."""
    if not material or not material.node_tree:
        return None
    if {t.key for t in types if t.socket == "ALPHA" and t.key in found} - set(unplugged(material, found)):
        return None
    sock = _alpha_socket(material)
    if sock is None or not sock.is_linked:
        return None
    feeding = [node.image for node, _, _ in _upstream_images(sock)]
    for t in types:
        node = found.get(t.key) if t.socket == "BASE" else None
        if node is not None and node.image in feeding:
            return node
    return None


def _upstream_nodes(socket, stop=None):
    """Every node that feeds *socket*, directly or through others. What feeds the node *stop*
    is left out."""
    seen, todo = {}, [socket]
    while todo:
        for link in todo.pop().links:
            node = link.from_node
            if node.name not in seen:
                seen[node.name] = node
                if node != stop:
                    todo += [i for i in node.inputs if i.is_linked]
    return list(seen.values())


def see_through(material, found):
    """Whether a Transparent BSDF makes the material see-through, which Pack doesn't read:
    "" no, "map" where the alpha of a packed map says so (the atlas gets no alpha for it, so it
    comes out solid), "other" by a value or something else (an atlas copy of it still has that)."""
    out = _output(material.node_tree) if material.node_tree else None
    nodes = _upstream_nodes(out.inputs["Surface"]) if out else []
    if not any(n.type == "BSDF_TRANSPARENT" for n in nodes):
        return ""
    packed = {n.image for n in found.values()}
    for mix in (n for n in nodes if n.type == "MIX_SHADER"):
        if any(n.image in packed and output == "Alpha" for n, _, output in _upstream_images(mix.inputs[0])):
            return "map"
    return "other"


def ways_out(material, nodes):
    """{image name: ways} for those of *nodes* that reach the material output, so removing or
    swapping them shows. ways: names of the Principled inputs they feed, "" for any other way."""
    nt = material.node_tree
    out = _output(nt) if nt else None
    if out is None:
        return {}
    bsdf = _principled(nt)
    reached = [("", n) for s in out.inputs for n in _upstream_nodes(s, stop=bsdf)]
    if any(n == bsdf for _way, n in reached):
        reached += [(s.name, n) for s in bsdf.inputs for n in _upstream_nodes(s)]
    images = {n.name: n.image.name for n in nodes}
    ways = {}
    for way, n in reached:
        if n.name in images:
            ways.setdefault(images[n.name], set()).add(way)
    return {name: sorted(w) for name, w in sorted(ways.items())}


def unplugged(material, found):
    """Keys of the maps that were found by their file name only: their texture leads to neither the
    material output nor the Principled node, so the material doesn't show it."""
    nt = material.node_tree
    ends = [n for n in (_output(nt), _principled(nt)) if n] if nt else []
    reached = {n.name for end in ends for s in end.inputs for n in _upstream_nodes(s)}
    return [k for k, node in found.items() if not any(n.name in reached for n in same_image(node))]


def flat_value(material, mtype):
    """What a material without a texture for this map shows there: ([r, g, b, a] as written
    in the atlas, source). source is "" for a value set on the Principled node, "nodes" when
    other nodes make it and "image" when a texture does; those can't be read, and get the
    fill colour. None when the material has no such input."""
    if mtype.socket not in SOCKETS or not material.node_tree:
        return None
    bsdf = _principled(material.node_tree)
    socks = [bsdf.inputs[n] for n in SOCKETS[mtype.socket] if n in bsdf.inputs] if bsdf else []
    if not socks:
        return None
    linked = [s for s in socks if s.is_linked]
    source = ""
    if linked:
        fed = [n.type for s in linked for n in _upstream_nodes(s)]
        source = "image" if "TEX_IMAGE" in fed else "nodes"
    fill = list(mtype.fill)
    if mtype.socket == "ORM":
        rough, metal = (fill[1 + i] if s.is_linked else s.default_value for i, s in enumerate(socks))
        return [1.0, rough, metal, 1.0], source
    if linked or mtype.socket == "NORMAL":
        return fill, source
    if mtype.socket == "ALPHA":
        return [socks[0].default_value] * 3 + [1.0], source
    rgb = list(socks[0].default_value)[:3]
    strength = bsdf.inputs.get("Emission Strength")
    if mtype.socket == "EMISSION" and strength and not strength.is_linked and strength.default_value == 0:
        rgb = [0.0, 0.0, 0.0]
    value = np.array([[rgb + [1.0]]], np.float32)
    if mtype.colorspace == "sRGB":
        value = imaging.linear_to_srgb(value)
    return [float(x) for x in value[0, 0]], source


def emission_strength(material):
    """Emission Strength of the Principled node, or None when other nodes make it. 1 for a
    material without such a node: its emission texture is then taken as it is."""
    bsdf = _principled(material.node_tree) if material.node_tree else None
    sock = bsdf.inputs.get("Emission Strength") if bsdf else None
    if sock is None:
        return 1.0
    return None if sock.is_linked else sock.default_value


def same_image(node):
    """The image nodes in *node*'s material that show the same image, *node* first."""
    return [node] + [n for n in node.id_data.nodes
                     if n.type == "TEX_IMAGE" and n.image == node.image and n != node]


def mapped(found):
    """Keys of the maps whose image node is fed by a Mapping node. Pack places every
    atlas texture with AtlasUV, so that Mapping is dropped."""
    out = []
    for key, node in found.items():
        if any(l.from_node.type == "MAPPING" for n in same_image(node) for l in n.inputs["Vector"].links):
            out.append(key)
    return out


def uv_names(found):
    """Names of the UV maps the packed textures ask for in a UV Map or Attribute node, and ""
    when one that is wired up has no such node: it reads the UV map that is on for render."""
    out = set()
    for node in (n for f in found.values() for n in same_image(f)):
        links = node.inputs["Vector"].links
        name, seen = "", set()
        while links and links[0].from_node.name not in seen:
            n = links[0].from_node
            seen.add(n.name)                # nodes can be wired in a loop
            if n.type == "UVMAP":
                name = n.uv_map
            if n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY":
                name = n.attribute_name
            if n.type == "MAPPING":
                links = n.inputs["Vector"].links
            else:
                links = n.inputs[0].links if n.type == "REROUTE" else ()
        if name or any(o.is_linked for o in node.outputs):
            out.add(name)
    return out


def source_resolution(found):
    return max((max(n.image.size) for n in found.values() if n.image), default=0)
