"""Code shared by all images of the trainer: comparing texts, converting audio, the score and the verdict per word.
The choices (weights, thresholds, calibration) come from the pilot; see docs/RESEARCH.md and the git tag 'proef'.
"""

import os
import re
import unicodedata
from pathlib import Path

DATA = Path(os.environ.get("DATA", "/data"))


def row_of_request(request):
    """The sentence of an API request {"wav": path, "id": piece id, "tekst": text}."""
    return {"id": request.get("id", ""), "zweeds": request["tekst"]}


def extra_dictionary():
    """Pronunciations of words that the MFA dictionary lacks, mostly names, made by dictionary/make_dictionary.py:
    [(word, pronunciation)]. Empty when the file does not exist."""
    path = Path(os.environ.get("WOORDENBOEK_EXTRA", "/teksten/woordenboek_extra.dict"))
    if not path.exists():
        return []
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].strip():
            result.append((parts[0].strip(), parts[-1].strip()))
    return result


# ---------- comparing texts ----------

EQUAL_SPELLINGS = {"idag": "i dag"}  # spellings that count as equal


def _number_word(w):
    """A number that Whisper wrote in digits, in words: that is how the import writes the texts."""
    if w in EQUAL_SPELLINGS or not w.isdigit():
        return EQUAL_SPELLINGS.get(w, w)
    try:
        from num2words import num2words

        return num2words(int(w), lang="sv")
    except (ImportError, NotImplementedError, ValueError, OverflowError):
        return w


def normalise(text):
    """Lower case, no punctuation, numbers in words; for comparing sentences."""
    text = unicodedata.normalize("NFC", text.lower())
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(_number_word(w) for w in text.split())


def edit_operations(a, b):
    """Levenshtein alignment of two lists. Returns (distance, ops), ops being (kind, a_item, b_item) with kind in
    {'=', 'S', 'D', 'I'}."""
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    ops, i, j = [], n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            ops.append(("=" if a[i - 1] == b[j - 1] else "S", a[i - 1], b[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            ops.append(("D", a[i - 1], ""))
            i -= 1
        else:
            ops.append(("I", "", b[j - 1]))
            j -= 1
    return d[n][m], ops[::-1]


def error_rate(expected, recognised):
    """Operations as a fraction of the length of 'expected' (WER or PER)."""
    distance, _ = edit_operations(expected, recognised)
    return distance / max(len(expected), 1)


def describe_operations(ops):
    """Only the differences, readable: 'a→b', '-a', '+b'."""
    parts = []
    for kind, x, y in ops:
        if kind == "S":
            parts.append(f"{x}→{y}")
        elif kind == "D":
            parts.append(f"-{x}")
        elif kind == "I":
            parts.append(f"+{y}")
    return " ".join(parts)


# ---------- converting and cleaning audio (ffmpeg) ----------

LOW = "lowpass=f=80,lowpass=f=80"  # hum, and the pop when a microphone switches on
SPEECH = "highpass=f=80,highpass=f=80"  # everything that holds speech
POP_SEC = 0.6  # length of that pop (measured: about 0.6 s)


def _rms(source, filter_, start=None, end_at=None):
    """RMS (dB) of a part of the audio after a filter, by ffmpeg astats."""
    import subprocess

    trim = f"atrim={start or 0}" + (f":{end_at}" if end_at else "") + "," if start or end_at else ""
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(source),
            "-af",
            f"{trim}{filter_},astats=metadata=0:measure_overall=RMS_level:measure_perchannel=none",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    ).stderr
    m = re.findall(r"RMS level dB: (-?[\d.]+|-inf)", result)
    return float(m[-1]) if m and m[-1] != "-inf" else -120.0


def convert(source, target):
    """Recording → clean 16 kHz mono wav. When it starts with a pop (far more low sound than speech in the first
    0.25 s, typical for a headset that switches on), the first 0.6 s is dropped; hum below 80 Hz always goes.
    Returns information for a warning on the page."""
    import subprocess

    pop_low = _rms(source, LOW, 0, 0.25)
    # A real pop is loud, stops and is only in the low range; a voice that starts at once is not.
    low_after = _rms(source, LOW, 0.7)
    speech_start = _rms(source, SPEECH, 0, 0.25)
    pop = pop_low > -30 and pop_low > speech_start + 6 and pop_low > low_after + 12
    start = POP_SEC if pop else 0
    hum = _rms(source, LOW, max(start, 0.25))
    speech = _rms(source, SPEECH, start)
    af = (f"atrim=start={start},asetpts=PTS-STARTPTS," if pop else "") + SPEECH
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-af",
            af,
            "-ac",
            "1",
            "-ar",
            "16000",
            "-sample_fmt",
            "s16",
            str(target),
        ],
        check=True,
    )
    return {
        "plof_weggehaald": pop,
        "brom_db": round(hum, 1),
        "spraak_db": round(speech, 1),
        # The fundamental of a low voice is below 80 Hz too: only when the low range is louder than the speech is it
        # really hum (a fan, air flow).
        "veel_brom": hum > speech + 3 and hum > -40,
        "zacht": speech < -45,
    }


