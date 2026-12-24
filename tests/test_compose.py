# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for sheet composition: pasting tiles into an atlas and moving UVs to match.
Needs numpy but not Blender:

    python -m unittest discover -s tests -v

The rule under test: the pixel a face showed before Pack is the pixel it shows after.
compose.py is loaded by file path because importing the om3d_atlas package would pull in bpy.
"""
import importlib.util
import os
import tracemalloc
import unittest
from unittest import mock

import numpy as np

_PATH = os.path.join(os.path.dirname(__file__), "..", "om3d_atlas", "compose.py")
_spec = importlib.util.spec_from_file_location("om3d_compose_under_test", _PATH)
compose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compose)

BLACK = (0.0, 0.0, 0.0, 1.0)


def numbered(size, alpha=1.0):
    """A size x size image in which every pixel has its own colour: R = column, G = row."""
    a = np.zeros((size, size, 4), np.float32)
    a[..., 0] = np.arange(size)[None, :] / 100.0
    a[..., 1] = np.arange(size)[:, None] / 100.0
    a[..., 3] = alpha
    return a


def place(pixels, tile, px, py, channels=4):
    return compose.Placement(pixels=pixels, channels=channels, tile=tile, px=px, py=py)


class SamePixelBeforeAndAfter(unittest.TestCase):
    """A 12 px source in a 16 px tile with 2 px of padding is copied 1:1, so the check is exact."""

    SIZE, TILE, INSET, PX, PY, SRC = 32, 16, 2, 16, 0, 12

    def setUp(self):
        self.src = numbered(self.SRC)
        self.sheet, _alpha = compose.sheet(
            self.SIZE, BLACK, [place(self.src, self.TILE, self.PX, self.PY)], self.INSET, False, False)
        self.xform = compose.uv_transform(self.TILE, self.PX, self.PY, self.INSET, self.SIZE)

    def sample(self, image, u, v):
        h, w = image.shape[:2]
        return image[int(v * h), int(u * w)]

    def test_every_source_pixel_is_found_at_its_moved_uv(self):
        scale, ou, ov = self.xform
        for row in range(self.SRC):
            for col in range(self.SRC):
                u, v = (col + 0.5) / self.SRC, (row + 0.5) / self.SRC
                before = self.sample(self.src, u, v)
                after = self.sample(self.sheet, u * scale + ou, v * scale + ov)
                np.testing.assert_allclose(after[:3], before[:3], atol=1e-6, err_msg=f"pixel {col},{row}")

    def test_remap_uvs_applies_the_same_move(self):
        src_uv = np.array([[0.0, 0.0], [1.0, 1.0], [0.5, 0.25]], np.float32)
        slots = np.array([0, 0, 0], np.int32)
        out = compose.remap_uvs(src_uv, slots, {0: self.xform})
        scale, ou, ov = self.xform
        np.testing.assert_allclose(out, src_uv * scale + np.array([ou, ov], np.float32), atol=1e-6)

    def test_padding_repeats_the_edge_pixels(self):
        s, i = self.sheet, self.INSET
        for k in range(self.SRC):
            np.testing.assert_allclose(s[self.PY, self.PX + i + k, :3], self.src[0, k, :3], atol=1e-6)
            np.testing.assert_allclose(s[self.PY + self.TILE - 1, self.PX + i + k, :3],
                                       self.src[self.SRC - 1, k, :3], atol=1e-6)
            np.testing.assert_allclose(s[self.PY + i + k, self.PX, :3], self.src[k, 0, :3], atol=1e-6)
            np.testing.assert_allclose(s[self.PY + i + k, self.PX + self.TILE - 1, :3],
                                       self.src[k, self.SRC - 1, :3], atol=1e-6)

    def test_the_rest_of_the_sheet_keeps_the_fill_colour(self):
        fill = (0.5, 0.5, 1.0, 1.0)
        sheet, _ = compose.sheet(self.SIZE, fill, [place(self.src, self.TILE, self.PX, self.PY)],
                                 self.INSET, False, False)
        np.testing.assert_allclose(sheet[0, 0], fill, atol=1e-6)
        np.testing.assert_allclose(sheet[self.SIZE - 1, self.PX - 1], fill, atol=1e-6)
        np.testing.assert_allclose(sheet[self.TILE, self.PX], fill, atol=1e-6)

    def test_two_tiles_do_not_touch_each_other(self):
        red = np.zeros((12, 12, 4), np.float32)
        red[..., 0] = 1.0
        green = np.zeros((12, 12, 4), np.float32)
        green[..., 1] = 1.0
        sheet, _ = compose.sheet(32, BLACK, [place(red, 16, 0, 0), place(green, 16, 16, 0)], 2, False, False)
        self.assertTrue((sheet[0:16, 0:16, 0] == 1.0).all() and (sheet[0:16, 0:16, 1] == 0.0).all())
        self.assertTrue((sheet[0:16, 16:32, 1] == 1.0).all() and (sheet[0:16, 16:32, 0] == 0.0).all())


class Alpha(unittest.TestCase):
    def one(self, alpha, channels, keep):
        src = numbered(12, alpha=alpha)
        return compose.sheet(32, BLACK, [place(src, 16, 0, 0, channels)], 2, False, keep)[1]

    def test_transparency_is_reported_when_the_set_wants_it(self):
        self.assertTrue(self.one(0.5, 4, True))

    def test_not_reported_when_the_set_is_opaque(self):
        self.assertFalse(self.one(0.5, 4, False))

    def test_not_reported_for_a_source_without_an_alpha_channel(self):
        self.assertFalse(self.one(0.5, 3, True))

    def test_not_reported_when_every_pixel_is_opaque(self):
        self.assertFalse(self.one(1.0, 4, True))


class NormalMaps(unittest.TestCase):
    def test_normals_come_out_unit_length(self):
        src = np.zeros((12, 12, 4), np.float32)
        src[..., :3] = (0.6, 0.6, 0.6)      # decodes to (0.2, 0.2, 0.2): far from unit length
        src[..., 3] = 1.0
        sheet, _ = compose.sheet(16, (0.5, 0.5, 1.0, 1.0), [place(src, 16, 0, 0)], 2, True, False)
        lengths = np.linalg.norm(sheet[..., :3] * 2.0 - 1.0, axis=2)
        np.testing.assert_allclose(lengths, 1.0, atol=1e-5)


class Resample(unittest.TestCase):
    def test_halving_averages_each_2x2_block(self):
        a = np.zeros((4, 4, 4), np.float32)
        a[0:2, 0:2, 0] = (0.0, 1.0)          # block mean 0.5
        a[2:4, 2:4, 0] = 1.0
        out = compose.resample(a, 2)
        np.testing.assert_allclose(out[..., 0], [[0.5, 0.0], [0.0, 1.0]], atol=1e-6)

    def test_same_size_is_left_alone(self):
        a = numbered(8)
        np.testing.assert_allclose(compose.resample(a, 8), a, atol=1e-7)

    def test_upscaling_a_flat_colour_stays_flat(self):
        a = np.full((4, 4, 4), 0.25, np.float32)
        np.testing.assert_allclose(compose.resample(a, 8), 0.25, atol=1e-6)


class UvTiles(unittest.TestCase):
    def test_unit_tile(self):
        self.assertEqual(compose.unit_tile((0.1, 0.1, 0.9, 0.9)), (0, 0))
        self.assertEqual(compose.unit_tile((1.2, 0.0, 1.8, 0.5)), (1, 0))
        self.assertEqual(compose.unit_tile((0.0, 2.0, 1.0, 3.0)), (0, 2))
        self.assertIsNone(compose.unit_tile((0.5, 0.0, 1.5, 0.5)))
        self.assertEqual(compose.unit_tile(None), (0, 0))

    def test_uvs_in_another_tile_are_moved_home_before_scaling(self):
        src_uv = np.array([[1.5, 0.5], [1.25, 0.75]], np.float32)
        out = compose.remap_uvs(src_uv, np.array([0, 0], np.int32), {0: (0.5, 0.25, 0.0)})
        np.testing.assert_allclose(out, [[0.5, 0.25], [0.375, 0.375]], atol=1e-6)

    def test_each_slot_gets_its_own_move_and_other_slots_are_untouched(self):
        src_uv = np.array([[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]], np.float32)
        slots = np.array([0, 1, 2], np.int32)
        out = compose.remap_uvs(src_uv, slots, {0: (0.5, 0.0, 0.0), 1: (0.5, 0.5, 0.5)})
        np.testing.assert_allclose(out, [[0.25, 0.25], [0.75, 0.75], [0.5, 0.5]], atol=1e-6)

    def test_a_slot_spread_over_several_tiles_is_not_shifted(self):
        src_uv = np.array([[0.5, 0.5], [1.5, 0.5]], np.float32)
        out = compose.remap_uvs(src_uv, np.array([0, 0], np.int32), {0: (0.5, 0.0, 0.0)})
        np.testing.assert_allclose(out, [[0.25, 0.25], [0.75, 0.25]], atol=1e-6)

    def test_the_source_uvs_are_not_modified(self):
        src_uv = np.array([[0.5, 0.5]], np.float32)
        compose.remap_uvs(src_uv, np.array([0], np.int32), {0: (0.5, 0.25, 0.25)})
        np.testing.assert_allclose(src_uv, [[0.5, 0.5]])


class Strips(unittest.TestCase):
    """The steps work on some rows at a time: one 8K texture takes 1 GB, and copies of all of it
    in every step filled the memory of a 16 GB machine."""

    def noise(self, h, w):
        return np.random.default_rng(43).random((h, w, 4), np.float32)

    def results(self, strip):
        with mock.patch.object(compose, "STRIP", strip):
            for h, w, tile in ((64, 64, 48), (64, 64, 64), (30, 50, 64), (100, 100, 32), (64, 128, 32)):
                for is_normal in (False, True):
                    yield compose.sheet(64, BLACK, [place(self.noise(h, w), tile, 0, 0)], 4, is_normal, False)[0]
            yield compose.linear_to_srgb(self.noise(70, 50))

    def test_the_pixels_are_the_same_as_in_one_go(self):
        for strip in (1, 7, 64):
            for some, all_rows in zip(self.results(strip), self.results(10 ** 6)):
                np.testing.assert_array_equal(some, all_rows)

    def peak(self, work, *args):
        """Memory *work* takes on the way, as a share of one 512 px image."""
        with mock.patch.object(compose, "STRIP", 16):
            tracemalloc.start()
            try:
                work(*args)
                return tracemalloc.get_traced_memory()[1] / (512 * 512 * 16)
            finally:
                tracemalloc.stop()

    def test_a_sheet_takes_little_more_memory_than_itself(self):
        for is_normal in (False, True):
            tile = place(self.noise(512, 512), 512, 0, 0)
            self.assertLess(self.peak(compose.sheet, 512, BLACK, [tile], 8, is_normal, False), 1.5)

    def test_encoding_a_16_bit_texture_takes_little_memory(self):
        self.assertLess(self.peak(compose.linear_to_srgb, self.noise(512, 512)), 0.5)


class LinearToSrgb(unittest.TestCase):
    def test_mid_grey_is_encoded_and_alpha_is_left_alone(self):
        a = np.full((2, 2, 4), 0.2140, np.float32)
        a[..., 3] = 0.25
        out = compose.linear_to_srgb(a)
        np.testing.assert_allclose(out[..., :3], 0.5, atol=0.002)
        np.testing.assert_allclose(out[..., 3], 0.25)

    def test_black_and_white_stay_put_and_values_above_one_are_clipped(self):
        a = np.array([[[0.0, 1.0, 4.0, 1.0]]], np.float32)
        np.testing.assert_allclose(compose.linear_to_srgb(a)[0, 0], [0.0, 1.0, 1.0, 1.0], atol=1e-5)


class SrgbToLinear(unittest.TestCase):
    def test_it_undoes_the_encoding_and_leaves_alpha_alone(self):
        a = np.repeat(np.linspace(0, 1, 101, dtype=np.float32)[None, :, None], 4, axis=2)
        out = compose.srgb_to_linear(a.copy())
        self.assertAlmostEqual(float(out[0, 50, 0]), 0.2140, places=3)
        np.testing.assert_allclose(out[..., 3], a[..., 3])
        np.testing.assert_allclose(compose.linear_to_srgb(out), a, atol=1e-5)


class Dim(unittest.TestCase):
    """A texture that has to give less light because its set has one, higher, strength."""

    def test_an_srgb_texture_is_dimmed_in_linear_light(self):
        a = np.array([[[0.9, 0.5, 0.0, 0.3]]], np.float32)
        light = compose.srgb_to_linear(a.copy())
        out = compose.srgb_to_linear(compose.dim(a.copy(), 0.25, True))
        np.testing.assert_allclose(out[..., :3], light[..., :3] * 0.25, atol=1e-5)
        np.testing.assert_allclose(out[..., 3], 0.3)

    def test_a_linear_texture_is_just_multiplied(self):
        a = np.array([[[0.8, 0.4, 0.0, 0.3]]], np.float32)
        np.testing.assert_allclose(compose.dim(a, 0.25, False), [[[0.2, 0.1, 0.0, 0.3]]], atol=1e-6)

    def test_a_factor_of_1_changes_nothing_at_all(self):
        a = numbered(16)
        np.testing.assert_array_equal(compose.dim(a.copy(), 1.0, True), a)


class Unpremultiply(unittest.TestCase):
    def test_colour_is_divided_by_alpha_where_there_is_any(self):
        a = np.array([[[0.4, 0.3, 0.2, 0.5], [0.8, 0.6, 0.4, 1.0], [0.1, 0.1, 0.1, 0.0]]], np.float32)
        out = compose.unpremultiply(a)
        np.testing.assert_allclose(out, [[[0.8, 0.6, 0.4, 0.5], [0.8, 0.6, 0.4, 1.0], [0.1, 0.1, 0.1, 0.0]]],
                                   atol=1e-6)


class OpacityFromAlpha(unittest.TestCase):
    def test_the_alpha_becomes_the_colour_and_the_map_is_solid(self):
        a = numbered(4)
        a[1, 2, 3] = 0.25
        out = compose.alpha_as_grey(a)
        np.testing.assert_allclose(out[1, 2], (0.25, 0.25, 0.25, 1.0))
        np.testing.assert_allclose(out[0, 0], (1.0, 1.0, 1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
