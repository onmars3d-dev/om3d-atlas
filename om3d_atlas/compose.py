# SPDX-License-Identifier: GPL-3.0-or-later
"""Sheet composition: paste source textures into an atlas sheet and move UVs to match.

numpy only (no bpy), so the one rule Atlas must never break can be tested anywhere
(tests/test_compose.py): the pixel a face showed before Pack is the pixel it shows after.

That rule depends on three things agreeing, and all three live here:
  - where a tile's pixels go in the sheet, and its padding (sheet, fill_tile),
  - the scale and offset that take a 0-1 UV to that place (uv_transform),
  - how a mesh's UVs are moved with it (remap_uvs).

Arrays are (h, w, 4) float32 with row 0 at the bottom, the same layout as Image.pixels.
"""
import math
from dataclasses import dataclass

import numpy as np

UV_EPS = 1e-3
STRIP = 256     # rows worked on at a time: a whole 8K texture takes 1 GB, and so does every copy


@dataclass
class Placement:
    """One source texture and where its tile goes in the sheet."""
    pixels: object      # (h, w, 4) float32
    channels: int       # channels in the source file (4 means it has its own alpha)
    tile: int           # tile size in px, padding included
    px: int             # the tile's corner in the sheet
    py: int


# --------------------------------------------------------------------------
# Pixels
# --------------------------------------------------------------------------

def _half(a):
    h, w = a.shape[:2]
    return a[: h - h % 2, : w - w % 2].reshape(h // 2, 2, w // 2, 2, 4).mean(axis=(1, 3))


def _strips(a):
    """Views of *a*, STRIP rows each."""
    return [a[y:y + STRIP] for y in range(0, len(a), STRIP)]


def _bilinear(a, out):
    """Fill *out* with *a*, scaled to its size."""
    h, w = a.shape[:2]
    out_h, out_w = out.shape[:2]
    if (w, h) == (out_w, out_h):
        out[:] = a
        return
    # pixel centres: src = (dst + 0.5) * scale - 0.5
    xs = (np.arange(out_w) + 0.5) * (w / out_w) - 0.5
    ys = (np.arange(out_h) + 0.5) * (h / out_h) - 0.5
    xs = np.clip(xs, 0, w - 1)
    ys = np.clip(ys, 0, h - 1)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (xs - x0)[None, :, None].astype(np.float32)
    fy = (ys - y0)[:, None, None].astype(np.float32)
    for strip, y0s, y1s, fys in zip(_strips(out), _strips(y0), _strips(y1), _strips(fy)):
        top, bot = a[y0s], a[y1s]
        top = top[:, x0] * (1 - fx) + top[:, x1] * fx
        bot = bot[:, x0] * (1 - fx) + bot[:, x1] * fx
        strip[:] = top * (1 - fys) + bot * fys


def resample(a, size, out=None):
    """Square *size* x *size*: box halving while possible, bilinear for the rest. Written to
    *out* when given."""
    if out is None:
        out = np.empty((size, size, 4), np.float32)
    while a.shape[0] >= 2 * size and a.shape[1] >= 2 * size:
        a = _half(a)
    _bilinear(a, out)
    return out


def linear_to_srgb(a):
    """Encode the RGB of a linear float array as sRGB, in place. Alpha is left alone.
    Blender holds 16-bit and float textures as linear values; an 8-bit sRGB sheet needs
    them encoded, or the tile comes out too dark."""
    for strip in _strips(a):
        rgb = np.clip(strip[..., :3], 0.0, 1.0)
        low = rgb <= 0.0031308
        strip[..., :3] = np.where(low, rgb * 12.92, 1.055 * np.power(rgb, 1.0 / 2.4) - 0.055)
    return a


def srgb_to_linear(a):
    """The other way round, in place: the light an sRGB colour stands for."""
    rgb = a[..., :3]
    a[..., :3] = np.where(rgb <= 0.04045, rgb / 12.92, np.power((rgb + 0.055) / 1.055, 2.4))
    return a


def dim(a, factor, srgb):
    """The same texture giving *factor* times the light, in place. srgb: its colours are encoded."""
    if factor == 1.0:
        return a
    if srgb:
        a = srgb_to_linear(a)
    a[..., :3] *= factor
    return linear_to_srgb(a) if srgb else a


def unpremultiply(a):
    """Undo a colour that was multiplied by its alpha, in place. Where alpha is 0 it stays."""
    alpha = a[..., 3:4]
    np.divide(a[..., :3], alpha, out=a[..., :3], where=alpha > 0)
    return a


def alpha_as_grey(a):
    """Turn a texture into an opacity map of its own alpha, in place."""
    a[..., :3] = a[..., 3:4]
    a[..., 3] = 1.0
    return a


def renormalize(a):
    """Give every normal its unit length back, in place."""
    for strip in _strips(a):
        v = strip[..., :3] * 2.0 - 1.0
        v /= np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)
        strip[..., :3] = v * 0.5 + 0.5
    return a


