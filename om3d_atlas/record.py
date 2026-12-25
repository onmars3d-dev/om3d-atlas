# SPDX-License-Identifier: GPL-3.0-or-later
"""The pack record: everything Pack has to remember so that Revert can undo it.

Pack tells this module what it is about to change (remember_slots, remember_uv,
tag_atlas_material, protect_original, file_written). Revert, the panel and the Revert
dialog ask it (packed_objects, files, restore). Where the notes are kept - which custom
properties, on which datablocks, in what format - is this module's business only.

Original materials are stored as pointers, not names, so renaming a material while the
scene is packed doesn't break Revert, and a material with no other user survives a save.
Every face is marked with the number of its material, because slots don't stay what they were:
artists remove those that show the same atlas material twice, and Blender merges them in a join.
A mesh has a note about its slots as well as its objects, because an object can have another mesh by
the time of Revert.
"""
import json
import os
import random

import bpy
import numpy as np

from . import density, ledger

ATLAS_UV = "AtlasUV"

_SLOTS = "om3d_atlas_orig"         # object and mesh: {"mesh": number, "count": n, "links": "DOD", "<slot>": material}
_NUMBERS = "om3d_atlas_numbers"    # mesh: the number of the material in each slot (number_materials)
_MARKS = ".om3d_atlas_material"    # face attribute: the number of its material, 0 for a face made since Pack
_MEMBERS = "om3d_atlas_members"    # atlas material: {"<number>": original material}
_EMPTY = 1                         # the number of an empty slot; those of materials are higher
_SRC_UV = "om3d_atlas_src_uv"      # mesh: name of the UV layer that was on for render before Pack
_RENAMED = "om3d_atlas_renamed"    # mesh: a layer already called AtlasUV was renamed to this
_EDIT_UV = "om3d_atlas_edit_uv"    # mesh: name of the UV layer that was shown in the UV editor
_CLONE_UV = "om3d_atlas_clone_uv"  # mesh: name of the UV layer that was on for cloning
_SET = "om3d_atlas_set"            # atlas material: set name
_FAKE = "om3d_atlas_fake"          # original material: Pack switched its fake user on
_LAYOUT = "om3d_atlas_layout"      # image: the layout preview Pack rendered
_ATLAS_IMAGE = "om3d_atlas_image"  # image: Pack made it; the texture name it was made for
_FILES = "om3d_atlas_written"      # scene: ledger text (files the last Pack wrote)
_BLEND = "om3d_atlas_blend"        # scene: the .blend the last Pack ran in ("" = not saved yet)

# Packed objects can go to another .blend that has a Pack of its own. The numbers in the notes are
# random, or those of one file could stand for something else in the other. A script that calls
# random.seed() can't make this one repeat itself.
_random = random.SystemRandom()


# --------------------------------------------------------------------------
# What is packed
# --------------------------------------------------------------------------

def linked(obj):
    """Whether an object or its mesh comes from another .blend, as a link or a library override.
    What changes there is gone when this file closes."""
    return bool(obj.library or obj.override_library or obj.data.library or obj.data.override_library)


def packed_objects():
    """Every object in the file that Pack changed and Revert hasn't put back yet. Not one that
    is linked from a packed .blend: that file has the Revert for it."""
    packed = [o for o in bpy.data.objects if _SLOTS in o]
    return [o for o in packed if not linked(o)] if bpy.data.libraries else packed


def _note(number, mats, links=""):
    """A note about the slots of a mesh, or of an object that has it. number: stands for that mesh.
    links: for each slot, "O" when its material is on the object itself, "D" when it is on the mesh."""
    return {"mesh": number, "count": len(mats), "links": links,
            **{str(i): m for i, m in enumerate(mats) if m is not None}}


def _noted(data):
    """The materials in the note of an object or a mesh (None for an empty slot)."""
    slots = data[_SLOTS]
    if isinstance(slots, str):
        # packed by 0.4.5 or older: a JSON list of material names
        try:
            names = json.loads(slots)
        except ValueError:
            return []
        return [bpy.data.materials.get(n) if n else None for n in names]
    return [slots.get(str(i)) for i in range(slots["count"])]


