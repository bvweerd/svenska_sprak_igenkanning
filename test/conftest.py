"""Starts the real web server with stand-ins for the three model services (they need several GB of models)."""

import json
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests

APP = Path(__file__).parent.parent / "app"
CALIBRATION = APP / "calibration"
os.environ.setdefault("IJKING", str(CALIBRATION / "score_calibration.json"))
os.environ.setdefault("KLANK_VARIANTEN", str(CALIBRATION / "phone_variants.json"))

TEXT = "Hej! Mitt hus är stort. Ditt hus är litet."


def piece(piece_id, text):
    return {"id": piece_id, "tekst": text}


TEXTS = {
    "teksten": [
        {
            "site": "A",
            "hoofdstuk": 1,
            "niveau": "A1",
            "thema": "Kennismaken",
            "id": "A-H01-huset",
            "soort": "lezen",
            "soort_naam": "Leestekst",
            "titel": "Huset",
            "titel_nl": "Lezen",
            "stukken": [
                piece("A-H01-huset-1", TEXT),
                piece("A-H01-huset-2", "Jag heter Fleur."),
                piece("A-H01-huset-3", "Tack!"),
            ],
        },
        {
            "site": "B",
            "hoofdstuk": 2,
            "niveau": "B1",
            "thema": "Arbete",
            "id": "B-H02-jobb",
            "soort": "dialoog",
            "soort_naam": "Dialoog",
            "titel": "Jobbet",
            "titel_nl": "Lees de dialoog",
            "stukken": [piece("B-H02-jobb-1", "Vad jobbar du med?")],
        },
    ]
}


def wait_until(condition, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := condition():
            return result
        time.sleep(0.05)
    raise AssertionError(f"not true after {seconds} s")


def write_wav(path, seconds=1.0, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(
            b"".join(
                struct.pack("<h", int(9000 * math.sin(2 * math.pi * 300 * i / rate)))
                for i in range(int(seconds * rate))
            )
        )
    return path


def phones(word, wrong=False):
    """One word in the answer of the phone recogniser; wrong: every phone differs."""
    expected = {"hus": "h ʉ s"}.get(word, "a b k")
    if not wrong:
        return {"woord": word, "verwacht": expected, "herkend": expected, "fouten": [], "score": 1.0}
    faults = [{"soort": "anders", "verwacht": p, "gehoord": "m"} for p in expected.split()]
    return {"woord": word, "verwacht": expected, "herkend": "m m m", "fouten": faults, "score": 0.0}


class Models:
    """The three model services. Tests change the answers, hold them back, or let them fail."""

    def __init__(self):
        self.go = threading.Event()
        self.go.set()
        self.requests, self.fail, self.heard, self.wrong_phones, self.choices = [], set(), None, set(), []
        self.servers = {name: self._serve(name) for name in ("whisper", "klanken", "mfa")}

    def reset(self):
        self.go.set()
        self.requests, self.fail, self.heard, self.wrong_phones, self.choices = [], set(), None, set(), []

    def answer(self, name, request):
        words = [w.strip(".,!?").lower() for w in request["tekst"].split()]
        if name == "whisper":
            heard = self.heard or request["tekst"]
            wrong = sum(a != b for a, b in zip(heard.split(), request["tekst"].split(), strict=False))
            return {
                "herkend": heard,
                "wer_verwacht": wrong / len(words),
                "woorden": " ".join(f"{w}:0.95" for w in heard.split()),
            }
        if name == "klanken":
            result = [phones(w, i in self.wrong_phones) for i, w in enumerate(words)]
            return {m: {"per": 0.2, "per_woord": result} for m in ("xlsr300m-sv", "xlsr53-espeak")}
        return {
            "woorden": [{"woord": w, "start": i * 0.1, "duur_ms": 90, "klanken": ""} for i, w in enumerate(words)],
            "keuze": self.choices,
        }

    def _serve(self, name):
        models = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, code, data):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(200, {"ok": True})

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                models.requests.append((name, request))
                models.go.wait(30)
                if name in models.fail:
                    self.reply(500, {"fout": "broken"})
                else:
                    self.reply(200, models.answer(name, request))

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def environment(self):
        return {f"{name.upper()}_API": f"http://127.0.0.1:{s.server_port}" for name, s in self.servers.items()}


class Trainer:
    def __init__(self, directory, models):
        self.data, self.texts, self.models = directory / "data", directory / "teksten.json", models
        self.texts.write_text(json.dumps(TEXTS), encoding="utf-8")
        # The image has all files in one directory
        self.code = directory / "code"
        self.code.mkdir()
        for file in (APP / "common/shared.py", APP / "services/mfa/variants.tsv", *(APP / "web").glob("*.*")):
            shutil.copy(file, self.code)
        self.log = directory / "log.txt"
        self.process = None

    def start(self):
        environment = {
            **os.environ,
            **self.models.environment(),
            "DATA": str(self.data),
            "TEKSTEN": str(self.texts),
            "GEBRUIKERS": "Anna,Björn",
            "POORT": "0",
            "CADDY_ROOT": str(self.data / "root.crt"),
        }
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-u", "server.py"],
                cwd=self.code,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        line = wait_until(lambda: next((x for x in self.log.read_text().splitlines() if " on port " in x), None))
        self.url = "http://127.0.0.1:" + line.split(" on port ")[1].split()[0]
        return self

    def stop(self):
        self.process.terminate()
        self.process.wait(10)

    def get(self, path):
        return requests.get(self.url + path, timeout=10)

    def post(self, path, **kwargs):
        return requests.post(self.url + path, timeout=30, **kwargs)

    def record(self, piece_id="A-H01-huset-1", user="anna", seconds=1.0, **kwargs):
        audio = write_wav(self.data.parent / "in.wav", seconds).read_bytes()
        return self.post(
            f"/api/opname?gebruiker={user}&stuk={piece_id}",
            data=audio,
            headers={"Content-Type": "audio/wav", **kwargs.pop("headers", {})},
            **kwargs,
        )

    def result(self, name, user="anna"):
        def finished():
            answer = self.get(f"/api/{user}/analyse/{name}").json()
            return answer if answer["status"] in ("klaar", "mislukt") else None

        return wait_until(finished)


@pytest.fixture(scope="session")
def all_models():
    return Models()


@pytest.fixture
def models(all_models):
    all_models.reset()
    yield all_models
    all_models.go.set()


@pytest.fixture
def trainer(tmp_path, models):
    trainer = Trainer(tmp_path, models).start()
    yield trainer
    trainer.stop()
