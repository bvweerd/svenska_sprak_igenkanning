"""Friendly feedback in Dutch, with what proved reliable in the pilot (see docs/RESEARCH.md):
- the verdict comes from the score on the whole piece, in words;
- a few tips, most reliable first: what Whisper understood differently (only when a phone recogniser confirms it),
  a wrong variant of a target word according to MFA, and only then a phone tip;
- phone tips in Dutch sounds, without IPA, from a fixed list of typical errors of Dutch speakers;
- word times (MFA) to hear your own word and the example (MMS) one after the other;
- patterns over your recent recordings: one phone tip says little, ten times the same error does.
"""

from collections import Counter, defaultdict

from shared import (
    PHONE_MODELS,
    SCORE_PHONES,
    compare,
    describe_phone,
    edit_operations,
    judge_phones,
    normalise,
    raw_score,
    read_calibration,
    read_phone_variants,
    score_components,
    target_variant,
)


def _is_first(w, f):
    """Is this extra phone the first of the word (an 'eh' before it)?"""
    recognised, expected = w["herkend"].split(), w["verwacht"].split()
    return bool(recognised) and recognised[0] == f["gehoord"] and (not expected or expected[0] != f["gehoord"])


# Typical errors of Dutch speakers in Swedish: id, title, explanation, test on one phone error (f) in word (w).
ERRORS = [
    (
        "v_f",
        "v klinkt als f",
        "Laat je stem meetrillen, zoals in het Engelse *very*. In het Zweeds is de v altijd stemhebbend, ook aan het "
        "begin van een woord (*vi*, *var*, *vill*).",
        lambda f, w: f["soort"] == "anders" and f["verwacht"] == "v" and f["gehoord"] == "f",
    ),
    (
        "aa",
        "å klinkt als a",
        "De Zweedse å klinkt bijna als de oo in *boot* (lang, *på*, *två*) of de o in *pot* (kort, *gått*), niet als een a.",
        lambda f, w: f["soort"] == "anders" and f["verwacht"] in ("o", "ɔ") and f["gehoord"] in ("a", "ɑ"),
    ),
    (
        "sj",
        "sj-klank",
        "De Zweedse sj (*sj*, *sk*, *skj*, *stj*) is geen Nederlandse sj: lippen iets naar voren, lucht achter in de "
        "mond, bijna een zachte, fluisterende ch.",
        lambda f, w: f.get("verwacht") == "ɧ",
    ),
    (
        "tj",
        "tj-klank",
        "De Zweedse tj (*tj*, en k vóór e, i, y, ä, ö: *kök*, *köpa*): tongpunt achter de ondertanden, midden van de "
        "tong tegen het verhemelte. Een zachte sj-achtige klank, geen t-j en geen harde k.",
        lambda f, w: f.get("verwacht") == "ɕ",
    ),
    (
        "zw_u",
        "Zweedse u",
        "De Zweedse u (*hus*, *du*, *nu*) ligt tussen de Nederlandse uu en oe: lippen sterk getuit en naar voren, "
        "tong in het midden.",
        lambda f, w: f["soort"] != "extra" and f.get("verwacht") in ("ʉ", "ɵ"),
    ),
    (
        "zw_y",
        "Zweedse y",
        "De Zweedse y (*ny*, *cykla*, *tycker*): lippen getuit als bij oe, tong vooraan zoals bij ie.",
        lambda f, w: f["soort"] != "extra" and f.get("verwacht") in ("y", "ʏ"),
    ),
    (
        "o_oe",
        "o klinkt niet als oe",
        "Een Zweedse lange o (*sol*, *bo*, *stor*, *hon*) klinkt bijna als de Nederlandse oe.",
        lambda f, w: f["soort"] == "anders" and f["verwacht"] == "u" and f["gehoord"] in ("o", "ɔ", "ʊ"),
    ),
    (
        "rs",
        "rs-klank",
        "r en s smelten in het Zweeds samen tot één sj-achtige klank (*först*, *kurs*, *personnummer*): spreek ze "
        "niet apart uit.",
        lambda f, w: f.get("verwacht") == "ʂ",
    ),
    (
        "extra_e",
        "een 'eh' vóór het woord",
        "Begin direct met de eerste klank van het woord, zonder kort 'eh' ervoor.",
        lambda f, w: f["soort"] == "extra" and f["gehoord"] in ("ɛ", "e") and _is_first(w, f),
    ),
]
INFO = {i: (t, u) for i, t, u, _ in ERRORS}


