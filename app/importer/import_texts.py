"""Texts of site A (svenska_ovningar, A1–A2) and site B (svenska_ovningar_b, B1–B2) → teksten/teksten.json (in git).

The sites are only read (content/chapters/*.yaml and content/index.yaml). Per chapter:
  - the reading, easy reading and listening texts (exercises with 'text');
  - the dialogues (items of type 'dialogue'), complete;
  - the example sentences of the vocabulary (vocab[].ex, with Dutch translation), each a piece of its own.
Chapter 0 (single words) is left out: single words are no good practice.

Every text is divided into pieces of a few sentences: the longer a recording, the slower the analysis and the vaguer
the feedback. Numbers become words: the example voice cannot read digits, and the analysis compares words.

  python import_texts.py      (in the container; sources in /bron/a and /bron/b)
"""

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import yaml
from num2words import num2words

SOURCES = {"A": Path(os.environ.get("BRON_A", "/bron/a")), "B": Path(os.environ.get("BRON_B", "/bron/b"))}
OUTPUT = Path(os.environ.get("TEKSTEN", "/teksten/teksten.json"))
PIECE_MAX = 320  # characters per piece (about 2–4 sentences)
PARAGRAPH_MAX = 420  # a paragraph up to this length stays whole
SMALL = 70  # a smaller last piece joins the previous one

KIND_NAME = {
    "lezen": "Leestekst",
    "makkelijk": "Makkelijk lezen",
    "luisteren": "Luistertekst",
    "dialoog": "Dialoog",
    "woordenschat": "Woordenschat (voorbeeldzinnen)",
}


# ---------- cleaning texts ----------


def slug(t):
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "x"


def number_word(n, kind="cardinal"):
    try:
        return num2words(n, lang="sv", to=kind)
    except (NotImplementedError, OverflowError):
        return num2words(n, lang="sv")


def numbers_to_words(t):
    t = re.sub(r"(\d+)\s?%", lambda m: f"{number_word(int(m.group(1)))} procent", t)
    t = re.sub(
        r"(\d+),(\d+)",
        lambda m: f"{number_word(int(m.group(1)))} komma {' '.join(number_word(int(c)) for c in m.group(2))}",
        t,
    )
    t = re.sub(r"\b(\d+):([ae])\b", lambda m: number_word(int(m.group(1)), "ordinal"), t)  # 1:a, 3:e
    t = re.sub(
        r"\b(\d{1,2})[.:](\d{2})\b", lambda m: f"{number_word(int(m.group(1)))} {number_word(int(m.group(2)))}", t
    )  # 14.30
    t = re.sub(r"(\d)\s(\d{3})\b", r"\1\2", t)  # 12 000
    return re.sub(r"\d+", lambda m: number_word(int(m.group(0))), t)


def clean(t):
    """Removes the markup of the sites: **bold**, *italic*, {a|b} (first choice), [optional] (kept)."""
    t = re.sub(r"\{([^{}|]*)\|[^{}]*\}", r"\1", t)
    t = t.replace("**", "").replace("*", "").replace("[", "").replace("]", "")
    t = numbers_to_words(t)
    return re.sub(r"[ \t]+", " ", t).strip()


SPEAKER = re.compile(r"^\s*(?:[A-ZÅÄÖ][\wåäöéü-]*(?: [A-ZÅÄÖ][\wåäöéü-]*)?):\s+")


def line_without_speaker(r):
    """'Olle: Hej!' → 'Hej!'; '– Hej!' → 'Hej!' (a dialogue is read out as a whole)."""
    return re.sub(r"^\s*[–—-]\s+", "", SPEAKER.sub("", r))


def sentences_of(paragraph):
    return [z for z in re.split(r"(?<=[.!?…])\s+(?=[\"”„'–—A-ZÅÄÖÉ0-9])", paragraph) if z.strip()]


def to_pieces(paragraphs):
    """Paragraphs → pieces of about PIECE_MAX characters at most. Short paragraphs (lines of dialogue) are joined."""
    # A paragraph up to PARAGRAPH_MAX stays whole; a longer one is split into sentences.
    units = [z for a in paragraphs for z in ([a] if len(a) <= PARAGRAPH_MAX else sentences_of(a))]
    pieces, present = [], ""
    for z in units:
        if present and len(present) + 1 + len(z) > PIECE_MAX:
            pieces.append(present)
            present = ""
        present = f"{present} {z}".strip()
    if present:
        pieces.append(present)
    if len(pieces) > 1 and len(pieces[-1]) < SMALL:
        pieces[-2:] = [pieces[-2] + " " + pieces[-1]]
    return pieces


