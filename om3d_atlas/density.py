# SPDX-License-Identifier: GPL-3.0-or-later
"""Texel density and UV sanity per (object, material).

px/cm at resolution R = sqrt(uv_area * R^2 / world_area_cm2), area weighted
over the faces that use the material. A material is judged by its worst
object.
"""
import math

import numpy as np

from .compose import unit_tile


class ObjStat:
    __slots__ = ("obj", "uv_area", "world_cm2", "visible", "uv_out", "no_uv", "bbox", "tile")

    def __init__(self, obj, visible):
        self.obj = obj
        self.uv_area = 0.0
        self.world_cm2 = 0.0
        self.visible = visible
        self.uv_out = False
        self.no_uv = False
        self.bbox = None     # [umin, vmin, umax, vmax] of this material's UVs on this object
        self.tile = (0, 0)   # UDIM-style unit tile the UVs sit in

    def td(self, res):
        if self.world_cm2 <= 0 or self.uv_area <= 0:
            return None
        return math.sqrt(self.uv_area * res * res / self.world_cm2)


def source_uv(mesh):
    """The UV layer the original materials read (active render layer)."""
    for l in mesh.uv_layers:
        if l.active_render:
            return l
    return mesh.uv_layers.active


def mesh_objects(context):
    """The meshes to pack: those in the collection picked in step 1, or in the whole view layer."""
    only = context.scene.om3d_atlas.collection
    inside = set(only.all_objects) if only else None
    return [o for o in context.view_layer.objects
            if o.type == "MESH" and o.data.polygons and (inside is None or o in inside)]


def face_slots(mesh):
    """Material slot of every face. An index past the last slot counts as the last one, as
    Blender draws it."""
    slots = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", slots)
    return np.maximum(np.minimum(slots, len(mesh.materials) - 1), 0)


def _world_areas(obj):
    """Area of every face in world space, in scene units."""
    faces = obj.data.polygons
    area = np.empty(len(faces), np.float32)
    normal = np.empty((len(faces), 3), np.float32)
    faces.foreach_get("area", area)
    faces.foreach_get("normal", normal.ravel())
    # A normal as long as the face's area goes to world space with the cross products of the
    # object's axes, also when it is mirrored, flattened or sheared. Matrix.adjugated() should
    # give the same, but is wrong in Blender 4.5
    x, y, z = obj.matrix_world.to_3x3().col
    return area * np.linalg.norm(normal @ np.array((y.cross(z), z.cross(x), x.cross(y))), axis=1)


def _uv_faces(mesh, layer):
    """(UV area, lowest UV, highest UV) of every face."""
    first = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_start", first)
    uv = np.empty((len(mesh.loops), 2), np.float32)
    layer.uv.foreach_get("vector", uv.ravel())
    after = np.arange(1, len(uv) + 1)           # the next corner of the same face
    after[first[1:] - 1] = first[:-1]
    after[-1] = first[-1]
    u, v = uv.T.astype(np.float64)
    twice = np.add.reduceat(u * v[after] - u[after] * v, first)
    return np.abs(twice) / 2, np.fmin.reduceat(uv, first), np.fmax.reduceat(uv, first)


def gather(context, materials):
    """{material name: [ObjStat]} for every mesh object using one of *materials*."""
    wanted = {m.name for m in materials}
    scale = context.scene.unit_settings.scale_length or 1.0
    to_cm2 = (scale * 100.0) ** 2
    out = {n: [] for n in wanted}
    for obj in mesh_objects(context):
        slots = {i: s.material.name for i, s in enumerate(obj.material_slots)
                 if s.material and s.material.name in wanted}
        if not slots:
            continue
        uv = source_uv(obj.data)
        visible = obj.visible_get()
        stats = {i: ObjStat(obj, visible) for i in slots}
        face_slot = face_slots(obj.data)
        world = np.bincount(face_slot, _world_areas(obj), len(obj.material_slots))
        if uv is not None:
            area, low, high = _uv_faces(obj.data, uv)
        for i, st in stats.items():
            st.world_cm2 = float(world[i]) * to_cm2
            st.no_uv = uv is None
            mine = face_slot == i
            if uv is not None and mine.any():
                st.uv_area = float(area[mine].sum())
                st.bbox = np.fmin.reduce(low[mine]).tolist() + np.fmax.reduce(high[mine]).tolist()
            t = unit_tile(st.bbox)
            st.uv_out = t is None
            st.tile = t or (0, 0)
        # several slots can hold the same material: merge them
        merged = {}
        for i, st in stats.items():
            name = slots[i]
            m = merged.get(name)
            if m is None:
                merged[name] = st
            else:
                m.uv_area += st.uv_area
                m.world_cm2 += st.world_cm2
                if st.bbox is not None:      # a slot with no faces has no tile of its own
                    if m.bbox is None:
                        m.bbox, m.tile, m.uv_out = st.bbox, st.tile, st.uv_out
                    else:
                        m.uv_out = m.uv_out or st.uv_out or (m.tile != st.tile)
                m.no_uv = m.no_uv or st.no_uv
        for name, st in merged.items():
            out[name].append(st)
    return out


P_IGNORE = "om3d_atlas_td_ignore"   # object: leave out of the density check


def is_ignored(obj):
    return bool(obj.get(P_IGNORE, False))


def worst(stats, res, include_hidden):
    """(td, object name) of the lowest density object, or (None, '').
    Objects flagged 'Ignore in density' are skipped."""
    best = (None, "")
    for st in stats:
        if not st.visible and not include_hidden:
            continue
        if is_ignored(st.obj):
            continue
        td = st.td(res)
        if td is None:
            continue
        if best[0] is None or td < best[0]:
            best = (td, st.obj.name)
    return best
