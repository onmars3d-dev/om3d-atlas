# SPDX-License-Identifier: GPL-3.0-or-later
"""Scan, plan, pack and revert. Works on the scene state (Scene.om3d_atlas)."""
import json
import os
import re

import bpy
import numpy as np

from . import compose, density, imaging, layout as atlas_layout, maps, planner, record

ATLAS_UV = record.ATLAS_UV
ATLAS_UV_PREV = "AtlasUV_prev"
UV_NODE = "OM3D Atlas UV"
P_ISOLATED = "om3d_atlas_isolated"  # scene: JSON list of objects hidden by Show Only Packed
P_COLOR = "om3d_atlas_color"      # object: original viewport colour before Preview Colors
P_SHADING = "om3d_atlas_shading"  # screen: JSON {area index: [shading, colour in Solid]} before Preview Colors
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # characters a file name can't hold

EXT = {"TARGA": ".tga", "PNG": ".png"}

# While > 0, property update callbacks do nothing (scan writes many props at once).
SUPPRESS = 0


def prefs(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def map_types(context):
    return maps.from_prefs(prefs(context))


def _states():
    """The Atlas settings of every scene in this file."""
    return [s.om3d_atlas for s in record.own_scenes()]


def settings(state):
    return planner.Settings(int(state.max_size), state.target_td, state.inset, state.max_sets)


# --------------------------------------------------------------------------
# Naming
# --------------------------------------------------------------------------

def _type_prefixes(context):
    p = prefs(context)
    if p is None:
        return "M_", "T_"
    return p.material_prefix, p.texture_prefix


def _stem(state, set_name):
    prefix = state.prefix.strip()
    core = f"{prefix}_{set_name}" if prefix else set_name
    return core + state.suffix.strip()


def material_name(context, state, set_name):
    return _type_prefixes(context)[0] + _stem(state, set_name)


def texture_name(context, state, set_name, key):
    return f"{_type_prefixes(context)[1]}{_stem(state, set_name)}_{key}"


# --------------------------------------------------------------------------
# Opacity detection
# --------------------------------------------------------------------------

SOLID = 0.95        # a pixel with at least this opacity counts as solid: a white map has some noise
_op_cache = {}


def transparent_fraction(image, tile=(0, 0), channel=0):
    """Share of pixels in an opacity map (R channel) that aren't solid, or with channel=3 in the
    alpha of a base colour map. Remembered until the next scan. For a UDIM image, reads the tile
    the material uses."""
    key = (bpy.data.filepath, image.name, image.filepath, tuple(image.size),
           tuple(tile) if image.source == "TILED" else None, channel)
    if key not in _op_cache:
        a, channels = imaging.load_source(image, tile)
        if channel == 3 and channels < 4:
            _op_cache[key] = 0.0
        else:
            _op_cache[key] = float((a[..., channel] < SOLID).mean())
        del a
    return _op_cache[key]


def _opacity_keys(types):
    """Keys of the opacity maps in the map types table: OP, unless the artist renamed it."""
    return [t.key for t in types if t.socket == "ALPHA"]


def effective_found(it, found, types):
    """Drop the opacity map when the item is treated as opaque, or when its transparency comes
    from the base colour and the opacity map isn't plugged in."""
    if it.masked and not it.op_in_base:
        return found
    opacity = _opacity_keys(types)
    return {k: v for k, v in found.items() if k not in opacity}


# --------------------------------------------------------------------------
# Scan
# --------------------------------------------------------------------------

def used_materials(context):
    seen = {}
    packed = record.packed_objects()
    for obj in density.mesh_objects(context):
        for s in obj.material_slots:
            m = s.material
            if m and not (packed and record.is_atlas_material(m)) and m.name not in seen:
                seen[m.name] = m
    return [seen[k] for k in sorted(seen)]


def _names(objs, n=3):
    return ", ".join(objs[:n]) + ("..." if len(objs) > n else "")


def _ignored(stats):
    """The objects left out of the density check, one name on a line: a name can have a comma."""
    return "\n".join(sorted(s.obj.name for s in stats if density.is_ignored(s.obj)))


def scan(context, reread=True):
    """Refresh the material list. Keeps set names, exclude, overrides and opacity mode.
    reread: look at the opacity maps again, one may have been edited since the last scan."""
    global SUPPRESS
    if reread:
        _op_cache.clear()
    record.release()
    SUPPRESS += 1
    try:
        n = _scan(context)
    finally:
        SUPPRESS -= 1
    relayout(context)
    if context.scene.om3d_atlas.isolate:
        isolate_apply(context)
    return n


def _uv_name_note(stats, wanted):
    """What to tell the artist when a material's textures read another UV map than the one
    Pack moves (the one on for render), or "". wanted: maps.uv_names()."""
    for s in stats:
        layers = s.obj.data.uv_layers
        if not layers:
            continue
        on = density.source_uv(s.obj.data).name
        names = sorted({n or on for n in wanted if not n or n in layers})
        if len(names) > 1:
            return f"reads UV maps {', '.join(names)} on {s.obj.name}, Pack can only move one"
        if names and names[0] != on:
            return (f"reads UV map '{names[0]}' but '{on}' is on for render "
                    f"on {s.obj.name}: click the camera icon on {names[0]}")
    return ""


def _other_colour_space(material, found, types):
    """Names of the 8-bit textures that Blender shows in another colour space than their atlas
    texture will have. Their values are copied as they are; 16-bit ones are converted."""
    out = set()
    for t in types:
        node = found.get(t.key)
        if node is None or node.image.is_float or not node.outputs["Color"].is_linked:
            continue
        space = node.image.colorspace_settings
        if (space.is_data or space.name.startswith("Linear")) != (t.colorspace == "Non-Color"):
            out.add(node.image.name)
    return sorted(out)


def _scan(context):
    state = context.scene.om3d_atlas
    # one that had no textures was left out by the last scan, not by the artist
    keep = {it.name: (it.set_name, it.exclude and bool(it.roles_raw), it.override, it.op_mode,
                      it.plan_tile, it.plan_kind) for it in state.items}
    types = map_types(context)
    opacity = _opacity_keys(types)
    p = prefs(context)
    solid_limit = (p.op_solid_threshold if p else 0.1) / 100.0
    mats = used_materials(context)
    stats = density.gather(context, mats)
    state.items.clear()
    for m in mats:
        found, rest = maps.discover(m, types)
        res = maps.source_resolution(found)
        it = state.items.add()
        it.name = m.name
        it.library = m.library.filepath if m.library else ""
        if m.name in keep:
            it.set_name, it.exclude, it.override, it.op_mode, it.plan_tile, it.plan_kind = keep[m.name]
        it.roles_raw = ",".join(t.key for t in types if t.key in found)
        st = stats.get(m.name, [])
        all_tiles = sorted({s.tile for s in st if not s.uv_out and s.bbox is not None})
        tile = all_tiles[0] if all_tiles else (0, 0)
        it.src_tile_u, it.src_tile_v = tile
        udim = [n.image for n in found.values() if n.image.source == "TILED"]
        udim_err = ""
        if udim and len(all_tiles) > 1:
            udim_err = (f"UDIM texture but its objects use {len(all_tiles)} tiles: "
                        + ", ".join(f"{imaging.udim_number(t)}" for t in all_tiles[:4]))
        elif udim and not (0 <= tile[0] <= 9 and tile[1] >= 0):
            udim_err = f"UDIM texture but its UVs sit in tile u{tile[0]} v{tile[1]}, outside the UDIM range"
        elif udim:
            missing = [i.name for i in udim if not imaging.has_tile(i, tile)]
            if missing:
                udim_err = f"UDIM tile {imaging.udim_number(tile)} missing on disk: " + _names(missing)
        # opacity: real transparency, or an OP map that is basically solid
        it.op_transparent = -1.0
        it.op_note = ""
        loose = maps.unplugged(m, found)
        op_key = next((k for k in opacity if k in found), None)
        op_node = found.get(op_key)
        alpha_node = maps.base_alpha_node(m, found, types)
        it.op_in_base = alpha_node is not None
        if op_node is not None or alpha_node is not None:
            what = "alpha" if alpha_node is not None else "OP map"
            try:
                if alpha_node is not None:
                    frac = transparent_fraction(alpha_node.image, tile, channel=3)
                else:
                    frac = transparent_fraction(op_node.image, tile, maps.opacity_channel(m, op_node))
            except RuntimeError:
                frac = 1.0
            it.op_transparent = frac * 100.0
            if it.op_mode == "OPAQUE":
                it.masked = False
                it.op_note = f"Forced opaque: {what} ignored"
            elif it.op_mode == "MASKED":
                it.masked = True
            elif alpha_node is None and op_key in loose:
                it.masked = False
                it.op_note = f"{what} ignored: not plugged in"
            else:
                it.masked = frac >= solid_limit
                if not it.masked:
                    it.op_note = f"{what[0].upper() + what[1:]} ignored: {100 - frac * 100:.2f}% solid"
            if op_key in loose and not it.masked:
                op_node = None              # the material doesn't show it, so there is nothing to lose
        else:
            it.masked = False
        eff = effective_found(it, found, types)
        it.roles = ",".join(t.key for t in types if t.key in eff)
        # an opacity map that isn't plugged in is only here because the artist asked for it
        it.loose = ",".join(k for k in loose if k in eff and k not in opacity)
        packed = [n.image for n in eff.values()]
        flat = {t.key: maps.flat_value(m, t, packed) for t in types if t.key not in eff or t.key in loose}
        it.flat = json.dumps({k: v for k, v in flat.items() if v})
        it.src_res = res
        td, obj = density.worst(st, res, state.include_hidden) if res else (None, "")
        it.td_src = td if td is not None else -1.0
        it.worst_obj = obj
        it.ignored = _ignored(st)
        it.object_count = len(st)
        out = [s.obj.name for s in st if s.uv_out]
        tiles = sorted({s.tile for s in st if not s.uv_out and s.tile != (0, 0)})
        it.uv_tile = ", ".join(f"u{u} v{v}" for u, v in tiles)
        no_uv = [s.obj.name for s in st if s.no_uv]
        notes = []
        if no_uv:
            notes.append("No UV map: " + _names(no_uv))
        if out:
            notes.append("UVs span more than one 0-1 tile: " + _names(out))
        if udim_err:
            notes.append(udim_err)
        other_uv = _uv_name_note(st, maps.uv_names(eff))
        if other_uv:
            notes.append(other_uv)
        # a texture whose file is missing loads as 0 x 0 pixels and can't be packed
        no_data = sorted({n.image.name for n in found.values()
                          if n.image.source != "TILED" and 0 in tuple(n.image.size)})
        if no_data:
            notes.append("Texture file missing: " + _names(no_data))
        if rest:
            notes.append("Unknown images: " + _names([n.image.name for n in rest]))
        if not found:
            notes.append("No textures found")
        it.note = " | ".join(notes)
        # things Pack will leave behind: shown as warnings, they don't block
        warn = []
        if rest:
            warn.append("texture not packed (not a known map type): "
                        + _names(sorted(n.image.name for n in rest)))
        moved = maps.mapped(eff)
        if moved:
            warn.append("Mapping node is dropped on " + ", ".join(moved))
        for what, keys in maps.not_by_uv(eff).items():
            warn.append(f"{what} dropped on {', '.join(keys)}: Pack uses the UV map")
        deep = sorted({n.image.name for n in found.values() if n.image.is_float})
        if deep:
            warn.append("16-bit or float texture, the atlas is written 8-bit: " + _names(deep))
        other = _other_colour_space(m, eff, types)
        if other:
            warn.append("Color Space doesn't fit this kind of map, will look different: " + _names(other))
        by_texture = any(flat.get(k) and flat[k][1] in {"map", "image"} for k in opacity)
        if op_node is None and alpha_node is None and by_texture:
            warn.append("Alpha comes from a texture packed as another map, comes out solid")
        it.warn = " | ".join(warn)
        shown = {k: n for k, n in eff.items() if k not in loose}
        it.setup = json.dumps(maps.setups(m, shown, types)) if found else ""
        it.lost = json.dumps(maps.ways_out(m, rest))
        it.see_through = maps.see_through(m, found) if op_node is None else ""
        it.uv_error = bool(out or no_uv or udim_err or other_uv or no_data)
        it.udim = bool(udim)
        if not found:
            it.exclude = True
    return len(mats)


def refresh_density(context, names):
    """Re-measure density for a few materials only (after an ignore toggle)."""
    state = context.scene.om3d_atlas
    items = [it for it in state.items if it.name in names and it.material]
    stats = density.gather(context, [it.material for it in items])
    for it in items:
        st = stats.get(it.name, [])
        td, obj = density.worst(st, it.src_res, state.include_hidden) if it.src_res else (None, "")
        it.td_src = td if td is not None else -1.0
        it.worst_obj = obj
        it.ignored = _ignored(st)
    relayout(context)


# --------------------------------------------------------------------------
# Plan
# --------------------------------------------------------------------------

def _entries(state):
    out = []
    for it in state.items:
        roles = [r for r in it.roles.split(",") if r]
        e = planner.Entry(it.name, roles, it.src_res, it.td_src if it.td_src >= 0 else None,
                          it.set_name.strip(), it.exclude, int(it.override), masked=it.masked,
                          plan_tile=it.plan_tile, plan_kind=it.plan_kind)
        out.append(e)
    return out


def _write_back(state, entries, sets):
    by_name = {e.name: e for e in entries}
    for it in state.items:
        e = by_name.get(it.name)
        if e is None or it.exclude or not it.set_name.strip():
            it.tile = 0
            it.td_tile = -1.0
            it.flag = ""
            continue
        it.tile = e.tile
        it.plan_note = e.plan_kind if (e.plan_tile and not e.override and e.tile == e.plan_tile) else ""
        it.td_tile = e.td_tile if e.td_tile is not None else -1.0
        it.flag = e.flag
        it.px = e.x
        it.py = e.y
    state.sets.clear()
    for name in sorted(sets):
        info = sets[name]
        row = state.sets.add()
        row.name = name
        row.size = info["size"] or 0
        row.fill = info["fill"]
        row.count = len(info["members"])
        row.mixed = info["mixed"]
        row.masked = any(e.masked for e in info["members"])


_busy = False


def relayout(context):
    global _busy
    if _busy:
        return
    _busy = True
    try:
        state = context.scene.om3d_atlas
        entries = _entries(state)
        sets = planner.layout(entries, settings(state))
        _write_back(state, entries, sets)
    finally:
        _busy = False


def auto_plan(context):
    state = context.scene.om3d_atlas
    entries = _entries(state)
    for e in entries:
        e.set_name = ""
    state.over_budget = bool(planner.auto_plan(entries, settings(state), fill=state.fill_gaps))
    by_name = {e.name: e for e in entries}
    global SUPPRESS
    SUPPRESS += 1
    try:
        for it in state.items:
            if not it.exclude:
                it.set_name = by_name[it.name].set_name
            it.plan_tile = by_name[it.name].plan_tile
            it.plan_kind = by_name[it.name].plan_kind
    finally:
        SUPPRESS -= 1
    relayout(context)


def _own_textures():
    """Files Pack must not write over: every texture the scene uses. One that an earlier Pack
    made in this file only counts when something uses it, not when an editor just shows it."""
    images, made = [], []
    for i in bpy.data.images:
        if i.users:
            (made if record.made_by_pack(i) and not i.library else images).append(i)
    images += record.used_by_data(made)
    return {os.path.normcase(os.path.abspath(p)) for i in images for p in imaging.file_paths(i)}


def _own_material(name):
    """This file's material called *name*, or None. A linked one may have the same name."""
    return bpy.data.materials.get((name, None))


def problems(context):
    """Blocking problems for Pack, as a list of strings."""
    state = context.scene.om3d_atlas
    out = []
    no_folder = imaging.folder_problem(state.output_dir)
    if no_folder:
        out.append(no_folder)
    for label, text in (("Prefix", state.prefix), ("Suffix", state.suffix)):
        if BAD_NAME.search(text):
            out.append(f"{label} has a character a file name can't use")
    packed = record.packed_objects()
    if packed:
        out.append("Scene is already packed: Revert first")
    active = [it for it in state.items if not it.exclude]
    if not active:
        out.append("Nothing to pack")
    for it in active:
        if not it.set_name.strip():
            out.append(f"{it.name}: no set")
        elif BAD_NAME.search(it.set_name):
            out.append(f"Set {it.set_name}: has a character a file name can't use")
        if it.flag == planner.FLAG_NOFIT:
            out.append(f"{it.name}: set {it.set_name} does not fit {state.max_size}")
        if it.uv_error:
            out.append(f"{it.name}: {it.note}")
    set_names = sorted({it.set_name.strip() for it in active} - {""})
    spelled = {}
    for sname in set_names:
        spelled.setdefault(sname.lower(), []).append(sname)
    for same in spelled.values():
        if len(same) > 1:       # one file on Windows and macOS, so the second set would replace the first
            out.append(f"Sets {' and '.join(same)} differ only by case: rename one")
    for sname in [] if packed else set_names:
        mname = material_name(context, state, sname)
        old = _own_material(mname)
        if old is not None and old.users:
            out.append(f"Material {mname} already exists: rename set {sname} or change the prefix")
    own = set() if packed else _own_textures()
    for path in planned_files(context):
        if os.path.normcase(os.path.abspath(path)) in own:
            out.append(f"{os.path.basename(path)} is a texture this scene uses: "
                       "change the prefix, set name or output folder")
    names = {it.name for it in active}
    users = _mesh_users(context)
    out += _same_name_materials(users, names)
    out += _shared_mesh_conflicts(users, names)
    # a change to linked data lasts until the file is closed, then it is gone
    linked = sorted(o.name for objs in users.values() for o in objs
                    if will_pack(o, names)
                    and (o.library or o.data.library or o.override_library or o.data.override_library))
    if linked:
        out.append("Linked from another file (make it local, or leave its materials out): " + _names(linked))
    # Pack adds one UV map (AtlasUV) and keeps the others, one already called AtlasUV included.
    # Blender allows 8 per mesh
    full = []
    seen = set()
    for obj in density.mesh_objects(context):
        me = obj.data
        if me in seen:
            continue
        seen.add(me)
        if (len(me.uv_layers) >= 8
                and any(s.material and s.material.name in names for s in obj.material_slots)):
            full.append(obj.name)
    if full:
        out.append("Already has 8 UV maps (Blender's limit), remove one: " + _names(full))
    return out


def warnings(context):
    """Non-blocking warnings (shown in yellow, Pack still runs)."""
    state = context.scene.om3d_atlas
    types = map_types(context)
    out = []
    by_set = {}
    for it in state.items:
        if not it.exclude and it.set_name.strip():
            by_set.setdefault(it.set_name.strip(), []).append(it)
    for s in state.sets:
        if s.mixed:
            masked = [it.name for it in by_set.get(s.name, []) if it.masked]
            out.append(f"Set {s.name} mixes opaque and masked: move {_names(masked, 2)}")
    if state.over_budget and state.max_sets:
        out.append(f"Max Sets {state.max_sets} can't be met: every tile is already at its smallest")
    low = [it.name for it in state.items if not it.exclude and it.flag == planner.FLAG_LOW]
    if low:
        out.append(f"Below {state.target_td:g} px/cm: {_names(low, 3)}")
    if not state.prefix.strip():
        out.append("No prefix: names will be M_<Set>")
    for it in state.items:
        if not it.exclude and it.warn:
            out += [f"{it.name}: {w}" for w in it.warn.split(" | ")]
    for name, members in by_set.items():
        if len(members) > 1:
            out += _lost_warnings(name, members, types)
            out += _setup_warnings(name, members, types)
        out += _transparent_warnings(name, members)
        out += _value_warnings(name, members, types)
    return out + _modifier_warnings(context, by_set)


def _template(members):
    """The item whose material a set's atlas material is copied from: the one with most maps."""
    return max(members, key=lambda it: len(it.roles.split(",")) if it.roles else 0)


def _plugged_in(members):
    """Keys of the maps that at least one material of a set shows. The atlas material has only those
    plugged in; a texture that was found by its file name alone is packed, but stays unplugged."""
    return {r for it in members for r in it.roles.split(",") if r not in it.loose.split(",")}


def _lost_warnings(set_name, members, types):
    """Textures that show in a material but aren't packed. The atlas material is a copy of the
    template, so every object gets those of the template, except in an input that a map of
    another material takes over."""
    lost = {it.name: json.loads(it.lost) for it in members if it.lost not in {"", "{}"}}
    if not lost:
        return []
    top = _template(members)
    new = _plugged_in(members) - _plugged_in([top])
    taken = {name for t in types if t.key in new for name in maps.SOCKETS.get(t.socket, ())}
    kept = [image for image, ways in lost.get(top.name, {}).items() if set(ways) - taken]
    what = (f"all its objects will use {_names(kept)}" if kept
            else ", ".join(f"{n} loses {_names(list(images))}" for n, images in list(lost.items())[:3]))
    return [f"Set {set_name} will look wrong: {what}"]


def _setup_warnings(set_name, members, types):
    """Nodes and settings around the textures that aren't the same on all materials of a set
    (maps.setups). All get those of the template."""
    top = _template(members)
    parts = {it.name: json.loads(it.setup or "{}") for it in members}
    by_label = {maps.LABELS[t.socket]: t for t in types if t.socket in maps.LABELS}

    def shows(it, t):
        """Whether a material has its own texture for this map; for transparency any texture will do."""
        return it.masked if t.socket == "ALPHA" else t.key in _plugged_in([it])
    # an opacity sheet is plugged in the usual way when the template read its transparency elsewhere
    sheet = any(it.masked and not it.op_in_base for it in members)
    out, others, labels = [], [], []
    for it in members:
        differ, lost = [], []
        for label in dict.fromkeys([*parts[top.name], *parts[it.name]]):
            t = by_label.get(label)
            usual = maps.USUAL[t.socket] if t else []
            has, gets = (parts[i.name].get(label, usual) for i in (it, top))
            kept = True
            if t is not None:
                if not any(shows(i, t) for i in members):
                    continue            # no texture in this set: see _value_warnings
                if not shows(it, t):    # its tile has one colour, which goes through the nodes too
                    value, source = json.loads(it.flat).get(t.key, (None, "none"))
                    if (source or (t.socket == "EMISSION" and not any(value[:3]))
                            or (t.socket == "NORMAL" and "ShaderNodeBump" not in (gets or ()))):
                        continue
                    has = usual
                kept = shows(top, t) and not (t.socket == "ALPHA" and top.op_in_base and sheet)
                if not kept:
                    gets = usual
            if has is not None and gets is not None and not maps.alike(has, gets):
                (differ if kept else lost).append(label)
        if lost:
            out.append(f"{it.name}: nodes and settings on {', '.join(lost)} are lost in this set")
        if differ:
            others.append(it.name)
            labels += ["Shader"] if "Shader" in differ else differ
    if others:
        out.append(f"Set {set_name}: {', '.join(dict.fromkeys(labels))} set up differently on {_names(others)}, "
                   f"all get what {top.name} has")
    return out


def _transparent_warnings(set_name, members):
    """Transparency made with a Transparent BSDF instead of the Alpha input. Pack doesn't read
    it: only what the template has is still there, and then every object in the set gets it."""
    top = _template(members)
    solid = [it.name for it in members if it.see_through == "map" or (it.see_through and not top.see_through)]
    out = []
    if solid:
        out.append(f"{_names(solid)}: transparency from a Transparent BSDF comes out solid, "
                   "use the Alpha input of the Principled BSDF")
    if top.see_through == "other" and len(members) > 1:
        out.append(f"Set {set_name} will look wrong: all its objects get the Transparent BSDF of {top.name}")
    return out


def _value_warnings(set_name, members, types):
    """Values set on the materials themselves that Pack can't carry over to the atlas."""
    out = []
    plugged = _plugged_in(members)
    flats = {it.name: json.loads(it.flat or "{}") for it in members}
    parts = {it.name: json.loads(it.setup or "{}") for it in members}
    for t in types:
        label = maps.LABELS.get(t.socket)
        have = {it.name: flats[it.name][t.key] for it in members if t.key in flats[it.name]
                and (t.key not in plugged or t.key not in it.roles.split(","))}
        # a texture that isn't packed has its own warning, and so has any texture that makes the Alpha
        told = {"image", "map"} if t.socket == "ALPHA" else {"image"}
        have = {n: (value, source) for n, (value, source) in have.items() if source not in told}
        by_nodes = [n for n, (_value, source) in have.items() if source]
        shared = [n for n in by_nodes if have[n][1] == "map" and t.socket == "EMISSION"]
        advice = [f"{n}: Emission uses the texture of another map and will look wrong: "
                  "give it an image node of its own" for n in shared]
        if t.key in plugged:
            made = {"nodes": "nodes", "map": "the texture of another map"}
            out += advice + [f"{n}: {label} comes from {made[have[n][1]]}, its tile gets the Fill colour"
                             for n in by_nodes if n not in shared]
            for it in members:
                off = t.socket == "EMISSION" and it.material and maps.emission_strength(it.material) == 0
                if t.key in it.loose.split(",") and label and not off:
                    out.append(f"{it.name}: the {t.key} texture isn't plugged in, but it will show after Pack")
            if t.socket == "EMISSION" and len(members) > 1:
                out += [f"{it.name}: Emission Strength comes from nodes, counted as 1" for it in members
                        if it.material and maps.emission_strength(it.material) is None]
        elif t.socket == "ALPHA":
            solid = [it.name for it in members if not it.masked and it.name in have
                     and (it.name in by_nodes or have[it.name][0][0] < 1.0)]
            if solid:
                out.append(f"Alpha without a texture is lost, comes out solid: {_names(solid)}")
        elif len(have) > 1:
            power = dict.fromkeys(have, 1.0)
            if t.socket == "EMISSION":          # the light it gives, not only its colour
                power.update((it.name, maps.emission_strength(it.material)) for it in members if it.material)
            values = [[c * (power[n] or 1.0) for c in v[:3]] for n, (v, source) in have.items() if not source]
            wired = [[*(parts[n].get(label) or []), power[n]] for n in by_nodes]
            spread = max((max(c) - min(c) for c in zip(*values)), default=0.0)
            if (spread > 0.02 or (wired and values) or not all(maps.alike(w, wired[0]) for w in wired)
                    or any(power[n] is None and (source or any(v[:3])) for n, (v, source) in have.items())):
                out += advice or [f"Set {set_name}: {label} differs and has no texture, "
                                  f"all get the one of {_template(members).name}"]
    return out


# The modifiers that can read a texture by UV: its settings on them
_BY_UV = {**dict.fromkeys(("DISPLACE", "WARP", "WAVE"), ("texture", "texture_coords", "uv_layer")),
          **dict.fromkeys(("VERTEX_WEIGHT_EDIT", "VERTEX_WEIGHT_MIX", "VERTEX_WEIGHT_PROXIMITY"),
                          ("mask_texture", "mask_tex_mapping", "mask_tex_uv_layer"))}


def _reads_uvs(modifier, mesh):
    """Whether a modifier places its texture with the UVs that Pack moves: the active UV map,
    unless it has the name of another one."""
    if modifier.type not in _BY_UV:
        return False
    texture, by, uv_map = (getattr(modifier, name) for name in _BY_UV[modifier.type])
    return texture is not None and by == "UV" and (uv_map == ATLAS_UV or uv_map not in mesh.uv_layers)


def _modifier_warnings(context, by_set):
    """Modifiers that move UVs, or read a texture by UV. They get the UVs Pack placed in a tile, so
    the texture shifts or another tile shows, or the mesh changes. Harmless: a shift by whole
    tiles, and a flip or a texture in a sheet with one tile."""
    packed = {it.name for members in by_set.values() for it in members}
    shared = {it.name for members in by_set.values() if len(members) > 1 for it in members}
    found, reading = {}, {}
    for obj in density.mesh_objects(context):
        for m in obj.modifiers:
            if not (m.show_viewport or m.show_render):
                continue
            moves = m.type in {"UV_PROJECT", "UV_WARP"}
            if m.type in {"ARRAY", "MIRROR"}:
                moves = m.offset_u % 1 or m.offset_v % 1
            if m.type == "MIRROR" and (m.use_mirror_u or m.use_mirror_v):
                moves = moves or will_pack(obj, shared)
            if moves and will_pack(obj, packed):
                found.setdefault(m.name, []).append(obj.name)
            elif _reads_uvs(m, obj.data) and will_pack(obj, shared):
                reading.setdefault(m.name, []).append(obj.name)
    return ([f"Modifier {name} changes UVs on {_names(sorted(objs))}: apply it before Pack"
             for name, objs in sorted(found.items())]
            + [f"Modifier {name} reads its texture by UV on {_names(sorted(objs))}: "
               "pick a UV map in it, or apply it before Pack" for name, objs in sorted(reading.items())])


def _mesh_users(context):
    """{mesh: [objects]} for the meshes of this view layer. The objects can be anywhere in
    the file: Pack moves the UVs of the mesh, so it changes all of them."""
    users = {obj.data: [] for obj in density.mesh_objects(context)}
    for obj in bpy.data.objects:
        if obj.users and obj.type == "MESH" and obj.data in users:
            users[obj.data].append(obj)
    return users


def _same_name_materials(users, packed_names):
    """The list goes by name, but a linked material can have the name of another one."""
    called = {}
    for objs in users.values():
        for m in (s.material for o in objs for s in o.material_slots):
            if m and m.name in packed_names:
                called.setdefault(m.name, set()).add(m)
    return [f"Two materials are called {name} " +
            ("(one is linked): rename the local one" if any(m.library is None for m in mats)
             else "(both are linked): make one local and rename it")
            for name, mats in sorted(called.items()) if len(mats) > 1]


def _shared_mesh_conflicts(users, packed_names):
    out = []
    for mesh, objs in users.items():
        sig = None
        for o in objs:
            s = tuple((sl.material.name if sl.material and sl.material.name in packed_names else None)
                      for sl in o.material_slots)
            if sig is None:
                sig = s
            elif s != sig:
                out.append(f"Mesh {mesh.name} is shared by objects with different materials: "
                           f"{objs[0].name}, {o.name}")
                break
    return out


# --------------------------------------------------------------------------
# Show only packed objects
# --------------------------------------------------------------------------

def will_pack(obj, names):
    return obj.type == "MESH" and any(s.material and s.material.name in names for s in obj.material_slots)


def objects_to_pack(context):
    """Every object Pack would change, those elsewhere that share a mesh included."""
    names = {it.name for it in context.scene.om3d_atlas.items if not it.exclude}
    return {o for objs in _mesh_users(context).values() for o in objs if will_pack(o, names)}


def isolate_apply(context):
    """Hide every visible object that won't be packed; remember them for restore."""
    scene = context.scene
    isolate_restore(context)
    packed = objects_to_pack(context)
    hidden = []
    for o in context.view_layer.objects:
        if not o.hide_get() and o not in packed:
            o.hide_set(True)
            hidden.append(o.name)
    scene[P_ISOLATED] = json.dumps(hidden)


def isolate_restore(context):
    scene = context.scene
    raw = scene.get(P_ISOLATED)
    if not raw:
        return
    for n in json.loads(raw):
        o = context.view_layer.objects.get(n)
        if o is not None:
            o.hide_set(False)
    del scene[P_ISOLATED]


# --------------------------------------------------------------------------
# Pack
# --------------------------------------------------------------------------

def _output_dir(state):
    return bpy.path.abspath(state.output_dir)


def _wire_missing(nt, node, mtype):
    """Connect the atlas image node of a role the template lacks or doesn't have plugged in."""
    bsdf = maps._principled(nt)
    if bsdf is None:
        return
    if mtype.socket == "BASE":
        nt.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
    elif mtype.socket == "ALPHA":
        nt.links.new(node.outputs["Color"], bsdf.inputs["Alpha"])
    elif mtype.socket == "EMISSION":
        sock = bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")
        nt.links.new(node.outputs["Color"], sock)       # pack() sets the strength
    elif mtype.socket == "ORM":
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        sep.location = node.location.x + 300, node.location.y
        nt.links.new(node.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
        nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    elif mtype.socket == "NORMAL":
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.uv_map = ATLAS_UV
        nm.location = node.location.x + 300, node.location.y
        nt.links.new(node.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])


def _ignore_opacity(nt, node, bsdf):
    """Take out an opacity map that counts as solid. Alpha is set to 1; anything else it fed,
    such as the factor of a Mix Shader, reads a plain 1 instead."""
    fed = [l.to_socket for out in node.outputs for l in out.links]
    if bsdf is not None and bsdf.inputs["Alpha"] in fed:
        fed.remove(bsdf.inputs["Alpha"])
        bsdf.inputs["Alpha"].default_value = 1.0
    if fed:
        one = nt.nodes.new("ShaderNodeValue")
        one.label, one.location = node.label, node.location
        one.outputs[0].default_value = 1.0
        for sock in fed:
            nt.links.new(one.outputs[0], sock)
    nt.nodes.remove(node)


def _make_material(name, template, found_template, images, types_by_key, plugged, masked=True, alpha_key=None,
                   alone=False):
    """Copy *template*, swap its images for the atlas ones, drop maps the set
    doesn't have (an ignored opacity map), add maps the template lacks.
    plugged: keys of the maps to plug in, see _plugged_in.
    alpha_key: the map whose alpha channel carries the set's transparency, if any.
    alone: no other material in the set, so the wiring for transparency is right as it is."""
    old = _own_material(name)
    if old is not None:
        if old.users:
            raise RuntimeError(f"Material {name} already exists and is in use")
        bpy.data.materials.remove(old)
    mat = template.copy()
    mat.name = name
    nt = mat.node_tree
    uv_node = nt.nodes.new("ShaderNodeUVMap")
    uv_node.name = uv_node.label = UV_NODE
    uv_node.uv_map = ATLAS_UV
    xs = [n.location.x for n in nt.nodes if n.type == "TEX_IMAGE"] or [0]
    uv_node.location = min(xs) - 300, 0
    own = {}                # map key: the template's node for it
    loose = maps.unplugged(template, found_template)
    claimed = {n.name for n in found_template.values()}
    for key, src_node in found_template.items():
        # every node that shows this image, except one that stands for another map
        for twin in maps.same_image(src_node):
            if twin != src_node and twin.name in claimed:
                continue
            claimed.add(twin.name)
            node = nt.nodes.get(twin.name)
            if node is None:
                continue
            if key not in images:
                _ignore_opacity(nt, node, maps._principled(nt))
                continue
            node.image = images[key]
            node.projection = "FLAT"
            for l in list(node.inputs["Vector"].links):
                nt.links.remove(l)
            nt.links.new(uv_node.outputs["UV"], node.inputs["Vector"])
            if types_by_key[key].socket == "ALPHA":     # the atlas map has its opacity in the colour
                for l in list(node.outputs["Alpha"].links):
                    nt.links.new(node.outputs["Color"], l.to_socket)
            own.setdefault(key, node)
    y = -900
    for key, img in images.items():
        node = own.get(key)
        if node is None:
            node = nt.nodes.new("ShaderNodeTexImage")
            node.image = img
            node.label = key
            node.location = uv_node.location.x + 300, y
            y -= 300
            nt.links.new(uv_node.outputs["UV"], node.inputs["Vector"])
        elif key not in loose or types_by_key[key].socket == "ALPHA":       # opacity comes last, see below
            continue
        if key in plugged:
            _wire_missing(nt, node, types_by_key[key])
    for n in nt.nodes:
        if n.type == "NORMAL_MAP":
            n.uv_map = ATLAS_UV
    if not masked:
        # opaque set: nothing may drive Alpha (e.g. a D alpha that mirrored a near-solid OP)
        bsdf = maps._principled(nt)
        if bsdf is not None and "Alpha" in bsdf.inputs:
            for l in list(bsdf.inputs["Alpha"].links):
                nt.links.remove(l)
            bsdf.inputs["Alpha"].default_value = 1.0
        return mat
    # The set's transparency is in the opacity sheet, or else in the alpha of the alpha_key map.
    # A template that was opaque, or had its opacity map unplugged, has no link for it
    sheet = next((k for k in images if types_by_key[k].socket == "ALPHA"), None)
    key = sheet or alpha_key
    nodes = [n for n in nt.nodes if n.type == "TEX_IMAGE" and key in images and n.image == images[key]]
    bsdf = maps._principled(nt)
    if alone or bsdf is None or not nodes or bsdf.inputs["Alpha"].is_linked:
        return mat
    if sheet:
        if sheet in loose:
            nt.links.new(nodes[0].outputs["Color"], bsdf.inputs["Alpha"])
    # not when a Mix Shader reads this alpha already: the tiles would be transparent twice
    elif maps.see_through(mat, {key: nodes[0]}) != "map":
        nt.links.new(nodes[0].outputs["Alpha"], bsdf.inputs["Alpha"])
    return mat


def _emission_strengths(members, key):
    """(Emission Strength of a set, {item name: factor for its tile}). An atlas material has
    one strength: the highest in the set. The tiles of the other materials are dimmed, so each
    gives the light it gave. A strength made by nodes can't be read and counts as 1."""
    own, lit = {}, []
    for it in members:
        strength = maps.emission_strength(it.material)
        own[it.name] = 1.0 if strength is None else strength
        colour = None if key in it.roles.split(",") else json.loads(it.flat).get(key)
        if colour is None or any(colour[0][:3]):        # a texture, or a colour that isn't black
            lit.append(own[it.name])
    top = max(lit, default=0.0)
    return top, {n: min(s / top, 1.0) if top else 1.0 for n, s in own.items()}


def _set_emission_strength(mat, value):
    bsdf = maps._principled(mat.node_tree)
    sock = bsdf.inputs.get("Emission Strength") if bsdf else None
    if sock is not None:
        for l in list(sock.links):
            mat.node_tree.links.remove(l)
        sock.default_value = value


def _loop_material_index(mesh):
    """Material slot of every loop (vectorised)."""
    n = len(mesh.polygons)
    ls = np.empty(n, np.int32)
    lt = np.empty(n, np.int32)
    mesh.polygons.foreach_get("loop_start", ls)
    mesh.polygons.foreach_get("loop_total", lt)
    order = np.argsort(ls, kind="stable")
    return np.repeat(density.face_slots(mesh)[order], lt[order]).astype(np.int32)


def _write_atlas_uv(mesh, slot_xform):
    """slot_xform: {slot index: (scale, offset_u, offset_v)} in 0-1 atlas space.

    Each slot's UVs are first moved back from their unit tile (UDIM-style layouts
    keep every material in its own tile), then scaled and offset into the atlas.
    A pre-existing layer called AtlasUV is renamed AtlasUV_prev, or AtlasUV_prev2 and so on
    when that is taken (Revert names it back). The name has to be free: Blender 5 drops the
    other layer when two get the same name."""
    renamed = None
    if ATLAS_UV in mesh.uv_layers and not record.has_uv_note(mesh):
        renamed, n = ATLAS_UV_PREV, 1
        while renamed in mesh.uv_layers:
            n += 1
            renamed = f"{ATLAS_UV_PREV}{n}"
        mesh.uv_layers[ATLAS_UV].name = renamed
    src = density.source_uv(mesh)
    layers = []
    for l in mesh.uv_layers:
        a = np.empty(len(l.data) * 2, np.float32)
        l.data.foreach_get("uv", a)
        # Pinned UVs, read and written where Blender keeps them: setting pin_uv can crash 4.5
        pinned, pins = mesh.attributes.get(f".pn.{l.name}"), None
        if pinned is not None:
            pins = np.empty(len(l.data), bool)
            pinned.data.foreach_get("value", pins)
        layers.append((l.name, a.reshape(-1, 2), pins))
    src_uv = next(a for n, a, _pins in layers if n == src.name)
    new = compose.remap_uvs(src_uv, _loop_material_index(mesh), slot_xform)
    # noted before the layers are rebuilt, so Revert knows this mesh whatever happens next
    record.remember_uv(mesh, src.name, renamed)
    while mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[0])
    first = mesh.uv_layers.new(name=ATLAS_UV)
    first.data.foreach_set("uv", new.ravel())
    for n, a, pins in layers:
        l = mesh.uv_layers.new(name=n)
        l.data.foreach_set("uv", a.ravel())
        if pins is not None and pins.any():
            mesh.attributes.new(f".pn.{n}", "BOOLEAN", "CORNER").data.foreach_set("value", pins)
    mesh.uv_layers.active = mesh.uv_layers[ATLAS_UV]
    mesh.uv_layers[ATLAS_UV].active_render = True


