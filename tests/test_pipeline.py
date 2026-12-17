"""Synthetic, offline behavior tests for the released skill and its CLI."""

from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import glyphfit
from gf_anchor import anchor
from gf_demo import generate
from gf_model import Model, Observation, image_luma, inverse_levels, models, radiance
from gf_probe import probe
from gf_report import make_report
from gf_search import Lattice, alphabet_gb, decode, fit
from gf_words import lexical_paths, word_choices, word_list


def run(*args):
    with patch.object(sys, "argv", ["glyphfit", *map(str, args)]), redirect_stdout(StringIO()) as out:
        glyphfit.cli()
    return json.loads(out.getvalue())


def model(**fields):
    opt = dict(
        size=28,
        x=7.5,
        baseline=36,
        fg=220,
        bg=27,
        mode="mean",
        pitch=29.5,
        block=[7, 5],
        phase=[3, 2],
        tap=[6, 3],
    )
    return Model.parse({**opt, **fields})


class Operators(unittest.TestCase):
    def test_sample_rectangles_and_phase(self):
        a = np.arange(32 * 80).reshape(32, 80) / (32 * 80)
        o = Observation(a, model(mode="sample"))
        np.testing.assert_allclose(o.project(a), a[5::5, 9::7])
        self.assertTrue(np.isnan(o.expand(o.project(a))[:, 1]).all())

    def test_partial_means_and_mask(self):
        a = np.random.default_rng(7).random((22, 40))
        o = Observation(a, model(partial="clip", ignore=[[0, 0, 2, 1]]))
        p = o.project(a)
        self.assertAlmostEqual(p[0, 0], a[:2, :3].mean())
        self.assertAlmostEqual(p[-1, -1], a[-5:, -2:].mean())
        self.assertEqual(o.count, p.size - 1)
        self.assertTrue(np.isnan(o.expand(p)[:2, :3]).all())

    def test_blinding_and_gamma(self):
        values = np.linspace(0, 1, 100)
        for fg, bg in [(255, 5), (0, 251)]:
            for gamma in [0.75, 1, 1.8]:
                m = model(fg=fg, bg=bg, gamma=gamma)
                np.testing.assert_allclose(inverse_levels(radiance(values, m), m), values, atol=1e-12)
        with self.assertRaises(ValueError):
            Observation(np.zeros((20, 60)), model(ignore=[[0, 0, 60, 20]]))

    def test_unknown_configuration(self):
        for opt in [
            dict(font_size=1),
            dict(block=0),
            dict(tap=[1, 9]),
            dict(mode="sample", partial="clip"),
            dict(steps=[4, 5]),
            dict(gamma=0),
        ]:
            with self.assertRaises(ValueError):
                model(**opt)
        with self.assertRaises(ValueError):
            list(models({"sweep": {"x": []}}))

    def test_lattice_matches_renderer(self):
        a = np.zeros((50, 135))
        for mode in ("mean", "sample", "gaussian", "box3", "clear"):
            with self.subTest(mode=mode):
                m = model(mode=mode, pitch=None, steps=[29.5, 19.5, 29.5, 29], ink_power=0.83)
                o = Observation(a, m)
                lattice = Lattice(o, list("A2BN"), stride=1)
                actual = inverse_levels(o.render("A2BN")[0], m)
                np.testing.assert_allclose(lattice.mean, actual, atol=2e-5)

    def test_anchor_after_crop(self):
        rng = np.random.default_rng(22)
        ref = rng.integers(0, 256, (84, 160), dtype=np.uint8)
        sampled = ref[2::7, 5::8].repeat(7, 0).repeat(8, 1)
        roi = np.s_[4:78, 13:156]
        result = anchor(sampled[roi], ref[roi], (8, 7), (3, 3))
        best = result["leaders"][0]
        self.assertEqual(best["mode"], "sample")
        self.assertEqual(best["tap"], [5, 2])
        self.assertEqual(best["heldout_rmse"], 0)

    def test_blank_and_missing_glyphs(self):
        o = Observation(np.full((40, 130), 27.0), model())
        result = glyphfit.summarize(o, [o.score("Maybe")])
        self.assertEqual(result["status"], "insufficient_signal")
        with self.assertRaisesRegex(ValueError, "missing"):
            o.score("风")
        with self.assertRaises(ValueError):
            anchor(np.zeros((16, 16)), np.zeros((12, 16)), [4, 4])

    def test_mixed_alphabet(self):
        self.assertEqual(len(alphabet_gb()), 6763)
        self.assertIn("风", alphabet_gb())
        m = model(steps=[30, 16, 30], pitch=None, partial="clip")
        source = Observation(np.zeros((51, 106)), m)
        gray = source.expand(source.render("B2G")[0])
        rows, meta = decode(Observation(gray, m), ["ABC", "123", "GEF"])
        self.assertEqual(rows[0]["text"], "B2G")
        self.assertEqual(meta["search"], "fixed")

    def test_proportional(self):
        m = model(pitch=None, partial="clip")
        obs = Observation(np.zeros((47, 120)), m)
        g = obs.expand(obs.render("PEAR")[0])
        rows, meta = decode(Observation(g, m), ["ABERPLS"] * 4, beam=14)
        self.assertEqual(rows[0]["text"], "PEAR")
        self.assertEqual(meta["search"], "proportional")

    def test_language_proposes_but_closeness_is_explicit(self):
        words = {"云海": 1.0, "水手": 0.001}
        options = list(lexical_paths(["云水", "海手"], [np.zeros(2)] * 2, words))
        self.assertEqual(options[0], "云海")
        rows = [{"text": "water", "rmse": 1.2}, {"text": "wine", "rmse": 1.3}]
        self.assertEqual(word_choices(rows, {"water": 1, "wine": 9}, 0.01), rows[:1])
        self.assertEqual(word_choices(rows, {"water": 1, "wine": 9}, 0.2)[0], rows[1])

    def test_report_escapes_untrusted_text_and_excludes_local_path(self):
        o = Observation(np.zeros((50, 470)), model())
        summary = glyphfit.summarize(o, [o.score("<script>")])
        page = make_report(o, summary)
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertEqual(replace(o.m, font="private/local.ttf").export()["font"], "local.ttf")


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.report = generate(cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_independent_synthesis(self):
        for kind in ("mean", "gaussian", "sample"):
            result = self.report["cases"][kind]
            self.assertAlmostEqual(result["rmse"], result["truth_rmse"], delta=0.05)
            self.assertEqual(result["probe"], "smooth" if kind == "gaussian" else "grid")
        self.assertEqual(self.report["cases"]["mean"]["inferred_rule"]["mode"], "mean")
        self.assertEqual(self.report["cases"]["sample"]["inferred_rule"]["tap"], [4, 4])

    def test_cli_fit_freeze_decode_report(self):
        p = self.base
        result = run(
            "fit",
            p / "mean.png",
            "--model",
            p / "sweep.json",
            "--candidates",
            p / "lines.txt",
            "--save-model",
            p / "frozen.json",
        )
        self.assertEqual(result["models_tried"], 27)
        self.assertEqual(result["ranking"][0]["text"], self.report["truth"])
        winner = run(
            "decode",
            p / "mean.png",
            "--model",
            p / "frozen.json",
            "--slots",
            p / "slots.json",
            "--report",
            p / "compare.html",
        )
        self.assertEqual(winner["ranking"][0]["text"], self.report["truth"])
        self.assertTrue((p / "compare.html").is_file())
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            run("doctor", "--out", p / "compare.html")

    def test_empty_evidence_abstains(self):
        p = self.base
        Image.new("L", (180, 60), 235).save(p / "flat.png")
        data = run(
            "decode", p / "flat.png", "--model", p / "mean.json", "--length", "3", "--charset", "digits"
        )
        self.assertEqual(data["ranking"], [])
        self.assertEqual(data["status"], "insufficient_signal")

    def test_collisions_exposed_even_with_top_one(self):
        m = model(mode="sample", block=12, phase=0, tap=0, x=6, pitch=36)
        o = Observation(np.zeros((60, 120)), m)
        gray = o.expand(o.render("LIT")[0])
        o = Observation(gray, m)
        alphabet = ["ABCDEFGHIJKLMNOPQRSTUVWXYZ "] * 3
        rows, meta = decode(o, alphabet, beam=32, alternatives=1)
        summary = glyphfit.summarize(o, rows, meta, top=1)
        self.assertGreater(summary["top_ties"], 1)
        self.assertTrue(any(p["indistinguishable"] > 1 for p in meta["positions"]))
        for p in meta["positions"]:
            self.assertIn(p["glyph"], p["equivalent_glyphs"])

    def test_multimodel_and_ranked_prior(self):
        p = self.base
        data = json.loads((p / "gaussian.json").read_text())
        data["sweep"] = {"sigma": [2.5, 5.25]}
        (p / "multiple.json").write_text(json.dumps(data))
        (p / "vocab.txt").write_text("PAPER\t2\nKITE\n")
        self.assertEqual(word_list(p / "vocab.txt")["PAPER"], 2.0)
        res = run(
            "decode",
            p / "gaussian.png",
            "--model",
            p / "multiple.json",
            "--slots",
            p / "slots.json",
            "--lexicon",
            p / "vocab.txt",
        )
        self.assertEqual(res["model"]["sigma"][0], 5.25)
        self.assertEqual(res["ranking"][0]["text"], self.report["truth"])
        self.assertTrue(res["language_candidates"])

    def test_crop_and_levels(self):
        p = self.base
        arr = image_luma(p / "clear.png", (6, 0, 150, 58))
        self.assertEqual(arr.shape, (58, 144))
        self.assertEqual(probe(arr)["levels"]["edge_median"], 244)
        with self.assertRaises(ValueError):
            image_luma(p / "clear.png", (0, 0, 999, 123))

    def test_dark_polarity_and_clipped_suffix(self):
        opts = model(partial="clip").export()
        o = Observation(np.zeros((51, 80)), Model.parse(opts))
        g = o.expand(o.render("CAT")[0])
        _obs, rows, _extra = fit(g, opts, ["CAP", "CAT"], 2)
        self.assertEqual(rows[0]["text"], "CAT")
        self.assertTrue(rows[0]["clipped"])


if __name__ == "__main__":
    unittest.main()
