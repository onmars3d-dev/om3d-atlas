# SPDX-License-Identifier: GPL-3.0-or-later
"""OM3D Atlas: pack a character's texture sets into fewer atlases.

Six steps in the sidebar: 1 Scan, 2 Choose, 3 Name, 4 Plan, 5 Pack, 6 Results.
Scan finds each material's maps (node tree first, filename suffix fallback),
whether it is really transparent, and its worst-object texel density.
Auto Plan keeps opaque and masked materials apart and quadtree-packs them at
the density target. Pack writes the atlases, copies a material of each set onto
them, adds AtlasUV as UV channel 0 and keeps everything needed for Revert.
"""
import os

import bpy

from . import density, imaging, layout as atlas_layout, ledger, maps, packer, planner, record
from .notes import note


def _read_version():
    try:
        with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"),
                  encoding="utf-8") as fh:
            for line in fh:
                if line.strip().startswith("version"):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "?"


VERSION = _read_version()


def _relayout(self, context):
    if packer.SUPPRESS:
        return
    packer.relayout(context)


def _exclude_changed(self, context):
    if packer.SUPPRESS:
        return
    packer.relayout(context)
    if context.scene.om3d_atlas.isolate:
        packer.isolate_apply(context)


def _rescan(self, context):
    if packer.SUPPRESS:
        return
    if len(context.scene.om3d_atlas.items):
        packer.scan(context, reread=False)


def _in_this_scene(self, collection):
    return collection in self.id_data.collection.children_recursive


def _isolate_changed(self, context):
    if self.isolate:
        packer.isolate_apply(context)
    else:
        packer.isolate_restore(context)


# Blender 4.5+ warns about a // default on a DIR_PATH unless it says it supports it
_PATH_OPTS = {"options": {"PATH_SUPPORTS_BLEND_RELATIVE"}} if bpy.app.version >= (4, 5, 0) else {}

SIZES = [("2048", "2K", ""), ("4096", "4K", ""), ("8192", "8K", "")]
OP_MODES = [
    ("AUTO", "Auto", "Masked if the opacity map has real transparency, opaque if it is almost solid"),
    ("OPAQUE", "Opaque", "Ignore the opacity map"),
    ("MASKED", "Masked", "Always keep the opacity map"),
]
SOCKET_ITEMS = [
    ("BASE", "Base Color", ""), ("ORM", "Roughness/Metallic (packed)", ""),
    ("NORMAL", "Normal", ""), ("ALPHA", "Alpha", ""), ("EMISSION", "Emission", ""),
    ("NONE", "None (suffix only)", ""),
]
COLORSPACES = [("sRGB", "sRGB", ""), ("Non-Color", "Non-Color", "")]

# Dynamic enum items must stay referenced from Python or Blender shows garbage labels.
_enum_cache = {}


def _tile_items(self, context):
    """Tile dropdown: '2K auto' shows what Auto picked; the rest force a size. The size comes first
    because the closed dropdown only has room for a few letters."""
    auto = f"{planner.size_label(self.tile)} auto" if self.tile else "Auto"
    if self.plan_note == "fill":
        auto += " (filled)"
    elif self.plan_note == "budget":
        auto += " (shrunk)"
    items = [("0", auto, "Smallest tile that meets the density target (Auto Plan may grow it to fill free space)", 0)]
    items += [(str(z), planner.size_label(z), f"Force a {planner.size_label(z)} tile", i + 1)
              for i, z in enumerate((256, 512, 1024, 2048, 4096, 8192))]
    _enum_cache[("tile", self.name)] = items
    return items


def _move_items(self, context):
    state = context.scene.om3d_atlas
    names = [st.name for st in state.sets]
    items = [(n, n, f"Move to {n}", i) for i, n in enumerate(names)]
    items.append(("__NEW__", "New Set", "Move to a new set of its own", len(items)))
    _enum_cache["move"] = items
    return items


TIP_PREFIX = ("Text added to the name of every material and texture this tool creates, "
              "e.g. Knight gives M_Knight_Main1 and T_Knight_Main1_D. "
              "It does not select objects or collections")
TIP_SUFFIX = "Optional text added after the set name, e.g. _Atlas gives M_Knight_Main1_Atlas"
TIP_PADDING = ("Atlas padding: an empty border inside each tile, filled by stretching the tile's "
               "edge pixels, so mipmaps don't bleed into the neighbouring tile. "
               "8 px protects about 3 mip levels at 4K. 0 = tiles touch (pixel-exact copy)")


# --------------------------------------------------------------------------
# Preferences
# --------------------------------------------------------------------------

class OM3D_AT_MapType(bpy.types.PropertyGroup):
    key: bpy.props.StringProperty(name="Key", description="Short name used in texture names")
    suffixes: bpy.props.StringProperty(name="Suffixes", description="Comma separated filename suffixes")
    colorspace: bpy.props.EnumProperty(name="Colorspace", items=COLORSPACES)
    fill: bpy.props.FloatVectorProperty(name="Fill", size=4, subtype="COLOR", min=0, max=1,
                                        default=(0, 0, 0, 1),
                                        description=("Color for the empty space in a sheet, and for a material whose "
                                                     "value for this map comes from nodes Pack can't read"))
    is_normal: bpy.props.BoolProperty(name="Normal", description="Re-normalise after resampling")
    socket: bpy.props.EnumProperty(name="Socket", items=SOCKET_ITEMS,
                                   description="Principled input used to find this map in the node tree")


