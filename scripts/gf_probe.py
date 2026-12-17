# SPDX-License-Identifier: MIT
"""Local image diagnostics. Coordinates refer to the input crop in pixels."""

from __future__ import annotations

import operator
from dataclasses import dataclass

import numpy as np
from numpy import fft
from gf_math import box_axis, gaussian_axis, local_peaks


@dataclass(frozen=True)
class _Axis:
    period: int
    phase: int
    score: float
    edges: int
    sharp: float

    def report(self) -> dict:
        return dict(period=self.period, phase=self.phase, score=round(self.score, 4), edges=self.edges)


def _profile(image: np.ndarray, contrast: float) -> tuple[np.ndarray, float, float]:
    """Measure coherent jumps along columns while limiting outlier leverage."""
    delta = np.diff(image, axis=1)
    energy = float(np.sum(delta * delta, dtype=np.float64))
    # Average parallel to an edge, avoiding any shift in the measured phase.
    delta = box_axis(delta, 1, axis=0, border="symmetric")
    np.abs(delta, out=delta)
    jump = float(np.percentile(delta, 99.7)) / contrast
    # Light codec noise and a single frame edge should not dominate the vote.
    floor = min(12.0, max(1.0, contrast * 0.07))
    np.clip(delta, floor, max(floor, 0.55 * contrast), out=delta)
    delta -= floor
    line = np.sum(delta * delta, axis=0, dtype=np.float64) ** 0.75
    if line.size and line.max() > 0:
        n = min(5, line.size)
        cap = max(line.max() * 0.40, np.partition(line, -n)[-n] * 2)
        np.minimum(line, cap, out=line)
        # A crop often starts or ends on the antialiased edge of a bubble.
        if line.size > 8:
            line[[0, -1]] *= 0.12
    return line, energy, jump


def _grid_axis(profile: np.ndarray, low: int, high: int, min_edges: int = 3) -> _Axis | None:
    """Fold edges by candidate spacing, giving empty predicted lines a cost."""
    total = float(profile.sum())
    if total <= 0 or profile.size < min_edges:
        return None
    # A jump in diff[..., i] marks the first pixel of a new cell at i + 1.
    x = np.arange(1, profile.size + 1)
    strong = profile >= profile.max() * 0.12
    best = None
    for p in range(low, min(high, profile.size) + 1):
        residues = x % p
        mass = np.bincount(residues, weights=profile, minlength=p) / total
        phase = int(np.argmax(mass))
        aligned = residues == phase
        count = int(aligned.sum())
        hits = int(np.count_nonzero(aligned & strong))
        if hits < min_edges:
            continue
        chance = count / profile.size
        sharp = (mass[phase] - chance) / (1.0 - chance)
        # A resampled step can place its energy on two adjacent columns.
        focus = sharp
        if p >= 4:
            neighbor = max((phase - 1) % p, (phase + 1) % p, key=mass.__getitem__)
            chance2 = chance + np.count_nonzero(residues == neighbor) / profile.size
            pair = (mass[phase] + mass[neighbor] - chance2) / (1.0 - chance2)
            focus = max(focus, 0.80 * pair)
        # A divisor also explains every jump but predicts extra empty lines.
        score = float(np.clip(focus * (0.80 + 0.20 * hits / count), 0, 1))
        if best is None or score > best.score:
            best = _Axis(p, phase, score, hits, float(sharp))
    return best