def _own(obj):
    """{slot index: material} of the slots that held their material on the object itself."""
    slots, now = obj[_SLOTS], "".join(s.link[0] for s in obj.material_slots)
    if isinstance(slots, str) or "links" not in slots:
        links = now                 # an older version didn't note them
    elif "O" not in now and slots.get("mesh") != obj.data[_SLOTS]["mesh"]:
        links = now                 # a join or Separate put them on the mesh, and then it got another one
    else:
        links = slots["links"]
    return {i: m for i, (m, link) in enumerate(zip(_noted(obj), links)) if link == "O"}


def original_materials(obj):
    """The materials an object had in its slots before Pack (None for an empty slot), or None when
    the object isn't packed. Those on the mesh are the ones of the mesh it has now: it can have
    another one since Pack (Link Object Data)."""
    if _SLOTS not in obj:
        return None
    mesh, was = obj.data, _noted(obj)
    if _SLOTS in mesh:
        own = _own(obj)
        return [own.get(i, m) for i, m in enumerate(_noted(mesh))]
    if isinstance(mesh, bpy.types.Mesh) and _SRC_UV not in mesh:
        # Pack never touched this one, so only what the object holds itself can be an atlas material
        return [was[i] if s.link == "OBJECT" and is_atlas_material(s.material) and i < len(was) else s.material
                for i, s in enumerate(obj.material_slots)]
    return was


def is_atlas_material(mat):
    return mat is not None and _SET in mat


# --------------------------------------------------------------------------
# Pack: remember before changing
# --------------------------------------------------------------------------

def number_materials():
    """{material: number} for this Pack. None stands for an empty slot."""
    start = _random.randrange(_EMPTY + 1, 1 << 30)
    return {None: _EMPTY, **{m: n for n, m in enumerate(bpy.data.materials, start)}}


def remember_slots(objs, numbers):
    """Note the materials in the slots of *objs*, which share a mesh, and mark its faces. Call
    before swapping any of them. numbers: number_materials()."""
    mesh, number = objs[0].data, _random.randrange(1 << 31)
    for obj in objs:
        slots = obj.material_slots
        obj[_SLOTS] = _note(number, [s.material for s in slots], "".join(s.link[0] for s in slots))
    mesh[_SLOTS] = _note(number, mesh.materials)
    mesh[_NUMBERS] = [numbers[s.material] for s in objs[0].material_slots]
    marks = mesh.attributes.get(_MARKS) or mesh.attributes.new(_MARKS, "INT", "FACE")
    marks.data.foreach_set("value", np.array(mesh[_NUMBERS], np.int32)[density.face_slots(mesh)])


def has_uv_note(mesh):
    return _SRC_UV in mesh


def remember_uv(mesh, source_layer, renamed_layer=None):
    """Note which UV layers the mesh used before Pack, and the new name of a layer that was
    already called AtlasUV. Call before the mesh's UV layers are rebuilt."""
    mesh[_SRC_UV] = source_layer
    if renamed_layer:
        mesh[_RENAMED] = renamed_layer
    active = mesh.uv_layers.active
    mesh[_EDIT_UV] = active.name if active else source_layer
    for l in mesh.uv_layers:
        if l.active_clone:
            mesh[_CLONE_UV] = l.name


def tag_atlas_material(mat, set_name, members):
    """Mark a material Pack created, so Revert can remove it.
    members: {number: original material} of the materials it replaces."""
    mat[_SET] = set_name
    mat[_MEMBERS] = {str(n): m for n, m in members.items()}


def protect_original(mat):
    """Keep a replaced material in the file even when nothing uses it any more."""
    if mat is not None and not mat.use_fake_user:
        mat.use_fake_user = True
        mat[_FAKE] = True


def tag_atlas_image(image, name):
    image[_ATLAS_IMAGE] = name


def atlas_image(name, path):
    """The image an earlier Pack made for the texture *name* in the file *path*, or None. An
    image of the artist's own that happens to have that name is never returned, and neither is
    a copy of an atlas image that shows another file."""
    return next((i for i in bpy.data.images if i.get(_ATLAS_IMAGE) == name
                 and i.library is None and i.packed_file is None
                 and os.path.normcase(_full_path(i.filepath)) == os.path.normcase(_full_path(path))), None)


def tag_layout_image(image):
    image[_LAYOUT] = True


