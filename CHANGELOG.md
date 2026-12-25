# Changelog

## v0.5.0 (2026-12-25)

### After updating

- Pack stores its notes in a new format. A scene packed with 0.4.5 or older can still be reverted.
- To let Revert use what is new below, revert a scene that was packed with an older version and pack it again.
- Pack a scene again when it has hair, leaves or other see-through parts, 16-bit textures, or materials without a texture for every map. Those tiles could come out wrong before.
- Removed the hidden `delete_files` option on the Revert operator (use `file_action='KEEP'`). `packer.revert` now takes `files='MOVE' | 'DELETE' | 'KEEP'`.

### Transparency

- Transparency stored in the Base Color texture's alpha (hair cards, lashes) is kept. When that texture's Alpha drives the shader's Alpha, step 2 measures it like an opacity map, the material goes into a masked set, and the atlas texture keeps its alpha. Before, the alpha was dropped and the atlas came out solid.
- Transparency survives when Alpha comes from the Alpha output of a second image node, which is how Blender's FBX import wires a leaf or hair card, or from a separate opacity texture that keeps it in its alpha channel. Before, those came out solid without a warning. Such materials now go into a masked set.
- Hair cards with their transparency in the color texture stay transparent when they share a set with a material that has a separate opacity map. Auto Plan puts the two together, and before, the hair came out solid. The hair's transparency is then in the opacity atlas, not in the alpha of the color atlas.
- A set stays transparent when the material it is copied from has an opacity map that isn't plugged in. Before, the hair and leaves in that set came out solid. The other maps are plugged in as well, so the rest of the set keeps its normal map, roughness or glow.
- Glass, a visor or thin cloth that is evenly see-through keeps its transparency. Every pixel under 95% opacity counts as transparent now. Before, only those under 50% did, so an opacity map of 60% all over was called "100.00% solid" and left out.
- An opacity map that isn't plugged in no longer makes its material transparent. Step 2 says that it is ignored, and Opacity set to Masked packs it anyway. Before, a leftover opacity texture put holes in a solid body, or made a hair card solid whose transparency came from the color texture.
- An opacity map that is ignored, because it is almost solid or you set the material to Opaque, is taken out of the atlas material. Before, a Mix Shader went on reading it with the atlas UVs, which put holes in the wrong place, and hair in the same set could come out solid.
- The alpha of a texture is kept when the material reads something else than transparency from it, such as the smoothness in textures made for Unity. Before, an opaque set dropped it without a word and everything in that set came out as shiny as a mirror.
- New warning in step 5: transparency made with a Mix Shader and a Transparent BSDF, instead of the Alpha input of the Principled BSDF, comes out solid. It names the material. Before, hair wired that way turned solid without a word.
- Renaming the opacity map type in the preferences, for example from OP to A, no longer switches transparency off. The name preview in step 3 follows the table too.
- Packing again while an atlas texture of the last Pack is open in an Image Editor writes that file with an alpha when the set needs one now. Before, it stayed a texture without alpha, so hair you had just made transparent came out solid.

### Textures, colors and materials