def _source_node(it, found, mtype, types):
    """(image node that fills an item's tile in this map's sheet or None, True when the map
    is in that image's alpha). Opacity can be in an opacity map or in the base colour's alpha."""
    node = found.get(mtype.key)
    if mtype.socket != "ALPHA":
        return node, False
    if node is not None:
        return node, maps.opacity_channel(it.material, node) == 3
    return (maps.base_alpha_node(it.material, found, types) if it.masked else None), True


def _placement(it, node, mtype, from_alpha, light=1.0, opacity_sheet=False):
    """One plan item's source texture, loaded now, and where its tile goes. Without a texture
    (node is None) the tile has one colour: the value the material has for this map.
    light: how much of its light an emission map gives (_emission_strengths).
    opacity_sheet: the set has one. Transparency in a base colour is moved to it: kept here as
    well, Blender would darken the colour by it, or make the tile transparent twice."""
    srgb = mtype.colorspace == "sRGB"
    if node is None:
        pixels, channels = np.array([[json.loads(it.flat)[mtype.key][0]]], np.float32), 3
    else:
        pixels, channels = imaging.load_source(node.image, (it.src_tile_u, it.src_tile_v), srgb)
        if from_alpha:
            pixels, channels = compose.alpha_as_grey(pixels), 3
        elif opacity_sheet and mtype.socket == "BASE" and it.masked and it.op_in_base:
            pixels[..., 3] = 1.0
    return compose.Placement(compose.dim(pixels, light, srgb), channels, it.tile, it.px, it.py)


