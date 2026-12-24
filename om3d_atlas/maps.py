# SPDX-License-Identifier: GPL-3.0-or-later
"""Map types and texture discovery.

A map type is a row in the add-on preferences (key, suffixes, colorspace,
fill colour, is-normal, shader socket). Discovery finds which image in a
material plays which role: node tree first, filename suffix as fallback.
"""
import os
import re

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


def reads_alpha(material, node):
    """Whether something else than the Alpha input reads the alpha of a packed texture, such as the
    smoothness that textures made for Unity keep there."""
    bsdf = _principled(material.node_tree)
    others = [s for s in bsdf.inputs if s.name != "Alpha"] if bsdf else []
    reached = {n.name for s in others for n in _upstream_nodes(s)}
    return any(l.to_node.name in reached or l.to_socket in others
               for n in same_image(node) for l in n.outputs["Alpha"].links)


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


def _no_normal_map(node):
    """True for a Normal Map node that changes nothing. Blender's FBX import puts one, with
    strength 0, on every material that has no normal map."""
    if node.type != "NORMAL_MAP" or any(s.is_linked for s in node.inputs):
        return False
    strength, colour = (node.inputs[n].default_value for n in ("Strength", "Color"))
    return strength == 0 or all(abs(c - flat) < 0.01 for c, flat in zip(colour, (0.5, 0.5, 1.0)))


def flat_value(material, mtype, packed=()):
    """What a material without a texture for this map shows there: ([r, g, b, a] as written
    in the atlas, source). source is "" for a value set on the Principled node, "nodes" when
    other nodes make it, "map" when a texture does that is packed as another map and "image" for
    any other texture; those can't be read, and get the fill colour. None when the material has no
    such input.
    packed: the images that are packed for the material."""
    if mtype.socket not in SOCKETS or not material.node_tree:
        return None
    bsdf = _principled(material.node_tree)
    socks = [bsdf.inputs[n] for n in SOCKETS[mtype.socket] if n in bsdf.inputs] if bsdf else []
    if not socks:
        return None
    linked = [s for s in socks if s.is_linked]
    if mtype.socket == "EMISSION" and emission_strength(material) == 0:
        return [0.0, 0.0, 0.0, 1.0], ""
    source = ""
    if linked:
        images = [n.image for s in linked for n in _upstream_nodes(s) if n.type == "TEX_IMAGE"]
        source = "nodes" if not images else "map" if all(i in packed for i in images) else "image"
        if mtype.socket == "NORMAL" and _no_normal_map(linked[0].links[0].from_node):
            source = ""
    fill = list(mtype.fill)
    if mtype.socket == "ORM":
        rough, metal = (fill[1 + i] if s.is_linked else s.default_value for i, s in enumerate(socks))
        return [1.0, rough, metal, 1.0], source
    if linked or mtype.socket == "NORMAL":
        return fill, source
    if mtype.socket == "ALPHA":
        return [socks[0].default_value] * 3 + [1.0], source
    value = np.array([[list(socks[0].default_value)[:3] + [1.0]]], np.float32)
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


# What setups() says about a map that is plugged in the usual way
USUAL = {
    "BASE": ["BASE", "Color"],
    "ORM": ["ShaderNodeSeparateColor", "Green", "ORM", "Color", "ShaderNodeSeparateColor", "Blue", "ORM", "Color"],
    "NORMAL": ["ShaderNodeNormalMap", "Normal", 1.0, "NORMAL", "Color"],
    "ALPHA": ["ALPHA", "Color"],
    "EMISSION": ["EMISSION", "Color"],
}
# Inputs of the Principled node that go together: while the first one is 0, the others do nothing
LAYERS = ("Subsurface", "Specular", "Anisotropic", "Transmission", "Coat", "Sheen", "Thin Film")
_ANY_NODE = {p.identifier for p in bpy.types.Node.bl_rna.properties} | {"uv_map"}      # Pack sets the UV map


