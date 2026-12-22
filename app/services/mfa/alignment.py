"""What MFA's alignment (TextGrid) says about one recording:
1. chosen pronunciation (alignment with variants): which variant of variants.tsv did MFA choose per target word?
2. word boundaries (standard alignment): start and duration of every word, for "Luister en vergelijk".
"""

import os
from pathlib import Path

from praatio import textgrid

from shared import edit_operations

VARIANTS = Path(os.environ.get("VARIANTEN", "/app/variants.tsv"))


def read_variants():
    variants = {}
    for line in VARIANTS.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split("\t")
        variants.setdefault(parts[0], []).append((parts[1], parts[2]))
    return variants


def tiers(path):
    tg = textgrid.openTextgrid(str(path), includeEmptyIntervals=False)
    words = phones = None
    for name in tg.tierNames:
        if name.endswith("words"):
            words = tg.getTier(name).entries
        elif name.endswith("phones"):
            phones = tg.getTier(name).entries
    return words or [], phones or []


def phones_in(phones, start, end_at):
    return [k for k in phones if k.start >= start - 1e-4 and k.end <= end_at + 1e-4]


def chosen_pronunciation(variants_path, variants):
    """Per target word the variant that MFA chose: the exact match, or else the nearest."""
    result = []
    words, phones = tiers(variants_path)
    for w in words:
        if w.label in variants:
            chosen = " ".join(k.label for k in phones_in(phones, w.start, w.end))
            label, dist = min(
                ((lab, edit_operations(u.split(), chosen.split())[0]) for lab, u in variants[w.label]),
                key=lambda x: x[1],
            )
            result.append({"woord": w.label, "gekozen": label, "exact": int(dist == 0), "klanken": chosen})
    return result


def word_boundaries(standard_path):
    """[{woord, start, duur_ms, klanken}] of the standard alignment (also '<eps>' for a pause)."""
    words, phones = tiers(standard_path)
    return [
        {
            "woord": w.label,
            "start": round(w.start, 3),
            "duur_ms": round(1000 * (w.end - w.start)),
            "klanken": " ".join(k.label for k in phones_in(phones, w.start, w.end)),
        }
        for w in words
    ]
