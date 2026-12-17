# SPDX-License-Identifier: MIT
"""Optional single-line macOS renderer. Requires NumPy and a local Clang toolchain."""

from __future__ import annotations

import ctypes as ct
import math
import operator
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

import numpy as np


_DoublePtr = ct.POINTER(ct.c_double)
_lib = None
_lock = threading.Lock()


def _native() -> ct.CDLL:
    global _lib
    if sys.platform != "darwin":
        raise RuntimeError("The CoreText backend requires macOS. Select another renderer.")
    with _lock:
        if _lib is not None:
            return _lib
        compiler = shutil.which("clang")
        if not compiler:
            raise RuntimeError("CoreText needs Clang from the Apple Command Line Tools.")
        source = Path(__file__).resolve().with_suffix(".c")
        if not source.is_file():
            raise RuntimeError("The CoreText backend needs its companion gf_coretext.c.")
        with tempfile.TemporaryDirectory(prefix="glyphfit-") as build:
            binary = Path(build) / "coretext.dylib"
            command = [
                compiler,
                "-std=c11",
                "-O2",
                "-dynamiclib",
                str(source),
                "-framework",
                "CoreFoundation",
                "-framework",
                "CoreGraphics",
                "-framework",
                "CoreText",
                "-o",
                str(binary),
            ]
            try:
                subprocess.run(command, cwd=build, check=True, capture_output=True)
                lib = ct.CDLL(str(binary))
            except subprocess.CalledProcessError as exc:
                details = exc.stderr.decode(errors="replace").strip()
                raise RuntimeError(
                    "CoreText compilation failed. Check the Apple Command Line Tools "
                    f"and macOS SDK. {details}"
                ) from exc
            except OSError as exc:
                raise RuntimeError(f"Unable to build or load the CoreText backend. {exc}") from exc

            lib.gf_layout.restype = ct.c_int
            lib.gf_layout.argtypes = [
                ct.c_char_p,
                ct.c_size_t,
                ct.c_char_p,
                ct.c_size_t,
                ct.c_double,
                ct.c_double,
                ct.c_uint,
                ct.c_double,
                ct.c_double,
                ct.c_void_p,
                ct.c_size_t,
                ct.c_size_t,
                ct.POINTER(_DoublePtr),
                ct.POINTER(ct.c_size_t),
                _DoublePtr,
            ]
            lib.gf_free_positions.argtypes = [_DoublePtr]
            lib.gf_free_positions.restype = None
            _lib = lib
        return _lib


def _layout(text, size, scale, face, flags, x=0.0, baseline=0.0, shape=None):
    if not isinstance(text, str) or not isinstance(face, str):
        raise TypeError("text and face must be strings")
    if any(c in text for c in "\r\n\u0085\u2028\u2029"):
        raise ValueError("CoreText expects one line of text")
    if not face.strip() or "\0" in face:
        raise ValueError("face must be 'system' or a font name")
    flags = operator.index(flags)
    if not 0 <= flags <= 7:
        raise ValueError("flags must be a bit mask from 0 through 7")
    size, scale, x, baseline = map(float, (size, scale, x, baseline))
    if not all(map(math.isfinite, (size, scale, size * scale, x, baseline))):
        raise ValueError("font geometry must be finite")
    if size <= 0 or scale <= 0:
        raise ValueError("size and scale must be positive")
    height, width = shape or (0, 0)
    if not math.isfinite(x / scale) or not math.isfinite((height - baseline) / scale):
        raise ValueError("text position exceeds the scale's numeric range")

    value = text.encode("utf-8")
    name = b"" if face.casefold() == "system" else face.encode("utf-8")
    lib = _native()
    pixels = None if shape is None else np.empty(shape, dtype=np.uint8)
    xs = _DoublePtr()
    count = ct.c_size_t()
    distance = ct.c_double()
    status = lib.gf_layout(
        value,
        len(value),
        name,
        len(name),
        size,
        scale,
        flags,
        x,
        baseline,
        None if pixels is None else pixels.ctypes.data,
        width,
        height,
        ct.byref(xs),
        ct.byref(count),
        ct.byref(distance),
    )
    if status:
        message = {
            1: "invalid text encoding",
            2: "font selection failed",
            3: "line shaping failed",
            4: "insufficient memory for glyph positions",
            5: "could not create a grayscale bitmap",
        }.get(status, "unexpected native error")
        raise RuntimeError(f"CoreText rendering failed ({message})")
    try:
        origins = xs[: count.value] if count.value else []
    finally:
        if xs:
            lib.gf_free_positions(xs)
    return pixels, origins, distance.value


def draw_line(
    text: str,
    width: int,
    height: int,
    x: float,
    baseline: float,
    size: float,
    scale: float = 1.0,
    face: str = "system",
    flags: int = 6,
) -> tuple[np.ndarray, list[float], float]:
    """Return float32 ink coverage, shaped glyph x origins and full advance.

    The canvas origin is the top left. Positions and the advance are in pixels.
    Size is in points and scale is pixels per point. Glyphs may extend beyond
    the canvas or cover multiple code points. Flags 1, 2 and 4 enable font
    smoothing, subpixel positioning and subpixel quantization respectively.
    """
    width, height = operator.index(width), operator.index(height)
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive integers")
    gray, origins, distance = _layout(text, size, scale, face, flags, x, baseline, (height, width))
    ink = gray.astype(np.float32)
    np.subtract(255.0, ink, out=ink)
    ink /= 255.0 - 26.0
    np.clip(ink, 0.0, 1.0, out=ink)
    return ink, origins, distance


def advance(
    text: str,
    size: float,
    scale: float = 1.0,
    face: str = "system",
    flags: int = 6,
) -> float:
    """Measure the full typographic advance in pixels without a bitmap."""
    return _layout(text, size, scale, face, flags)[2]
