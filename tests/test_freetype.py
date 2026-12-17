# SPDX-License-Identifier: MIT
"""Optional backend tests. Set GLYPHFIT_TEST_FONT to a Latin font or collection."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf_freetype as backend


def _test_font():
    configured = os.environ.get("GLYPHFIT_TEST_FONT")
    if configured:
        return str(Path(configured).expanduser())
    try:
        from PIL import ImageFont
    except ImportError:
        return None
    for name in ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, 16).path
        except OSError:
            continue
    return None


class OptionalDependencyTests(unittest.TestCase):
    def test_missing_dependency(self):
        with patch.dict(sys.modules, {"freetype": None}):
            with self.assertRaisesRegex(RuntimeError, "freetype-py"):
                backend.advance("A", 18)


class FreeTypeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import freetype
        except (ImportError, OSError, RuntimeError) as exc:
            raise unittest.SkipTest("freetype-py is unavailable") from exc
        cls.ft = freetype
        cls.path = _test_font()
        if not cls.path:
            raise unittest.SkipTest("Set GLYPHFIT_TEST_FONT to a local font")
        cls.font = freetype.Face(cls.path)
        if not all(cls.font.get_char_index(ord(c)) for c in "AgM "):
            raise unittest.SkipTest("Test font needs Latin letters and space")

    def test_linear_metrics_and_coverage(self):
        for flag in range(5):
            with self.subTest(flag=flag):
                kwargs = dict(size=24.5, scale=1.5, face=self.path, flags=flag)
                ink, origins, total = backend.draw_line("Ag M", 192, 72, 3.25, 49.5, **kwargs)
                self.assertEqual(ink.shape, (72, 192))
                self.assertTrue(np.issubdtype(ink.dtype, np.floating))
                self.assertTrue(np.all((ink >= 0) & (ink <= 1)))
                self.assertTrue(np.any((ink > 0) & (ink < 1)))
                self.assertEqual(total, backend.advance("Ag M", **kwargs))
                for i, origin in enumerate(origins):
                    self.assertEqual(origin, 3.25 + backend.advance("Ag M"[:i], **kwargs))
                self.assertEqual(len(origins), 4)
                self.font.set_char_size(0, round(24.5 * 1.5 * 64), 72, 72)
                self.font.load_char("A", self.ft.FT_LOAD_NO_BITMAP)
                self.assertEqual(origins[1] - origins[0], self.font.glyph.linearHoriAdvance / 65536)

    def test_subpixel_offsets(self):
        def center(x, y):
            ink, _, _ = backend.draw_line("M", 128, 72, x, y, 24.5, face=self.path, flags=1)
            rows, cols = np.indices(ink.shape)
            return np.array([(grid * ink).sum() / ink.sum() for grid in (cols, rows)])

        delta = center(12.375, 44.625) - center(12, 44)
        np.testing.assert_allclose(delta, [0.375, 0.625], atol=0.1)

    def test_clipping_matches_canvas_crop(self):
        kwargs = dict(size=31.25, face=self.path, flags=1)
        whole, origins, total = backend.draw_line("MgAM", 192, 96, 21.75, 53.5, **kwargs)
        cut, shifted, width = backend.draw_line("MgAM", 35, 16, -6.25, 12.5, **kwargs)
        np.testing.assert_array_equal(cut, whole[41:57, 28:63])
        self.assertGreater(cut.sum(), 0)
        self.assertEqual(shifted, [p - 28 for p in origins])
        self.assertEqual(width, total)

    def test_empty_and_offscreen(self):
        for text in ("", " ", "Ag"):
            ink, origins, total = backend.draw_line(text, 48, 30, -256, -32, 18, face=self.path)
            self.assertFalse(ink.any())
            self.assertEqual(len(origins), len(text))
            self.assertEqual(total, backend.advance(text, 18, face=self.path))
            self.assertEqual(total > 0, bool(text))

    def test_collection_index(self):
        if self.font.num_faces < 2:
            self.skipTest("Set GLYPHFIT_TEST_FONT to a multi-face collection")
        other = self.ft.Face(self.path, index=1)
        if not other.get_char_index(ord("A")):
            self.skipTest("The second face needs a Latin A")
        other.set_char_size(0, 20 * 64, 72, 72)
        other.load_char("A", self.ft.FT_LOAD_NO_BITMAP)
        ink, _, total = backend.draw_line("A", 48, 32, 2, 24, 20, face=self.path, index=1)
        self.assertTrue(ink.any())
        self.assertEqual(total, other.glyph.linearHoriAdvance / 65536)

    def test_invalid_arguments_and_missing_glyphs(self):
        for kwargs in ({"flags": 5}, {"index": -1}, {"scale": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                backend.advance("A", 18, face=self.path, **kwargs)
        with self.assertRaisesRegex(ValueError, "font file"):
            backend.advance("A", 18)
        with self.assertRaisesRegex(ValueError, r"U\+10FFFF"):
            backend.draw_line(chr(0x10FFFF), 12, 12, 0, 0, 18, face=self.path)


if __name__ == "__main__":
    unittest.main()