class Blocked(RuntimeError):
    """Pack can't start. Nothing in the scene or in the output folder was touched."""


def _check_output(folder, paths):
    """Raise Blocked when the folder can't be created or a file in it can't be replaced, so
    Pack doesn't stop halfway through a set of textures."""
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as exc:
        raise Blocked(f"Can't create the output folder {folder}: {exc.strerror}") from exc
    locked = []
    for path in paths:
        if os.path.exists(path):
            try:
                open(path, "r+b").close()       # changes nothing, not even the modified time
            except OSError:
                locked.append(os.path.basename(path))
    if locked:
        raise Blocked(f"Can't replace {_names(locked)}: read-only, or open in another program")


def pack(context, progress=None):
    state = context.scene.om3d_atlas
    scan(context)
    bad = problems(context)
    if bad:
        raise Blocked("; ".join(bad[:5]))
    _check_output(_output_dir(state), planned_files(context, with_layout=False))
    # a new Pack starts a new list: files from an earlier Pack the user kept are theirs now
    record.start_files(context.scene)
    types = map_types(context)
    types_by_key = {t.key: t for t in types}
    order = [t.key for t in types]
    inset = state.inset
    ext = EXT[state.file_format]
    out_dir = _output_dir(state)
    relative = state.output_dir.startswith("//")

    items = [it for it in state.items if not it.exclude]
    sets = {}
    for it in items:
        sets.setdefault(it.set_name.strip(), []).append(it)
    set_size = {r.name: r.size for r in state.sets}

    numbers = record.number_materials()
    new_mat = {}       # source material name -> atlas material
    xform = {}         # source material name -> (scale, ou, ov)
    written = []
    state.results.clear()
    for sname, members in sorted(sets.items()):
        size = set_size[sname]
        every = {it.name: maps.discover(it.material, types)[0] for it in members}
        found = {it.name: effective_found(it, every[it.name], types) for it in members}
        roles = [k for k in order if any(k in f for f in found.values())]
        plugged = _plugged_in(members)
        images = {}
        template = _template(members)
        opacity_sheet = any(types_by_key[k].socket == "ALPHA" for k in roles)
        strength = None         # of the atlas material, when its materials have to agree on one
        for key in roles:
            mt = types_by_key[key]
            light = {}
            if mt.socket == "EMISSION" and len(members) > 1 and key in plugged:
                strength, light = _emission_strengths(members, key)
            nodes = [(it, *_source_node(it, found[it.name], mt, types)) for it in members]
            sources = (_placement(it, node, mt, from_alpha, light.get(it.name, 1.0), opacity_sheet)
                       for it, node, from_alpha in nodes if node is not None or key in json.loads(it.flat))
            shows = found[template.name].get(key)
            data = shows is not None and maps.reads_alpha(template.material, shows)
            atlas, has_alpha = compose.sheet(size, mt.fill, sources, inset, mt.is_normal,
                                             keep_alpha=data or any(it.masked for it in members))
            name = texture_name(context, state, sname, key)
            path = os.path.join(out_dir, name + ext)
            images[key] = imaging.save(name, atlas, path, mt.colorspace, state.file_format, has_alpha,
                                       relative=relative)
            if data:                # the alpha isn't transparency, so it must not darken the colour
                images[key].alpha_mode = "CHANNEL_PACKED"
            written.append(path)
            record.file_written(context.scene, path, relative)
            del atlas
            if progress:
                progress(name)
        mname = material_name(context, state, sname)
        alpha_key = None
        if any(it.masked and it.op_in_base for it in members):
            alpha_key = next((k for k in roles if types_by_key[k].socket == "BASE"), None)
        mat = _make_material(mname, template.material, every[template.name], images, types_by_key, plugged,
                             masked=any(it.masked for it in members), alpha_key=alpha_key,
                             alone=len(members) == 1)
        if strength is not None:
            _set_emission_strength(mat, strength)
        record.tag_atlas_material(mat, sname, {numbers[it.material]: it.material for it in members})
        for it in members:
            new_mat[it.name] = mat
            xform[it.name] = compose.uv_transform(it.tile, it.px, it.py, inset, size)
        # results (a snapshot, not live)
        r = state.results.add()
        r.kind = "SET"
        r.name = sname
        kind = "masked" if any(it.masked for it in members) else "opaque"
        r.text = f"{mname}  {planner.size_label(size)}, {len(members)} tiles, {kind}"
        for it in sorted(members, key=lambda it: (-it.tile, it.name)):
            r = state.results.add()
            r.kind = "TILE"
            r.name = sname
            r.text = f"{it.name}  {planner.size_label(it.tile)}  {planner.density_label(it.td_tile)}"
        for img in images.values():
            r = state.results.add()
            r.kind = "TEX"
            r.name = sname
            r.text = os.path.basename(img.filepath)

    users = _mesh_users(context)
    meshes = 0
    for objs in users.values():
        first = objs[0]
        slot_x = {i: xform[s.material.name] for i, s in enumerate(first.material_slots)
                  if s.material and s.material.name in xform}
        if not slot_x:
            continue
        # record every user first: data-linked slots change for all users at once
        record.remember_slots(objs, numbers)
        _write_atlas_uv(first.data, slot_x)
        meshes += 1
        for o in objs:
            for s in o.material_slots:
                if s.material and s.material.name in new_mat:
                    s.material = new_mat[s.material.name]
    relayout(context)
    state.results_dir = out_dir
    # originals now have no users; protect them so Revert still works after save + reopen
    for it in items:
        record.protect_original(it.material)
    return {"sets": len(sets), "images": len(written), "meshes": meshes, "dir": out_dir}