def load_default_types(prefs):
    prefs.map_types.clear()
    for key, suf, cs, fill, nrm, sock in maps.DEFAULT_TYPES:
        r = prefs.map_types.add()
        r.key, r.suffixes, r.colorspace, r.fill, r.is_normal, r.socket = key, suf, cs, fill, nrm, sock


class OM3D_UL_at_map_types(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "key", text="", emboss=False)
        row.label(text=item.suffixes)


class OM3D_AT_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    map_types: bpy.props.CollectionProperty(type=OM3D_AT_MapType)
    map_index: bpy.props.IntProperty()
    material_prefix: bpy.props.StringProperty(name="Material Prefix", default="M_",
                                              description="Type prefix for atlas materials (some studios use MI_)")
    texture_prefix: bpy.props.StringProperty(name="Texture Prefix", default="T_",
                                             description="Type prefix for atlas textures")
    op_solid_threshold: bpy.props.FloatProperty(
        name="Solid Opacity Threshold %", default=0.1, min=0.0, max=10.0, precision=3,
        description="An opacity map with less than this share of transparent pixels counts as opaque")

    def draw(self, context):
        col = self.layout.column()
        row = col.row()
        row.prop(self, "material_prefix")
        row.prop(self, "texture_prefix")
        col.prop(self, "op_solid_threshold")
        col.separator()
        col.label(text="Map types")
        row = col.row()
        row.template_list("OM3D_UL_at_map_types", "", self, "map_types", self, "map_index", rows=5)
        side = row.column(align=True)
        side.operator("om3d.atlas_map_type_add", text="", icon="ADD")
        side.operator("om3d.atlas_map_type_remove", text="", icon="REMOVE")
        side.separator()
        side.operator("om3d.atlas_map_type_defaults", text="", icon="FILE_REFRESH")
        if 0 <= self.map_index < len(self.map_types):
            r = self.map_types[self.map_index]
            box = col.box()
            box.prop(r, "key")
            box.prop(r, "suffixes")
            box.prop(r, "socket")
            box.prop(r, "colorspace")
            box.prop(r, "fill")
            box.prop(r, "is_normal")
        if not len(self.map_types):
            col.label(text="Empty table: the built-in defaults are used", icon="INFO")


class OM3D_OT_atlas_map_type_add(bpy.types.Operator):
    bl_idname = "om3d.atlas_map_type_add"
    bl_label = "Add Map Type"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        p = packer.prefs(context)
        if not len(p.map_types):
            load_default_types(p)
        r = p.map_types.add()
        r.key, r.suffixes, r.socket = "NEW", "_NEW", "NONE"
        p.map_index = len(p.map_types) - 1
        return {"FINISHED"}


class OM3D_OT_atlas_map_type_remove(bpy.types.Operator):
    bl_idname = "om3d.atlas_map_type_remove"
    bl_label = "Remove Map Type"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        p = packer.prefs(context)
        if 0 <= p.map_index < len(p.map_types):
            p.map_types.remove(p.map_index)
            p.map_index = max(0, p.map_index - 1)
        return {"FINISHED"}


class OM3D_OT_atlas_map_type_defaults(bpy.types.Operator):
    bl_idname = "om3d.atlas_map_type_defaults"
    bl_label = "Reset Map Types"
    bl_description = "Replace the table with the built-in defaults (D, ORM, N, OP, E)"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        load_default_types(packer.prefs(context))
        return {"FINISHED"}


# --------------------------------------------------------------------------
# Scene state
# --------------------------------------------------------------------------

class OM3D_AT_Item(bpy.types.PropertyGroup):
    """A row of the scan list. Its name is that of the material."""
    library: bpy.props.StringProperty()     # path of the .blend the material is linked from, if any

    @property
    def material(self):
        """The material, or None when it was renamed or deleted since the scan. Not stored as a
        pointer: that counts as a user, so the material could never be purged."""
        return bpy.data.materials.get((self.name, self.library or None))

    set_name: bpy.props.StringProperty(name="Set", update=_relayout,
                                       description="Atlas set this material goes into")
    exclude: bpy.props.BoolProperty(name="Exclude", update=_exclude_changed,
                                    description="Leave this material out (hair cards, for example)")
    override: bpy.props.EnumProperty(name="Tile", items=_tile_items, update=_relayout,
                                     description="Tile size. Auto picks the smallest that meets the target")
    plan_tile: bpy.props.IntProperty()
    plan_kind: bpy.props.StringProperty()
    plan_note: bpy.props.StringProperty()   # "fill" / "budget" when that size is in use
    op_mode: bpy.props.EnumProperty(name="Opacity", items=OP_MODES, update=_rescan,
                                    description="How the opacity map is treated")
    masked: bpy.props.BoolProperty()
    op_transparent: bpy.props.FloatProperty(default=-1)
    op_in_base: bpy.props.BoolProperty()    # transparency comes from the base colour's alpha
    warn: bpy.props.StringProperty()        # what Pack will leave behind, " | " separated
    loose: bpy.props.StringProperty()       # those of its maps that aren't plugged in (maps.unplugged)
    flat: bpy.props.StringProperty()        # JSON: values for the maps it shows no texture for (maps.flat_value)
    setup: bpy.props.StringProperty()       # JSON: its nodes and settings, apart from the maps (maps.setups)
    lost: bpy.props.StringProperty()        # JSON: textures that show but aren't packed (maps.ways_out)
    see_through: bpy.props.StringProperty()     # by a Transparent BSDF, which isn't packed (maps.see_through)
    op_note: bpy.props.StringProperty()
    roles: bpy.props.StringProperty()
    roles_raw: bpy.props.StringProperty()
    src_res: bpy.props.IntProperty()
    td_src: bpy.props.FloatProperty(default=-1)
    worst_obj: bpy.props.StringProperty()
    ignored: bpy.props.StringProperty()     # objects left out of the density check, one on a line
    object_count: bpy.props.IntProperty()
    note: bpy.props.StringProperty()
    uv_tile: bpy.props.StringProperty()   # UDIM-style tiles the UVs are shifted back from
    src_tile_u: bpy.props.IntProperty()   # tile the material's UVs sit in (UDIM source textures read this tile)
    src_tile_v: bpy.props.IntProperty()
    udim: bpy.props.BoolProperty()        # a source map is a UDIM (TILED) image
    uv_error: bpy.props.BoolProperty()
    tile: bpy.props.IntProperty()
    td_tile: bpy.props.FloatProperty(default=-1)
    flag: bpy.props.StringProperty()
    px: bpy.props.IntProperty()
    py: bpy.props.IntProperty()