def _values(value):
    """The value of a socket or a setting as a list."""
    return list(value) if hasattr(value, "__len__") and not isinstance(value, str) else [value]


def _settings(node):
    """What is set on a node itself, next to its inputs, as far as it isn't the default."""
    out = []
    for p in node.bl_rna.properties:
        value = None if p.identifier in _ANY_NODE else getattr(node, p.identifier)
        if p.type in {"BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"} and value not in (None, p.default):
            out += [p.identifier, *_values(value)]
        elif isinstance(value, bpy.types.ID):       # .001 is most likely the same group, appended again
            out.append(re.sub(r"\.\d{3}$", "", value.name))
        elif isinstance(value, bpy.types.ColorRamp):
            out += [value.color_mode, value.interpolation]
            out += [x for e in value.elements for x in (e.position, *e.color)]
        elif isinstance(value, bpy.types.CurveMapping):
            out += [x for c in value.curves for point in c.points for x in point.location]
    if node.type in {"VALUE", "RGB"}:       # these two keep theirs on the output
        out += _values(node.outputs[0].default_value)
    return out


def _describe(socket, words, shader):
    """What feeds a socket, as one flat list of words and numbers: every node with its settings and
    values. The same wiring gives the same list. None when a texture that isn't packed is part of
    it, which has a warning of its own.
    words: {(image, output): what to call it} for the packed textures. shader: a node to leave closed."""
    out, seen, todo = [], {}, [socket]
    while todo:
        sock = todo.pop()
        if not sock.is_linked:
            out += _values(getattr(sock, "default_value", ""))
            continue
        node, output = sock.links[0].from_node, sock.links[0].from_socket
        if node == shader:
            out.append("shader")
        elif node.type == "TEX_IMAGE" and node.image:
            if (node.image, output.name) not in words:
                return None
            out += words[node.image, output.name]
        elif node.name in seen:
            out += [seen[node.name], output.identifier]     # it feeds two inputs, or itself
        else:
            seen[node.name] = f"#{len(seen)}"
            through = [l.from_socket for l in node.internal_links if l.to_socket == output] if node.mute else []
            if node.type != "REROUTE" and not through:
                out += [node.bl_idname, output.identifier, *_settings(node)]
            todo += through or [s for s in reversed(node.inputs) if s.enabled]
    return out


def setups(material, shown, types):
    """{part: description} of how a material is set up around its textures: the nodes between a
    texture and the shader, the other inputs of the shader, the way to the output, the settings of
    the material. A description is a list, see _describe. All materials of a set get these from a
    single one, the material the atlas material is copied from.
    shown: {key: image node} of the maps that are packed and plugged in."""
    out, bsdf = _output(material.node_tree), _principled(material.node_tree)
    inputs = {s.name: s for s in bsdf.inputs if s.enabled} if bsdf else {}

    def told(sockets, own=None):
        """own: the map these sockets are for. One image can be two maps, such as colour and emission."""
        words = {(shown[t.key].image, output): [t.socket if t.socket in SOCKETS else t.key, output]
                 for t in [*reversed(types), own] if t and t.key in shown for output in ("Color", "Alpha")}
        if own and own.socket == "ALPHA":
            # Pack puts all transparency in one place, from an opacity map or from a texture's alpha
            words.update((k, USUAL["ALPHA"]) for k, word in words.items() if k[1] == "Alpha" or word[0] == "ALPHA")
        lists = [_describe(s, words, bsdf) for s in sockets]
        return None if None in lists else sum(lists, [])

    parts = {}
    for t in types:
        socks = [inputs[n] for n in SOCKETS.get(t.socket, ()) if n in inputs]
        if any(s.is_linked for s in socks):
            parts[LABELS[t.socket]] = told(socks, t)
    layers = {}
    elsewhere = {n for names in SOCKETS.values() for n in names} | {"Emission Strength"}
    for name, sock in inputs.items():
        if name not in elsewhere:
            layer = next((x for x in LAYERS if name.startswith(x)), "Anisotropic" if name == "Tangent" else name)
            layers.setdefault(layer, []).append(sock)
    for layer, socks in layers.items():
        if layer not in LAYERS or socks[0].is_linked or socks[0].default_value:
            parts[layer] = told(socks)
    for s in out.inputs if out else ():
        if s.is_linked:
            parts["Shader" if s.name == "Surface" else s.name] = told([s])
    if see_through(material, shown):
        parts["Shader"] = None              # has a warning of its own
    parts["Backface Culling"] = [material.use_backface_culling]
    parts["Render Method"] = [material.surface_render_method]
    return parts