def revert(context, files="MOVE"):
    """Put the scene back. files: "MOVE", "DELETE" or "KEEP" (see record.restore)."""
    r = record.restore(files)
    preview_restore(context, shading=False)
    for state in _states():         # Pack may have run in another scene of this file
        if files != "KEEP" and not (state.layout_path and os.path.isfile(state.layout_path)):
            state.layout_path = ""
        state.results.clear()
        state.last_report = ""
    scan(context)
    return r


# --------------------------------------------------------------------------
# Files Pack will write (for the overwrite check)
# --------------------------------------------------------------------------

def planned_files(context, with_layout=not bpy.app.background):
    """Paths of the textures and the layout image (which Pack can't draw in the background)."""
    state = context.scene.om3d_atlas
    out_dir = _output_dir(state)
    ext = EXT[state.file_format]
    order = [t.key for t in map_types(context)]
    sets = {}
    for it in state.items:
        if not it.exclude and it.set_name.strip():
            sets.setdefault(it.set_name.strip(), set()).update(r for r in it.roles.split(",") if r)
    out = []
    for sname, roles in sorted(sets.items()):
        for key in order:
            if key in roles:
                out.append(os.path.join(out_dir, texture_name(context, state, sname, key) + ext))
    if sets and with_layout and atlas_layout.image_path(state):
        out.append(atlas_layout.image_path(state))
    return out


