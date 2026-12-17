"""Single-line layout, antialias coverage and observation operators."""

from __future__ import annotations

import itertools
import math
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from gf_math import box_axis, gaussian_axis


def image_luma(path, roi=None):
    """Orient once, crop in display pixels and composite transparency on white."""
    with Image.open(path) as original:
        im = ImageOps.exif_transpose(original)
        if roi is not None:
            check_rect(roi, im.width, im.height)
            im = im.crop(roi)
        if "A" in im.getbands() or "transparency" in im.info:
            bg = Image.new("RGBA", im.size, "white")
            im = Image.alpha_composite(bg, im.convert("RGBA"))
        return np.asarray(im.convert("L"), dtype=np.float64)


def check_rect(box, width, height):
    if not isinstance(box, (list, tuple)) or len(box) != 4 or any(type(i) is not int for i in box):
        raise ValueError("Use four integer coordinates [left, top, right, bottom].")
    left, top, right, bottom = box
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError(f"Rectangle {box} outside {width} x {height} or empty.")


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def pair(value, key, integer):
    if finite(value):
        value = [value, value]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{key} needs a number or an [x,y] pair.")
    if any(not finite(v) or (integer and type(v) is not int) for v in value):
        raise ValueError(f"Invalid {key}: {value}")
    return tuple(value)


@dataclass(frozen=True)
class Model:
    mode: str
    size: float
    x: float
    baseline: float
    bg: float = 255.0
    fg: float = 24.0
    engine: str = "pillow"
    font: str = ""
    index: int = 0
    flags: int | None = None
    scale: float = 1.0
    pitch: float | None = None
    steps: tuple = ()
    block: tuple = (8, 8)
    phase: tuple = (0, 0)
    tap: tuple = (0, 0)
    partial: str = "drop"
    sigma: tuple = (4.0, 4.0)
    gamma: float = 1.0
    ink_power: float = 1.0
    ignore: tuple = ()

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError("The model must be a JSON object.")
        raw = dict(raw)
        unknown = raw.keys() - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"Unknown model fields: {sorted(unknown)}")
        for key in ("mode", "size", "x", "baseline"):
            if key not in raw:
                raise ValueError(f"Specify {key} in the model.")
        for key in ("block", "phase", "tap", "sigma"):
            if key in raw:
                raw[key] = pair(raw[key], key, key != "sigma")
        if "ignore" in raw:
            raw["ignore"] = tuple(tuple(box) for box in raw["ignore"])
        if "steps" in raw:
            raw["steps"] = tuple(raw["steps"])
        m = cls(**raw)
        if m.mode not in ("mean", "sample", "gaussian", "box3", "clear"):
            raise ValueError("mode must be mean, sample, gaussian, box3 or clear.")
        if m.engine not in ("pillow", "coretext", "freetype") or not isinstance(m.font, str):
            raise ValueError("Use a string font with pillow, coretext or freetype.")
        if not all(finite(v) for v in (m.x, m.baseline, m.fg, m.bg)):
            raise ValueError("Check x, baseline and foreground/background levels.")
        if not (0 <= m.bg <= 255 and 0 <= m.fg <= 255 and m.fg != m.bg):
            raise ValueError("Set distinct fg and bg in [0,255].")
        if any(
            not finite(v) or v <= 0 for v in (m.size, m.scale, m.gamma, m.ink_power, *m.sigma, *m.steps)
        ):
            raise ValueError("Size, scale, powers, sigma and steps must be positive.")
        if m.pitch is not None and (not finite(m.pitch) or m.pitch <= 0):
            raise ValueError("pitch must be positive.")
        if m.pitch is not None and m.steps:
            raise ValueError("Use pitch or steps, not both.")
        if m.flags is not None and type(m.flags) is not int:
            raise ValueError("flags must be an integer.")
        if type(m.index) is not int or m.index < 0:
            raise ValueError("index must be a non-negative integer.")
        if min(m.block) < 1 or m.partial not in ("drop", "clip"):
            raise ValueError("Use positive block sizes and partial = drop or clip.")
        if any(not 0 <= p < b for p, b in zip(m.tap, m.block)):
            raise ValueError("The sampling tap must be inside the block.")
        if m.mode == "sample" and m.partial != "drop":
            raise ValueError("Partial cells are supported only for block means.")
        if m.engine == "freetype" and not m.font:
            raise ValueError("Pass a local font for the FreeType backend.")
        if m.engine == "pillow" and (m.flags is not None or m.scale * m.size < 1):
            raise ValueError("Pillow needs at least one pixel and does not take hint flags.")
        return replace(m, phase=tuple(p % b for p, b in zip(m.phase, m.block)))

    @property
    def grid(self):
        return self.mode in ("mean", "sample")

    @property
    def padding(self):
        if self.mode == "gaussian":
            return math.ceil(4 * max(self.sigma)) + 1
        if self.mode == "box3":
            return max(3 * box_radius(s) for s in self.sigma) + 1
        return 0

    def spacing(self, count):
        if self.steps:
            if len(self.steps) not in (count, count - 1):
                raise ValueError("Use one step per character, optionally omitting the last.")
            return self.steps if len(self.steps) == count else (*self.steps, self.size * self.scale)
        return (self.pitch,) * count if self.pitch is not None else None

    def export(self, private=False):
        values = asdict(self)
        if values["font"] and self.engine != "coretext" and not private:
            values["font"] = Path(self.font).name
        return {key: val for key, val in values.items() if val is not None and val != ()}


