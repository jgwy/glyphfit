# SPDX-License-Identifier: MIT
"""All fixtures are geometric patterns generated in memory."""

import io
import json
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, features

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf_probe import probe


def lattice(dy, dx, rows=7, columns=23):
    rng = np.random.default_rng(716)
    values = rng.integers(25, 226, (rows, columns), dtype=np.uint8)
    return values.repeat(dy, axis=0).repeat(dx, axis=1)


def text_like(sigma):
    y, x = np.mgrid[:76, :414]
    u = x % 23
    strokes = ((u >= 3) & (u < 8)) | ((y < 32) & (u >= 8) & (u < 18))
    ink = strokes & (y >= 23) & (y < 52)
    return np.asarray(
        Image.fromarray((232 - 184 * ink).astype(np.uint8)).filter(ImageFilter.GaussianBlur(sigma))
    )


def compress(array, codec, quality):
    with io.BytesIO() as buf:
        Image.fromarray(array.astype(np.uint8)).save(buf, format=codec, quality=quality)
        buf.seek(0)
        with Image.open(buf) as image:
            return np.array(image.convert("L"))


class ProbeTests(unittest.TestCase):
    def check_grid(self, crop, dx, dy, left, top, **kwargs):
        result = probe(crop, **kwargs)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["kind"], "grid", result)
        self.assertEqual(result["grid"]["sampling"], "unknown")
        self.assertIsNone(result["smooth"])
        for axis, pitch, offset in (("x", dx, left), ("y", dy, top)):
            detected = result["grid"][axis]
            self.assertIsNotNone(detected, result)
            self.assertEqual(detected["period"], pitch, result)
            self.assertEqual(detected["phase"], -offset % pitch, result)
            self.assertGreater(detected["edges"], 0)
            self.assertGreater(detected["score"], 0)
            self.assertLessEqual(detected["score"], 1)

    def test_rectangular_cells_arbitrary_phase_and_readonly_crop(self):
        crop = lattice(11, 17)[16:-5, 29:-2]
        crop.setflags(write=False)
        self.check_grid(crop, 17, 11, 29, 16)

    def test_fundamental_and_search_endpoints(self):
        for p in (3, 8, 12, 30, 48):
            with self.subTest(p=p):
                crop = lattice(p, p)[2:, 1:]
                self.check_grid(crop, p, p, 1, 2, min_period=3, max_period=48)

    def test_missing_edges_and_unknown_sampling_rule(self):
        cells = np.random.default_rng(4).integers(0, 2, (6, 31), dtype=np.uint8)
        source = (cells * 143).repeat(9, axis=0).repeat(9, axis=1)
        # A block-constant input makes point and average observations identical.
        means = source.reshape(6, 9, 31, 9).mean(axis=(1, 3))
        np.testing.assert_array_equal(means, source[::9, ::9])
        self.check_grid(source[3:, 5:], 9, 9, 5, 3)

    def test_jpeg_on_narrow_grid(self):
        crop = lattice(13, 13, rows=3)[5:, 4:]
        image = compress(crop, "JPEG", 61)
        self.check_grid(image, 13, 13, 4, 5)

    def test_real_grid_sharing_a_codec_period(self):
        crop = lattice(8, 8, rows=3)[2:, 4:]
        self.check_grid(compress(crop, "JPEG", 45), 8, 8, 4, 2)

    def test_missing_axis_is_explicit(self):
        stripes = lattice(7, 13, rows=1)
        result = probe(stripes[:, 6:])
        self.assertEqual(result["kind"], "grid", result)
        self.assertEqual(result["grid"]["x"]["phase"], 7)
        self.assertIsNone(result["grid"]["y"])

    @unittest.skipUnless(features.check("webp"), "Pillow lacks WebP support")
    def test_webp_then_crop(self):
        image = compress(lattice(15, 15), "WEBP", 54)
        self.check_grid(image[6:-4, 21:-7], 15, 15, 21, 6)

    def test_smooth_band_either_polarity(self):
        pattern = text_like(3.3)
        for a in (pattern, 255 - pattern):
            result = probe(a)
            json.dumps(result, allow_nan=False)
            self.assertEqual(result["kind"], "smooth", result)
            self.assertIsNone(result["grid"])
            smooth = result["smooth"]
            y0, y1 = smooth["band_y"]
            self.assertLessEqual(abs(y0 - 23), 6)
            self.assertLessEqual(abs(y1 - 52), 6)
            self.assertAlmostEqual(smooth["pitch_px"], 23, delta=0.4)
            self.assertGreater(smooth["pitch_score"], 0.6)
            low, high = smooth["font_px_range"]
            self.assertLessEqual(low, 29)
            self.assertGreaterEqual(high, 29)

    def test_no_repeat_in_single_smooth_mark(self):
        y, x = np.mgrid[:61, :131]
        mark = 179 * np.exp(-((y - 28) ** 2 + (x - 56) ** 2) / 110)
        result = probe(mark)
        self.assertEqual(result["kind"], "smooth", result)
        self.assertIsNone(result["smooth"]["pitch_px"])

    def test_codec_blocks_over_soft_pattern(self):
        for quality in (22, 54):
            image = compress(text_like(8.5), "JPEG", quality)
            result = probe(image[3:, 5:])
            self.assertNotEqual(result["kind"], "grid", result)

    def test_flat_and_unclear(self):
        flat = probe(np.full((13, 29), 147))
        self.assertEqual((flat["kind"], flat["width"], flat["height"]), ("flat", 29, 13))
        noise = np.random.default_rng(8).integers(0, 256, size=(59, 191))
        self.assertEqual(probe(noise)["kind"], "unclear")
        self.assertEqual(probe(np.array([[0, 255]]))["kind"], "unclear")

    def test_invalid_inputs(self):
        for array in (
            np.empty((0, 6)),
            np.zeros((2, 2, 3)),
            np.zeros(17),
            np.array([[np.nan]]),
            np.array([[np.inf]]),
            np.array([[-1]]),
            np.array([[256]]),
        ):
            with self.subTest(shape=array.shape), self.assertRaises(ValueError):
                probe(array)
        for lo, hi in ((1, 4), (9, 8)):
            with self.subTest(lo=lo, hi=hi), self.assertRaises(ValueError):
                probe(np.zeros((10, 10)), lo, hi)


if __name__ == "__main__":
    unittest.main()