def _is_normal(f, variants):
    """Is this deviation normal for native speakers (learned in the pilot, frozen in app/calibration)?"""
    variants = variants or {}
    if f["soort"] == "anders":
        return [f["verwacht"], f["gehoord"]] in variants.get("anders", [])
    if f["soort"] == "weg":
        return f["verwacht"] in variants.get("weg", [])
    return f["gehoord"] in variants.get("extra", [])


# Short function words are almost always reduced in normal speech (och → "ok", det → "de", jag → "ja"); the dictionary
# has the full form. No phone tips on those.
SHORT_WORDS = {"och", "det", "de", "dem", "jag", "mig", "dig", "sig", "med", "ska", "en", "ett", "att", "är"}


def _heard_by_other(f, w_other):
    """Did the other phone recogniser (espeak) hear what was expected in the same word? Then the deviation of the
    Swedish model is doubtful (sjön: Swedish model [ɛ r n], espeak [ɧ ø n])."""
    if not w_other:
        return False
    heard = w_other["herkend"].split()
    if f["soort"] == "extra":
        return f["gehoord"] not in heard
    return f["verwacht"] in heard


def phone_tips(w, variants, w_other=None):
    """Tip categories for one word (an item of per_woord of the Swedish model), only when the word gets a remark.
    w_other: the same word according to the espeak recogniser, as a check."""
    if w["woord"] in SHORT_WORDS or judge_phones(w, variants)[0] == "goed":
        return []
    result, real = [], False
    for f in w["fouten"]:
        if _is_normal(f, variants) or _heard_by_other(f, w_other):
            continue
        real = True
        for i, _, _, test in ERRORS:
            if test(f, w) and i not in result:
                result.append(i)
    if not result and real:
        result.append("klank")
    return result


def nothing_heard(wh, sound):
    """An (almost) silent or cut-off recording: Whisper heard no word and the recording is very soft."""
    return bool((sound or {}).get("zacht")) and not normalise((wh or {}).get("herkend", "")).split()


def verdict(score, wh, tips=(), sound=None):
    """One verdict in words: (heading, sentence, kind). No 'Uitstekend' while there is a reliable tip."""
    level = (score or {}).get("niveau")
    wer = (wh or {}).get("wer_verwacht")
    understood = wer is not None and float(wer) <= 0.1
    reliable_tip = any(t.get("bron") in ("verstaan", "uitspraak") for t in tips)
    if nothing_heard(wh, sound):
        return (
            "Niets gehoord",
            "De opname is (bijna) stil of heel kort. Kies bij Microfoon de goede microfoon, "
            "druk op Opnemen, lees het hele stuk en druk dan pas op Stop.",
            "onbekend",
        )
    if not level:
        return ("Geen oordeel", "De analyse is niet gelukt; probeer het nog eens.", "onbekend")
    if level == "als een moedertaalspreker" and reliable_tip:
        return ("Goed", "Bijna als een moedertaalspreker; let op de tip hieronder.", "goed")
    if level == "als een moedertaalspreker":
        return ("Uitstekend", "Je klinkt als een moedertaalspreker.", "top")
    if level == "met een licht accent":
        return ("Goed", ("Goed verstaanbaar" if understood else "Verstaanbaar") + ", met een licht accent.", "goed")
    if level == "met een duidelijk accent":
        return (
            "Redelijk",
            ("Verstaanbaar" if understood else "Deels verstaanbaar") + ", met een duidelijk accent.",
            "redelijk",
        )
    return (
        "Oefen dit stuk nog eens",
        "Een Zweed zou je hier lastig verstaan. Luister naar het voorbeeld en probeer het rustig opnieuw.",
        "zwak",
    )


# ---------- names: Whisper does not know them well; another spelling is no pronunciation error ----------

ALL_NAMES = set()


def names_in(text):
    """Words with a capital inside a sentence (Wilma, Fleur, Västerås)."""
    result, at_start = set(), True
    for w in text.split():
        if w[:1].isupper() and not at_start:
            result.update(normalise(w).split())
        at_start = w[-1:] in ".!?"
    return result


def set_names(texts):
    """Names from all pieces: that way Olle counts as a name at the start of a sentence too."""
    ALL_NAMES.clear()
    for text in texts:
        ALL_NAMES.update(names_in(text))


def names(r):
    return ALL_NAMES | names_in(r["zweeds"])


def _confirmed(k, res, all_variants):
    """A Whisper tip only passes when neither phone recogniser thought the word was right: in doubt Whisper guesses a
    more likely word, even when the sounds were correct. Without phone analysis it passes."""
    verdicts = []
    for m in PHONE_MODELS:
        words_sv = res.get("klanken", {}).get(m, {}).get("per_woord") or []
        if k < len(words_sv):
            verdicts.append(judge_phones(words_sv[k], all_variants.get(m))[0])
    return not verdicts or all(o != "goed" for o in verdicts)