def _grid(px: np.ndarray, py: np.ndarray, low: int, high: int, jump: float) -> dict | None:
    profiles = [px, py]
    axes = [_grid_axis(p, low, high) for p in profiles]
    # In a narrow strip the longer dimension can constrain the other period.
    for i in (0, 1):
        other = axes[1 - i]
        if other is None or other.score < 0.65:
            continue
        shared = _grid_axis(profiles[i], other.period, other.period, 1)
        # One visible transition is weaker evidence than two agreeing ones.
        margin = 0.10 if shared and shared.edges == 1 else 0.0
        if shared and (axes[i] is None or shared.score > axes[i].score + margin):
            axes[i] = shared
    axes = [a if a and a.score >= 0.47 else None for a in axes]
    good = [a for a in axes if a]
    if not good or max(a.edges for a in good) < 3:
        return None
    if len(good) == 1:
        a = good[0]
        if a.edges < 4 or a.sharp < 0.77 or a.score < 0.80:
            return None
    elif np.mean([a.score for a in good]) < 0.58:
        return None
    # Block codecs can produce a strong 4/8/16-pixel lattice. Require most
    # gradient energy to be on the actual boundaries for such candidates.
    if all(a.period in (4, 8, 16, 32) for a in good):
        if jump < 0.20 or np.mean([a.sharp for a in good]) < 0.59:
            return None
    return {
        "x": axes[0].report() if axes[0] else None,
        "y": axes[1].report() if axes[1] else None,
        "sampling": "unknown",
    }


def _band(blur: np.ndarray, contrast: float) -> tuple[int, int] | None:
    """Locate a dominant band using variation within rows, for either polarity."""
    spread = gaussian_axis(np.std(blur, axis=1), 1.0)
    baseline = float(np.min(spread))
    maximum = float(np.max(spread))
    if maximum - baseline < max(0.55, 0.04 * contrast):
        return None
    active = np.flatnonzero(spread > baseline + 0.22 * (maximum - baseline))
    runs = np.split(active, np.flatnonzero(np.diff(active) > 4) + 1)
    main = max(runs, key=lambda run: np.sum(spread[run] - baseline))
    start, end = int(main[0]), int(main[-1]) + 1
    if end - start < 5:
        return None
    return start, end


