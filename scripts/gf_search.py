"""Search complete lines, fixed positions with overlapping blur, or variable advances."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from gf_model import Observation, blur, inverse_levels, line_mask, models


def choose(values, count):
    """Stable tie order matters when a coarse grid collapses many glyphs."""
    flat = values.ravel()
    if count >= len(flat):
        return np.argsort(flat, kind="stable")
    threshold = np.partition(flat, count - 1)[count - 1]
    better = np.flatnonzero(flat < threshold)
    tied = np.flatnonzero(flat == threshold)
    return np.r_[better[np.argsort(flat[better], kind="stable")], tied[: count - len(better)]]


def rank(obs, texts):
    rows = [obs.score(t) for t in dict.fromkeys(texts)]
    if not rows:
        raise ValueError("No non-empty candidate lines.")
    return sorted(rows, key=lambda row: row["rmse"])


def fit(gray, settings, texts, top):
    """Return a global best model plus a comparison on that frozen geometry."""
    texts = list(dict.fromkeys(texts))
    if not texts:
        raise ValueError("Supply candidates or known reference text.")
    best, winners = None, []
    n = 0
    for m in models(settings):
        o = Observation(gray, m)
        n += 1
        result = rank(o, texts)
        leader = result[0]
        k = leader["rmse"]
        if best is None or k < best[0]:
            best = (k, o, result)
        winners.append({"model": m.export(), **leader})
        winners.sort(key=lambda r: r["rmse"])
        del winners[top:]
    _, obs, rows = best
    return obs, rows, {"models_tried": n, "candidates_tried": len(texts), "sweep_leaders": winners}


def alphabet_gb():
    return "".join(
        bytes((high, low)).decode("gb2312", "ignore")
        for high in range(176, 248)
        for low in range(161, 255)
    )


def clean_slots(slots):
    if not isinstance(slots, list) or not slots or not all(isinstance(s, str) and s for s in slots):
        raise ValueError("slots must be a non-empty JSON array of non-empty strings.")
    if any(any(c in s for c in "\n\r\0") for s in slots):
        raise ValueError("Line breaks and NULs are invalid within slots.")
    return ["".join(dict.fromkeys(chars)) for chars in slots]


@dataclass
class Field:
    chars: str
    columns: slice
    values: np.ndarray
    mean: np.ndarray
    var: np.ndarray


class Lattice:
    """Project glyphs on a compact observation grid, retaining cross-slot overlap.

    The prefix search marginalizes unseen glyphs by their first two moments.
    Order is only an approximation. The final score always uses the full renderer.
    """

    def __init__(self, obs, slots, stride=0):
        m = obs.m
        steps = m.spacing(len(slots))
        if not steps:
            raise ValueError("Fixed-position search requires pitch or steps.")
        if stride < 0 or (m.grid and stride > 1):
            raise ValueError("stride applies only to smooth images and must be non-negative.")
        self.obs = obs
        if not stride:
            stride = max(1, int(min(m.sigma) / 2)) if m.mode in ("gaussian", "box3") else 1
        self.stride = stride
        h, w = obs.shape
        self.ys = np.arange(min(stride // 2, h - 1), h, stride)
        self.xs = np.arange(min(stride // 2, w - 1), w, stride)
        self.fields = []
        self.cache = {}
        self.cache_size = 0
        pick = np.s_[:, :] if m.grid else np.ix_(self.ys, self.xs)
        self.target = inverse_levels(obs.values[pick], m)
        self.live = obs.valid[pick]
        if not self.live.any():
            raise ValueError("No observations at this stride. Use --stride 1.")
        self.mean, self.var = np.zeros_like(self.target), np.zeros_like(self.target)
        x = m.x
        for chars, step in zip(slots, steps):
            sl, bank = self.templates(x, chars)
            ave = bank.mean(axis=0, dtype=np.float64)
            var = bank.var(axis=0, dtype=np.float64)
            self.fields.append(Field(chars, sl, bank, ave, var))
            self.mean[:, sl] += ave
            self.var[:, sl] += var
            x += step
        self.cache.clear()

    def templates(self, x, chars):
        """Tight horizontal atlas, indexed by phase so repeated positions reuse work."""
        o = self.obs
        m = o.m
        h, w = o.shape
        pad = m.padding
        em = m.size * m.scale
        extra = math.ceil(0.35 * em) + 1
        left = math.floor(x) - extra - pad
        span = math.ceil(1.5 * em) + extra + 2 * pad + 2
        right = left + span
        if m.grid:
            xx = np.flatnonzero((o.x1 > left) & (o.x0 < right))
        else:
            xx = np.flatnonzero((self.xs >= left) & (self.xs < right))
        if not xx.size:
            raise ValueError("A slot lies outside the crop. Reduce the length or adjust x.")
        sl = slice(int(xx[0]), int(xx[-1]) + 1)
        origin = round(x - left, 8)
        if m.grid:
            offsets = tuple(o.x0[sl] - left), tuple(o.x1[sl] - left)
        else:
            offsets = tuple(self.xs[sl] - left)
        key = (chars, origin, offsets)
        if key in self.cache:
            return sl, self.cache[key]
        raw_key = (chars, origin, None)
        atlas = self.cache.get(raw_key)
        shape = (len(chars), h + 2 * pad, span)
        keep = atlas is None and np.prod(shape) * 4 < 80_000_000 - self.cache_size
        if keep:
            atlas = np.empty(shape, dtype=np.float32)
        values = np.empty((len(chars), len(self.target), len(xx)), dtype=np.float32)
        batch = max(1, min(256, 4_000_000 // ((h + 2 * pad) * span)))
        for first in range(0, len(chars), batch):
            r = slice(first, min(first + batch, len(chars)))
            if keep or atlas is None:
                part = np.stack(
                    [line_mask(m, c, span, h + 2 * pad, origin, m.baseline + pad)[0] for c in chars[r]]
                )
                part = blur(part**m.ink_power, m)
                if keep:
                    atlas[r] = part
            else:
                part = atlas[r]
            if m.mode == "sample":
                taps = o.x0[sl] + m.tap[0] - left
                mask = (0 <= taps) & (taps < span)
                val = part[:, (o.y0 + m.tap[1])[:, None], taps.clip(0, span - 1)]
                val[:, :, ~mask] = 0
            elif m.mode == "mean":
                sums = np.pad(part.cumsum(1, dtype=np.float64).cumsum(2), ((0, 0), (1, 0), (1, 0)))
                bands = sums[:, o.y1] - sums[:, o.y0]
                hi, lo = [(axis[sl] - left).clip(0, span) for axis in (o.x1, o.x0)]
                val = (bands[:, :, hi] - bands[:, :, lo]) / o.area[:, sl]
            else:
                val = part[:, (self.ys + pad)[:, None], self.xs[sl] - left]
            values[r] = val
        if keep:
            self.cache[raw_key] = atlas
            self.cache_size += atlas.nbytes
        if self.cache_size + values.nbytes < 110_000_000:
            self.cache[key] = values
            self.cache_size += values.nbytes
        return sl, values

    def solve(self, beam, noise):
        """Track differences against the full line, swapping a prior for one glyph."""
        residual = (self.mean - self.target)[None, :, :]
        var = self.var.copy()
        floor = (noise / abs(self.obs.m.bg - self.obs.m.fg)) ** 2
        costs = np.array([np.sum(self.live * residual[0] ** 2 / (floor + var))])
        words = [""]
        for field in self.fields:
            s = field.columns
            valid = self.live[:, s]
            before = residual[:, :, s]
            old = (before**2 * valid / (floor + var[:, s])).sum((1, 2))
            var[:, s] = np.maximum(0, var[:, s] - field.var)
            weight = valid / (floor + var[:, s])
            base = before - field.mean
            bank = field.values.reshape(len(field.chars), -1)
            a = (base * weight).reshape(len(words), -1)
            cross = 2 * (a @ bank.T)
            quad = np.einsum("ij,ij,j->i", bank, bank, weight.ravel(), dtype=np.float64)
            prefix = costs - old + (base**2 * weight).sum((1, 2))
            cand = prefix[:, None] + cross + quad[None, :]
            pick = choose(cand, beam)
            parents, choices = np.unravel_index(pick, cand.shape)
            residual = residual[parents].copy()
            residual[:, :, s] = base[parents] + field.values[choices]
            costs = cand[parents, choices]
            words = [words[i] + field.chars[j] for i, j in zip(parents, choices)]
        return words

    def local_errors(self, text, noise):
        m = self.obs.m
        base = self.target.copy()
        for c, f in zip(text, self.fields):
            base[:, f.columns] -= f.values[f.chars.index(c)]
        result = []
        for c, f in zip(text, self.fields):
            target = base[:, f.columns] + f.values[f.chars.index(c)]
            residual = f.values - target
            err = residual[:, self.live[:, f.columns]]
            result.append((err**2).sum(1) * 0.5 * ((m.bg - m.fg) / noise) ** 2)
        return result

    def substitutions(self, best, count):
        """Local alternatives with the other slots fixed. Preserve exact collisions."""
        residual = -self.target.copy()
        for c, f in zip(best, self.fields):
            residual[:, f.columns] += f.values[f.chars.index(c)]
        result = []
        for i, (c, f) in enumerate(zip(best, self.fields)):
            s = f.columns
            view = self.live[:, s]
            base = f.values[f.chars.index(c)]
            deviations = f.values - base
            errors = (residual[:, s] + deviations)[:, view]
            units = abs(self.obs.m.bg - self.obs.m.fg)
            if view.any():
                rms = np.sqrt(np.mean(errors**2, axis=1)) * units
                order = choose(rms, count)
                matches = np.flatnonzero(np.max(abs(deviations[:, view]), axis=1) < 1e-6)
            else:
                order = []
                matches = range(len(f.chars))
            result.append(
                {
                    "index": i,
                    "glyph": c,
                    "indistinguishable": len(matches),
                    "equivalent_glyphs": "".join(f.chars[j] for j in matches),
                    "options": [f.chars[j] for j in order],
                }
            )
        return result


def variable_beam(obs, slots, beam):
    """Score measured prefixes using actual shaping and rescore completed lines."""
    m = obs.m
    target = inverse_levels(obs.values, m)
    columns = obs.x1 if m.grid else np.arange(obs.shape[1]) + 1
    prefixes = [""]
    for index, chars in enumerate(slots):
        if index == len(slots) - 1:
            return [start + c for start in prefixes for c in chars]
        candidates = []
        for prefix in prefixes:
            for c in chars:
                word = prefix + c
                mask, advance = _natural(m, word, obs.shape)
                end = m.x + advance
                known = columns <= end - m.padding
                boundary = (columns <= end) & ~known
                if m.grid:
                    boundary |= (obs.x0 < end) & (obs.x1 > end)
                weight = (known | boundary) & obs.valid
                diff = obs.project(mask) - target
                diff[:, boundary] = np.maximum(diff[:, boundary], 0)
                cost = np.sum(diff**2 * weight) / max(1, weight.sum())
                candidates.append((cost, word))
        candidates.sort(key=lambda pair: pair[0])
        prefixes = [word for _, word in candidates[:beam]]
    return prefixes


def _natural(m, text, shape):
    h, w = shape
    p = m.padding
    ink, _, advance = line_mask(m, text, w + 2 * p, h + 2 * p, m.x + p, m.baseline + p)
    return ink.astype(np.float64) ** m.ink_power, advance


def decode(obs, slots, beam=64, noise=2.0, stride=0, alternatives=12, words=None, slack=0.35):
    slots = clean_slots(slots)
    if beam < 1 or not math.isfinite(noise) or noise <= 0 or alternatives < 1:
        raise ValueError("Use positive beam, noise and alternatives.")
    if obs.m.pitch is None and not obs.m.steps:
        candidates = variable_beam(obs, slots, beam)
        rows = rank(obs, candidates)
        meta = {"search": "proportional", "beam": beam}
        if words:
            from gf_words import word_choices

            meta["language_candidates"] = word_choices(rows, words, slack)
        return rows, meta
    lattice = Lattice(obs, slots, stride)
    contextual = None
    if obs.m.mode in ("box3", "gaussian"):
        from gf_context import condition

        contextual = condition(lattice, noise)
    texts = lattice.solve(beam, noise)
    if contextual is not None:
        texts.append("".join(f.chars[int(np.argmin(e))] for f, e in zip(lattice.fields, contextual)))
    rows = rank(obs, texts)
    meta = {}
    if contextual is not None:
        meta["context_candidate"] = obs.score(texts[-1])
    if words:
        from gf_words import lexical_paths

        local = contextual if contextual is not None else lattice.local_errors(rows[0]["text"], noise)
        suggestions = lexical_paths(slots, local, words)
        meta["language_candidates"] = rank(obs, suggestions)
    return rows, {
        **meta,
        "search": "fixed",
        "beam": beam,
        "stride": lattice.stride,
        "positions": lattice.substitutions(rows[0]["text"], alternatives),
    }