def _shown_words(r):
    """The words as shown (with punctuation), and per normalised word the number of the shown word."""
    shown = r["zweeds"].split()
    shown_index = []
    for i, w in enumerate(shown):
        shown_index += [i] * len(normalise(w).split())
    return shown, shown_index


def _times(expected, aligned):
    """Per normalised word (start, end) from MFA's list of (start, end, word)."""
    result = [None] * len(expected)
    _, ops = edit_operations(expected, [w for _, _, w in aligned])
    i = j = 0
    for kind, _, _ in ops:
        if kind in ("=", "S"):
            result[i] = aligned[j][:2]
        i += kind != "I"
        j += kind != "D"
    return result


def word_times(r, res, example):
    """Per shown word its times in your own recording and in the example, for "Luister en vergelijk".
    example: [(start, end, word)] of the example voice, or empty."""
    shown, shown_index = _shown_words(r)
    expected = normalise(r["zweeds"]).split()
    own = [
        (w["start"], w["start"] + w["duur_ms"] / 1000, w["woord"])
        for w in res.get("mfa", {}).get("woorden", [])
        if w.get("woord") not in (None, "", "<eps>", "<unk>")
    ]
    result = [{"eigen": None, "voorbeeld": None} for _ in shown]
    for kind, pending in (("eigen", own), ("voorbeeld", example or [])):
        for k, t in enumerate(_times(expected, pending) if pending else []):
            if t and k < len(shown_index):
                old = result[shown_index[k]][kind]
                result[shown_index[k]][kind] = (
                    [min(old[0], t[0]), max(old[1], t[1])] if old else [round(t[0], 3), round(t[1], 3)]
                )
    return result


def max_tips_for(n_words):
    """A sentence: two tips. A longer piece has more room for errors, so more tips (four at most)."""
    return 2 if n_words <= 15 else 3 if n_words <= 40 else 4


def choices_by_position(expected, res):
    """[(word number, choice of MFA)]. MFA returns every occurrence of a target word, in order: when the text has
    'hus' twice, the second choice belongs to the second 'hus'."""
    result, start_from = [], defaultdict(int)
    for k in res.get("mfa", {}).get("keuze", []):
        word = k["woord"]
        if word in expected[start_from[word] :]:
            i = expected.index(word, start_from[word])
            start_from[word] = i + 1
            result.append((i, k))
    return result


