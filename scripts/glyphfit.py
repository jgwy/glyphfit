#!/usr/bin/env python3
"""GlyphFit: local, evidence-based comparison of obscured screenshot text."""

from __future__ import annotations

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import platform
import string
import sys

try:
    import numpy as np
    import PIL
    from PIL import features
    from gf_anchor import anchor
    from gf_model import Model, Observation, image_luma, line_mask, models
    from gf_probe import probe
    from gf_report import make_report
    from gf_search import alphabet_gb, decode, fit
except ImportError as error:
    raise SystemExit(f"{error}. Install the dependencies in requirements.txt.") from error


def runtime():
    result = {
        "python": platform.python_version(),
        "platform": platform.system(),
        "numpy": np.__version__,
        "pillow": PIL.__version__,
        "pillow_freetype": features.version_module("freetype2"),
    }
    try:
        import freetype

        result["optional_freetype"] = ".".join(str(n) for n in freetype.version())
    except (ImportError, RuntimeError, OSError, AttributeError):
        result["optional_freetype"] = None
    for package in ("wordfreq", "freetype-py", "fonttools"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    return result


def decode_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def output(path, text):
    if path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(text)
    else:
        sys.stdout.write(text)


def config(args):
    raw = decode_json(args.model)
    if not isinstance(raw, dict):
        raise ValueError("Expected a model object in JSON.")
    if args.font:
        raw["font"] = args.font
    if raw.get("font") and raw.get("engine", "pillow") != "coretext":
        base = Path.cwd() if args.font else Path(args.model).resolve().parent
        raw["font"] = str((base / Path(raw["font"]).expanduser()).resolve())
    if "font" in raw.get("sweep", {}):
        raise ValueError("Select one --font at a time to compare renderers.")
    return raw


def slots_for(args):
    if args.slots and args.length is not None:
        raise ValueError("--slots already gives the length.")
    if not args.slots and (not args.length or args.length < 1):
        raise ValueError("Specify --length or a JSON --slots file.")
    if args.alphabet_file:
        chars = "".join(Path(args.alphabet_file).read_text(encoding="utf-8-sig").splitlines())
    elif args.alphabet:
        chars = args.alphabet
    elif args.common_zh is not None:
        from gf_words import common_zh

        chars = common_zh(args.common_zh)
    elif args.charset == "gb2312":
        chars = alphabet_gb() + "，。？！、："
    elif args.charset == "digits":
        chars = string.digits
    elif args.charset == "latin":
        chars = string.ascii_letters + " "
    else:
        chars = None
    if args.slots:
        slots = decode_json(args.slots)
        if not isinstance(slots, list):
            raise ValueError("Expected a JSON array for --slots.")
        return [chars if option is None else option for option in slots]
    if not chars:
        raise ValueError("Supply --alphabet, --alphabet-file, --common-zh or --charset.")
    return [chars] * args.length


def summarize(obs, rows, extra=None, top=5):
    status = "ranked"
    warnings = []
    baseline = np.sqrt(np.mean((obs.values[obs.valid] - obs.m.bg) ** 2))
    if obs.contrast <= 3 or rows[0]["rmse"] >= baseline:
        status = "insufficient_signal"
        warnings.append("Flat observations or no improvement over blank. Do not infer text.")
    elif len(rows) == 1:
        status = "single_candidate"
        warnings.append("Only one line was scored. Compare plausible substitutions.")
    elif abs(rows[0]["rmse"] - rows[1]["rmse"]) < 1e-6:
        status = "tie"
        warnings.append("At least two tested strings have equal scores.")
    if rows[0]["clipped"]:
        warnings.append("The predicted advance extends beyond the crop. Check partial glyphs.")
    ties = sum(abs(r["rmse"] - rows[0]["rmse"]) < 1e-6 for r in rows)
    if ties > top:
        warnings.append(
            f"{ties} scored lines tie at the top. Increase --top and check equivalent_glyphs."
        )
    extra = extra or {}
    if any(slot["indistinguishable"] > 1 for slot in extra.get("positions", [])):
        warnings.append(
            "Some glyphs have identical search samples. Inspect positions and alternatives."
        )
    if extra.get("models_tried", 0) > 1:
        warnings.append("Sweep selected on this crop. Recheck the frozen model on independent anchors.")
    if "beam" in extra:
        warnings.append("Beam search is approximate. Check wider beams, spellings and layout variants.")
    if obs.m.engine == "coretext" and obs.m.font not in ("", "system"):
        warnings.append("CoreText may substitute a different face. Check a known glyph.")
    return {
        "status": status,
        "warnings": warnings,
        "runtime": runtime(),
        "model": obs.m.export(),
        "crop_wh": list(obs.shape[::-1]),
        "contrast": obs.contrast,
        "blank_rmse": float(baseline),
        "top_ties": ties,
        "ranking": rows[:top],
        **extra,
    }


def measure(args):
    model = Model.parse(
        dict(
            mode="clear",
            size=args.size,
            scale=args.scale,
            engine=args.engine,
            flags=args.flags,
            index=args.index,
            font=args.font,
            x=0,
            baseline=0,
        )
    )
    em = int(np.ceil(model.size * model.scale))
    if not 1 <= em <= 512 or not 1 <= len(args.text) <= 128:
        raise ValueError("Measure a short sample (1–128 characters, 1–512 px per em).")
    width = (2 * len(args.text) + 2) * em
    if width * 3 * em > 16000000:
        raise ValueError("Shorten the sample or reduce the size.")
    mask, origins, advance = line_mask(model, args.text, width, 3 * em, em, 2 * em)
    ys, xs = np.nonzero(mask > 0)
    box = (
        None
        if not len(xs)
        else [
            int(xs.min() - em),
            int(ys.min() - 2 * em),
            int(xs.max() - em + 1),
            int(ys.max() - 2 * em + 1),
        ]
    )
    answer = {
        "advance": advance,
        "ink_box_relative_to_baseline": box,
        "runtime": runtime(),
        "engine": model.engine,
    }
    if origins:
        answer["glyph_x"] = [v - em for v in origins]
        answer["glyph_steps"] = np.diff(answer["glyph_x"] + [advance]).tolist()
    else:
        from gf_model import pillow_font

        font, _ = pillow_font(model.font, model.size * model.scale, model.index)
        answer["prefix_steps"] = np.diff(
            [0] + [font.getlength(args.text[:k]) for k in range(1, len(args.text) + 1)]
        ).tolist()
    return answer


def solve(args):
    if args.command == "doctor":
        return runtime()
    if args.command == "measure":
        return measure(args)
    if args.command == "demo":
        from gf_demo import generate

        return generate(Path(args.directory), args.font)
    gray = image_luma(args.image, args.roi)
    if args.command == "probe":
        return probe(gray, args.min_period, args.max_period)
    if args.command == "anchor":
        ref = image_luma(args.reference, args.ref_roi)
        return anchor(gray, ref, args.block, args.phase, args.ignore, args.gammas, args.top)
    raw = config(args)
    if args.command == "fit":
        texts = args.text or []
        if args.candidates:
            lines = Path(args.candidates).read_text(encoding="utf-8-sig").splitlines()
            texts += [line for line in lines if line]
        obs, rows, info = fit(gray, raw, texts, args.top)
    else:
        from gf_words import frequencies, word_list

        words = word_list(args.lexicon) if args.lexicon else None
        if args.wordfreq:
            words = frequencies(args.wordfreq)
        slots = slots_for(args)
        trials = []
        winner = None
        for m in models(raw):
            candidate = Observation(gray, m)
            if candidate.contrast <= 3:
                continue
            options, meta = decode(
                candidate,
                slots,
                beam=args.beam,
                noise=args.noise,
                stride=args.stride,
                alternatives=args.alternatives,
                words=words,
                slack=args.slack,
            )
            trials.append({"model": m.export(), **options[0]})
            if winner is None or options[0]["rmse"] < winner[1][0]["rmse"]:
                winner = candidate, options, meta
        if winner is None:
            return {
                "status": "insufficient_signal",
                "ranking": [],
                "warnings": ["Flat measurements. Try a larger crop with visible variation."],
            }
        obs, rows, info = winner
        if len(trials) > 1:
            info["models_tried"] = len(trials)
            info["sweep_leaders"] = sorted(trials, key=lambda item: item["rmse"])
    result = summarize(obs, rows, info, args.top)
    if args.save_model:
        output(args.save_model, dumps(obs.m.export(private=True)))
    if args.report:
        output(args.report, make_report(obs, result))
    return result


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", help="new local JSON file (default stdout)")
    commands.add_parser("doctor", parents=[common], help="show runtime versions, including FreeType")
    demo = commands.add_parser("demo", parents=[common], help="build and solve synthetic cases")
    demo.add_argument("directory", help="new or empty directory")
    demo.add_argument("--font", help="local CJK font file to run a Chinese demo")

    metric = commands.add_parser("measure", parents=[common], help="measure a public font test string")
    metric.add_argument("--text", default="KITE 27")
    metric.add_argument("--engine", choices=("pillow", "coretext", "freetype"), default="pillow")
    metric.add_argument("--font", default="")
    metric.add_argument("--size", required=True, type=float)
    metric.add_argument("--scale", default=1.0, type=float)
    metric.add_argument("--index", default=0, type=int)
    metric.add_argument("--flags", type=int)

    source = argparse.ArgumentParser(add_help=False, parents=[common])
    source.add_argument("image", help="local image file")
    source.add_argument(
        "--roi",
        nargs=4,
        type=int,
        metavar=("L", "T", "R", "B"),
        help="display crop after EXIF orientation, right/bottom exclusive",
    )
    scan = commands.add_parser("probe", parents=[source], help="estimate grid or text band")
    scan.add_argument("--min-period", type=int, default=3)
    scan.add_argument("--max-period", type=int, default=48)

    scored = argparse.ArgumentParser(add_help=False, parents=[source])
    scored.add_argument("--top", type=int, default=5)
    cal = commands.add_parser(
        "anchor", parents=[scored], help="infer the sampling rule on known pixels"
    )
    cal.add_argument("reference", help="matching clear reference image")
    cal.add_argument("--ref-roi", type=int, nargs=4, metavar=("L", "T", "R", "B"))
    cal.add_argument("--block", required=True, nargs=2, type=int, metavar=("W", "H"))
    cal.add_argument("--phase", nargs=2, type=int, default=(0, 0), metavar=("X", "Y"))
    cal.add_argument("--ignore", nargs=4, type=int, action="append", default=[])
    cal.add_argument("--gammas", nargs="+", type=float, default=[1.0])

    modeled = argparse.ArgumentParser(add_help=False, parents=[scored])
    modeled.add_argument("--model", required=True, help="local JSON settings")
    modeled.add_argument("--font", help="override font path or CoreText face")
    modeled.add_argument(
        "--report", help="new offline HTML report containing the text and measurements"
    )
    modeled.add_argument(
        "--save-model", help="new JSON with frozen parameters, including local font path"
    )
    cmp = commands.add_parser("fit", parents=[modeled], help="compare lines or calibrate parameters")
    cmp.add_argument(
        "--text", action="append", help="repeat for public examples, prefer a file for private text"
    )
    cmp.add_argument("--candidates", help="UTF-8 file with one hypothesis per line")
    dec = commands.add_parser("decode", parents=[modeled], help="search glyphs without whole phrases")
    dec.add_argument(
        "--length", type=int, help="number of code points including spaces and punctuation"
    )
    dec.add_argument("--slots", help="JSON character sets, null uses the shared alphabet")
    group = dec.add_mutually_exclusive_group()
    group.add_argument(
        "--common-zh", type=int, help="N common Han characters plus punctuation (wordfreq)"
    )
    vocab = dec.add_mutually_exclusive_group()
    vocab.add_argument("--wordfreq", choices=("zh", "en"), help="also suggest language-based readings")
    vocab.add_argument("--lexicon", help="local UTF-8 words, optional tab-separated weights")
    dec.add_argument("--slack", type=float, default=0.35, help="proportional word rerank RMSE window")
    group.add_argument("--alphabet", help="allowed characters, including literal spaces")
    group.add_argument("--alphabet-file", help="UTF-8 characters, line breaks discarded")
    group.add_argument("--charset", choices=("gb2312", "latin", "digits"))
    dec.add_argument("--beam", type=int, default=64)
    dec.add_argument(
        "--noise", type=float, default=2.0, help="fixed-slot search noise scale in gray levels"
    )
    dec.add_argument("--stride", type=int, default=0, help="smooth search stride, 0 for auto")
    dec.add_argument("--alternatives", type=int, default=12)
    args = parser.parse_args()
    if getattr(args, "top", 1) < 1:
        parser.error("--top must be positive")
    try:
        result = solve(args)
        output(args.out, dumps(result))
    except FileExistsError as exc:
        parser.error(f"Choose a new path. Output already exists: {exc.filename}")
    except (ValueError, TypeError, OSError, RuntimeError, OverflowError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    cli()