def models(raw):
    """Enumerate a Cartesian sweep. Pairs must be wrapped in an outer list."""
    if not isinstance(raw, dict):
        raise ValueError("Supply a JSON object.")
    opts = dict(raw)
    sweep = opts.pop("sweep", {})
    if not isinstance(sweep, dict) or any(not isinstance(v, list) or not v for v in sweep.values()):
        raise ValueError("sweep must map fields to non-empty lists.")
    for choice in itertools.product(*sweep.values()):
        yield Model.parse({**opts, **dict(zip(sweep, choice))})


@lru_cache(maxsize=24)
def pillow_font(path, size, index):
    if not path:
        if index != 0:
            raise ValueError("index requires a font file.")
        return ImageFont.load_default(size=size), frozenset(range(32, 127))
    from fontTools.ttLib import TTFont

    with TTFont(path, fontNumber=index, lazy=True) as font:
        codes = frozenset(font.getBestCmap() or {})
    return ImageFont.truetype(path, size=size, index=index), codes


def line_mask(m, text, width, height, x, baseline):
    """Natural shaping for a complete string or a single explicitly placed glyph."""
    if not text or any(c in text for c in "\r\n\0"):
        raise ValueError("Supply one non-empty line of text.")
    if m.engine == "coretext":
        from gf_coretext import draw_line

        return draw_line(
            text,
            width,
            height,
            x,
            baseline,
            m.size,
            m.scale,
            m.font or "system",
            6 if m.flags is None else m.flags,
        )
    if m.engine == "freetype":
        from gf_freetype import draw_line

        return draw_line(
            text, width, height, x, baseline, m.size, m.scale, m.font, m.flags or 0, m.index
        )
    font, codes = pillow_font(m.font, float(m.size * m.scale), m.index)
    missing = next((c for c in text if ord(c) not in codes), None)
    if missing:
        raise ValueError(f"Font missing U+{ord(missing):04X}. Supply a suitable --font and index.")
    canvas = Image.new("L", (width, height), 0)
    ImageDraw.Draw(canvas).text((x, baseline), text, fill=255, font=font, anchor="ls")
    return np.asarray(canvas, dtype=np.float32) / 255.0, [], float(font.getlength(text))


def layout(m, text, width, height):
    """The returned mask contains a real text halo for blurred, cropped lines."""
    pad = m.padding
    width, height = width + 2 * pad, height + 2 * pad
    steps = m.spacing(len(text))
    start = m.x + pad
    base = m.baseline + pad
    if not steps:
        mask, _, advance = line_mask(m, text, width, height, start, base)
    else:
        mask = np.zeros((height, width), dtype=np.float32)
        cursor = start
        for c, step in zip(text, steps):
            glyph = line_mask(m, c, width, height, cursor, base)[0]
            mask += glyph * (1 - mask)
            cursor += step
        advance = cursor - start
    return mask.astype(np.float64) ** m.ink_power, advance


def box_radius(sigma):
    # Three discrete uniform kernels of width 2r+1 have variance r(r+1).
    return max(1, round(math.sqrt(sigma * sigma + 0.25) - 0.5))


def blur(ink, m):
    if m.mode == "gaussian":
        return gaussian_axis(gaussian_axis(ink, m.sigma[1], -2, "constant"), m.sigma[0], -1, "constant")
    if m.mode == "box3":
        for axis, sigma in [(-1, m.sigma[0]), (-2, m.sigma[1])]:
            for _ in range(3):
                ink = box_axis(ink, box_radius(sigma), axis=axis)
    return ink


