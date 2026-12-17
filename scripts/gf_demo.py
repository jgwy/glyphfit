"""Generate original synthetic strips using an encoder independent of the search."""

from __future__ import annotations

import json
from pathlib import Path
import string

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from gf_anchor import anchor
from gf_model import Model, Observation
from gf_probe import probe
from gf_search import decode


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def generate(directory, font=None):
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Choose an empty demo directory.")
    directory.mkdir(parents=True, exist_ok=True)
    if font:
        truth = "纸船飘过石桥"
        alphabet = "风雪草纸花云飘漂叶木绿桥水雨河石天门山月星过越岛树舟船林灯春小蓝"
        face = ImageFont.truetype(font, 36)
    else:
        truth = "PAPER KITE"
        alphabet = string.ascii_uppercase + " "
        face = ImageFont.load_default(size=36)
    pitch = 36
    w, h = pitch * len(truth) + 24, 60
    clean = Image.new("L", (w, h), 244)
    painter = ImageDraw.Draw(clean)
    for j, c in enumerate(truth):
        painter.text((12 + pitch * j, 42), c, font=face, fill=18, anchor="ls")
    clear = np.asarray(clean)
    clean.save(directory / "clear.png")
    options = (
        ["纸船飘过石桥", "纸船漂过石桥", "纸船飘过木桥"]
        if font
        else ["PAPER KITE", "PAPER KITS", "PAPER SITE"]
    )
    (directory / "lines.txt").write_text("\n".join(options) + "\n", encoding="utf-8")
    (directory / "alphabet.txt").write_text(alphabet + "\n", encoding="utf-8")
    save_json(directory / "slots.json", [alphabet] * len(truth))
    base = dict(size=36, x=12, baseline=42, pitch=pitch, fg=18, bg=244)
    if font:
        base["font"] = str(Path(font).expanduser().resolve())
    report = {"truth": truth, "alphabet_size": len(alphabet), "cases": {}}
    for case in ("mean", "sample", "gaussian", "offset"):
        mode = "sample" if case == "offset" else case
        raw = dict(base, mode=mode)
        if mode == "gaussian":
            raw["sigma"] = 5.25
            blurred = clean.filter(ImageFilter.GaussianBlur(raw["sigma"]))
            image = np.asarray(blurred)
        else:
            p = 6
            raw["block"] = p
            if mode == "sample":
                raw["tap"] = [1, 2] if case == "offset" else [4, 4]
                tx, ty = raw["tap"]
                cell = clear[ty::p, tx::p]
            else:
                cell = np.rint(clear.reshape(h // p, p, w // p, p).mean((1, 3)))
            image = cell.repeat(p, 0).repeat(p, 1).astype(np.uint8)
        Image.fromarray(image).save(directory / f"{case}.png")
        save_json(directory / f"{case}.json", raw)
        obs = Observation(image.astype(float), Model.parse(raw))
        rows, extra = decode(obs, [alphabet] * len(truth), beam=48)
        result = {
            "probe": probe(image)["kind"],
            "best": rows[0]["text"],
            "rmse": round(rows[0]["rmse"], 4),
            "truth_rmse": round(obs.score(truth)["rmse"], 4),
            "truth_in_beam": any(row["text"] == truth for row in rows),
            "ambiguous_slots": [r["index"] for r in extra["positions"] if r["indistinguishable"] > 1],
        }
        if mode != "gaussian":
            verdict = anchor(image, clear, (6, 6))
            result["inferred_rule"] = verdict["leaders"][0]
        report["cases"][case] = result
    sweep = {
        **base,
        "mode": "mean",
        "block": 6,
        "sweep": {"x": [11, 12, 13], "baseline": [41, 42, 43], "size": [34, 36, 38]},
    }
    save_json(directory / "sweep.json", sweep)
    save_json(directory / "summary.json", report)
    return report
