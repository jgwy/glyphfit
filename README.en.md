# GlyphFit

[中文](README.md) · [Skill instructions](SKILL.md) · [MIT](LICENSE)

GlyphFit is a local [Agent Skill](https://agentskills.io/specification) and a Python CLI for testing possible readings of pixelated or blurred text. It measures image structure, renders candidate strings, applies a simulated transformation and compares the result with the observed pixels. The CLI runs without a model API.

![Synthetic comparison of grid averages, two sample positions and a smooth blur](assets/demo.svg)

All four rows encode the same synthetic line. The decoder knows the font, layout, length and a 27-character alphabet. Changing the sampling offset alone leaves five ambiguous positions in the last row. A question mark marks each collision. Different rendering environments may change which glyphs tie.

## Install

Clone the entire repository into a [Codex skills directory](https://developers.openai.com/codex/skills/) or the equivalent directory for your client. The skill instructions and field notes are in Simplified Chinese. The command reference below covers the main workflow in English.

```sh
git clone https://github.com/jgwy/glyphfit.git ~/.agents/skills/glyphfit
cd ~/.agents/skills/glyphfit
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/glyphfit.py doctor
python scripts/glyphfit.py demo cases
```

Use Python 3.10 or later. On Windows, run `py -3 -m venv .venv` in the repository and use `.venv\Scripts\python.exe` for subsequent commands. Start a new agent session, attach an authorized image and try this prompt.

> Use $glyphfit to read as much of this image as possible. Run the comparison locally and show which positions remain ambiguous.

## Reproduce the example

```sh
python scripts/glyphfit.py probe cases/sample.png
python scripts/glyphfit.py anchor cases/sample.png cases/clear.png --block 6 6
python scripts/glyphfit.py decode cases/sample.png --model cases/sample.json --slots cases/slots.json --report cases/check.html
python scripts/glyphfit.py decode cases/offset.png --model cases/offset.json --slots cases/slots.json --top 3
python scripts/glyphfit.py fit cases/mean.png --model cases/sweep.json --candidates cases/lines.txt --save-model cases/fixed.json
```

The synthetic generator independently encodes a line using block means, two point-sampling offsets and a Pillow blur. The decoder reads the image, model and character sets. `top_ties` counts ties among scored survivors. `positions[].equivalent_glyphs` shows alternatives with identical samples on the search grid. The best score is conditional on the candidates, geometry and renderer. A low error can occur even when many readings fit.

## Use your own data

Work with one horizontal line at a time. Supply a cropped file or `--roi LEFT TOP RIGHT BOTTOM` after EXIF orientation, with exclusive right and bottom edges. The crop origin becomes (0, 0).

1. Run `probe` on a line with some background. Use `levels` for the observed range and visible bounds. `grid` gives the spacing and local boundary phase for each supported axis. For a known matching clear patch, `anchor` compares cell averaging and all sampling offsets on alternating cells and reports held-out errors.
2. Render a known string with `measure --size 28 --text "BLUE SKY"`. Compare the advance and ink box with the reference. Set the font, left origin and baseline in a JSON file. A starting model for the synthetic example follows.
3. Run `fit` with one candidate per line in a UTF-8 file. Use `--save-model` to freeze a parameter sweep. Change the origin and phase when moving to a different crop.
4. For unknown readings, run `decode` with `--alphabet "ABCDEFGHIJKLMNOPQRSTUVWXYZ " --length 10` or a JSON `--slots` file containing one string of allowed characters per position. A null slot uses the shared alphabet. With `pitch` or explicit pixel `steps`, the search models adjacent characters jointly. Omit both for natural advances and a smaller alphabet. Rescore plausible alternatives with a fixed model.

```json
{
  "mode": "gaussian", "size": 36, "pitch": 36, "x": 12,
  "baseline": 42, "bg": 244, "fg": 18,
  "sweep": {"mode": ["gaussian", "box3"], "sigma": [3, 4.5, 5.25, 6]}
}
```

For a grid, choose `mean` or `sample`. Set `block`, `phase` and the within-cell `tap` to horizontal and vertical integer pairs. Partial cells are dropped by default. For a clear reference, use `clear`. To mask contamination, add `ignore` rectangles in crop coordinates. Scores use one measurement per grid cell or one per pixel for smooth images. Compare readings on the same support.

Pillow's bundled demo font covers the ASCII example. For CJK, supply a suitable local font with `--font`. A collection takes a zero-based `index`. Optional `pip install freetype-py wordfreq` enables the FreeType backend and local frequency suggestions. On macOS, `engine` set to `coretext` uses the system shaper and requires Clang. Its size is in points, with `scale` pixels per point. Compare font advances, punctuation and baseline spacing on the actual device. See the [field notes](references/layout.md), [search method](references/method.md) and [CLI details](references/commands.md).

## Privacy and tests

Use only material you own or have permission to analyze. The scripts do not send data over the network. Your agent host may process uploaded files separately. Reports contain observed pixels and candidate strings. Saved settings can include local font paths. Use synthetic reproductions in public issues.

Run `python -m unittest discover -s tests -v`. Optional backend tests depend on the host and installed tools. Set `GLYPHFIT_TEST_FONT` to choose a local test font.

## Author and license

**东南大学 张正明**<br>
**Zhengming Zhang from Southeast University**

Released under the [MIT License](LICENSE). Fonts, dependencies and optional frequency data retain their own licenses.
