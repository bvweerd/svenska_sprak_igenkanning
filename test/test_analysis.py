import json
from pathlib import Path

import pytest

import coach
import import_texts
import shared

APP = Path(__file__).parent.parent / "app"


def test_normalised_text():
    assert shared.normalise("Hej, Åsa! Klockan är 12.") == "hej åsa klockan är tolv"
    assert shared.normalise("Idag") == "i dag"


def test_alignment():
    distance, operations = shared.edit_operations("a b c d".split(), "a x c e d".split())
    assert distance == 2
    assert operations == [("=", "a", "a"), ("S", "b", "x"), ("=", "c", "c"), ("I", "", "e"), ("=", "d", "d")]
    assert shared.error_rate([], ["a"]) == 1


def test_score_scale():
    calibration = shared.read_calibration()
    best = shared.compare(100, calibration)
    assert (best["gelijkenis"], best["niveau"]) == (100, "als een moedertaalspreker")
    anchor = calibration["anker"]["mediaan"]
    assert shared.compare(anchor, calibration)["gelijkenis"] == 0
    assert shared.compare(None, calibration) == {"ruw": None}


@pytest.mark.parametrize(
    "text, level, heading",
    [
        ("Hej", "als een moedertaalspreker", "Uitstekend"),
        ("Hej", "met een licht accent", "Goed"),
        ("Hej", "met een duidelijk accent", "Redelijk"),
        ("Hej", None, "Geen oordeel"),
    ],
)
def test_judgement(text, level, heading):
    assert coach.verdict({"niveau": level}, {"herkend": text, "wer_verwacht": 0})[0] == heading


def test_silent_recording():
    assert coach.verdict({"niveau": "x"}, {"herkend": ""}, sound={"zacht": True})[0] == "Niets gehoord"


def test_choice_per_occurrence():
    choices = [{"woord": "hus", "gekozen": g} for g in ("goed", "fout", "fout")]
    found = coach.choices_by_position(["hus", "och", "hus"], {"mfa": {"keuze": choices}})
    assert [(i, c["gekozen"]) for i, c in found] == [(0, "goed"), (2, "fout")]


def test_import_of_texts(tmp_path):
    content = tmp_path / "content"
    (content / "chapters").mkdir(parents=True)
    (content / "index.yaml").write_text("chapters: [{chapter: 1, theme: Hem}]", encoding="utf-8")
    (content / "chapters/01.yaml").write_text(
        """
chapter: 1
sections:
  - exercises:
      - {id: läs, title: Lezen, textTitle: "**Hemma**", text: "Klockan är 14.30.\\n\\nJag har {två|2} barn."}
      - id: prat
        title: Prata
        items: [{type: dialogue, id: d1, lines: ["Olle: Hej!", "Anna Berg: Hej då!"]}]
vocab:
  - {sv: hus, ex: "Ett *hus*.", exNl: Een huis.}
  - {sv: hus, ex: "Två hus."}
""",
        encoding="utf-8",
    )
    texts = import_texts.read_site("A", tmp_path)
    assert [(t["id"], t["soort"], t["titel"]) for t in texts] == [
        ("A-H01-las", "lezen", "Hemma"),
        ("A-H01-prat-d1", "dialoog", "Prata"),
        ("A-H01-woordenschat", "woordenschat", "Woordenschat"),
    ]
    assert texts[0]["stukken"] == [{"id": "A-H01-las-1", "tekst": "Klockan är fjorton trettio. Jag har två barn."}]
    assert texts[1]["stukken"][0]["tekst"] == "Hej! Hej då!"
    assert [s["id"] for s in texts[2]["stukken"]] == ["A-H01-woordenschat-hus", "A-H01-woordenschat-hus-2"]


def test_long_text_is_split_between_sentences():
    pieces = import_texts.to_pieces([" ".join(["Det här är en mening."] * 40)])
    assert len(pieces) > 1 and all(len(p) <= 420 and p.endswith(".") for p in pieces)


def test_texts_in_the_repository():
    texts = json.loads((APP / "teksten/teksten.json").read_text(encoding="utf-8"))["teksten"]
    pieces = [s for t in texts for s in t["stukken"]]
    assert len(pieces) > 2000 and len({s["id"] for s in pieces}) == len(pieces)
    assert all(shared.normalise(s["tekst"]) for s in pieces)