def fill_tile(tile, src, inset, is_normal):
    """Scale a source into its tile of the sheet, with *inset* px of edge-extended padding."""
    end = inset + max(len(tile) - 2 * inset, 1)
    content = tile[inset:end, inset:end]
    resample(src, len(content), content)
    if is_normal:
        renormalize(content)
    tile[inset:end, :inset] = content[:, :1]
    tile[inset:end, end:] = content[:, -1:]
    tile[:inset] = tile[inset]          # whole rows, so the corners are filled too
    tile[end:] = tile[end - 1]


def blank(size, fill):
    a = np.empty((size, size, 4), np.float32)
    a[:] = fill
    return a


def sheet(size, fill, placements, inset, is_normal, keep_alpha):
    """One atlas sheet: *fill* everywhere, each placement's tile pasted at its corner.

    placements may be a generator: each one is used and let go before the next is asked
    for, so only one source texture has to be in memory at a time.
    keep_alpha: the alpha of the sources matters, for transparency or for something else.
    Returns (pixels, has_alpha). has_alpha is True when keep_alpha is set and a source
    with its own alpha channel has a pixel that isn't fully opaque."""
    out = blank(size, fill)
    has_alpha = False
    pending = iter(placements)
    while True:
        p = None                        # let the previous source go before loading the next
        try:
            p = next(pending)
        except StopIteration:
            break
        if keep_alpha and p.channels == 4 and float(p.pixels[..., 3].min()) < 1.0:
            has_alpha = True
        fill_tile(out[p.py:p.py + p.tile, p.px:p.px + p.tile], p.pixels, inset, is_normal)
    return out, has_alpha


# --------------------------------------------------------------------------
# UVs
# --------------------------------------------------------------------------

def uv_transform(tile_size, px, py, inset, size):
    """(scale, offset_u, offset_v) taking a 0-1 UV to its tile's content area in the sheet."""
    content = tile_size - 2 * inset
    return content / size, (px + inset) / size, (py + inset) / size


def unit_tile(bbox):
    """(tu, tv) of the single unit square holding *bbox*, or None if it spans more than one.
    Lets per-material UDIM layouts (each material in its own tile) pack like 0-1 UVs."""
    if bbox is None:
        return (0, 0)
    umin, vmin, umax, vmax = bbox
    tu = math.floor(umin + UV_EPS)
    tv = math.floor(vmin + UV_EPS)
    if umin < tu - UV_EPS or vmin < tv - UV_EPS or umax > tu + 1 + UV_EPS or vmax > tv + 1 + UV_EPS:
        return None
    return (tu, tv)


def remap_uvs(src_uv, loop_slot, slot_xform):
    """New (n, 2) UVs for a mesh. src_uv: (n, 2) per-loop UVs; loop_slot: (n,) material slot
    of each loop; slot_xform: {slot index: uv_transform result}.

    Each slot's UVs are first moved back from their unit tile (UDIM-style layouts keep every
    material in its own tile), then scaled and offset into the sheet. Loops of a slot that
    isn't in slot_xform keep their UVs. src_uv is not modified."""
    new = src_uv.copy()
    for slot, (scale, ou, ov) in slot_xform.items():
        mask = loop_slot == slot
        if not mask.any():
            continue
        tu, tv = unit_tile([float(src_uv[mask, 0].min()), float(src_uv[mask, 1].min()),
                            float(src_uv[mask, 0].max()), float(src_uv[mask, 1].max())]) or (0, 0)
        new[mask, 0] = (src_uv[mask, 0] - tu) * scale + ou
        new[mask, 1] = (src_uv[mask, 1] - tv) * scale + ov
    return new