def serve(analyse, port):
    """Small internal JSON API: POST {"wav": path, "id": piece id, "tekst": text} → analysis.
    One request at a time (the models are not thread-safe); GET / is the health check."""
    import json
    import traceback
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, {"ok": True})

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                self._send(200, analyse(json.loads(self.rfile.read(n) or b"{}")))
            except Exception as e:  # noqa: BLE001 — reported to the web server
                traceback.print_exc()
                self._send(500, {"fout": repr(e)})

        def log_message(self, *a):
            pass

    print(f"API listens on port {port}", flush=True)
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


# ---------- score: how close is a recording to a native speaker? ----------
# One raw score (0–100) from three components, compared with the frozen calibration of the pilot: 0 = Dutch accent
# (Swedish text read by espeak-ng nl), 100 = median of native speakers (FLEURS).

SCORE_WEIGHT = {"klanken": 0.5, "verstaan": 0.3, "uitspraak": 0.2}
SCORE_PHONES = "xlsr300m-sv"  # for the explanation per word
PHONE_MODELS = ("xlsr300m-sv", "xlsr53-espeak")
NATIVE_PER = {"xlsr300m-sv": 0.25, "xlsr53-espeak": 0.40}  # replaced by the calibration
PHONE_WEIGHT = {"xlsr300m-sv": 0.75, "xlsr53-espeak": 0.25}
CALIBRATION = Path(os.environ.get("IJKING", "/calibration/score_calibration.json"))
PHONE_VARIANTS = Path(os.environ.get("KLANK_VARIANTEN", "/calibration/phone_variants.json"))
ACCENT_NAME = "Nederlands accent"


def target_variant(word):
    """The intended variant of the words in variants.tsv: always 'goed' (the pitch accent words of the pilot,
    anden/tanken, are not in the texts)."""
    return "goed"


def score_components(whisper=None, phones=None, choices=None, native_per=None):
    """Components (0–1) from the raw results; missing ones are left out.
    whisper: dict with wer_verwacht and woorden ('w:0.93 ...'); phones: {model: dict with per};
    choices: list of dicts with woord and gekozen (the variant that MFA chose)."""
    result = {}
    # Per phone model 1 − PER, divided by what a native speaker reaches with that model (at most 1). The Swedish
    # model weighs 75%: only that one really hears an accent (pilot: AUC 0.96 against 0.64 for espeak).
    native = native_per or NATIVE_PER
    rel = {
        m: min(1.0, max(0.0, 1 - float(r["per"])) / (1 - native.get(m, 0.3)))
        for m, r in (phones or {}).items()
        if r and r.get("per") not in (None, "")
    }
    if rel:
        weight = {m: PHONE_WEIGHT.get(m, 0.5) for m in rel}
        result["klanken"] = sum(weight[m] * v for m, v in rel.items()) / sum(weight.values())
    if whisper and whisper.get("wer_verwacht") not in (None, ""):
        confidence = [float(w.rsplit(":", 1)[1]) for w in str(whisper.get("woorden", "")).split() if ":" in w]
        good = max(0.0, 1 - float(whisper["wer_verwacht"]))
        result["verstaan"] = 0.75 * good + 0.25 * (sum(confidence) / len(confidence) if confidence else good)
    if choices:
        result["uitspraak"] = sum(r["gekozen"] == target_variant(r["woord"]) for r in choices) / len(choices)
    return result


def raw_score(components):
    weight_sum = sum(SCORE_WEIGHT[n] for n in components)
    return round(100 * sum(SCORE_WEIGHT[n] * v for n, v in components.items()) / weight_sum, 1) if weight_sum else None


def _read_json(path):
    import json

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_calibration():
    return _read_json(CALIBRATION)


def compare(raw, calibration):
    """Raw score on a scale with two fixed points: 0 = median of the Dutch accent anchor, 100 = median of the native
    speakers. Plus percentile and level. 'As a native speaker' only from their 25th percentile: strict enough that
    the accent anchor (almost) never reaches it."""
    if raw is None or not calibration:
        return {"ruw": raw}
    s = calibration["scores"]
    percentile = round(100 * sum(x <= raw for x in s) / len(s))
    zero = (calibration.get("anker") or {}).get("mediaan")
    accent = (calibration.get("anker") or {}).get("accent", ACCENT_NAME)
    if zero is not None and calibration["mediaan"] > zero:
        scale = round(100 * (raw - zero) / (calibration["mediaan"] - zero))
    else:
        scale = round(100 * raw / calibration["mediaan"]) if calibration["mediaan"] else None
    likeness = None if scale is None else max(0, min(100, scale))
    if raw >= calibration.get("p25", calibration["p10"]):
        level = "als een moedertaalspreker"
    elif likeness is not None and likeness >= 50:
        level = "met een licht accent"
    elif likeness is not None and likeness > 0:
        level = "met een duidelijk accent"
    else:
        level = f"met een sterk {accent}"
    return {"ruw": raw, "percentiel": percentile, "gelijkenis": likeness, "niveau": level, "nul": accent}


