"""Standalone, script-free evidence report for a single local crop."""

from __future__ import annotations

import base64
import html
import io
import json

from PIL import Image
import numpy as np


def _plot(values):
    """Encode grayscale measurements as a new, metadata-free array plot."""
    pixels = np.rint(np.nan_to_num(values, nan=212)).clip(0, 255).astype(np.uint8)
    image = Image.fromarray(pixels)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def make_report(obs, summary):
    esc = html.escape
    observed = obs.expand(obs.values)
    figures = []
    rows = list(summary["ranking"])
    labels = {r["text"] for r in summary.get("language_candidates", [])}
    present = {r["text"] for r in rows}
    for item in summary.get("language_candidates", []):
        if item["text"] not in present:
            rows.append(item)
    for n, row in enumerate(rows):
        pred, clean, _ = obs.render(row["text"])
        diff = np.abs(pred - obs.values)
        label = esc(row["text"])
        tag = " · 词表建议 / Lexicon" if row["text"] in labels else ""
        figures.append(f"""
        <details {"open" if n == 0 else ""}>
        <summary><span>{n + 1:02d}　<code>{label}</code>{tag}</span>
        <b>RMSE {row["rmse"]:.3f}</b></summary>
        <div class="pair"><p>观测值 · Observed</p><img alt="Observed" src="{_plot(observed)}"></div>
        <div class="pair"><p>正向模拟 · Simulated</p><img alt="Simulation" src="{_plot(obs.expand(pred))}"></div>
        <div class="pair"><p>排版候选 · Candidate</p><img alt="Typeset candidate" src="{_plot(clean)}"></div>
        <div class="pair"><p>绝对误差 × 5 · Error</p><img alt="Absolute error times five" src="{_plot(obs.expand(diff * 5))}"></div>
        <footer>MAE {row["mae"]:.3f}　·　Max {row["max_error"]:.3f}　·　Advance {row["advance"]:.2f} px
        {"　·　超出裁切范围 / Clipped" if row["clipped"] else ""}</footer>
        </details>""")
    notes = "".join(f"<li>{esc(t)}</li>" for t in summary["warnings"])
    collisions = "　".join(
        f"{r['index'] + 1} ({r['indistinguishable']}) "
        + esc(r["equivalent_glyphs"][:30].replace(" ", "␣"))
        + ("…" if r["indistinguishable"] > 30 else "")
        for r in summary.get("positions", [])
        if r["indistinguishable"] > 1
    )
    if collisions:
        notes += f"<li>等效字形所在位置及数量 · Position (count)　{collisions}</li>"
    recorded = {"model": summary["model"], "runtime": summary["runtime"]}
    config = esc(json.dumps(recorded, ensure_ascii=False, indent=2))
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>GlyphFit · 文字候选对照</title>
<style>
*{{box-sizing:border-box}} body{{background:#f2f6f3;color:#143633;margin:auto;max-width:960px;padding:25px 16px;font:15px/1.6 system-ui,sans-serif}}
h1{{font-size:26px;margin:0}} p,footer{{color:#435f59;font-size:13px}} details{{background:white;border:1px solid #dae4df;padding:15px 18px;border-radius:12px;margin:12px 0}}
summary{{cursor:pointer;padding:3px 0}} b{{float:right;color:#00695b;font-variant-numeric:tabular-nums}} code{{font:600 18px system-ui;white-space:pre-wrap;overflow-wrap:anywhere}} summary:after{{content:"";display:block;clear:both}}
.pair{{display:grid;grid-template-columns:150px 1fr;align-items:center;margin:8px 0}} img{{display:block;width:100%;image-rendering:pixelated;max-height:400px;object-fit:contain}} pre{{white-space:pre-wrap;overflow-wrap:anywhere}} li{{font-size:14px}}
@media(max-width:600px){{.pair{{display:block}}p{{margin:6px 0}}b{{float:none;display:block}}}}
</style><main>
<h1>GlyphFit　<span style="font-size:19px">文字候选比对</span></h1>
<p>{esc(summary["status"])}　·　{obs.count} observations　·　{esc(obs.m.mode)}　·　{esc(obs.m.engine)}</p>
<p>每个候选使用同一套参数。方格观测取格内中值，浅灰遮罩区不参与评分。误差越小，当前模拟越贴近输入。</p>
<p>Scores use one fixed model. Grid values are cell medians. Masked regions are excluded. Ranking is conditional on the candidates tested.</p>
<ul>{notes}</ul>{"".join(figures)}
<details><summary>参数与环境 · Parameters and runtime</summary><pre>{config}</pre></details>
<p>报告含文字和图像观测，请留在本地。 · Contains text and pixel data. Keep this report private.</p>
</main></html>"""
