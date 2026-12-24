# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading source textures from Blender images and writing atlas sheets to disk.
What happens to the pixels in between is in compose.py.

Arrays are (h, w, 4) float32 with row 0 at the bottom, the same layout as
Image.pixels.
"""
import os

import bpy
import mathutils
import numpy as np

from . import compose, record


def load(image):
    w, h = image.size
    a = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(h, w, 4)


def linear_to_srgb(a):
    """Encode Blender's linear colours as sRGB, in place. They are Rec.709 unless the .blend has
    another working space, such as ACEScg."""
    to_rec709 = np.array([mathutils.Color(c).from_scene_linear_to_rec709_linear()[:] for c in np.eye(3)], np.float32)
    if not np.allclose(to_rec709, np.eye(3), atol=1e-4):
        a[..., :3] = a[..., :3] @ to_rec709
    return compose.linear_to_srgb(a)


def udim_number(tile):
    """UDIM tile number for a (u, v) unit tile: (0, 0) -> 1001, (3, 1) -> 1014."""
    u, v = tile
    return 1001 + u + 10 * v


def _tile_file(image, tile):
    path = bpy.path.abspath(image.filepath, library=image.library)
    if "<UDIM>" in path:
        return path.replace("<UDIM>", str(udim_number(tile)))
    if "<UVTILE>" in path:
        u, v = tile
        return path.replace("<UVTILE>", f"u{u + 1}_v{v + 1}")
    return None


def tile_path(image, tile):
    """File of one UDIM tile of a TILED image, or None if it isn't on disk."""
    path = _tile_file(image, tile)
    return path if path and os.path.exists(path) else None


def _packed_tile(image, tile):
    """The file of one UDIM tile as Pack Resources keeps it in the .blend, or None."""
    n = udim_number(tile)
    return next((p.packed_file for p in image.packed_files if p.tile_number == n and p.packed_file), None)


def has_tile(image, tile):
    """Whether a UDIM tile of a TILED image can be read, from the .blend or from disk."""
    return _packed_tile(image, tile) is not None or tile_path(image, tile) is not None


def file_paths(image):
    """Every file an image reads: one, or one per tile of a UDIM image. Doesn't touch the disk."""
    if not image.filepath:
        return []
    if image.source != "TILED":
        return [bpy.path.abspath(image.filepath, library=image.library)]
    tiles = [((t.number - 1001) % 10, (t.number - 1001) // 10) for t in image.tiles]
    return [p for p in (_tile_file(image, t) for t in tiles) if p]


def _premultiplied(image):
    """True when Blender holds the colour multiplied by the alpha, as it does for 16-bit and
    float images. Not for data, or when the alpha is set to Channel Packed or None."""
    return (image.is_float and image.channels == 4 and image.alpha_mode in {"STRAIGHT", "PREMUL"}
            and not image.colorspace_settings.is_data)


def load_source(image, tile=(0, 0), as_srgb=False):
    """(pixels, channels) of a source texture, its colour not multiplied by its alpha. For a
    UDIM (TILED) image, Image.pixels only holds the first tile, so the tile file the material's
    UVs point at is loaded instead.

    as_srgb: the pixels are going into an 8-bit sRGB sheet. A 16-bit or float source is
    held by Blender as linear values, so it is encoded here; an 8-bit one already is."""
    src, tmp = image, None
    try:
        if image.source == "TILED":
            path, packed = tile_path(image, tile), _packed_tile(image, tile)
            if packed:              # what Blender shows; it doesn't look at the file on disk
                src = tmp = bpy.data.images.new(image.name, 1, 1)
                tmp.pack(data=packed.data, data_len=packed.size)
                tmp.source = "FILE"
            elif path:
                src = tmp = bpy.data.images.load(path, check_existing=False)
            else:
                raise RuntimeError(f"{image.name}: UDIM tile {udim_number(tile)} not found on disk")
            tmp.colorspace_settings.name = image.colorspace_settings.name
            tmp.alpha_mode = image.alpha_mode
        if _premultiplied(src) and src.alpha_mode == "STRAIGHT" and src.source == "FILE" and not src.is_dirty:
            # read the file as it is: dividing by alpha can't bring back the colour where alpha is 0
            tmp = tmp or image.copy()
            tmp.alpha_mode = "CHANNEL_PACKED"
            if tmp.size[0]:         # 0 when the file is gone and only Blender still holds the pixels
                src = tmp
        a, channels, linear, multiplied = load(src), src.channels, src.is_float, _premultiplied(src)
    finally:
        if tmp is not None:
            bpy.data.images.remove(tmp)
    if multiplied:
        compose.unpremultiply(a)
    if as_srgb and linear:
        linear_to_srgb(a)
    return a, channels


def folder_problem(output_dir):
    """Why nothing can be written to this output folder, or "" when it is fine."""
    if not output_dir.strip():
        return "Set an output folder"
    if output_dir.startswith("//"):
        return "" if bpy.data.filepath else "Save the .blend first (output path is relative)"
    # without a drive Windows would put the files on whichever drive is the current one
    if os.path.isabs(output_dir) and (os.name != "nt" or os.path.splitdrive(output_dir)[0]):
        return ""
    return "Output has to start with // (the folder of the .blend) or be a full path"


def save(name, arr, path, colorspace, file_format, alpha=False, relative=False):
    """Write *arr* to *path* and return a FILE image pointing at it, relative to the .blend
    if asked.

    alpha=False forces A to 1 and writes RGB. alpha=True keeps straight alpha
    (some diffuse maps carry opacity in A).
    Only an image an earlier Pack made is used again. When the artist has one with this
    name, Blender numbers the new one (.001); the file on disk is still called *name*.
    """
    size = arr.shape[0]
    if not alpha:
        arr[..., 3] = 1.0
    old = record.atlas_image(name, path)
    if old is not None and old.users == 0:
        bpy.data.images.remove(old)
        old = None
    # Always written from a new image: an image keeps the alpha, or the lack of one, that it was made with
    img = bpy.data.images.new(name, size, size, alpha=alpha)
    record.tag_atlas_image(img, name)
    img.alpha_mode = "STRAIGHT"
    img.colorspace_settings.name = colorspace
    img.pixels.foreach_set(arr.ravel())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.filepath_raw = path
    img.file_format = file_format
    img.save()
    if old is not None:         # still open in an editor, for example: that one shows the new file
        bpy.data.images.remove(img)
        img = old
        img.alpha_mode = "STRAIGHT"
        img.colorspace_settings.name = colorspace
    img.source = "FILE"
    img.filepath = bpy.path.relpath(path) if relative else path
    img.reload()
    return img
