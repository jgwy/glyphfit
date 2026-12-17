"""Estimate the contribution of neighboring glyphs in a blurred line."""

from __future__ import annotations

import math
import numpy as np


def softmax(scores):
    p = np.exp(scores - scores.max())
    return p / p.sum()


def _context_scores(lattice, i, cuts, weights, noise):
    """Integrate out neighboring glyphs using a local Gaussian approximation."""
    m = lattice.obs.m
    tx, ty = lattice.xs, lattice.ys
    spread = m.sigma[0]
    field = lattice.fields[i]
    start, end = field.columns.start, field.columns.stop
    a = max(start, np.searchsorted(tx, cuts[i] - 1.45 * spread))
    b = min(end, np.searchsorted(tx, cuts[i + 1] + 1.45 * spread))
    rows, cols = np.where(lattice.live[:, a:b])
    if not len(rows):
        return np.zeros(len(field.chars))
    # Limit the dense covariance system independently of the final scoring grid.
    if len(rows) > 290:
        if len(rows) <= 580:
            keep = (rows + cols) % 2 == 0
        else:
            step = math.ceil(math.sqrt(len(rows) / 290))
            keep = ((rows % step) == 0) & ((cols % step) == 0)
        if keep.sum() < 8 or keep.sum() > 420:
            keep = np.linspace(0, len(rows) - 1, min(len(rows), 290), dtype=int)
        rows, cols = rows[keep], cols[keep]
    cols = cols + a
    target = lattice.target[rows, cols]
    xy = np.c_[tx[cols], ty[rows]]
    d2 = np.sum((xy[:, None] - xy[None, :]) ** 2, axis=2)
    variance = (noise / abs(m.fg - m.bg)) ** 2
    # White plus short- and long-range correlated errors from rasterization,
    # compression and background drift. These are tuning values in pixel units.
    cov = 0.23 * np.eye(len(rows))
    for strength, radius in ((0.50, 2.4), (0.28, 6.1), (0.12, 10.5)):
        cov += strength * np.exp(-d2 / (2 * radius**2))
    cov *= variance

    for k, neighbor in enumerate(lattice.fields):
        if k == i or neighbor.columns.stop <= a or neighbor.columns.start >= b:
            continue
        use = np.flatnonzero((cols >= neighbor.columns.start) & (cols < neighbor.columns.stop))
        if not len(use):
            continue
        bank = neighbor.values[:, rows[use], cols[use] - neighbor.columns.start]
        visible = bank.max(axis=0) > 1e-4
        use = use[visible]
        if not len(use):
            continue
        bank = bank[:, visible].astype(float)
        p = weights[k]
        mean = p @ bank
        delta = bank - mean
        target[use] -= mean
        cov[np.ix_(use, use)] += (delta.T * p) @ delta

    root = np.linalg.cholesky(cov)
    here = field.values[:, rows, cols - start]
    white = np.linalg.solve(root, (here - target).T)
    return 0.5 * (white**2).sum(axis=0)


def condition(lattice, noise):
    """Two soft updates initialize beam search. No character frequencies enter."""
    m = lattice.obs.m
    fields = lattice.fields
    cuts = m.x + np.r_[0, np.cumsum(m.spacing(len(fields)))]
    weights = [np.full(len(f.chars), 1.0 / len(f.chars)) for f in fields]
    for temperature in (1.5, 1.0):
        scores = [_context_scores(lattice, i, cuts, weights, noise) for i in range(len(fields))]
        weights = [softmax(-s / temperature) for s in scores]
    lattice.mean.fill(0)
    lattice.var.fill(0)
    for f, p in zip(fields, weights):
        f.mean = np.einsum("i,ijk->jk", p, f.values)
        f.var = np.einsum("i,ijk->jk", p, (f.values - f.mean) ** 2)
        lattice.mean[:, f.columns] += f.mean
        lattice.var[:, f.columns] += f.var
    return scores