def made_by_pack(image):
    """True for an atlas texture or a layout image, not for one of the artist's own."""
    return _ATLAS_IMAGE in image or _LAYOUT in image


def used_by_data(images):
    """Those of *images* that a material or anything else in the file uses. An editor that shows
    an image counts as one of its users in Blender, but not here."""
    users = bpy.data.user_map(subset=images) if images else {}
    return [i for i, by in users.items() if any(u.users for u in by)]


def is_layout_image(image):
    return image is not None and bool(image.get(_LAYOUT))


# --------------------------------------------------------------------------
# Files Pack wrote
# --------------------------------------------------------------------------

def _from_blend(path):
    """*path* as seen from the .blend, so the list follows a project that is copied or moved.
    In a copied project the full path would still point at the original's files."""
    if not bpy.data.filepath:
        return path
    try:
        return bpy.path.relpath(path)
    except ValueError:                  # on another drive
        return path


def _in_project(path):
    """True for a file in the .blend's folder or below it."""
    folder = os.path.join(os.path.dirname(bpy.data.filepath), "")
    return os.path.normcase(path).startswith(os.path.normcase(folder))


def _full_path(path):
    return os.path.normpath(bpy.path.abspath(path))


def own_scenes():
    """Every scene of this file. A linked one belongs to its own .blend, files included."""
    return [s for s in bpy.data.scenes if s.library is None]


def _ledger(scene=None):
    """The file list noted on one scene, or on all of them."""
    led = ledger.Ledger()
    for s in [scene] if scene else own_scenes():
        led.add(ledger.Ledger.from_text(s.get(_FILES), _full_path))
    return led


def _store(scene, led, relative):
    if led.files():
        scene[_FILES] = led.to_text(lambda p: _from_blend(p) if relative or _in_project(p) else p)
    elif _FILES in scene:
        del scene[_FILES]


def _forget_files():
    for s in own_scenes():
        for key in (_FILES, _BLEND):
            if key in s:
                del s[key]


def start_files(scene):
    """A new Pack starts a new list: files an earlier Pack left behind are the user's now."""
    _forget_files()
    scene[_BLEND] = bpy.data.filepath


def other_blend():
    """Name of the .blend the last Pack ran in when that is another file than this one, and
    may still use the packed textures. "" when they belong to this file."""
    now = bpy.data.filepath
    for s in own_scenes():             # a scene can be appended from another packed .blend
        was = s.get(_BLEND)
        if was is None or os.path.normcase(was) == os.path.normcase(now):
            continue
        if ((not was or os.path.normcase(os.path.basename(was)) == os.path.normcase(os.path.basename(now)))
                and all(_in_project(p) for p in files(s))):
            continue                    # the project folder was copied or moved, textures included
        return os.path.basename(was) or "a .blend that wasn't saved yet"
    return ""


def file_written(scene, path, relative=False):
    """Note a file Pack just wrote. Call straight after writing it, so a Pack that stops
    halfway still knows its files.
    relative: Output starts with //, so the folder moves with the .blend even when it is
    outside the project. Any other folder outside the project keeps its full path."""
    led = _ledger(scene)
    led.record(path)
    _store(scene, led, relative)


def files(scene=None):
    """Files the last Pack wrote that are still on disk: those noted on *scene*, or on every
    scene. Revert puts the whole file back, whichever scene is open, so it needs them all."""
    return _ledger(scene).files()


def _images_in_use():
    return [os.path.abspath(bpy.path.abspath(i.filepath, library=i.library))
            for i in bpy.data.images if i.filepath and i.users]


# --------------------------------------------------------------------------
# Revert
# --------------------------------------------------------------------------

def _restore_slots(data, objs):
    """Put the materials back on *objs*, which share *data*, and every face in the slot it had."""
    noted = _SLOTS in data          # not when an older version packed it, or when Pack never touched it
    if noted:
        _restore_faces(data, original_materials(objs[0]), [s.material for s in objs[0].material_slots], objs)
    for obj in objs:
        back = _own(obj) if noted else {i: m for i, m in enumerate(original_materials(obj)) if m is not None}
        for i, s in enumerate(obj.material_slots):
            link = s.link if not noted else "OBJECT" if i in back else "DATA"
            s.link = "OBJECT"
            if link == "DATA" and is_atlas_material(s.material):    # Separate can leave it here, out of sight
                s.material = None
            s.link = link
            if i in back:
                s.material = back[i]
        del obj[_SLOTS]