def paragraphs_of(text, is_dialogue=False):
    lines = [r for r in re.split(r"\n\s*\n" if not is_dialogue else r"\n", text) if r.strip()]
    result = []
    for r in lines:
        r = " ".join(line_without_speaker(x) for x in r.splitlines() if x.strip())
        r = clean(r)
        if r:
            result.append(r)
    return result


# ---------- reading the sites ----------


def levels(site, source):
    index = yaml.safe_load((source / "content" / "index.yaml").read_text(encoding="utf-8")) or {}
    result = {}
    for h in index.get("chapters", []):
        n = int(h["chapter"])
        level = h.get("level") or ("A1" if n <= 6 else "A2")  # site A: chapters 1–6 A1, 7–12 A2 (PLAN.md of that site)
        result[n] = {"niveau": level, "thema": h.get("theme", "")}
    return result


def items_recursive(items):
    for it in items or []:
        yield it
        yield from items_recursive(it.get("steps"))


def read_site(site, source):
    info = levels(site, source)
    texts = []
    for path in sorted((source / "content" / "chapters").glob("*.yaml")):
        h = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        n = int(h.get("chapter", -1))
        if n <= 0:
            continue
        base = {
            "site": site,
            "hoofdstuk": n,
            "niveau": info.get(n, {}).get("niveau", ""),
            "thema": info.get(n, {}).get("thema", ""),
        }
        pre = f"{site}-H{n:02d}"
        for section in h.get("sections", []):
            for exercise in section.get("exercises", []):
                if exercise.get("text"):
                    kind = (
                        "luisteren"
                        if exercise.get("listen")
                        else "makkelijk"
                        if exercise.get("kind") == "makkelijk"
                        else "lezen"
                    )
                    is_dialogue = bool(re.search(r"^\s*[A-ZÅÄÖ][\wåäö]+:\s", exercise["text"], re.M))
                    texts.append(
                        dict(
                            base,
                            id=f"{pre}-{slug(exercise['id'])}",
                            soort=kind,
                            titel=clean(exercise.get("textTitle") or exercise.get("title", "")),
                            titel_nl=exercise.get("title", ""),
                            alineas=paragraphs_of(exercise["text"], is_dialogue),
                        )
                    )
                for it in items_recursive(exercise.get("items")):
                    if it.get("type") == "dialogue" and it.get("lines"):
                        texts.append(
                            dict(
                                base,
                                id=f"{pre}-{slug(exercise['id'])}-{slug(it.get('id', 'd'))}",
                                soort="dialoog",
                                titel=exercise.get("title", "Dialoog"),
                                titel_nl=exercise.get("instruction", ""),
                                alineas=[clean(line_without_speaker(r)) for r in it["lines"]],
                            )
                        )
        examples = [(v["sv"], clean(v["ex"]), v.get("exNl", "")) for v in h.get("vocab", []) if v.get("ex")]
        if examples:
            seen, pieces = set(), []
            for sv, ex, nl in examples:
                sid = f"{pre}-woordenschat-{slug(sv)}"
                while sid in seen:
                    sid += "-2"
                seen.add(sid)
                pieces.append({"id": sid, "tekst": ex, "nl": nl, "woord": sv})
            texts.append(
                dict(
                    base,
                    id=f"{pre}-woordenschat",
                    soort="woordenschat",
                    titel="Woordenschat",
                    titel_nl="Voorbeeldzinnen bij de woorden van dit hoofdstuk",
                    stukken=pieces,
                )
            )
    for t in texts:
        if "stukken" not in t:
            t["stukken"] = [{"id": f"{t['id']}-{i + 1}", "tekst": s} for i, s in enumerate(to_pieces(t.pop("alineas")))]
        t["soort_naam"] = KIND_NAME[t["soort"]]
    return [t for t in texts if t["stukken"]]


def main():
    texts = []
    for site, source in SOURCES.items():
        if not (source / "content" / "chapters").exists():
            print(f"Site {site}: not found in {source} (skipped)", file=sys.stderr)
            continue
        part = read_site(site, source)
        print(
            f"Site {site}: {len(part)} texts, {sum(len(t['stukken']) for t in part)} pieces, "
            f"{sum(len(s['tekst']) for t in part for s in t['stukken'])} characters"
        )
        texts += part
    if not texts:
        sys.exit("No texts found: are the sites in BRON_A/BRON_B (see README.md)?")
    ids = [s["id"] for t in texts for s in t["stukken"]] + [t["id"] for t in texts]
    duplicates = {i for i in ids if ids.count(i) > 1}
    assert not duplicates, f"duplicate ids: {sorted(duplicates)[:5]}"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"gemaakt": time.strftime("%Y-%m-%d %H:%M"), "teksten": texts}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    tmp.replace(OUTPUT)
    print(f"→ {OUTPUT}")


if __name__ == "__main__":
    main()
