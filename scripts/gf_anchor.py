"""Compare sampling hypotheses on an aligned, known calibration patch."""

from __future__ import annotations

import numpy as np

from gf_model import Model, Observation


def anchor(gray, reference, block, phase=(0, 0), ignore=(), gammas=(1.0,), top=5):
    if gray.shape != reference.shape:
        raise ValueError("Match both crops at the same pixel scale and dimensions first.")
    if not gammas:
        raise ValueError("Provide at least one gamma.")
    model = Model.parse(
        dict(mode="mean", block=block, phase=phase, size=1, baseline=0, x=0, ignore=ignore)
    )
    obs = Observation(gray, model)
    if obs.count < 2 or obs.contrast < 3 or np.ptp(reference) < 3:
        raise ValueError("Need at least two usable cells and a non-flat common reference.")
    # Choose a rule on alternating cells. Report the other cells separately.
    active = np.flatnonzero(obs.valid)
    even = np.zeros_like(obs.valid)
    even.flat[active[::2]] = True
    unseen = obs.valid & ~even
    scores = []

    def measure(prediction, **kwargs):
        err = (prediction - obs.values) ** 2
        scores.append(
            dict(
                **kwargs,
                train_rmse=float(np.sqrt(err[even].mean())),
                heldout_rmse=float(np.sqrt(err[unseen].mean())),
                rmse=float(np.sqrt(err[obs.valid].mean())),
            )
        )

    for gamma in dict.fromkeys(gammas):
        if not np.isfinite(gamma) or gamma <= 0:
            raise ValueError("gamma must be positive.")
        v = obs.project((reference / 255.0) ** gamma)
        measure(255 * np.clip(v, 0, 1) ** (1 / gamma), mode="mean", gamma=gamma)
    bx, by = model.block
    for j in range(by):
        for i in range(bx):
            values = reference[np.ix_(obs.y0 + j, obs.x0 + i)]
            measure(values, mode="sample", tap=[i, j])
    scores.sort(key=lambda row: row["train_rmse"])
    by_rule = {key: next(r for r in scores if r["mode"] == key) for key in ("sample", "mean")}
    a, b = scores[:2]
    warnings = ["A constant alignment offset also shifts the apparent sampling tap."]
    if obs.count < 16:
        warnings.append("Few cells. Check another patch before transferring the model.")
    if np.isclose(a["train_rmse"], b["train_rmse"], atol=1e-6):
        warnings.append("Multiple rules tie on the calibration split.")
    if a["heldout_rmse"] > min(r["heldout_rmse"] for r in by_rule.values()) + 1e-6:
        warnings.append("The selected rule loses on held-out cells. Recheck alignment.")
    return {
        "block": model.block,
        "phase": model.phase,
        "train_cells": int(even.sum()),
        "heldout_cells": int(unseen.sum()),
        "by_rule": by_rule,
        "leaders": scores[:top],
        "warnings": warnings,
    }