- A material without a texture for a map keeps its own values: Base Color, Roughness, Metallic, Emission and Alpha are written into its tile. Before, the tile got the Fill color from the preferences, so a red metal bolt with only a normal map came out black and non-metallic.
- 16-bit and float color textures keep their brightness. Blender holds them as linear values, and they were written into the 8-bit atlas without converting, so those tiles came out too dark. A warning in step 5 says when a 16-bit source is being written 8-bit.
- 16-bit color textures with transparency, such as hair cards, keep their color where they are partly transparent. Blender holds them multiplied by their alpha, so the edges came out dark in the atlas. The color under fully transparent pixels is kept too, which avoids dark fringes in a game engine.
- Colors come out right in a .blend that works in ACEScg or Rec.2020 instead of the normal Rec.709 (Blender 5). Before, 16-bit textures and colors set on the material shifted in the atlas, for example a green towards brown.
- When several textures feed one input of the shader, the right one is packed: the one with the suffix of that map, or else the first that isn't the mask of a Mix node and isn't named like another map. Before, a dirt mask could be packed as the color map while Body_D was left out. Some mixed materials now give another atlas than before.
- A texture that no material in the set has plugged in is still packed, but it isn't plugged into the atlas material either. Before, that depended on which material the atlas was copied from. When another material has that map plugged in, the texture shows after Pack, and step 5 now warns about it.
- A height texture on a Bump node is no longer packed as if it were a normal map, which turned smooth heights into hard steps. A normal map plugged in behind the Bump is now found. The height texture itself isn't packed, and step 5 says so.
- Materials in one set can glow with different strengths. A set has one Emission Strength, so it gets the highest one and the emission tiles of the other materials are dimmed to match. Before, every material got the strength of one of them: a lamp at 1 next to a screen at 0.3 came out too dark. A strength made by nodes can't be read, counts as 1 and gives a warning. When no material in the set has an emission texture there is nothing to dim, so different strengths give a warning.
- A UDIM texture that is packed inside the .blend (File > External Data > Pack Resources) is read from there. Before, Atlas read the files on disk, which could be older or newer than what Blender showed, and Pack was blocked with "UDIM tile missing on disk" when they were gone.
- A very small texture, such as a 16 px color swatch, no longer stops Pack with a numpy error. It gets a tile larger than itself, so the padding fits.
- Faces whose material index has no slot, as some imported and scripted meshes have, move into the atlas with the rest. Blender draws them with the last material, but Pack skipped them, and they came out black or showed another tile.
- Two different materials with the same name, which happens when one is linked from another file, stop Pack with a message. Before, Pack counted them as one and the second got the texture of the first.
- An atlas material that is still in the file after Revert, because you put it on another object or copied it, shows up in the next Scan like any other material. Before, Scan skipped it without a word. It no longer holds on to the original materials either.
- A material that had no textures at the first Scan is no longer left out once it has them and you scan again. Before, its eye stayed closed in step 2 and Pack skipped it without a word.
- Scan reads the opacity maps again every time. Before, a map you had edited and reloaded kept its old result until Blender was restarted, so a leaf could stay opaque.
- Scan no longer counts as a user of the materials it lists. Before, a material you had scanned and then deleted from the scene couldn't be purged, and neither could its textures.

### Warnings in step 5