def radiance(coverage, m):
    cov = np.clip(coverage, 0, 1)
    if m.gamma == 1:
        return m.bg + (m.fg - m.bg) * cov
    return 255 * ((m.bg / 255) ** m.gamma * (1 - cov) + (m.fg / 255) ** m.gamma * cov) ** (1 / m.gamma)


def inverse_levels(gray, m):
    v = (gray / 255) ** m.gamma
    b, f = (m.bg / 255) ** m.gamma, (m.fg / 255) ** m.gamma
    return (v - b) / (f - b)


def intervals(length, step, phase, partial):
    """Visible pixel intervals in the input crop. No reflected or fabricated borders."""
    edges = np.arange(phase - step, length + step, step)
    lo, hi = edges[:-1], edges[1:]
    if partial == "clip":
        lo, hi = lo.clip(0, length), hi.clip(0, length)
    ok = (lo >= 0) & (hi <= length) & (hi > lo)
    if not np.any(ok):
        raise ValueError("No complete cells. Enlarge the crop or check phase/block.")
    return lo[ok], hi[ok]


class Observation:
    """One value per cell on a grid. One value per pixel on a smooth image."""

    def __init__(self, gray, m):
        h, w = gray.shape
        self.shape = (h, w)
        self.m = m
        valid = np.ones_like(gray, dtype=bool)
        for box in m.ignore:
            check_rect(box, w, h)
            left, top, right, bottom = box
            valid[top:bottom, left:right] = False
        if m.grid:
            self.x0, self.x1 = intervals(w, m.block[0], m.phase[0], m.partial)
            self.y0, self.y1 = intervals(h, m.block[1], m.phase[1], m.partial)
            blocks = []
            live = []
            for top, bottom in zip(self.y0, self.y1):
                row, mrow = [], []
                for left, right in zip(self.x0, self.x1):
                    dy, dx = (bottom - top) // 5, (right - left) // 5
                    core = gray[top + dy : bottom - dy, left + dx : right - dx]
                    row.append(float(np.median(core)))
                    mrow.append(valid[top:bottom, left:right].all())
                blocks.append(row)
                live.append(mrow)
            self.values = np.array(blocks)
            self.valid = np.array(live, dtype=bool)
            self.area = np.outer(self.y1 - self.y0, self.x1 - self.x0)
        else:
            self.values = gray
            self.valid = valid
        if not self.valid.any():
            raise ValueError("No usable observations after masking.")
        self.count = int(self.valid.sum())
        self.contrast = float(np.ptp(self.values[self.valid]))

    def project(self, ink):
        m = self.m
        if m.mode == "sample":
            return ink[np.ix_(self.y0 + m.tap[1], self.x0 + m.tap[0])]
        if m.mode == "mean":
            t = np.pad(ink.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
            v = t[self.y1] - t[self.y0]
            return (v[:, self.x1] - v[:, self.x0]) / self.area
        pad = m.padding
        v = blur(ink, m)
        return v[pad:-pad, pad:-pad] if pad else v

    def render(self, text):
        ink, width = layout(self.m, text, self.shape[1], self.shape[0])
        prediction = radiance(self.project(ink), self.m)
        pad = self.m.padding
        plain = radiance(ink[pad:-pad, pad:-pad] if pad else ink, self.m)
        return prediction, plain, width

    def expand(self, values):
        if not self.m.grid:
            return np.where(self.valid, values, np.nan)
        out = np.full(self.shape, np.nan)
        for i, (top, bottom) in enumerate(zip(self.y0, self.y1)):
            for j, (left, right) in enumerate(zip(self.x0, self.x1)):
                if self.valid[i, j]:
                    out[top:bottom, left:right] = values[i, j]
        return out

    def score(self, text, extra_mask=None):
        pred, _, width = self.render(text)
        mask = self.valid if extra_mask is None else self.valid & extra_mask
        if not mask.any():
            raise ValueError("There are no measurements in this selection.")
        err = pred[mask] - self.values[mask]
        return {
            "text": text,
            "rmse": float(np.sqrt(np.mean(err**2))),
            "mae": float(np.abs(err).mean()),
            "max_error": float(np.abs(err).max()),
            "samples": int(mask.sum()),
            "advance": float(width),
            "clipped": bool(self.m.x < 0 or self.m.x + width > self.shape[1]),
        }
