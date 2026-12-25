# OM3D Atlas

Blender extension that packs a character's texture sets into fewer atlases, with texel density checks. It lives in the **OM3D** tab of the 3D Viewport sidebar.

Made by Aunmar at [OnMars3D](https://onmars3d.com). Built with Claude.

![A textured revolver with its barrel cover lifted off and an old film camera on a dark floor, next to the Atlas panel with the Plan and Pack steps open: one 4K set, 75% used, with three materials in 2K tiles](docs/images/atlas-plan.jpg)

*My revolver and a camera after Auto Plan. Their three 4K texture sets go into one 4K atlas as 2K tiles, and the number in each row is the px/cm you get.*

Blender 4.2 or newer (tested on 4.2, 4.5, 5.2 and 5.3).

## Install

1. Download the latest `om3d_atlas` zip from the Releases page.
2. In Blender: Edit > Preferences > Get Extensions > Install from Disk (or drag the zip into Blender).
3. Open the sidebar (N) in the 3D Viewport and go to **OM3D > Atlas**.

## Workflow

The panel walks through six steps. Later steps stay greyed out until Scan has run, and steps 2 to 4 lock while a pack is applied.

1. **Scan.** Collects the materials in the scene and finds their maps. Pick a Collection to pack only the objects in it. Leave it empty to pack the whole scene, hidden objects included.
2. **Choose.** Eye toggle per material (excluded materials are left untouched), Show Only Packed Objects, opacity info, worst object and Ignore in density.
3. **Name.** Prefix and Suffix with a live preview: `M_<Prefix>_<Set><Suffix>` and `T_<Prefix>_<Set><Suffix>_<Map>`.
4. **Plan.** Max size, density target, padding, Fill Empty Space and Max Sets, then Auto Plan. One box per set (size, % used, opaque or masked, rename). Each row has the material, a tile dropdown and px/cm. Move a material to another set or a new one. Preview Colors, Material Preview and Layout Image sit under the sets. Preview Colors shows every object in the color of its set, and Restore View puts the colors and shading back.
5. **Pack.** Problems in red (they block the pack), warnings in yellow. Pack asks before overwriting existing textures. Pack or Revert.
6. **Results.** Snapshot of the sets, tiles with px/cm, textures written, and the layout image.

![The same revolver and camera side by side before and after Pack, with nine small textures of three materials under the left picture and three textures of one material under the right one](docs/images/before-after.jpg)

*The revolver and the camera before and after Pack. At this distance they look the same, but three materials with nine 4K textures are now one material with three 4K textures.*

## How it plans

- **Map discovery:** follows the shader nodes first (Base Color = D, Separate Color into Roughness/Metallic = ORM, image behind a Normal Map = N, Alpha = OP, or the Base Color texture's own alpha when that is what drives Alpha). Filename suffixes (`_D`, `_ORM`, `_N`, `_OP`, `_E`) are the fallback and can be edited in preferences. One image node counts as one map. When the color texture feeds Emission too, as on a screen, give Emission a second image node with the same image, and Pack writes an emission texture for it. A texture found by its suffix alone, without being plugged in, is packed too. It only shows after Pack when another material in the set has that map plugged in, and step 5 says so.
- **Texel density:** per object, area-weighted px/cm at the tile size it would get after padding. A material is judged by its worst visible object. Hidden objects are skipped by default, and any object can be set to Ignore in density (e.g. a base mesh under fur cards). The target defaults to 10 px/cm.
- **Opacity:** a material is masked only if its OP map is plugged in and has real transparency (more than 0.1% of its pixels are less than 95% opaque). There's a per-material override (Auto / Opaque / Masked). Auto Plan never puts opaque and masked in the same set.
- **Auto Plan:** opaque and masked groups are packed separately with first-fit decreasing into max-size sheets on a quadtree grid (power-of-two square tiles down to 1/8 of the sheet width). Each sheet then shrinks to the smallest size that holds it. Fill Empty Space grows tiles into leftover room, lowest density first.
- **Max Sets (optional):** caps the set count. Tiles that lose the least density are halved until the plan fits; anything pushed below target is flagged LOW.
- Tiles are never larger than their source texture, except for tiny ones (under 32 px at the default padding), which need room for the padding. A material that's below target even at full resolution gets its own full-size tile and a red flag.

![The revolver in red, the camera and the parts under the lifted barrel cover in blue, next to the Plan step with the sets Main1 and Main2 in the same two colors](docs/images/preview-colors.png)

*Preview Colors with the target raised to 60 px/cm: the red parts fill one 4K atlas, and the blue parts share a second one.*

## Output

- Atlas materials are copies of the set member with the most maps, with images swapped to the atlas maps and every image and Normal Map node pointed at `AtlasUV`. Custom nodes and blend settings are kept, except what places the packed textures: a Mapping node, Object coordinates or a box projection is dropped, because Pack uses the UV map alone. Step 5 warns about it. All materials in the set get those nodes and settings. When theirs are different, such as a tint on the texture or a Transmission of 1, step 5 names them. Give such a material a set of its own to keep its look.
- Textures go to `//Textures/Atlas` as TGA by default (PNG optional), plus `<Prefix>_Layout.png`, a picture of the plan.
- A material without a texture for a map gets a tile in its own values (Base Color, Roughness, Metallic, Emission, Alpha). A value that comes from nodes can't be read, so that tile gets the Fill color from the preferences and step 5 warns about it.
- Downsampling is 2x2 box averaging per halving, then bilinear. Normals are renormalized and keep their convention (DirectX stays DirectX). Alpha is kept when a source tile has it. In a set with an opacity map, transparency from a Base Color texture goes into that map instead.
- Atlas Padding: 8 px per tile edge by default, filled by edge-extend.
- Materials in one set can have different Emission Strengths. The set gets the highest one, and the emission tiles of the others are dimmed to match.
- `AtlasUV` becomes UV channel 0, and the original UV stays on channel 1. Shared mesh data is processed once. UVs that span more than one 0-1 tile, or a missing UV map, block the pack and name the object. A material sitting in a single other tile (UDIM-style) is moved back to 0-1, and UDIM texture sets are read tile by tile. An existing `AtlasUV` map is kept as `AtlasUV_prev`. A Displace, Wave or Warp modifier that reads its texture by UV follows `AtlasUV` too, unless you pick a UV map in it. Step 5 names those modifiers.
- Opaque sets carry no alpha, unless the nodes read something else from it, such as the smoothness in textures made for Unity. Original materials get a fake user while packed so Revert survives a save and reopen.
- Objects and their meshes store the original materials, and Revert restores materials, removes AtlasUV and moves the files the last Pack wrote into a `_reverted` folder, deletes them or keeps them, as you choose in the Revert dialog (only files unchanged since Pack are touched). The dialog starts on Keep when the .blend was saved under another name since Pack, because the older file may still use the textures. To undo a Pack use Revert, not Ctrl+Z: undo can't take back the files. Work in Object Mode. The tool never saves the .blend. Save the .blend before you pack when Output starts with `//`, because that folder is relative to the file.

![The layout image with three colored squares and one empty corner, next to the packed base color, ORM and normal atlases in the same arrangement](docs/images/layout.png)

*What Pack wrote for the revolver and the camera: the layout image, then the base color, ORM and normal atlases at 4K. The empty corner still has room for another 2K tile.*

## Known limits

- No 2:1 sheets (e.g. 4096x2048) for half-empty sets yet.
- Tint mask RGB packing and group hints for Auto Plan are planned, not built.
- The atlas is always 8-bit. 16-bit and float textures can be packed, and step 5 says so.
- Map types are copied as they are, with no channel repacking. Separate Roughness and Metallic textures are not packed: every object in the set would get the ones of a single material. Step 5 warns about it. Combine them into one ORM texture first.
- Revert puts the original material back in every packed slot. If you put another material in one of them, that one comes off and stays in the .blend with a fake user. For a material that should stay on the object, add a new slot. When you removed other slots before that, and your material is on every face of an original one, Revert can't tell the two apart and puts the original back.
- Packed objects that you join stay joined after Revert. Every face gets its own material back, but the textures only line up when the UV maps of those objects had the same name. Make a packed object the active one when you join: joined into an object that isn't packed, the parts stay on the atlas.

## About this tool

I built this for my own workflow and I'm sharing it as a starting point. Use it, change it, make it yours. It's provided as is, so test it on a copy of your scene first.

## License

GPL-3.0-or-later. See `LICENSE`.
