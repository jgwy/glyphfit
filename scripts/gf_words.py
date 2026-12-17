"""Optional character and word priors. These only propose additional candidates."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np


def word_list(path):
    """Read WORD or WORD<TAB>positive weight. No implicit corpus downloads."""
    words = Counter()
    for i, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line:
            continue
        word, tab, number = line.partition("\t")
        weight = float(number) if tab else 1.0
        if not word or not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"Invalid lexicon entry on line {i}.")
        words[word] += weight
    if not words:
        raise ValueError("Empty lexicon.")
    return words


@lru_cache(maxsize=2)
def frequencies(lang):
    try:
        from wordfreq import get_frequency_dict
    except ImportError as exc:
        raise RuntimeError(
            "Install wordfreq for --common-zh / --wordfreq or use a local file."
        ) from exc
    return get_frequency_dict(lang)


def common_zh(limit):
    if limit <= 0:
        raise ValueError("--common-zh requires a positive count.")
    counts = Counter()
    for word, weight in frequencies("zh").items():
        for c in word:
            if "\u4e00" <= c <= "\u9fff":
                counts[c] += weight
    return "".join(c for c, _ in counts.most_common(limit)) + "，。？！、："


def lexical_paths(slots, errors, words, width=100):
    """Viterbi over the stronger glyphs, backing off from pairs to singletons."""
    alphabet = set("".join(slots))
    singles = Counter()
    pairs = defaultdict(Counter)
    for word, weight in words.items():
        prev = None
        for c in word:
            if c in alphabet:
                singles[c] += weight
                if prev in alphabet:
                    pairs[prev][c] += weight
            prev = c
    total = sum(singles.values())
    if not total:
        raise ValueError("Lexicon has no overlap with the search alphabet.")
    q = {c: max(singles[c] / total, 1e-8) for c in alphabet}
    for c, v in zip("，。？！、：", (0.035, 0.02, 0.01, 0.01, 0.006, 0.004)):
        q[c] = max(q.get(c, 0), v)
    totals = {c: sum(row.values()) for c, row in pairs.items()}
    sets, image_costs, transitions = [], [], []
    for chars, err in zip(slots, errors):
        # Include frequent glyphs even if the samples leave hundreds tied.
        uni = -np.log([q[c] for c in chars])
        take = np.argsort(err + uni)[:width]
        selected = [chars[j] for j in take]
        image_costs.append(err[take] - float(np.min(err)))
        if sets:
            step = []
            for before in sets[-1]:
                counts = pairs.get(before, {})
                total = totals.get(before, 0.0)
                step.append(
                    [
                        -math.log(0.8 * q[c] + 0.2 * counts.get(c, 0.0) / (total + 1e-12))
                        for c in selected
                    ]
                )
            transitions.append(np.array(step))
        sets.append(selected)

    seen = set()
    for strength in (0.5, 1.0, 2.0, 4.0):
        cost = image_costs[0] - strength * np.log([q[c] for c in sets[0]])
        backs = []
        for step, local in zip(transitions, image_costs[1:]):
            joint = cost[:, None] + strength * step
            backs.append(np.argmin(joint, axis=0))
            cost = np.min(joint, axis=0) + local
        path = [int(np.argmin(cost))]
        for back in reversed(backs):
            path.append(int(back[path[-1]]))
        text = "".join(chars[j] for chars, j in zip(sets, reversed(path)))
        if text not in seen:
            yield text
            seen.add(text)


def word_choices(rows, words, slack):
    """Rerank only close matches of a proportional line with simple space boundaries."""
    if slack < 0 or not math.isfinite(slack):
        raise ValueError("slack must be a non-negative RMSE difference.")
    total = sum(words.values())
    floor = min(words.values()) * 0.01 / total
    scored = []
    for row in rows:
        if row["rmse"] > rows[0]["rmse"] + slack:
            break
        tokens = row["text"].casefold().split()
        if not tokens:
            continue
        cost = -sum(math.log(max(floor, words.get(w, 0) / total)) for w in tokens)
        scored.append((cost, row))
    scored.sort(key=lambda item: item[0])
    return [row for _, row in scored[:5]]