# ---------- verdict per word (phones): only deviations that native speakers do NOT make ----------
# The expected phones come from the MFA dictionary. Real speakers deviate from it all the time; which deviations are
# normal was learned from native speakers in the pilot (frozen in phone_variants.json).

PHONE_NAME = {
    "ɧ": "sj-klank (sj, sk, stj)",
    "ɕ": "tj-klank (tj, k vóór e/i/y/ä/ö)",
    "ʉ": "Zweedse u (hus)",
    "ɵ": "korte Zweedse u (buss)",
    "u": "o-klank (sol, als oe)",
    "ʊ": "korte o (ost)",
    "o": "å (lang)",
    "ɔ": "korte å/o",
    "y": "y (ny)",
    "ʏ": "korte y",
    "ø": "ö (lang)",
    "œ": "korte ö",
    "ɛ": "ä/e (kort)",
    "e": "e (lang)",
    "ɪ": "korte i",
    "i": "i",
    "ɑ": "lange a",
    "a": "korte a",
    "ŋ": "ng-klank",
    "ʂ": "rs-klank",
    "r": "r",
    "j": "j (ook g/gj/hj)",
    "v": "v (ook w)",
}

# Vowel pairs that differ only in length or openness (the phone recogniser does not hear length): 'let_op' at most.
NEAR = {
    frozenset(p)
    for p in [("e", "ɛ"), ("i", "ɪ"), ("u", "ʊ"), ("o", "ɔ"), ("a", "ɑ"), ("y", "ʏ"), ("ø", "œ"), ("ʉ", "ɵ")]
}


def describe_phone(k):
    return f"{PHONE_NAME[k]} [{k}]" if k in PHONE_NAME else f"[{k}]"


def read_phone_variants():
    return _read_json(PHONE_VARIANTS) or {}


def judge_phones(w, variants=None):
    """Verdict on one word of the phone recogniser (an item of per_woord): ('goed'|'let_op'|'fout', explanation|None).
    variants: what native speakers do according to this model."""
    if w.get("score") is None or not w.get("fouten"):
        return "goed", None
    variants = variants or {}
    different_ok = {tuple(x) for x in variants.get("anders", [])}
    dropped_ok, extra_ok = set(variants.get("weg", [])), set(variants.get("extra", []))
    n_expected = len(w["verwacht"].split())
    good = round(w["score"] * (n_expected + sum(f["soort"] == "extra" for f in w["fouten"])))
    usual, minor, real = 0, [], []
    for f in w["fouten"]:
        if (
            (f["soort"] == "anders" and (f["verwacht"], f["gehoord"]) in different_ok)
            or (f["soort"] == "weg" and f["verwacht"] in dropped_ok)
            or (f["soort"] == "extra" and f["gehoord"] in extra_ok)
        ):
            usual += f["soort"] != "extra"
        elif f["soort"] == "anders" and frozenset((f["verwacht"], f["gehoord"])) in NEAR:
            minor.append(f)
        else:
            real.append(f)
    n = n_expected + sum(f["soort"] == "extra" for f in real + minor)
    score = (good + usual + 0.5 * len(minor)) / max(n, 1)
    # One deviating phone says little: the recogniser is often wrong about native speakers too. With 'score < 0.6'
    # 18% of the words of Swedes get a remark, and 35% with a Dutch accent (pilot).
    if not real or score >= 0.6:
        return "goed", None
    parts = []
    for f in real + minor:
        if f["soort"] == "anders":
            parts.append(
                f"{describe_phone(f['verwacht'])} klonk als {describe_phone(f['gehoord'])}"
                + (" (bijna goed: lengte/openheid)" if f in minor else "")
            )
        elif f["soort"] == "weg":
            parts.append(f"{describe_phone(f['verwacht'])} niet gehoord")
        else:
            parts.append(f"extra {describe_phone(f['gehoord'])}")
    heard = f"verwacht [{w['verwacht']}], gehoord [{w['herkend'] or '–'}]"
    text = (
        f"klanken: de meeste klanken wijken af ({heard})"
        if len(parts) > 3
        else "klanken: " + "; ".join(parts) + f" ({heard})"
    )
    # 'fout' only when most of the word sounds different and there are at least two real deviations.
    return ("fout" if score < 0.34 and len(real) >= 2 else "let_op"), text
