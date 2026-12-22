"""Example voice: Meta MMS-TTS Swedish (facebook/mms-tts-swe, CC BY-NC 4.0), used by make_examples.py.

Piper often mispronounces the sj sound (pilot: Whisper understood 10 of 23 sj/tj words of Piper-NST and 20 of 23 of
MMS). MMS learns from letters and audio.

MMS knows no punctuation (its tokenizer drops . , ? !) and reads a sentence in one breath. So every clause is spoken
separately and joined with a pause: short at a comma, longer at a full stop. A question still sounds like a statement.
Very short clauses ("Och du?") come out almost silent; they join the clause before them.
"""

import re

import numpy as np
import torch

MODEL = "/models/mms-tts-swe"
VOICE = "mms-tts-swe+pauzes2"  # kept in the .json: another voice or method makes everything anew
PAUSE = {",": 0.25, ";": 0.3, ":": 0.3, ".": 0.5, "!": 0.5, "?": 0.5}  # seconds of silence after the punctuation mark
MIN_WORDS = 3  # shorter clauses join the previous (or next) one


def clauses(text):
    """[(clause, pause after it)]: the text split at punctuation, short clauses joined."""
    parts = [
        (m.group(1).strip(), PAUSE.get(m.group(2)[:1], 0.0))
        for m in re.finditer(r"([^,;:.!?]+)([,;:.!?]*)", text)
        if m.group(1).strip()
    ]
    result = []
    for piece, pause in parts:
        if result and len(piece.split()) < MIN_WORDS:
            result[-1] = (f"{result[-1][0]} {piece}", pause)  # no pause in between, but the one after this clause
        elif result and len(result[-1][0].split()) < MIN_WORDS:
            result[-1] = (f"{result[-1][0]} {piece}", pause)  # the first clause is too short: join this one
        else:
            result.append((piece, pause))
    return result


def trim_silence(samples, sr, margin=0.04):
    """MMS adds silence around every clause; without this each pause would be over half a second longer."""
    n = int(0.01 * sr)
    energy = np.sqrt(np.convolve(samples**2, np.ones(n) / n, mode="same"))
    loud = np.flatnonzero(energy > 0.03 * energy.max())
    if not len(loud):
        return samples
    return samples[max(0, loud[0] - int(margin * sr)) : loud[-1] + int(margin * sr)]


def speak(model, tok, text):
    waves, parts = [], clauses(text)
    parts[-1] = (parts[-1][0], 0.1)  # no long silence at the end
    for piece, pause in parts:
        torch.manual_seed(1)  # VITS has noise in its pronunciation: a fixed seed makes it repeatable
        with torch.no_grad():
            samples = model(**tok(piece, return_tensors="pt")).waveform[0].numpy()
        if np.sqrt((samples**2).mean()) < 0.02:
            print(f"  warning: almost silent clause „{piece}”")
        waves.append(trim_silence(samples, model.config.sampling_rate))
        waves.append(np.zeros(int(pause * model.config.sampling_rate), dtype=np.float32))
    return np.concatenate(waves)
