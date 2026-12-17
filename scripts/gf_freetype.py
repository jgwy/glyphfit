# SPDX-License-Identifier: MIT
"""Single-line grayscale coverage from a local, scalable Unicode font.

Size is multiplied by scale. Canvas dimensions, coordinates and returned
metrics are in pixels. Layout follows code points without shaping or kerning.
"""

import threading
import math
import operator
from pathlib import Path

import numpy as np


def _freetype():
    try:
        import freetype
    except (ImportError, OSError, RuntimeError) as exc:
        raise RuntimeError(
            "FreeType is unavailable. Install freetype-py with "
            "'python -m pip install freetype-py' and check the native FreeType library."
        ) from exc
    return freetype


_local = threading.local()


def _open_face(ft, path, index, size64):
    # Reuse only the current thread's last face when scanning a large alphabet.
    key = (path.resolve(), index, size64)
    if getattr(_local, "key", None) != key:
        try:
            font = ft.Face(str(path), index=index)
            if not font.is_scalable:
                raise ValueError("FreeType requires scalable font outlines")
            font.select_charmap(ft.FT_ENCODING_UNICODE)
            font.set_char_size(0, size64, 72, 72)
        except ft.FT_Exception as exc:
            raise ValueError(f"Cannot open or size Unicode font face {index}: {exc}") from exc
        _local.face, _local.key = font, key
    return _local.face


def _composite(canvas, glyph, x, y, ft):
    bitmap = glyph.bitmap
    left, top = x + glyph.bitmap_left, y - glyph.bitmap_top
    x0, y0 = max(0, left), max(0, top)
    x1 = min(canvas.shape[1], left + bitmap.width)
    y1 = min(canvas.shape[0], top + bitmap.rows)
    if x0 >= x1 or y0 >= y1:
        return
    if bitmap.pixel_mode != ft.FT_PIXEL_MODE_GRAY or bitmap.pitch < bitmap.width:
        raise ValueError("Expected a top-down grayscale glyph from FreeType")
    pixels = np.asarray(bitmap.buffer, dtype=np.uint8).reshape(bitmap.rows, bitmap.pitch)
    source = pixels[y0 - top : y1 - top, x0 - left : x1 - left]
    alpha = source.astype(np.float32) / (bitmap.num_grays - 1)
    target = canvas[y0:y1, x0:x1]
    target += (1.0 - target) * alpha


def _layout(text, size, scale, face, flags, index, canvas=None, x=0.0, baseline=0.0):
    ft = _freetype()
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if any(c in text for c in "\r\n\u0085\u2028\u2029"):
        raise ValueError("FreeType expects one line of text")
    flags, index = operator.index(flags), operator.index(index)
    x, baseline, size, scale = map(float, (x, baseline, size, scale))
    modes = {
        0: ft.FT_LOAD_DEFAULT,
        1: ft.FT_LOAD_NO_HINTING,
        2: ft.FT_LOAD_TARGET_LIGHT,
        3: ft.FT_LOAD_FORCE_AUTOHINT,
        4: ft.FT_LOAD_FORCE_AUTOHINT | ft.FT_LOAD_TARGET_LIGHT,
    }
    if flags not in modes:
        raise ValueError("FreeType flags must be 0, 1, 2, 3 or 4")
    path = Path(face).expanduser()
    if not path.is_file():
        raise ValueError("FreeType requires a local font file in face")
    if index < 0:
        raise ValueError("The font face index must be a nonnegative integer")
    if not all(map(math.isfinite, (x, baseline, size, scale, size * scale))):
        raise ValueError("Font size, scale and coordinates must be finite")
    if size <= 0 or scale <= 0 or size * scale < 1:
        raise ValueError("Size and scale must be positive with at least one pixel per em")

    font = _open_face(ft, path, index, round(size * scale * 64))
    # Transform is face state. Reset it even for metric-only calls.
    identity = ft.Matrix(65536, 0, 0, 65536)
    font.set_transform(identity, ft.Vector(0, 0))

    load = ft.FT_LOAD_NO_BITMAP | modes[flags]
    if canvas is not None:
        load |= ft.FT_LOAD_RENDER
        row, dy = divmod(round(baseline * 64), 64)
    positions = []
    total = 0.0
    for char in text:
        gid = font.get_char_index(ord(char))
        if not gid:
            raise ValueError(f"Font has no glyph for U+{ord(char):04X}")
        origin = x + total
        positions.append(origin)
        if canvas is not None:
            column, dx = divmod(round(origin * 64), 64)
            # FreeType uses a positive upward Y axis.
            font.set_transform(identity, ft.Vector(dx, -dy))
        try:
            font.load_glyph(gid, load)
        except ft.FT_Exception as exc:
            raise ValueError(f"Cannot load glyph U+{ord(char):04X}: {exc}") from exc
        glyph = font.glyph
        total += glyph.linearHoriAdvance / 65536.0 or glyph.advance.x / 64.0
        if canvas is not None:
            _composite(canvas, glyph, column, row, ft)
    return positions, total


def draw_line(
    text: str,
    width: int,
    height: int,
    x: float,
    baseline: float,
    size: float,
    scale: float = 1.0,
    face: str = "",
    flags: int = 0,
    index: int = 0,
) -> tuple[np.ndarray, list[float], float]:
    """Return ink coverage, per-character X origins and horizontal advance.

    Flags 0 through 4 select default, unhinted, light, auto and auto-light.
    Set face to a font file path. A collection uses the zero-based index.
    """
    width, height = operator.index(width), operator.index(height)
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive integers")
    canvas = np.zeros((height, width), dtype=np.float32)
    positions, total = _layout(text, size, scale, face, flags, index, canvas, x, baseline)
    return canvas, positions, total


def advance(
    text: str,
    size: float,
    scale: float = 1.0,
    face: str = "",
    flags: int = 0,
    index: int = 0,
) -> float:
    """Measure horizontal advance in pixels without rasterizing the glyphs."""
    return _layout(text, size, scale, face, flags, index)[1]