class OM3D_AT_Set(bpy.types.PropertyGroup):
    size: bpy.props.IntProperty()
    fill: bpy.props.FloatProperty()
    count: bpy.props.IntProperty()
    mixed: bpy.props.BoolProperty()
    masked: bpy.props.BoolProperty()
    color: bpy.props.FloatVectorProperty(subtype="COLOR", size=3, min=0, max=1, default=(0.5, 0.5, 0.5))


class OM3D_AT_Result(bpy.types.PropertyGroup):
    kind: bpy.props.StringProperty()   # SET, TILE, TEX
    text: bpy.props.StringProperty()
    expanded: bpy.props.BoolProperty()


class OM3D_AT_State(bpy.types.PropertyGroup):
    collection: bpy.props.PointerProperty(
        name="Collection", type=bpy.types.Collection, poll=_in_this_scene, update=_rescan,
        description=("Pack only the objects in this collection and in the ones inside it. "
                     "Empty = every object in the scene, hidden ones too"))
    prefix: bpy.props.StringProperty(name="Prefix", description=TIP_PREFIX)
    suffix: bpy.props.StringProperty(name="Suffix", description=TIP_SUFFIX)
    max_size: bpy.props.EnumProperty(name="Max Atlas", items=SIZES, default="4096", update=_relayout,
                                     description="Largest atlas sheet. A set uses a smaller sheet when its tiles fit")
    target_td: bpy.props.FloatProperty(name="Target px/cm", default=10.0, min=0.1, update=_relayout,
                                       description="Minimum texel density every visible object must keep")
    fill_gaps: bpy.props.BoolProperty(
        name="Fill Empty Space", default=True,
        description=("Auto Plan grows tiles (lowest density first) into space left empty in a sheet. "
                     "It never adds a sheet, makes a sheet bigger, or changes a tile you set by hand"))
    max_sets: bpy.props.IntProperty(
        name="Max Sets", default=0, min=0, max=32,
        description=("Cap on the number of atlas sets (opaque + masked). Auto Plan shrinks the tiles that lose "
                     "the least density until the plan fits, so some may drop below the target. 0 = off: "
                     "density first, sets added as needed"))
    over_budget: bpy.props.BoolProperty()
    preview_on: bpy.props.BoolProperty()
    layout_path: bpy.props.StringProperty()
    inset: bpy.props.IntProperty(name="Atlas Padding px", default=8, min=0, max=64, update=_relayout,
                                 description=TIP_PADDING)
    include_hidden: bpy.props.BoolProperty(name="Count Hidden Objects", update=_rescan,
                                           description="Count hidden objects when finding each material's worst density")
    isolate: bpy.props.BoolProperty(name="Show Only Packed Objects", update=_isolate_changed,
                                    description="Hide every object that won't be packed. Turn off to restore your visibility")
    file_format: bpy.props.EnumProperty(name="Format", items=[("TARGA", "TGA", ""), ("PNG", "PNG", "")])
    output_dir: bpy.props.StringProperty(name="Output", default="//Textures/Atlas", subtype="DIR_PATH",
                                         description="Folder for the atlas textures", **_PATH_OPTS)
    items: bpy.props.CollectionProperty(type=OM3D_AT_Item)
    index: bpy.props.IntProperty()
    sets: bpy.props.CollectionProperty(type=OM3D_AT_Set)
    results: bpy.props.CollectionProperty(type=OM3D_AT_Result)
    results_dir: bpy.props.StringProperty()
    last_report: bpy.props.StringProperty()


# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------

class OM3D_OT_atlas_scan(bpy.types.Operator):
    bl_idname = "om3d.atlas_scan"
    bl_label = "Scan Materials"
    bl_description = ("Find every material in the collection, or in the whole scene, "
                      "with its maps, opacity and worst texel density")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode first")
            return False
        return True

    def execute(self, context):
        n = packer.scan(context)
        only = context.scene.om3d_atlas.collection
        self.report({"INFO"}, f"{n} materials in {only.name}" if only else f"{n} materials")
        return {"FINISHED"}