def _pitch(band: np.ndarray) -> tuple[float | None, float]:
    """Find a repeat distance in the row-wise horizontal autocorrelation."""
    h, w = band.shape
    low = max(3, int(0.28 * h))
    high = min(w // 3, int(1.7 * h))
    if high < low:
        return None, 0.0
    # Remove slowly varying illumination. Sum row powers before inverting.
    field = band - gaussian_axis(band, max(2, h * 0.36), axis=1)
    nfft = 1 << (w * 2 - 1).bit_length()
    spectrum = fft.rfft(field, n=nfft, axis=1)
    power = np.sum(np.abs(spectrum) ** 2, axis=0, dtype=np.float64)
    cross = fft.irfft(power, n=nfft)[: 2 * high + 1]
    energy = np.r_[0, np.cumsum(np.sum(field * field, axis=0), dtype=np.float64)]
    lag = np.arange(len(cross))
    denominator = np.sqrt(energy[w - lag] * (energy[-1] - energy[lag]))
    rho = np.clip(cross / np.maximum(denominator, 1e-8), -1, 1)
    peaks = local_peaks(rho, minimum=0.27, drop=0.18)
    peaks = peaks[(peaks >= low) & (peaks <= high)]
    if not peaks.size:
        return None, 0.0
    quality = 0.78 * rho[peaks] + 0.22 * rho[2 * peaks]
    if quality.max() < 0.33:
        return None, 0.0
    # Prefer the first strong peak over its second or third harmonic.
    j = int(np.flatnonzero(quality >= 0.87 * quality.max())[0])
    p = int(peaks[j])
    score = float(quality[j])
    a, b, c = rho[p - 1 : p + 2]
    offset = 0.5 * (c - a) / max(2 * b - a - c, 1e-8)
    return round(float(p + offset), 2), round(score, 4)


def _spectral_candidates(band: np.ndarray) -> list[float]:
    """Secondary seeds for mixed text. Harmonics may describe strokes or spaces."""
    height, width = band.shape
    if width < max(42, 4 * height):
        return []
    low = max(4, height * 0.37)
    high = min(width / 5, height * 1.35)
    if low >= high:
        return []
    line = band.mean(axis=0, dtype=np.float64)
    delta = line - gaussian_axis(line, height * 0.24)
    count = 1 << (width * 8 - 1).bit_length()
    amp = np.abs(fft.rfft(delta * np.hanning(width), n=count))
    freq = fft.rfftfreq(count)
    # A derivative attenuates the envelope of whole words.
    power = amp * freq
    peaks = local_peaks(power)
    peaks = peaks[(freq[peaks] >= 1 / high) & (freq[peaks] <= 1 / low)]
    order = peaks[np.argsort(-power[peaks])]
    return [round(float(1 / freq[j]), 2) for j in order[:4]]


def probe(gray: np.ndarray, min_period: int = 3, max_period: int = 48) -> dict:
    """Classify one 2-D crop of finite 0..255 luminances.

    Grid periods are integer pixels. A boundary at column x starts a cell
    when x % period == phase, likewise for rows. An unsupported axis is None.
    Smooth-band y bounds are half-open. The font range is a broad search
    prior. All scores are heuristic strengths, never probabilities.
    """
    low, high = operator.index(min_period), operator.index(max_period)
    if not 2 <= low <= high:
        raise ValueError("Expected 2 <= min_period <= max_period")
    a = np.asarray(gray)
    if a.ndim != 2 or not a.size or a.dtype.kind not in "uif":
        raise ValueError("Expected a nonempty 2-D numeric grayscale array")
    if not np.isfinite(a).all() or a.min() < 0 or a.max() > 255:
        raise ValueError("Grayscale values must be finite and in [0, 255]")
    a = np.asarray(a, dtype=np.float32)
    h, w = a.shape
    span = float(np.ptp(a))
    contrast = float(np.diff(np.percentile(a, [0.2, 99.8]))[0])
    # Estimate visible contrast against the outer perimeter. In a masked
    # image these endpoints describe the observation, not the original ink.
    edge = float(np.median(np.concatenate((a[0], a[-1], a[:, 0], a[:, -1]))))
    delta = np.abs(a - edge)
    threshold = max(3.0, 0.12 * float(delta.max()))
    ink_y, ink_x = np.nonzero(delta > threshold)
    visible = (
        None
        if not len(ink_y)
        else [int(ink_x.min()), int(ink_y.min()), int(ink_x.max() + 1), int(ink_y.max() + 1)]
    )
    levels = {
        "min": float(a.min()),
        "max": float(a.max()),
        "edge_median": edge,
        "contrast_box": visible,
        "threshold": round(threshold, 3),
    }
    result = {
        "kind": "unclear",
        "width": w,
        "height": h,
        "levels": levels,
        "contrast": round(contrast, 3),
        "grid": None,
        "smooth": None,
        "warnings": [],
    }
    if span <= 3 or (contrast <= 2 and float(a.std()) < 0.5):
        result["kind"] = "flat"
        return result
    if min(h, w) < 3 or contrast < 2:
        result["warnings"].append("Insufficient spatial or tonal variation.")
        return result
    px, ex, jx = _profile(a, contrast)
    py, ey, jy = _profile(a.T, contrast)
    grid = _grid(px, py, low, high, max(jx, jy))
    if grid:
        result.update(kind="grid", grid=grid)
        result["warnings"].append(
            "Grid geometry alone cannot distinguish cell averaging from point sampling."
        )
        if grid["x"] is None or grid["y"] is None:
            result["warnings"].append("Only one axis has a supported period.")
        return result
    blur = gaussian_axis(gaussian_axis(a, 1.2, 0), 1.2, 1)
    smooth_energy = sum(float(np.sum(np.diff(blur, axis=i) ** 2, dtype=np.float64)) for i in (0, 1))
    band = _band(blur, contrast)
    if band is not None and smooth_energy >= 0.45 * (ex + ey):
        start, end = band
        height = end - start
        pitch, score = _pitch(blur[start:end])
        result.update(
            kind="smooth",
            smooth={
                "band_y": [start, end],
                "font_px_range": [max(3, int(height * 0.55)), int(np.ceil(height * 1.8))],
                "pitch_px": pitch,
                "pitch_score": score,
                "spectral_seeds": _spectral_candidates(blur[start:end]),
            },
        )
        if pitch is None:
            result["warnings"].append("No reliable horizontal repeat distance.")
    return result
