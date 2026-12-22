"""How do you say it? Two phone recognisers (wav2vec2) write down which phones were said, without a language model that
'corrects' the sentence; compared with the expected pronunciation in the swedish_mfa dictionary. Internal API.

Both sides are made coarse (no length, tone, dental or aspiration marks), because the models each have their own set of
phones. What remains is enough for sj/tj/k and u/y/oe. The espeak model has no ɧ (sj); the Swedish model writes 'sx'.

POST {"wav": path, "id": piece id, "tekst": text} → {model: {herkend, verwacht, per, verschillen, per_woord}}
"""

import os
import re
import time
import unicodedata

import soundfile as sf
import torch
from transformers import AutoProcessor, Wav2Vec2ForCTC

from shared import describe_operations, edit_operations, error_rate, extra_dictionary, normalise, row_of_request, serve

MODELS = {
    "xlsr53-espeak": "/models/wav2vec2-xlsr-53-espeak-cv-ft",
    "xlsr300m-sv": "/models/wav2vec2-xls-r-phoneme-300m-sv",
}
DICTIONARY = os.environ.get("WOORDENBOEK", "/models/swedish_mfa.dict")
SAME_PHONE = {"sx": "ɧ", "ʃ": "ɧ", "ʈ": "t", "ɖ": "d", "ɳ": "n", "ɭ": "l", "ʋ": "v", "ɐ": "a", "ə": "ɛ"}


def coarse(phone):
    """Makes one phone coarse: no length, tone, stress or diacritics."""
    k = unicodedata.normalize("NFD", phone)
    k = "".join(c for c in k if not unicodedata.combining(c))
    k = re.sub(r"[ːˑˈˌ˥˦˧˨˩ʰ0-9.:^]", "", k)
    return SAME_PHONE.get(k, k)


def read_dictionary():
    dictionary = {}
    with open(DICTIONARY, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2 and parts[0] not in dictionary:
                dictionary[parts[0]] = parts[-1].split()
    return dictionary


def word_phones(text, dictionary):
    """Per word the expected (coarse) phones: [(word, [phone, ...]), ...]; empty when the word is unknown."""
    return [(w, [g for g in (coarse(k) for k in dictionary.get(w, [])) if g]) for w in normalise(text).split()]


def per_word(words, ops):
    """Divides the alignment of the phones over the words: which phones of which word deviate.
    ops comes from edit_operations(expected, recognised), expected being the phones of all words in a row."""
    owner = [i for i, (_, ks) in enumerate(words) for _ in ks]  # word number per expected phone
    result = [
        {"woord": w, "verwacht": " ".join(ks), "herkend": [], "fouten": [], "goed": 0, "n": len(ks)} for w, ks in words
    ]

    def boundary(pos):
        """Words around the boundary before expected phone pos: (previous, unknown words in between, following)."""
        previous = owner[pos - 1] if pos > 0 else -1
        following = owner[pos] if pos < len(owner) else len(words)
        return previous, [i for i in range(previous + 1, following) if not words[i][1]], following

    def place(i, b, as_error):
        result[i]["herkend"].append(b)
        if as_error:
            result[i]["fouten"].append({"soort": "extra", "gehoord": b})
            result[i]["n"] += 1

    pos, waiting = 0, []  # waiting: extra phones on a word boundary, not yet assigned
    for kind, a, b in ops:
        if kind == "I":
            previous, unknown, following = boundary(pos)
            if unknown:  # phones of a word that the dictionary lacks
                place(unknown[0], b, False)
            elif 0 <= previous == (owner[pos] if pos < len(owner) else None):
                place(previous, b, True)  # inside a word
            else:
                waiting.append(b)  # on the boundary: depends on what follows
            continue
        i = owner[pos]
        if waiting:
            # When the next word goes wrong at once, the extra phone belongs to it; otherwise to the previous one.
            previous = owner[pos - 1] if pos > 0 else i
            target = i if kind != "=" or pos == 0 else previous
            for x in waiting:
                place(target, x, True)
            waiting = []
        pos += 1
        if kind == "=":
            result[i]["herkend"].append(b)
            result[i]["goed"] += 1
        elif kind == "S":
            result[i]["herkend"].append(b)
            result[i]["fouten"].append({"soort": "anders", "verwacht": a, "gehoord": b})
        else:
            result[i]["fouten"].append({"soort": "weg", "verwacht": a})
    for x in waiting:  # extra phones at the end
        if owner:
            place(owner[-1], x, True)
    for u in result:
        u["herkend"] = " ".join(u["herkend"])
        good, n = u.pop("goed"), u.pop("n")
        u["score"] = round(good / n, 2) if u["verwacht"] and n else None  # None: not in the dictionary
    return result


def recognise(model, processor, wav):
    audio, sr = sf.read(wav, dtype="float32")
    assert sr == 16000, f"{wav}: expected 16 kHz, got {sr}"
    inputs = processor(audio, sampling_rate=16000, return_tensors="pt")
    with torch.inference_mode():
        logits = model(inputs.input_values).logits
    ids = torch.argmax(logits, dim=-1)[0].tolist()
    # Own CTC decoding: join repetitions, drop blank tokens. That keeps phones of several characters (eː, sx) whole,
    # also with a tokenizer that glues everything together.
    merged = [i for n, i in enumerate(ids) if n == 0 or i != ids[n - 1]]
    tokens = processor.tokenizer.convert_ids_to_tokens(merged)
    blank = set(processor.tokenizer.all_special_tokens) | {"|", "<pad>", "<s>", "</s>", "<unk>"}
    return [t for t in tokens if t not in blank]


def analyse(model, processor, dictionary, wav, r):
    t0 = time.perf_counter()
    raw = recognise(model, processor, str(wav))
    recognised = [g for g in (coarse(k) for k in raw) if g]
    words = word_phones(r["zweeds"], dictionary)
    expected = [k for _, ks in words for k in ks]
    _, ops = edit_operations(expected, recognised)
    return {
        "verwacht": " ".join(expected),
        "herkend": " ".join(recognised),
        "herkend_ruw": " ".join(raw),
        "per": round(error_rate(expected, recognised), 3),
        "verschillen": describe_operations(ops),
        "per_woord": per_word(words, ops),
        "sec": round(time.perf_counter() - t0, 2),
    }


def main():
    # KLANKEN_THREADS: as many as the container has cores. More threads than cores is slower
    # (measured: 16 threads on 2 cores take 62 s instead of about 15 s).
    torch.set_num_threads(int(os.environ.get("KLANKEN_THREADS", 0)) or os.cpu_count() or 2)
    base = read_dictionary()
    models = {
        name: (Wav2Vec2ForCTC.from_pretrained(path).eval(), AutoProcessor.from_pretrained(path))
        for name, path in MODELS.items()
    }

    def analyse_request(v):
        # Words that the dictionary lacks (names in the texts) come from MFA's G2P. Read at every request, so that an
        # updated file counts at once, as in the MFA API; the dictionary goes first.
        extra = {}
        for word, pronunciation in extra_dictionary():
            extra.setdefault(word, pronunciation.split())
        dictionary = {**extra, **base}
        r = row_of_request(v)
        return {name: analyse(m, p, dictionary, v["wav"], r) for name, (m, p) in models.items()}

    serve(analyse_request, 8002)


if __name__ == "__main__":
    main()