class OM3D_OT_atlas_auto_plan(bpy.types.Operator):
    bl_idname = "om3d.atlas_auto_plan"
    bl_label = "Auto Plan"
    bl_description = ("Pack opaque and masked materials into separate sets at the density target. "
                      "Edit the set names afterwards")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode first")
            return False
        return True

    def execute(self, context):
        if not len(context.scene.om3d_atlas.items):
            packer.scan(context)
        packer.auto_plan(context)
        return {"FINISHED"}


class OM3D_OT_atlas_pack(bpy.types.Operator):
    bl_idname = "om3d.atlas_pack"
    bl_label = "Pack Atlases"
    bl_description = ("Write the atlas textures, create the atlas materials and AtlasUV (UV channel 0). "
                      "To undo a Pack use Revert, not Ctrl+Z: undo can't take back the files")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode first")
            return False
        return True

    def invoke(self, context, event):
        packer.scan(context)       # Pack scans again too: ask about the files it will really write
        bad = packer.problems(context)
        if bad:
            self.report({"ERROR"}, "; ".join(bad[:5]))
            return {"CANCELLED"}
        files = packer.planned_files(context)
        existing = [f for f in files if os.path.exists(f)]
        wm = context.window_manager
        if existing:
            folder = os.path.dirname(existing[0])
            try:
                return wm.invoke_confirm(self, event, title="Overwrite Atlas Textures?",
                                         message=f"{len(existing)} of {len(files)} files already exist in {folder}",
                                         confirm_text="Overwrite", icon="WARNING")
            except TypeError:      # Blender < 4.1: no custom text
                return wm.invoke_confirm(self, event)
        try:
            return wm.invoke_confirm(self, event, title="Pack Atlases",
                                     message=f"Write {len(files)} files", confirm_text="Pack")
        except TypeError:
            return wm.invoke_confirm(self, event)

    def execute(self, context):
        try:
            r = packer.pack(context)
        except packer.Blocked as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        except Exception as exc:  # anything unexpected: say so plainly instead of a traceback
            import traceback
            traceback.print_exc()
            context.scene.om3d_atlas.results.clear()
            msg = f"Pack stopped: {str(exc).strip().removeprefix('Error: ')}. "
            if record.packed_objects():
                self.report({"ERROR"}, msg + "Click Revert (or Ctrl+Z) to put the scene back")
                return {"FINISHED"}  # keep the undo step: some objects are already changed
            msg += "No object was changed"
            written = [os.path.basename(p) for p in record.files()]
            if written:
                msg += f". Already written: {', '.join(written)}"
            self.report({"ERROR"}, msg)
            return {"CANCELLED"}
        msg = f"{r['sets']} sets, {r['images']} textures, {r['meshes']} meshes"
        context.scene.om3d_atlas.last_report = msg
        try:
            atlas_layout.render(context)
        except Exception as exc:              # a preview image must never fail the pack
            self.report({"WARNING"}, f"Layout image skipped: {exc}")
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class OM3D_OT_atlas_layout_image(bpy.types.Operator):
    bl_idname = "om3d.atlas_layout_image"
    bl_label = "Layout Image"
    bl_description = ("Draw the current plan (sheets, tiles, size, px/cm, low tiles in red) to "
                      "<Prefix>_Layout.png in the output folder and show it in an Image Editor")
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        """Ask before replacing a file that neither Pack nor this button wrote."""
        state = context.scene.om3d_atlas
        path = atlas_layout.image_path(state)
        ours = {os.path.normcase(os.path.abspath(p))
                for p in [state.layout_path, *record.files()] if p}
        if not os.path.exists(path) or os.path.normcase(os.path.abspath(path)) in ours:
            return self.execute(context)
        wm = context.window_manager
        try:
            return wm.invoke_confirm(self, event, title="Overwrite Image?",
                                     message=f"{os.path.basename(path)} already exists in {os.path.dirname(path)}",
                                     confirm_text="Overwrite", icon="WARNING")
        except TypeError:      # Blender < 4.1: no custom text
            return wm.invoke_confirm(self, event)

    def execute(self, context):
        if bpy.app.background:
            self.report({"WARNING"}, "Layout Image needs the Blender window (GPU)")
            return {"CANCELLED"}
        img = atlas_layout.render(context)
        if img is None:
            self.report({"WARNING"}, "Nothing planned yet: run Auto Plan first")
            return {"CANCELLED"}
        atlas_layout.show(context, img)
        state = context.scene.om3d_atlas
        self.report({"INFO"}, f"Saved {state.layout_path}" if state.layout_path else
                    f"Layout shown but not saved. {imaging.folder_problem(state.output_dir)}")
        return {"FINISHED"}


class OM3D_OT_atlas_preview_colors(bpy.types.Operator):
    bl_idname = "om3d.atlas_preview_colors"
    bl_label = "Preview Colors"
    bl_description = ("Color every object by its atlas set (grey = not packed) and switch the 3D views of "
                      "this workspace to Solid with Object color. Restore View puts everything back")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = packer.preview_colors(context)
        self.report({"INFO"}, f"{n} objects colored by set")
        return {"FINISHED"}


