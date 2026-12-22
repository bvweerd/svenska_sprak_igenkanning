"""What do you say? KB-Whisper (KBLab) with faster-whisper on the CPU, as internal API for the web server.

POST {"wav": path (16 kHz mono), "id": piece id, "tekst": expected text} → recognised text, word error rate against
the text, and the confidence per word.
"""

import os
import time
import wave

import numpy as np
from faster_whisper import WhisperModel

from shared import error_rate, normalise, row_of_request, serve

FOLDER = os.environ.get("WHISPER_MAP", "/models")
SIZE = os.environ.get("WHISPER_API_MODEL", "small")
THREADS = int(os.environ.get("WHISPER_THREADS", "0"))  # 0 = all cores


def read_wav(path):
    """16 kHz mono 16-bit wav (made by the web server) → float32 array. Reading it here avoids version problems
    with PyAV in faster-whisper."""
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1, f"{path}: not 16 kHz mono"
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def analyse(model, wav, r):
    t0 = time.perf_counter()
    # No previous text as context: every recording stands alone.
    segments, _ = model.transcribe(
        read_wav(wav),
        language="sv",
        beam_size=5,
        condition_on_previous_text=False,
        word_timestamps=True,
        vad_filter=False,
    )
    segments = list(segments)
    recognised = " ".join(s.text.strip() for s in segments).strip()
    words = [w for s in segments for w in (s.words or [])]
    return {
        "model": f"kb-whisper-{SIZE}",
        "id": r["id"],
        "verwacht": r["zweeds"],
        "herkend": recognised,
        "wer_verwacht": round(error_rate(normalise(r["zweeds"]).split(), normalise(recognised).split()), 3),
        "laagste_woordzekerheid": round(min((w.probability for w in words), default=0), 3),
        "woorden": " ".join(f"{w.word.strip()}:{w.probability:.2f}" for w in words),
        "sec": round(time.perf_counter() - t0, 2),
    }


def main():
    model = WhisperModel(f"{FOLDER}/kb-whisper-{SIZE}", device="cpu", compute_type="int8", cpu_threads=THREADS)
    serve(lambda v: analyse(model, v["wav"], row_of_request(v)), 8001)


if __name__ == "__main__":
    main()