# --------------------------------------------------------------------------
# Preview Colors
# --------------------------------------------------------------------------

PALETTE = (
    (0.90, 0.36, 0.30), (0.30, 0.62, 0.90), (0.40, 0.80, 0.42), (0.95, 0.75, 0.25),
    (0.68, 0.45, 0.90), (0.25, 0.80, 0.78), (0.95, 0.55, 0.75), (0.65, 0.65, 0.35),
)
OTHER = (0.18, 0.18, 0.18)


def _set_of_object(obj, set_by_material):
    """Set name of the object's first slot that is in the plan (works before and after Pack)."""
    mats = record.original_materials(obj)
    if mats is None:
        mats = [s.material for s in obj.material_slots]
    for m in mats:
        if m is not None and m.name in set_by_material:
            return set_by_material[m.name]
    return None


MAXIMISED = "-nonnormal"    # Blender moves a maximised area to a screen with this added to the name


def _this_screen(context):
    screen = context.screen
    return screen and bpy.data.screens.get(screen.name.removesuffix(MAXIMISED), screen)


def _views(screen):
    """{area index: shading} of a screen's 3D views. A maximised one left an empty area behind."""
    views = {}
    for i, area in enumerate(screen.areas):
        if area.type == "EMPTY" and screen.name + MAXIMISED in bpy.data.screens:
            area = bpy.data.screens[screen.name + MAXIMISED].areas[0]
        if area.type == "VIEW_3D":
            views[str(i)] = area.spaces.active.shading
    return views