def _restore_faces(mesh, was, now, objs=()):
    """Give *mesh* the slots and materials it had, and put every face in the slot of its mark. What
    the artist added since Pack stays, in slots after the others: a slot of their own, or an object
    that was joined to this one.
    was, now: what the slots showed before Pack, and what they show now. objs: the objects with this mesh."""
    numbers = list(mesh[_NUMBERS])
    holds, on_mesh = dict(enumerate(mesh.materials)), _noted(mesh)      # what it has now, and what it gets
    own = {i: m for i, m in enumerate(now) if not is_atlas_material(m)}
    known = {m for data in (mesh, *objs) for m in _noted(data)}     # some were out of sight, under another
    slot = density.face_slots(mesh)
    mark = np.zeros(len(slot), np.int32)
    if _MARKS in mesh.attributes:           # Remesh makes new faces
        mesh.attributes[_MARKS].data.foreach_get("value", mark)

    def added(i):
        """Whether slot *i*, with a material of the artist's, is a new one. A slot from Pack that got another
        material looks the same once slots were removed, and that one is put back. Then only the faces tell:
        it's from Pack when it has faces of its old material and none of those is on the atlas in a slot of
        another one, or when it has nothing but whole old materials."""
        if i >= len(was):
            return True
        if own[i] in known or was[i] is None:
            return own[i] not in known
        here = mark[(slot == i) & (mark != 0)]
        if not len(here) or numbers[i] in here:
            others = [n for n in range(len(now)) if n not in own and numbers[n:n + 1] != [numbers[i]]]
            if not np.isin(slot[mark == numbers[i]], others).any():
                return False
        return not len(here) or np.isin(mark[slot != i], here).any()
    new = [i for i, m in own.items() if m is not None and added(i)]
    slots = list(was)

    def slot_of(mat, i):
        """The slot for a material that is in slot *i* now."""
        if slots[i:i + 1] == [mat]:
            return i
        if mat not in slots:
            slots.append(mat)
        return slots.index(mat)

    for i in new:                   # also those without faces
        slot_of(own[i], i)
    to = slot.copy()
    for both in np.unique((slot.astype(np.int64) << 32) + mark).tolist():
        i, n = divmod(both, 1 << 32)
        if i in new:
            goes = slot_of(own[i], i)
        elif n in numbers:
            goes = i if numbers[i:i + 1] == [n] else numbers.index(n)
            mat = _member(n, now) or was[goes]
            if is_atlas_material(holds.get(i)) or holds.get(i) == mat:
                on_mesh[goes] = mat     # the mesh holds it now: a join can have put it there from the object
        elif _member(n, now):       # it came from another packed object
            goes = slot_of(_member(n, now), i)
        elif i in own or n == _EMPTY:
            goes = slot_of(own.get(i), i)
        else:                       # made since Pack
            goes = min(i, len(was) - 1)
        to[(slot == i) & (mark == n)] = goes
    index = np.empty(len(slot), np.int32)
    mesh.polygons.foreach_get("material_index", index)
    right = np.clip(index, 0, len(slots) - 1) == to         # an index can be past the last slot
    if len(now) != len(slots) or not right.all():
        while len(mesh.materials) < len(slots):
            mesh.materials.append(None)
        while len(mesh.materials) > len(slots):
            mesh.materials.pop()
        mesh.polygons.foreach_set("material_index", np.where(right, index, to))
        mesh.update_tag()
    for i, mat in enumerate(on_mesh + slots[len(was):]):    # also those out of sight, under one on the object
        mesh.materials[i] = mat


def _member(number, mats):
    """The original material with this number, noted on one of the atlas materials *mats* or else
    on any in the file."""
    noted = (m[_MEMBERS].get(str(number)) for m in (*mats, *bpy.data.materials) if m is not None and _MEMBERS in m)
    return next((m for m in noted if m is not None), None)