class OM3D_OT_atlas_material_preview(bpy.types.Operator):
    bl_idname = "om3d.atlas_material_preview"
    bl_label = "Material Preview"
    bl_description = ("Put back the objects' own colors and the shading your 3D views had before Preview Colors. "
                      "When there is nothing to put back, switch this workspace to Material Preview")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        packer.preview_restore(context)
        return {"FINISHED"}


# Why Revert left a packed file where it is, in the artist's words.
KEPT_WHY = {ledger.IN_USE: "still used in this file", ledger.CHANGED: "changed since Pack",
            ledger.NOT_TEXTURE: "not a texture"}


class OM3D_OT_atlas_revert(bpy.types.Operator):
    bl_idname = "om3d.atlas_revert"
    bl_label = "Revert"
    bl_description = ("Put the original materials back and remove AtlasUV. The atlas textures and layout "
                      "image the last Pack wrote are moved to a _reverted folder, deleted or kept: you choose")
    bl_options = {"REGISTER", "UNDO"}

    file_action: bpy.props.EnumProperty(
        name="Packed Textures",
        description="What happens to the files the last Pack wrote. Only those files, and only if they "
                    "are unchanged since Pack. Your choice is remembered until Blender closes",
        items=[("MOVE", "Move", "Move them into a _reverted folder next to them. Nothing is lost"),
               ("DELETE", "Delete", "Delete them for good. Undo can't bring them back. "
                                    "Handy while testing, so old atlases don't pile up"),
               ("KEEP", "Keep", "Leave them where they are")],
        default="MOVE", options={"SKIP_SAVE"})
    last_choice = "MOVE"    # until Blender closes

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode first")
            return False
        return True

    def invoke(self, context, event):
        if not self.properties.is_property_set("file_action"):
            # another .blend may still need the files: start on the safe choice
            self.file_action = "KEEP" if record.other_blend() else OM3D_OT_atlas_revert.last_choice
        wm = context.window_manager
        try:
            return wm.invoke_props_dialog(self, width=420, title="Revert Atlas", confirm_text="Revert")
        except TypeError:      # Blender < 4.1: no custom text
            return wm.invoke_props_dialog(self, width=420)

    def draw(self, context):
        col = self.layout.column()
        col.label(text="Restore the original materials and remove AtlasUV")
        files = record.files()
        if not files:
            return
        col.separator()
        other = record.other_blend()
        if other:
            col.label(text=f"Packed in {other}, which may still use these files", icon="ERROR")
        col.label(text="Packed textures:")
        col.row(align=True).prop(self, "file_action", expand=True)
        box = col.box().column(align=True)
        box.enabled = self.file_action != "KEEP"
        if self.file_action == "DELETE":
            box.alert = True
            box.label(text=f"{len(files)} files will be deleted for good. Undo can't restore them", icon="ERROR")
            box.label(text=f"In {os.path.dirname(files[0])}", icon="FILE_FOLDER")
        elif self.file_action == "MOVE":
            folder = os.path.join(os.path.dirname(files[0]), ledger.REVERTED_DIR)
            box.label(text=f"{len(files)} files move to {folder}", icon="FILE_FOLDER")
        else:
            box.label(text=f"{len(files)} files stay where they are", icon="CHECKMARK")
        for p in files[:12]:
            box.label(text=os.path.basename(p), icon="DOT")
        if len(files) > 12:
            box.label(text=f"... and {len(files) - 12} more")
        col.label(text="Files changed since Pack, or still used in this file, stay where they are")
        if self.file_action != "KEEP":
            col.label(text="Ctrl+Z brings the packed scene back, not its files: Pack again instead")

    def execute(self, context):
        action = self.file_action
        if not record.other_blend():
            OM3D_OT_atlas_revert.last_choice = action
        r = packer.revert(context, files=action)
        f = r["files"]
        msg = f"Reverted {r['objects']} objects"
        if f.taken and action == "DELETE":
            msg += f", deleted {f.taken} files"
        elif f.taken:
            msg += f", moved {f.taken} files to {ledger.REVERTED_DIR}"
        if f.kept:
            kept = [f"{name} ({KEPT_WHY[why]})" for name, why in f.kept]
            msg += f"; left in place: {', '.join(kept[:3])}"
            if len(kept) > 3:
                msg += f" and {len(kept) - 3} more"
        if r["taken_off"]:
            names = r["taken_off"]
            msg += f"; no longer on an object, kept with a fake user: {', '.join(names[:3])}"
            if len(names) > 3:
                msg += f" and {len(names) - 3} more"
        if f.failed:
            msg += f"; couldn't remove {', '.join(f.failed[:3])}"
            self.report({"WARNING"}, msg)
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class OM3D_OT_atlas_select_object(bpy.types.Operator):
    bl_idname = "om3d.atlas_select_object"
    bl_label = "Select Object"
    bl_description = "Select this object"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = context.view_layer.objects.get(self.name)
        if obj is None:
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class OM3D_OT_atlas_pick(bpy.types.Operator):
    bl_idname = "om3d.atlas_pick"
    bl_label = "Select Material"
    bl_description = "Show this material's details below"
    bl_options = {"INTERNAL"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        context.scene.om3d_atlas.index = self.index
        return {"FINISHED"}


class OM3D_OT_atlas_move(bpy.types.Operator):
    bl_idname = "om3d.atlas_move"
    bl_label = "Move to Set"
    bl_description = "Move this material to another set, or to a new set of its own"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()
    target: bpy.props.EnumProperty(name="Set", items=_move_items)

    def execute(self, context):
        state = context.scene.om3d_atlas
        if not 0 <= self.index < len(state.items):
            return {"CANCELLED"}
        it = state.items[self.index]
        choice = self.target
        if choice == "__NEW__":
            used = {st.name for st in state.sets}
            base = "Masked" if it.masked else "Main"
            n = 1
            while f"{base}{n}" in used:
                n += 1
            choice = f"{base}{n}"
        it.set_name = choice
        return {"FINISHED"}


class OM3D_OT_atlas_rename_set(bpy.types.Operator):
    bl_idname = "om3d.atlas_rename_set"
    bl_label = "Rename Set"
    bl_description = "Rename this set (used in the material and texture names)"
    bl_options = {"REGISTER", "UNDO"}

    old: bpy.props.StringProperty()
    new: bpy.props.StringProperty(name="Name")

    def invoke(self, context, event):
        self.new = self.old
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        new = self.new.strip()
        if not new:
            return {"CANCELLED"}
        for it in context.scene.om3d_atlas.items:
            if it.set_name.strip() == self.old:
                it.set_name = new
        return {"FINISHED"}


class OM3D_OT_atlas_td_ignore(bpy.types.Operator):
    bl_idname = "om3d.atlas_td_ignore"
    bl_label = "Ignore in Density"
    bl_description = ("Leave this object out of the texel density check (e.g. a base mesh hidden "
                      "under fur cards). It is still packed")
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()
    material: bpy.props.StringProperty()
    ignore: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if obj is None:
            return {"CANCELLED"}
        if self.ignore:
            obj[density.P_IGNORE] = True
        elif density.P_IGNORE in obj:
            del obj[density.P_IGNORE]
        packer.refresh_density(context, {self.material})
        return {"FINISHED"}


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------

FLAG_ICON = {planner.FLAG_LOW: "ERROR", planner.FLAG_NOFIT: "CANCEL", planner.FLAG_CLAMP: "INFO"}


class OM3D_UL_atlas_choose(bpy.types.UIList):
    """Step 2: what gets packed."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "exclude", text="", icon="HIDE_ON" if item.exclude else "HIDE_OFF", emboss=False)
        sub = row.row()
        sub.active = not item.exclude
        ic = "CANCEL" if item.uv_error else ("MOD_MASK" if item.masked else "MATERIAL")
        sub.label(text=item.name, icon=ic)
        sub.label(text="Masked" if item.masked else "Opaque")


def _active(state):
    if 0 <= state.index < len(state.items):
        return state.items[state.index]
    return None


class _AtlasStep:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OM3D"
    bl_parent_id = "OM3D_PT_atlas"

    def gate(self, context, need_scan=True, block_when_packed=True):
        """Grey out a step that can't be used yet. Returns (layout, state, ok)."""
        layout = self.layout
        state = context.scene.om3d_atlas
        if block_when_packed and record.packed_objects():
            layout.label(text="Packed. Revert in step 5 to change this", icon="LOCKED")
            return layout, state, False
        if need_scan and not len(state.items):
            layout.label(text="Run step 1 Scan first", icon="INFO")
            return layout, state, False
        return layout, state, True


class OM3D_PT_atlas(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OM3D"
    bl_label = f"Atlas v{VERSION}"

    def draw(self, context):
        state = context.scene.om3d_atlas
        packed = record.packed_objects()
        if packed:
            self.layout.label(text=f"Packed: {len(packed)} objects", icon="CHECKMARK")
        elif len(state.items):
            n = sum(1 for it in state.items if not it.exclude)
            self.layout.label(text=f"{n} of {len(state.items)} materials, {len(state.sets)} sets planned")
        else:
            self.layout.label(text="Start with step 1")


class OM3D_PT_atlas_1_scan(_AtlasStep, bpy.types.Panel):
    bl_label = "1  Scan"

    def draw(self, context):
        layout, state, ok = self.gate(context, need_scan=False)
        if not ok:
            return
        col = layout.column()
        col.prop(state, "collection", text="", placeholder="Whole scene")
        col.operator("om3d.atlas_scan", icon="VIEWZOOM")
        col.prop(state, "include_hidden")
        if len(state.items):
            col.label(text=f"{len(state.items)} materials found", icon="CHECKMARK")


class OM3D_PT_atlas_2_choose(_AtlasStep, bpy.types.Panel):
    bl_label = "2  Choose"

    def draw(self, context):
        layout, state, ok = self.gate(context)
        if not ok:
            return
        layout.label(text="Click the eye to leave a material out")
        layout.template_list("OM3D_UL_atlas_choose", "choose", state, "items", state, "index", rows=6)
        layout.prop(state, "isolate", icon="HIDE_ON" if state.isolate else "HIDE_OFF", toggle=True)
        it = _active(state)
        if it is None:
            return
        b = layout.box()
        col = b.column(align=True)
        col.label(text=f"{it.name}: {it.object_count} objects", icon="MATERIAL")
        col.label(text=f"Maps: {it.roles_raw or 'none'}  ({planner.size_label(it.src_res)} source)")
        if it.op_transparent >= 0:
            src = "Base color alpha" if it.op_in_base else "Opacity map"
            col.label(text=f"{src}: {it.op_transparent:.3f}% transparent")
            col.prop(it, "op_mode")
            if it.op_note:
                note(context, col, it.op_note, "INFO", boxes=1)
        if it.worst_obj:
            r = col.row(align=True)
            r.label(text=f"Worst: {it.worst_obj}  {it.td_src:.1f} px/cm")
            op = r.operator("om3d.atlas_select_object", text="", icon="RESTRICT_SELECT_OFF")
            op.name = it.worst_obj
            op = r.operator("om3d.atlas_td_ignore", text="", icon="X")
            op.name, op.material, op.ignore = it.worst_obj, it.name, True
        for n in [n for n in it.ignored.split("\n") if n]:
            r = col.row(align=True)
            r.label(text=f"Ignored in density: {n}", icon="GHOST_DISABLED")
            op = r.operator("om3d.atlas_td_ignore", text="", icon="LOOP_BACK")
            op.name, op.material, op.ignore = n, it.name, False
        if it.uv_tile:
            note(context, col, f"UVs in tile {it.uv_tile}: moved to 0-1 for packing", "INFO", boxes=1)
        if it.udim and not it.uv_error:
            col.label(text=f"UDIM textures: reads tile {1001 + it.src_tile_u + 10 * it.src_tile_v}", icon="INFO")
        if it.note:
            for part in it.note.split(" | "):
                note(context, col, part, "ERROR", boxes=1)


class OM3D_PT_atlas_3_name(_AtlasStep, bpy.types.Panel):
    bl_label = "3  Name"

    def draw(self, context):
        layout, state, ok = self.gate(context)
        if not ok:
            return
        col = layout.column(align=True)
        note(context, col, "Added to every material and texture created")
        col.prop(state, "prefix")
        col.prop(state, "suffix")
        sets = [s.name for s in state.sets] or ["Main1"]
        b = layout.box()
        c = b.column(align=True)
        c.label(text="Preview", icon="SORTALPHA")
        c.label(text=packer.material_name(context, state, sets[0]))
        for t in packer.map_types(context)[:2]:
            c.label(text=packer.texture_name(context, state, sets[0], t.key) + packer.EXT[state.file_format])


def _preview_row(layout, state):
    row = layout.row(align=True)
    row.operator("om3d.atlas_preview_colors", icon="COLOR", depress=state.preview_on)
    if packer.preview_screens():
        row.operator("om3d.atlas_material_preview", text="Restore View", icon="VIEW3D")
    else:
        row.operator("om3d.atlas_material_preview", text="Material Preview", icon="MATERIAL")
    layout.operator("om3d.atlas_layout_image", icon="IMAGE_PLANE")


class OM3D_PT_atlas_4_plan(_AtlasStep, bpy.types.Panel):
    bl_label = "4  Plan"

    def draw(self, context):
        layout, state, ok = self.gate(context)
        if not ok:
            return
        col = layout.column(align=True)
        col.row(align=True).prop(state, "max_size", expand=True)
        col.prop(state, "target_td")
        col.prop(state, "inset")
        col.prop(state, "fill_gaps")
        col.prop(state, "max_sets")
        layout.operator("om3d.atlas_auto_plan", icon="AUTO")
        if state.max_sets and state.over_budget:
            note(context, layout, f"Can't reach {state.max_sets} sets: every tile is at its smallest", "ERROR")

        index = {it.name: i for i, it in enumerate(state.items)}
        groups = {}
        for it in state.items:
            if not it.exclude:
                groups.setdefault(it.set_name.strip(), []).append(it)
        order = [st.name for st in state.sets if st.name in groups]
        if "" in groups:
            order.append("")
        info = {st.name: st for st in state.sets}
        sel = _active(state)
        for name in order:
            box = layout.box()
            st = info.get(name)
            head = box.row(align=True)
            if not name:
                head.label(text="No set", icon="ERROR")
            elif st and st.size:
                kind = "  masked" if st.masked else ""
                if state.preview_on:
                    sw = head.row()
                    sw.ui_units_x = 1
                    sw.prop(st, "color", text="")
                head.label(text=f"{name}  {planner.size_label(st.size)}  {st.fill * 100:.0f}% used{kind}",
                           icon="ERROR" if st.mixed else "TEXTURE")
            else:
                head.label(text=f"{name}   does not fit {planner.size_label(int(state.max_size))}", icon="CANCEL")
            if name:
                op = head.operator("om3d.atlas_rename_set", text="", icon="GREASEPENCIL", emboss=False)
                op.old = name
            col = box.column(align=True)
            for it in sorted(groups[name], key=lambda x: (-x.tile, x.name)):
                row = col.row(align=True)
                split = row.split(factor=0.52, align=True)
                ic = FLAG_ICON.get(it.flag, "MOD_MASK" if it.masked else "MATERIAL")
                if it.uv_error:
                    ic = "CANCEL"
                op = split.operator("om3d.atlas_pick", text=it.name, icon=ic,
                                    depress=(sel is not None and sel.name == it.name))
                op.index = index[it.name]
                right = split.row(align=True)
                right.prop(it, "override", text="")
                low = it.td_tile >= 0 and it.td_tile < state.target_td
                right.label(text=f"{it.td_tile:.1f}" if it.td_tile >= 0 else "-",
                            icon="ERROR" if low else "BLANK1")
        if order:
            col = layout.column(align=True)
            col.label(text="Dropdown: size of the tile")
            col.label(text="Number: px/cm at that size")
            _preview_row(layout, state)

        if sel is not None and not sel.exclude:
            b = layout.box()
            c = b.column(align=True)
            c.label(text=sel.name, icon="MATERIAL")
            r = c.row(align=True)
            op = r.operator_menu_enum("om3d.atlas_move", "target", text=f"Move from {sel.set_name or 'no set'}",
                                      icon="FORWARD")
            op.index = state.index

            if sel.worst_obj:
                c.label(text=f"Worst object: {sel.worst_obj}")
            if sel.plan_note == "fill":
                c.label(text="Grown by Fill Empty Space", icon="INFO")
            elif sel.plan_note == "budget":
                c.label(text=f"Shrunk to fit Max Sets {state.max_sets}", icon="INFO")
            if sel.flag == planner.FLAG_CLAMP:
                c.label(text="Tile clamped to source size", icon="INFO")
            if sel.flag == planner.FLAG_LOW:
                largest = planner.tile_options(sel, packer.settings(state))[-1]
                c.label(text="Below target even at the largest tile" if sel.tile >= largest
                        else "Below target at this tile size", icon="ERROR")


class OM3D_PT_atlas_5_pack(_AtlasStep, bpy.types.Panel):
    bl_label = "5  Pack"

    def draw(self, context):
        packed = record.packed_objects()
        layout, state, ok = self.gate(context, need_scan=not packed, block_when_packed=False)
        if not ok:
            return
        if packed:
            if state.last_report:
                note(context, layout, state.last_report, "CHECKMARK")
            layout.operator("om3d.atlas_revert", icon="LOOP_BACK")
            if len(state.sets):         # not in another scene than the one that packed
                _preview_row(layout, state)
            return
        row = layout.row(align=True)
        row.prop(state, "file_format", text="")
        row.prop(state, "output_dir", text="")
        bad = packer.problems(context)
        warn = packer.warnings(context)
        if bad or warn:
            b = layout.box()
            for p in bad[:6]:
                note(context, b, p, "CANCEL", boxes=1)
            if len(bad) > 6:
                b.label(text=f"... {len(bad) - 6} more")
            for w in warn:
                note(context, b, w, "ERROR", boxes=1)
        row = layout.row()
        row.enabled = not bad
        row.scale_y = 1.4
        row.operator("om3d.atlas_pack", icon="IMAGE_DATA")


class OM3D_PT_atlas_6_results(_AtlasStep, bpy.types.Panel):
    bl_label = "6  Results"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        state = context.scene.om3d_atlas
        if not len(state.results):
            layout.label(text="Nothing packed yet")
            return
        sets = sum(1 for r in state.results if r.kind == "SET")
        texs = sum(1 for r in state.results if r.kind == "TEX")
        layout.label(text=f"{sets} sets, {texs} textures")
        if state.results_dir:
            layout.label(text=state.results_dir, icon="FILE_FOLDER")
        if state.layout_path:
            r = layout.row(align=True)
            r.label(text=os.path.basename(state.layout_path), icon="IMAGE_PLANE")
            r.operator("om3d.atlas_layout_image", text="", icon="HIDE_OFF")
        b = None
        for r in state.results:
            if r.kind == "SET":
                b = layout.box()
                b.label(text=r.text, icon="MATERIAL")
            elif b is not None:
                b.label(text=r.text, icon="IMAGE_DATA" if r.kind == "TEX" else "DOT")


classes = (
    OM3D_AT_MapType,
    OM3D_UL_at_map_types,
    OM3D_AT_Preferences,
    OM3D_OT_atlas_map_type_add,
    OM3D_OT_atlas_map_type_remove,
    OM3D_OT_atlas_map_type_defaults,
    OM3D_AT_Item,
    OM3D_AT_Set,
    OM3D_AT_Result,
    OM3D_AT_State,
    OM3D_OT_atlas_scan,
    OM3D_OT_atlas_auto_plan,
    OM3D_OT_atlas_pack,
    OM3D_OT_atlas_layout_image,
    OM3D_OT_atlas_preview_colors,
    OM3D_OT_atlas_material_preview,
    OM3D_OT_atlas_revert,
    OM3D_OT_atlas_select_object,
    OM3D_OT_atlas_pick,
    OM3D_OT_atlas_move,
    OM3D_OT_atlas_rename_set,
    OM3D_OT_atlas_td_ignore,
    OM3D_UL_atlas_choose,
    OM3D_PT_atlas,
    OM3D_PT_atlas_1_scan,
    OM3D_PT_atlas_2_choose,
    OM3D_PT_atlas_3_name,
    OM3D_PT_atlas_4_plan,
    OM3D_PT_atlas_5_pack,
    OM3D_PT_atlas_6_results,
)


def _fill_defaults():
    p = bpy.context.preferences.addons.get(__package__)
    if p and not len(p.preferences.map_types):
        load_default_types(p.preferences)
    return None


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.om3d_atlas = bpy.props.PointerProperty(type=OM3D_AT_State)
    bpy.app.timers.register(_fill_defaults, first_interval=0.5)


def unregister():
    del bpy.types.Scene.om3d_atlas
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