def preview_screens():
    """The screens whose 3D views Preview Colors switched and nothing has put back yet."""
    return [s for s in bpy.data.screens if P_SHADING in s]


def _views_to_object_colour(screen):
    """Noted on the screen, not on the scene: undo leaves the views as they are, so the note
    has to survive it too."""
    was = json.loads(screen.get(P_SHADING, "{}"))
    for key, view in _views(screen).items():
        if (view.type, view.color_type) != ("SOLID", "OBJECT"):
            again = key in was and view.color_type == "OBJECT"
            was[key] = view.type, was[key][1] if again else view.color_type
            view.type, view.color_type = "SOLID", "OBJECT"
    screen[P_SHADING] = json.dumps(was)


def _views_restore(screen):
    """A view that was set to something else since Preview Colors keeps that."""
    views = _views(screen)
    for key, (kind, colour) in json.loads(screen[P_SHADING]).items():
        view = views.get(key)
        if view is not None and view.color_type == "OBJECT":
            if view.type == "SOLID":
                view.type = kind
            view.color_type = colour
    del screen[P_SHADING]


def preview_colors(context):
    """Colour every object by its atlas set and show Solid / Object colour in this workspace."""
    state = context.scene.om3d_atlas
    set_by_material = {it.name: it.set_name.strip() for it in state.items
                       if not it.exclude and it.set_name.strip()}
    order = [st.name for st in state.sets]
    colour = {n: PALETTE[i % len(PALETTE)] for i, n in enumerate(order)}
    packed = set(record.packed_objects()) or objects_to_pack(context)
    count = 0
    for obj in context.view_layer.objects:
        if obj.type != "MESH":
            continue
        if P_COLOR not in obj:
            obj[P_COLOR] = list(obj.color)
        sname = _set_of_object(obj, set_by_material) if obj in packed else None
        rgb = colour.get(sname, OTHER) if sname else OTHER
        obj.color = (rgb[0], rgb[1], rgb[2], 1.0)
        count += 1 if sname else 0
    if _this_screen(context):
        _views_to_object_colour(_this_screen(context))
    for st in state.sets:
        rgb = colour.get(st.name, OTHER)
        st.color = (rgb[0], rgb[1], rgb[2])
    state.preview_on = True
    return count


def preview_restore(context, shading=True):
    """Put the objects' own colours and the 3D views back. shading: when no view has to go
    back, show Material Preview in this workspace."""
    for obj in bpy.data.objects:
        if P_COLOR in obj:
            obj.color = tuple(obj[P_COLOR])
            del obj[P_COLOR]
    changed = preview_screens()
    for screen in changed:
        _views_restore(screen)
    if shading and not changed and _this_screen(context):
        for view in _views(_this_screen(context)).values():
            view.type = "MATERIAL"
    for state in _states():
        state.preview_on = False