- New warnings in step 5 (they don't block Pack): a texture that isn't a known map type and won't be packed, such as a separate Roughness or Metallic map, and a Mapping node that Pack drops. When an unpacked texture means the set will look wrong, a second line says so and names the texture all its objects will get, or the one that is lost.
- New warnings in step 5 for values Pack can't carry over: one that comes from nodes, or from the texture of another map such as a bump made from the color texture, values that differ between the materials of a set where no material has a texture for them, and an Alpha that comes out solid, because it is a value below 1 or is read from another map such as the ORM texture.
- New warning in step 5 when the materials of a set are not set up the same around their textures: a tint or another node between texture and shader, Transmission, Coat, Specular, backface culling. The atlas material is a copy of one of them, so the others get its nodes and settings. Before, a piece of glass could turn the body in its set into glass without a word. Values made by nodes no longer give a warning when all materials of the set have the same nodes.
- New warning in step 5 for a color texture that feeds Emission too, as on a screen or lava, in a set with other materials. Before, everything in the set could glow, or the screen went dark. Give Emission an image node of its own with the same image, and every material keeps its light.
- New warning in step 5 for a texture that isn't placed by the UV map alone but by Object coordinates, a box projection, a Vector Math node and the like. Pack drops those, as it does a Mapping node. A box projection used to stay on in the atlas material, and then every object of the set could show the texture of another part.
- New warning in step 5 for an 8-bit texture whose Color Space doesn't fit its kind of map, such as a normal map left on sRGB. Its values are copied as they are, so it will look different after Pack.
- New warning in step 5 for a modifier that reads its texture by UV, such as Displace with a wrinkle map. It follows the new AtlasUV map, so before, the mesh changed its shape after Pack without a word. Pick the UV map by name in the modifier and nothing changes.
- New warning in step 5 for a modifier that changes UVs, such as a Mirror with Flip UV on: it goes on working after Pack and then shows another material's tile. The warning names the objects. Apply the modifier before Pack.

### Pack and your files

- Pack stops when it would write over a texture the scene uses, and names the file. This happens when a source texture already sits in the output folder under an atlas name, or when an atlas texture you kept from an earlier Pack is now used on another object. Before, the normal overwrite question let you destroy it.
- Pack asks before it replaces an existing `<Prefix>_Layout.png`, and so does the Layout Image button when the file isn't one it made. Before, your own file of that name was replaced without a word, and Revert could then delete it.
- The Pack button scans before it asks, so the overwrite question also counts maps you added since the last scan. Before, those files were replaced without being mentioned.
- Pack checks that it can create the output folder and replace the textures in it before it starts, and names a file that is read-only or open in another program. If it still has to stop before any object was changed, it says so and lists the textures already written. Before, it told you to click a Revert button that wasn't there.
- An Output folder typed without `//` or a drive, such as Textures/Atlas, stops Pack with a message. Before, the textures landed at the root of a drive instead of in the project. Layout Image doesn't write there either.
- Two sets whose names differ only by upper or lower case, such as Body and body, stop Pack. On Windows they are the same file, so before, the second set's textures replaced the first one's.
- A material that already has the name of an atlas material (M_<Prefix>_<Set>) stops Pack before it writes anything. Before, the textures were written first, then Pack stopped and there was no Revert button. A linked material with that name no longer gets in the way.
- An image of your own that has the same name as an atlas texture is left alone. Before, Pack took it over: another object could switch to the atlas, or the packed object showed your image. The same goes for a copy of an atlas texture that you saved as a file of your own. Images made by an older build are not recognised, so a leftover one gets a numbered neighbour.
- The atlas textures follow the project when you move, rename or copy its folder, as long as Output starts with `//`. Before, the atlas material kept looking in the old place and the textures were missing. Pack a scene again to give it the new paths.
- Pack refuses linked and library-override objects and meshes, with a message naming the objects. Changes to linked data are lost when the file closes, which left the scene marked as packed with its UVs gone.
- Pack stops when a texture reads a UV map that isn't the one switched on for render, through a UV Map or an Attribute node, and says which camera icon to click. When the textures of one material read different UV maps it says so, because Pack can only move one. Before, it moved the render map and the texture landed in the wrong place.
- A mesh with 8 UV maps blocks Pack even when one of them is called AtlasUV. Before, Pack failed halfway and one UV map was gone for good.
- A mesh that already has both AtlasUV and AtlasUV_prev, from packing it more than once, keeps every UV map through Pack and Revert. Before, one was lost (Blender 5) or two swapped names (Blender 4.5).
- An object in an excluded collection or another scene that shares a packed mesh is no longer forgotten. With the same materials it is packed and reverted too; with a material of its own it blocks Pack, and the message names both objects. Before, it kept its material but got the moved UVs, so its texture shifted.

### Revert

- Revert gives every face its own material back when the slots changed while the scene was packed: a slot you removed or moved, an object separated by material, or packed objects joined into one, also when one of them was packed in another .blend. Before, it went by slot number, so faces could get the material of another part, and the pieces of a separated object all got the same one. The scene has to be packed with this version.
- A slot with your own material that you add to a packed object stays through Revert, also when you removed other slots first. Before, Revert took it for one of those and put the old material back. When Revert does take a material of yours off, because you put it in one of the packed slots, it keeps that material in the .blend with a fake user and names it in the message. Blender dropped it with the next save before.
- An object that got the mesh of another one while the scene was packed, for example with Link Object Data, has the materials of that mesh after Revert. Before, Revert could put its old materials on the mesh, so the other objects that use the mesh got them too. The scene has to be packed with this version.
- Revert puts the original materials back even if you renamed them while the scene was packed. Before, a renamed material left its objects on the atlas material.
- Revert starts on Keep when the .blend was saved under another name since Pack, and names the older file. That file may still use the packed textures, and before, Revert moved them away by default.
- Revert in a copied project moves or deletes the copy's own atlas files. Before, it took the original project's. The Delete choice now shows the folder too. This needs a Pack with this version: if the project was packed with an older one, choose Keep when you revert in the copy, or the original loses its files.
- Move in the Revert dialog never replaces a file that is already in the `_reverted` folder. The textures of a later Revert get a number at the end, the same one for the whole set. Before, the second Revert wrote over the first one's files. The folder now grows until you empty it.
- Revert's message says why a file was left in place: still used in this file, changed since Pack, or not a texture.
- Looking at an atlas texture or at the layout in an Image Editor no longer makes Revert leave that file behind as still used. The layout is also taken along when you drew it again with the Layout Image button. An atlas texture you painted on and haven't saved yet stays.
- Deleting an object while the scene is packed, or joining it to another one, no longer gets in the way of Revert and the next Pack. Before, the atlas material and its textures counted as still in use until you saved and opened the file again: Revert left the files where they were, and Pack stopped because the names already existed.
- Revert works from any scene of the file. It already put back the objects of every scene; now the dialog also lists the packed textures of the scene that packed, moves or deletes them, and clears that scene's results. Before, those textures stayed on disk with no button left to remove them.
- Step 5 has the Revert button in every scene as long as something in the file is packed, also after you append a packed object to another file. Before, a scene without a Scan told you to scan first, and step 1 told you to revert first.
- The panel now counts every packed object in the file, including ones in an excluded collection or another scene. Before, hiding a packed object that way made the panel offer Pack again.
- A packed character that you link into another .blend no longer locks Atlas in that file. Before, every step said Packed there, and Revert stopped with a Python error. To revert it, open the file it was packed in.
- Revert brings back pinned UVs, and the UV map you were editing is active again instead of the one for render. The map for the clone brush comes back too.
- When a mesh's own AtlasUV map was the one switched on for render, Revert switches it on again. Before, another UV map could end up on and the textures looked shifted.
- The Revert dialog says that Ctrl+Z brings the packed scene back without its files, and to Pack again instead.
- A comma in a set name no longer leaves the atlas images in the .blend after Revert.

### Panel

- New Collection field in step 1: Atlas then scans, packs, previews and isolates only the objects in that collection and the ones inside it. Leave it empty to work on the whole scene, as before.
- Ctrl+Z after Auto Plan or any other change keeps the scanned materials and the layout image. Before, Scan added no undo step, so the whole list was gone and you had to scan again.
- Preview Colors only switches the 3D views of the workspace you are in. The button next to it says Restore View while you preview and puts back the shading each view had, and so does Revert. Before, every 3D view in the file ended up in Material Preview, and Solid stayed on Object color.
- The tile dropdowns in step 4 show the size first (`2K auto`). Before, every closed dropdown read `Auto...` and you had to open it to see the size.
- Step 4 no longer says a material is below the density target even at full size when you picked a smaller tile yourself, or when Max Sets shrunk it.
- Step 6 shows a dash for a material whose objects are all hidden, as step 4 does. Before, it showed -1.0 px/cm.
- An object with a comma in its name can be brought back after Ignore in density. Before, its row in step 2 was cut in two at the comma and the buttons did nothing.

### Speed and memory

- Scan is faster on heavy meshes: a mesh with a million faces takes about half a second instead of three or four. Pack, Revert and the Opacity setting scan too, so they no longer make Blender wait either. Changing Opacity doesn't read the textures again. Densities and tiles stay the same.
- Pack needs much less memory: about 3 GB for an 8K texture instead of 8, and 1 GB for a 4K one instead of 2. When the source is 16-bit, an 8K texture needs about 5 GB. The pixels are the same.

### For developers

- Internal: pasting tiles into a sheet and moving the UVs to match now live in `compose.py` (numpy only). Tests check that every source pixel is found at its moved UV, that padding repeats the edge pixels and that tiles don't bleed into each other. No change to the textures Pack writes.
- Internal: tests that need Blender are in `tests/blender` (`blender -b --factory-startup --python tests/blender/run_blender_tests.py`).
- Internal: everything Pack remembers for Revert now lives in `record.py`, and the rules for which files Revert may remove live in `ledger.py`, with tests in `tests/` that run without Blender (`python -m unittest discover -s tests`).

## v0.4.5 (2026-11-13)

- Revert lets you choose what happens to the packed textures: Move (to the `_reverted` folder, the default), Delete (for good, handy while testing so old atlases don't pile up) or Keep. The choice is remembered until Blender closes. Delete follows the same safety rules as Move: only files the last Pack wrote, and only if they are unchanged since Pack.

## v0.4.4 (2026-11-13)

- Revert no longer deletes anything. It moves the files the last Pack wrote into a `_reverted` folder next to them, and only files that are unchanged since Pack (same size and modified time). A texture you repainted or re-exported, a file another image in the .blend still uses, and anything that isn't a texture all stay where they are and are listed.
- The Revert dialog now shows the Remove Packed Textures checkbox and the file names before anything happens. In 0.4.3 the option only appeared after the files were gone.
- Reverting with the option off forgets the file list, so a later Revert can't take files you chose to keep. A list saved by 0.4.3 is never acted on.
- Pack records each file as it is written, so a Pack that stops halfway still knows its files.
- Scan, Auto Plan, Pack and Revert only run in Object Mode.
- New problems that block Pack with a plain message: a texture file missing on disk, a mesh that already has 8 UV maps, an empty output folder, a prefix, suffix or set name with a character a file name can't use, and UDIM UVs outside the UDIM range.
- A material slot with no faces no longer makes a UDIM material look like it uses two tiles.
- If Pack hits an unexpected error it reports it in the status bar instead of a Python traceback.
- Layout Image no longer removes an image of the same name that it didn't create.
- The manifest declares the files permission, and the tagline fits Blender's 64 character limit.

## v0.4.3 (2026-11-04)

- Revert now deletes the atlas textures and layout image the last Pack wrote (only those files, and not any that an image in the file still uses). The confirm dialog says how many files it will delete; a "Delete Packed Textures" option turns it off.

## v0.4.2 (2026-11-04)

- UDIM texture sets: when a source map is a UDIM (tiled) image shared by several materials, each material now reads the tile its UVs sit in (e.g. u1 v0 reads 1002). Before, every material got tile 1001, so packed textures came out wrong. Opacity detection reads the right tile too. A material whose objects use different tiles of one UDIM image, or whose tile file is missing, is flagged in step 2 and blocks the pack.

## v0.4.1 (2026-11-04)

- UDIM-style layouts: when a material's UVs sit inside one unit tile other than 0-1 (each material in its own tile), Pack moves them back to 0-1 before placing them in the atlas. Step 2 shows "UVs in tile u3 v1: moved to 0-1". Only UVs spanning more than one tile still block the pack.
- A UV map already named `AtlasUV` is renamed `AtlasUV_prev` on Pack and named back on Revert.

## v0.4.0 (2026-10-31)

- Max Sets (step 4, 0 = off): cap the number of atlas sets (opaque + masked). Auto Plan shrinks the tiles that lose the least density until the plan fits, then undoes shrinks it didn't need. Shrunk tiles show "Auto 1K (shrunk)", and any below target are flagged LOW. Runs before Fill Empty Space, which never adds a sheet.
- Preview Colors / Material Preview: colour every object by its set (grey = not packed) in Solid view, then restore the objects' own colours and Material Preview. Works before and after Pack.
- Layout Image: draws the plan (sheets to scale, tiles, size, px/cm, low tiles in red) to `<Prefix>_Layout.png` in the output folder and shows it in an Image Editor. Written automatically on Pack (skipped in background runs).
- Pack asks before overwriting existing atlas textures.
- Fix: opaque sets no longer keep a source diffuse alpha (e.g. a near-solid one); their material's Alpha is unlinked and set to 1.
- Fix: original materials get a fake user on Pack so Revert still works after save and reopen. Revert clears only the fake users it set.
- Blender 4.5+: no warning for the relative output folder default.
- Faster per-face material lookup.

## v0.3.0 (2026-10-15)

- Fill Empty Space (step 4, on by default, part of Auto Plan): after packing, each sheet shrinks to its smallest size, then tiles grow x2, lowest density first, into leftover space. It never adds a sheet, never grows a sheet, never goes above source resolution, and never touches hand-set tiles. Grown tiles show "Auto 2K (filled)".
- Step 4 Plan is grouped by set: one box per set (name, size, % used, opaque/masked, rename button), rows with full material name, tile dropdown and px/cm.
- Selected material: "Move from <set>" menu (existing set or New Set), worst object, filled/clamp/low notes.

## v0.2.0 (2026-10-14)

- Panel split into six steps: Scan, Choose, Name, Plan, Pack, Results.
- Prefix/Suffix naming with live preview: `M_<Prefix>_<Set><Suffix>`, `T_<Prefix>_<Set><Suffix>_<Map>`. M_/T_ editable in preferences.
- Opaque and masked never share a set in Auto Plan; a hand-made mix shows a warning.
- OP maps with under 0.1% transparent pixels count as opaque; per-material opacity override.
- Per-object Ignore in density. Show Only Packed Objects (hide and exact restore).
- Excluding a material (eye toggle) leaves it untouched.

## v0.1.0 (2026-10-14)

- First version: scan, map discovery (node trace, suffix fallback), worst-object texel density, quadtree Auto Plan, Atlas Padding, pack to TGA/PNG, AtlasUV on channel 0 with the original UV on channel 1, Revert.