def _restore_uv(mesh):
    if ATLAS_UV in mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[ATLAS_UV])
    prev = mesh.get(_RENAMED)
    if prev and prev in mesh.uv_layers:
        mesh.uv_layers[prev].name = ATLAS_UV

    def noted(key):
        """The UV layer noted under *key*, or None when it is gone."""
        name = mesh.get(key, "")
        return mesh.uv_layers.get(ATLAS_UV if name and name == prev else name)
    src, clone = noted(_SRC_UV), noted(_CLONE_UV)
    edit = noted(_EDIT_UV) or src
    if src:
        src.active_render = True
    if clone:
        clone.active_clone = True
    if edit:
        mesh.uv_layers.active = edit
    if _MARKS in mesh.attributes:
        mesh.attributes.remove(mesh.attributes[_MARKS])
    for key in (_SRC_UV, _RENAMED, _EDIT_UV, _CLONE_UV, _SLOTS, _NUMBERS):
        if key in mesh:
            del mesh[key]


def _restore_unused(mesh):
    """Put a mesh back that no packed object has any more: the object was deleted, joined to another
    one or got another mesh."""
    if _SLOTS in mesh:
        _restore_faces(mesh, _noted(mesh), list(mesh.materials))
    _restore_uv(mesh)


def _forget_materials():
    """Nothing is packed any more. The originals lose the fake user Pack gave them. An atlas
    material that is still used is the artist's own now: they put it on another object, or
    appended it."""
    for m in bpy.data.materials:
        if m.library is not None:
            continue
        if _FAKE in m:
            m.use_fake_user = False
            del m[_FAKE]
        if _SET in m and m.users:
            for key in (_SET, _MEMBERS):
                if key in m:
                    del m[key]


def release():
    """Let go of what no packed object needs any more. Every scan starts with this.
    Blender keeps the mesh of a deleted object until the file is closed. Those are put back, or
    they keep the atlas material and its textures in use."""
    for me in bpy.data.meshes:
        if _SRC_UV in me and not me.users and me.library is None:
            _restore_unused(me)
    if not packed_objects():
        _forget_materials()


def restore(files="MOVE"):
    """Undo everything the record knows about, across the whole file.

    files: what happens to the files the last Pack wrote.
      "MOVE"    unchanged ones go to a "_reverted" folder next to them
      "DELETE"  unchanged ones are deleted for good
      "KEEP"    they stay, and are forgotten so no later Revert can take them
    Returns a dict: objects, meshes, materials (counts), files (a ledger.Result), and taken_off: names
    of materials the artist put on packed objects that nothing uses any more. They get a fake user, or
    Blender drops them when it saves.
    """
    objs = packed_objects()
    theirs = {m for o in objs for m in (*(s.material for s in o.material_slots), *o.data.materials)
              if m is not None and not is_atlas_material(m) and _FAKE not in m and m.library is None}
    users = {}
    for o in objs:
        users.setdefault(o.data, []).append(o)
    for data, sharing in users.items():
        _restore_slots(data, sharing)
    meshes = [me for me in bpy.data.meshes if _SRC_UV in me and not (me.library or me.override_library)]
    for me in meshes:
        if me in users:
            _restore_uv(me)
        else:
            _restore_unused(me)
    made = [m for m in bpy.data.materials if _SET in m and m.library is None]
    used = used_by_data(made)           # m.users can be too high after Separate by Material
    mats = [m for m in made if m not in used and not m.use_fake_user]
    for m in mats:
        bpy.data.materials.remove(m)
    _forget_materials()
    used = used_by_data(theirs)
    taken_off = [m for m in theirs if m not in used and not m.use_fake_user]
    for m in taken_off:
        m.use_fake_user = True
    made = [i for i in bpy.data.images if made_by_pack(i) and i.library is None]
    if files == "KEEP":
        unused = [i for i in made if not i.users]
    else:                   # one that is only open in an editor goes too, or its file has to stay
        used = used_by_data(made) + [i for i in made if _ATLAS_IMAGE in i and i.is_dirty]   # painted, not saved
        unused = [i for i in made if i not in used and not i.use_fake_user]
    for img in unused:
        bpy.data.images.remove(img)
    result = ledger.Result()
    if files != "KEEP":
        result = _ledger().take_away(in_use=_images_in_use(), permanent=files == "DELETE")
    _forget_files()
    return {"objects": len(objs), "meshes": len(meshes), "materials": len(mats), "files": result,
            "taken_off": sorted(m.name for m in taken_off)}
