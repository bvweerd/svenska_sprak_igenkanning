"""Example voice for all practice pieces: a background task that does not overload the processor.

Per piece: MMS-TTS Swedish (with pauses at punctuation, see example_voice.py) → data/voorbeeld/<piece>.wav, then the
word times of the MFA API → data/voorbeeld/<piece>.json.
- 1 thread, lowest priority (nice 19) and a container with 1 core (docker-compose.yml);
- waits while a recording is analysed or queued (the users go first);
- only new or changed pieces (the .json holds the text); examples of removed pieces are deleted;
- the A texts first, then B, the vocabulary last.
"""

import json
import os
import time
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from transformers import AutoTokenizer, VitsModel

from example_voice import MODEL, VOICE, speak

DATA = Path(os.environ.get("DATA", "/data"))
TEXTS_FILE = Path(os.environ.get("TEKSTEN", "/teksten/teksten.json"))
OUTPUT = DATA / "voorbeeld"
WEB = os.environ.get("WEB", "http://web:8080")
MFA = os.environ.get("MFA_API", "http://mfa-api:8003")
RESTART_AFTER = int(os.environ.get("OPNIEUW_NA", 100))  # pieces per run (see below)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def read_json_file(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def find_work():
    d = read_json_file(TEXTS_FILE)
    if not d or not d.get("teksten"):
        # No (readable) texts: do nothing, and above all do not clean up, or all examples would go.
        log(f"no texts in {TEXTS_FILE}; waiting")
        return [], 0
    order = sorted(d["teksten"], key=lambda t: (t["soort"] == "woordenschat", t["site"], t["hoofdstuk"]))
    pieces = [s for t in order for s in t["stukken"]]
    ids = {s["id"] for s in pieces}
    for f in OUTPUT.glob("*.*"):  # pieces that no longer exist
        if f.stem not in ids:
            f.unlink(missing_ok=True)
    todo = []
    for s in pieces:
        j = read_json_file(OUTPUT / f"{s['id']}.json")
        if not j or j.get("tekst") != s["tekst"] or j.get("stem") != VOICE or not (OUTPUT / f"{s['id']}.wav").exists():
            todo.append((s, "wav"))
        elif j.get("woorden") is None and time.time() - j.get("geprobeerd", 0) > 600:
            todo.append((s, "times"))  ## the alignment failed: again after 10 minutes
    return todo, len(pieces)


def wait_until_idle():
    """Waits while there is an analysis, or while the web server cannot be reached."""
    while True:
        try:
            with urllib.request.urlopen(f"{WEB}/api/wachtrij", timeout=5) as r:
                w = json.load(r)
            if not w["lengte"] and not w["bezig"]:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(10)


def times(wav, piece):
    data = json.dumps({"wav": str(wav), "id": piece["id"], "tekst": piece["tekst"], "alleen_tijden": True}).encode()
    req = urllib.request.Request(MFA, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.load(r)
    if "fout" in d:
        raise RuntimeError(d["fout"])
    return [
        [w["start"], round(w["start"] + w["duur_ms"] / 1000, 3), w["woord"]]
        for w in d["woorden"]
        if w["woord"] not in ("", "<eps>", "<unk>")
    ]  # <eps>: the pauses at punctuation


def main():
    os.nice(19)
    torch.set_num_threads(1)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    model = tok = None
    done = 0
    while True:
        todo, total = find_work()
        if not todo:
            time.sleep(120)
            continue
        log(f"{len(todo)} of {total} pieces to do")
        for piece, what in todo[:20]:  # then look again: the import may have run
            wait_until_idle()
            wav, j = OUTPUT / f"{piece['id']}.wav", OUTPUT / f"{piece['id']}.json"
            t0 = time.time()
            if what == "wav":
                if model is None:
                    model, tok = VitsModel.from_pretrained(MODEL), AutoTokenizer.from_pretrained(MODEL)
                samples = speak(model, tok, piece["tekst"])
                sf.write(str(wav), np.clip(samples, -1, 1), model.config.sampling_rate, subtype="PCM_16")
            info = {"tekst": piece["tekst"], "stem": VOICE, "woorden": None, "geprobeerd": time.time()}
            wait_until_idle()
            try:
                info["woorden"] = times(wav, piece)
            except Exception as e:  # noqa: BLE001 — the example itself is there; the times later
                log(f"{piece['id']}: alignment failed: {e}")
            j.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            log(f"{piece['id']}: done in {time.time() - t0:.0f} s")
            done += 1
            if done >= RESTART_AFTER:
                # PyTorch memory fragments with ever different input lengths and grows per piece; Docker restarts the task
                # at once (restart: unless-stopped) and it continues where it was.
                log(f"{done} pieces done: restarting to free memory")
                return


if __name__ == "__main__":
    main()