def alike(a, b):
    """Whether two descriptions look the same. Small differences in a value don't count, such as an
    IOR of 1.45, the default in older Blender versions, next to one of 1.5."""
    def same(x, y):
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return abs(x - y) <= max(0.01, 0.05 * max(abs(x), abs(y)))
        return x == y
    return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))


def same_image(node):
    """The image nodes in *node*'s material that show the same image, *node* first."""
    return [node] + [n for n in node.id_data.nodes
                     if n.type == "TEX_IMAGE" and n.image == node.image and n != node]


def _maps_nothing(node):
    """True for a Mapping node that passes the UVs on as they are, the way Node Wrangler adds one."""
    vector, *moves = [s for s in node.inputs if s.enabled]
    return (vector.is_linked and node.vector_type != "NORMAL" and not any(s.is_linked for s in moves)
            and all(v == (s.name == "Scale") for s in moves for v in s.default_value))


def _placement(node):
    """What places an image node's texture: (UV map, mapping, other).
    UV map: the name in a UV Map or Attribute node, or "". mapping: whether a Mapping node changes
    it on the way. other: what places the texture apart from those, for a message, or ""."""
    name, mapping, other, seen = "", False, "", set()
    links = node.inputs["Vector"].links
    while links and links[0].from_node.name not in seen:
        n, output = links[0].from_node, links[0].from_socket.name
        seen.add(n.name)                    # nodes can be wired in a loop
        links = n.inputs[0].links if n.type == "MAPPING" else \
            next((s.links for s in n.inputs if s.is_linked), ())
        if n.type == "REROUTE" or n.mute:
            continue
        if n.type == "MAPPING":
            mapping = mapping or not _maps_nothing(n)
        elif n.type == "UVMAP":
            name = n.uv_map
        elif n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY":
            name = n.attribute_name
        elif n.type != "TEX_COORD":
            other = f"{n.bl_label} node is"
        elif output != "UV":
            other = f"{output} coordinates are"
    if not other and node.projection != "FLAT":
        other = f"{node.projection.title()} projection is"
    return name, mapping, other


def mapped(found):
    """Keys of the maps whose texture is moved by a Mapping node. Pack places every atlas
    texture with AtlasUV, so that Mapping is dropped."""
    return [key for key, node in found.items() if any(_placement(n)[1] for n in same_image(node))]


def not_by_uv(found):
    """{what: keys of the maps} for the packed textures that something else than a UV map places.
    Pack drops that too."""
    out = {}
    for key, node in found.items():
        shown = [n for n in same_image(node) if any(o.is_linked for o in n.outputs)]
        for what in dict.fromkeys(_placement(n)[2] for n in shown):
            if what:
                out.setdefault(what, []).append(key)
    return out


def uv_names(found):
    """Names of the UV maps the packed textures ask for in a UV Map or Attribute node, and ""
    when one that is wired up has no such node: it reads the UV map that is on for render."""
    out = set()
    for node in (n for f in found.values() for n in same_image(f)):
        name, _mapping, other = _placement(node)
        if name or (not other and any(o.is_linked for o in node.outputs)):
            out.add(name)
    return out


def source_resolution(found):
    return max((max(n.image.size) for n in found.values() if n.image), default=0)
