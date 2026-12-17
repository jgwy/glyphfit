# SPDX-License-Identifier: MIT
"""Synthetic CoreText tests. No fixtures or external fonts are needed."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf_coretext as coretext


class PortableTests(unittest.TestCase):
    def test_unsupported_platform(self):
        with patch.object(sys, "platform", "linux"):
            with self.assertRaisesRegex(RuntimeError, "macOS"):
                coretext.advance("Maple", 16)
            with self.assertRaisesRegex(RuntimeError, "macOS"):
                coretext.draw_line("Maple", 181, 67, 7, 43, 16)

    def test_invalid_input(self):
        for text in ("B\nC", "B\u2028C", "\ud800"):
            with self.subTest(text=repr(text)), self.assertRaises(ValueError):
                coretext.advance(text, 16)
        for size, scale in ((0, 1), (16, -1), (float("nan"), 1)):
            with self.subTest(size=size, scale=scale), self.assertRaises(ValueError):
                coretext.advance("Birch", size, scale)
        with self.assertRaises(ValueError):
            coretext.draw_line("Birch", 0, 63, 8, 45, 16)
        with self.assertRaises(ValueError):
            coretext.advance("Birch", 16, flags=8)


@unittest.skipUnless(sys.platform == "darwin", "requires macOS and Clang")
class CoreTextTests(unittest.TestCase):
    def test_mask_and_translation(self):
        def render(x, baseline):
            return coretext.draw_line("Cedar", 263, 91, x, baseline, 18, 2)

        ink, positions, distance = render(11.5, 54)
        moved, shifted, advance = render(18.5, 59)
        self.assertEqual(ink.shape, (91, 263))
        self.assertEqual(ink.dtype, np.float32)
        self.assertGreater(float(ink.sum()), 0)
        self.assertTrue(np.all((ink >= 0) & (ink <= 1)))
        self.assertAlmostEqual(positions[0], 11.5)
        self.assertAlmostEqual(advance, distance)
        np.testing.assert_allclose(shifted, np.asarray(positions) + 7)
        np.testing.assert_array_equal(moved[5:, 7:], ink[:-5, :-7])

    def test_typographic_width_and_clipping(self):
        text = "Linden  "
        one = coretext.advance(text, 16, face="Helvetica")
        two = coretext.advance(text, 16, scale=2, face="Helvetica")
        self.assertAlmostEqual(two, 2 * one)
        self.assertGreater(one, coretext.advance(text.rstrip(), 16, face="Helvetica"))
        empty, positions, length = coretext.draw_line(
            text, 37, 47, -320, 29, 16, scale=2, face="Helvetica"
        )
        self.assertFalse(empty.any())
        self.assertLess(positions[0], 0)
        self.assertAlmostEqual(two, length)

    def test_font_fallback(self):
        # Helvetica relies on the system cascade for these ideographs.
        masks = []
        for tree in ("橘", "桦"):
            text = "Q" + tree + "Q"
            ink, xs, width = coretext.draw_line(text, 233, 95, 13, 61, 18, scale=2, face="Helvetica")
            self.assertEqual(len(xs), 3)
            self.assertTrue(xs[0] < xs[1] < xs[2])
            self.assertAlmostEqual(width, coretext.advance(text, 18, 2, "Helvetica"))
            self.assertTrue(ink[:, int(xs[1]) : int(xs[2])].any())
            masks.append(ink)
        self.assertFalse(np.array_equal(*masks))

    def test_shaping_and_unicode(self):
        for text in ("A\u030a", "𝔄", "غصن", "S\0V", "J" * 151):
            with self.subTest(text=text):
                ink, xs, width = coretext.draw_line(text, 237, 83, 9, 53, 19, 1.5)
                self.assertTrue(ink.any())
                self.assertTrue(xs)
                self.assertTrue(np.isfinite(xs).all())
                self.assertAlmostEqual(width, coretext.advance(text, 19, 1.5))
                if text.startswith("J"):
                    self.assertEqual(len(xs), len(text))
        self.assertGreater(coretext.advance("S\0V", 16), coretext.advance("S", 16))

    def test_empty_line(self):
        ink, xs, width = coretext.draw_line("", 127, 45, 9, 27, 16)
        self.assertFalse(ink.any())
        self.assertEqual(xs, [])
        self.assertEqual(width, 0.0)


if __name__ == "__main__":
    unittest.main()