def choose_tips(piece_id, r, res, explanations, patterns=(), max_tips=None):
    """Tips, most reliable first. Each has titel, uitleg, woord (number of the shown word, or None) and possibly
    woorden (all words concerned). explanations: {(word, variant): explanation} from variants.tsv."""
    shown, shown_index = _shown_words(r)
    expected = normalise(r["zweeds"]).split()
    max_tips = max_tips or max_tips_for(len(expected))
    tips = []

    # 1. Whisper understood something else (reliable for dropped words and word order).
    wh = res.get("whisper", {})
    if "herkend" in wh:
        _, ops = edit_operations(expected, normalise(wh["herkend"]).split())
        proper_names, all_variants = names(r), read_phone_variants()
        i = 0
        for kind, a, b in ops:
            if a in proper_names:
                pass
            elif kind in ("S", "D") and not _confirmed(i, res, all_variants):
                pass
            elif kind == "S":
                tips.append(
                    {
                        "titel": f"„{a}” werd „{b}” verstaan",
                        "uitleg": f"Een Zweed hoort hier „{b}” in plaats van „{a}”. Luister naar het voorbeeld "
                        "en zeg het woord nog eens.",
                        "woord": shown_index[i] if i < len(shown_index) else None,
                        "bron": "verstaan",
                    }
                )
            elif kind == "D":
                tips.append(
                    {
                        "titel": f"„{a}” was niet te horen",
                        "uitleg": "Dit woord ontbrak of was te zacht. Spreek het duidelijk uit.",
                        "woord": shown_index[i] if i < len(shown_index) else None,
                        "bron": "verstaan",
                    }
                )
            i += kind != "I"
        different = [t for t in tips if t["bron"] == "verstaan"]
        if len(different) > 2:
            pending = ", ".join(
                t["titel"]
                .replace(" werd ", " als ")
                .replace(" verstaan", "")
                .replace(" was niet te horen", " (niet gehoord)")
                for t in different[:6]
            )
            tips = [
                {
                    "titel": f"{len(different)} woorden anders verstaan",
                    "uitleg": f"Een Zweed verstond: {pending}{' …' if len(different) > 6 else ''}. Luister ze na bij "
                    "„Luister en vergelijk” (rood) en zeg ze nog eens.",
                    "woord": different[0]["woord"],
                    "woorden": [t["woord"] for t in different],
                    "bron": "verstaan",
                }
            ]

    # 2. MFA: the wrong variant of a target word (such as a hard sk or a long a).
    for i, k in choices_by_position(expected, res):
        target = target_variant(k["woord"])
        if k["gekozen"] != target:
            tips.append(
                {
                    "titel": f"Uitspraak van „{k['woord']}”",
                    "uitleg": f"Klonk als {explanations.get((k['woord'], k['gekozen']), k['gekozen'])}; "
                    f"bedoeld: {explanations.get((k['woord'], target), target)}.",
                    "woord": shown_index[i],
                    "bron": "uitspraak",
                }
            )

    # 3. Phone tips: the most frequent category in this recording; recurring patterns go first.
    variants = read_phone_variants().get(SCORE_PHONES)
    words_sv = res.get("klanken", {}).get(SCORE_PHONES, {}).get("per_woord") or []
    words_espeak = res.get("klanken", {}).get("xlsr53-espeak", {}).get("per_woord") or []
    if len(words_sv) == len(expected):
        by_category = defaultdict(list)
        for k, w in enumerate(words_sv):
            for cat in phone_tips(w, variants, words_espeak[k] if len(words_espeak) == len(words_sv) else None):
                by_category[cat].append(k)
        recurring = {p["id"] for p in patterns}
        order = sorted(by_category, key=lambda c: (c == "klank", c not in recurring, -len(by_category[c])))
        for cat in order:
            k = by_category[cat][0]
            if cat == "klank":
                w = words_sv[k]
                w_es = words_espeak[k] if len(words_espeak) == len(words_sv) else None
                f = next((f for f in w["fouten"] if not _is_normal(f, variants) and not _heard_by_other(f, w_es)), None)
                explanation = (
                    f"{describe_phone(f['verwacht'])} klonk als {describe_phone(f['gehoord'])}."
                    if f and f["soort"] == "anders"
                    else "Een klank in dit woord klonk anders."
                ) + " Luister naar het voorbeeld en vergelijk."
                tips.append(
                    {
                        "titel": f"Klank in „{w['woord']}”",
                        "uitleg": explanation,
                        "woord": shown_index[k],
                        "bron": "klanken",
                    }
                )
            else:
                title, explanation = INFO[cat]
                words = ", ".join(f"„{words_sv[x]['woord']}”" for x in by_category[cat][:3])
                tips.append(
                    {
                        "titel": title,
                        "uitleg": f"{explanation} (in {words})",
                        "woord": shown_index[k],
                        "bron": "klanken",
                        "categorie": cat,
                        "terugkerend": cat in recurring,
                    }
                )
    chosen, words = [], set()
    for t in tips:
        if t["woord"] in words and t["woord"] is not None:
            continue
        chosen.append(t)
        words.add(t["woord"])
        if len(chosen) == max_tips:
            break
    return chosen


def patterns(analyses, min_count=3, max_count=3):
    """Recurring phone errors in your latest recording per piece. analyses: [res], the 'resultaten' of recent
    recordings, one per piece."""
    variants = read_phone_variants().get(SCORE_PHONES)
    counts, examples = Counter(), defaultdict(list)
    n = 0
    for res in analyses:
        try:
            by_model = res["klanken"]
            words_sv = by_model[SCORE_PHONES]["per_woord"]
            words_espeak = (by_model.get("xlsr53-espeak") or {}).get("per_woord") or []
        except (KeyError, TypeError):
            continue
        n += 1
        for k, w in enumerate(words_sv):
            for cat in phone_tips(w, variants, words_espeak[k] if len(words_espeak) == len(words_sv) else None):
                if cat != "klank":
                    counts[cat] += 1
                    if w["woord"] not in examples[cat]:
                        examples[cat].append(w["woord"])
    return [
        {"id": c, "titel": INFO[c][0], "uitleg": INFO[c][1], "aantal": a, "voorbeelden": examples[c][:4], "opnames": n}
        for c, a in counts.most_common()
        if a >= min_count
    ][:max_count]


def score_of(piece_id, res):
    """Score on the frozen calibration (native speakers = 100, Dutch accent = 0)."""
    wh, by_model, mfa = res.get("whisper", {}), res.get("klanken", {}), res.get("mfa", {})
    calibration = read_calibration()
    components = score_components(
        wh if "fout" not in wh else None,
        {m: by_model.get(m) for m in PHONE_MODELS if isinstance(by_model.get(m), dict)},
        mfa.get("keuze"),
        native_per=(calibration or {}).get("native_per"),
    )
    return {
        **compare(raw_score(components), calibration),
        "onderdelen": {n: round(100 * v) for n, v in components.items()},
    }
