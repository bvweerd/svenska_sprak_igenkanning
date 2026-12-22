"""Swedish pronunciation trainer: read practice pieces aloud, record them and get feedback.

- Texts: teksten/teksten.json (in git, made by importer/), /teksten in the container.
- Example voice: data/voorbeeld/<piece>.wav + .json with word times (example/, a background task).
- Recordings per user: data/opnames/<user>/<piece>__<timestamp>.{webm|m4a|…} (original), -16k.wav (cleaned),
  .meta.json (text, microphone) and .json (analysis); index.json has the verdict per recording.
- One queue, one analysis at a time, the three analyses one after the other: that keeps a light server usable.
Keys in stored files and in the HTTP API are Dutch: existing recordings and the page depend on them.
"""

import json
import os
import queue
import re
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from coach import choices_by_position, choose_tips, nothing_heard, patterns, score_of, set_names, verdict, word_times
from shared import SCORE_PHONES, convert, edit_operations, judge_phones, normalise, read_phone_variants, target_variant

DATA = Path(os.environ.get("DATA", "/data"))
TEXTS_FILE = Path(os.environ.get("TEKSTEN", "/teksten/teksten.json"))
RECORDINGS = DATA / "opnames"
EXAMPLES = DATA / "voorbeeld"
CADDY_ROOT = Path(os.environ.get("CADDY_ROOT", "/caddy/caddy/pki/authorities/local/root.crt"))
HERE = Path(__file__).parent
API = {  # in the order of the analysis
    "whisper": os.environ.get("WHISPER_API", "http://whisper-api:8001"),
    "klanken": os.environ.get("KLANKEN_API", "http://klanken-api:8002"),
    "mfa": os.environ.get("MFA_API", "http://mfa-api:8003"),
}
EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/aac": "aac",
}
NAME = re.compile(r"[A-Za-z0-9-]+__\d{8}-\d{6}")
MAX_RECORDING = 50 * 1024 * 1024  # the same as max_size in the Caddyfile
PATTERN_PIECES = 30  # patterns over the latest recording of this many recently practised pieces


def slug(t):
    import unicodedata

    t = unicodedata.normalize("NFKD", t.lower())
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in t if not unicodedata.combining(c))).strip("-")


USERS = {slug(n): n.strip() for n in os.environ.get("GEBRUIKERS", "Gebruiker 1,Gebruiker 2").split(",") if n.strip()}


def read_explanations():
    result = {}
    for line in (HERE / "variants.tsv").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            d = line.split("\t")
            result[(d[0], d[1])] = d[3] if len(d) > 3 else d[2]
    return result


EXPLANATIONS = read_explanations()


# ---------- texts (read again when the import ran) ----------


class Texts:
    def __init__(self):
        self.mtime, self.data, self.pieces, self.lock = None, {"teksten": []}, {}, threading.Lock()

    def refresh(self):
        with self.lock:
            try:
                m = TEXTS_FILE.stat().st_mtime
            except OSError:
                return
            if m == self.mtime:
                return
            try:
                data = json.loads(TEXTS_FILE.read_text(encoding="utf-8"))
                pieces = {
                    s["id"]: dict(s, tekst_id=t["id"], nr=i + 1, van=len(t["stukken"]))
                    for t in data["teksten"]
                    for i, s in enumerate(t["stukken"])
                }
            except (OSError, ValueError, KeyError, TypeError):
                # For example halfway a 'git pull': continue with the old texts and try again later.
                traceback.print_exc()
                return
            self.data, self.pieces, self.mtime = data, pieces, m
            set_names(s["tekst"] for s in pieces.values())

    def piece(self, piece_id):
        self.refresh()
        return self.pieces.get(piece_id)


TEXTS = Texts()


def row(piece):
    return {"id": piece["id"], "zweeds": piece["tekst"]}


# ---------- example voice ----------


def example(piece):
    """(wav, word times) of the example voice when it belongs to the current text; otherwise (None, [])."""
    j, w = EXAMPLES / f"{piece['id']}.json", EXAMPLES / f"{piece['id']}.wav"
    try:
        d = json.loads(j.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    if d.get("tekst") != piece["tekst"] or not w.exists():
        return None, []
    return w, [tuple(x) for x in d.get("woorden") or [] if x[2] not in ("", "<eps>", "<unk>")]  # <eps> = pause


_example_progress = {"t": 0, "uit": None}


def example_progress():
    if time.time() - _example_progress["t"] > 60:
        TEXTS.refresh()
        finished = sum(example(s)[0] is not None for s in TEXTS.pieces.values())
        _example_progress.update(t=time.time(), uit={"klaar": finished, "totaal": len(TEXTS.pieces)})
    return _example_progress["uit"]


# ---------- storage per user ----------


def folder_of(user):
    m = RECORDINGS / user
    m.mkdir(parents=True, exist_ok=True)
    return m


_index_lock = threading.Lock()


def read_index(user):
    try:
        return json.loads((folder_of(user) / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    """Replaces in one step: a reader sees the old or the new file, never half of one."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def update_index(user, name, values, replace_all=False):
    """Updates the verdict of a recording in index.json; replace_all=True drops the old fields."""
    with _index_lock:
        idx = read_index(user)
        idx[name] = dict(values) if replace_all else dict(idx.get(name, {}), **values)
        write_json(folder_of(user) / "index.json", idx)


def new_recording(user, piece_id, ext, audio):
    """Stores the recording under a free name; two in the same second must not overwrite each other."""
    m, t = folder_of(user), time.time()
    with _index_lock:
        while any(m.glob(f"{(name := f'{piece_id}__' + time.strftime('%Y%m%d-%H%M%S', time.localtime(t)))}[.-]*")):
            t += 1
        source = m / f"{name}.{ext}"
        source.write_bytes(audio)
    return name, source


def time_of(name):
    s = name.split("__")[1]
    return f"{s[6:8]}-{s[4:6]}-{s[:4]} {s[9:11]}:{s[11:13]}"


def recent_analyses(user):
    """The results of the latest recording of the most recently practised pieces (for the patterns)."""
    idx = read_index(user)
    latest = {}
    for name in sorted(idx):
        if idx[name].get("klaar"):
            latest[idx[name]["stuk"]] = name
    result = []
    # By time (the part after '__'), not by name, or the alphabetically last pieces would count instead of the recent.
    for name in sorted(latest.values(), key=lambda n: n.split("__")[1])[-PATTERN_PIECES:]:
        try:
            result.append(json.loads((folder_of(user) / f"{name}.json").read_text(encoding="utf-8"))["resultaten"])
        except (OSError, ValueError, KeyError):
            pass
    return result


# ---------- analysis ----------


def ask(name, wav, piece):
    data = json.dumps({"wav": str(wav), "id": piece["id"], "tekst": piece["tekst"]}).encode()
    req = urllib.request.Request(API[name], data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            return json.load(resp)
    except Exception as e:  # noqa: BLE001
        return {"fout": f"{name}: {e}"}


def judge_words(piece_id, r, res):
    """Per word goed / let_op / fout with an explanation (Whisper, phone recogniser, MFA), as in the pilot."""
    shown = r["zweeds"].split()
    normal_words = [normalise(w).split() for w in shown]
    expected = [w for ws in normal_words for w in ws]
    info = [{"fouten": [], "let_op": []} for _ in expected]
    wh = res.get("whisper", {})
    if "herkend" in wh:
        recognised = normalise(wh["herkend"]).split()
        confidence = []
        for piece in str(wh.get("woorden", "")).split():
            text, _, p = piece.rpartition(":")
            confidence += [float(p)] * len(normalise(text).split())
        if len(confidence) != len(recognised):
            confidence = [None] * len(recognised)
        _, ops = edit_operations(expected, recognised)
        i = j = 0
        for kind, a, b in ops:
            if kind == "I":
                if i < len(info):
                    info[i]["let_op"].append(f"daarvoor hoorde Whisper nog „{b}”")
                j += 1
                continue
            if kind == "=":
                p = confidence[j]
                if p is not None and p < 0.5:
                    info[i]["let_op"].append(f"Whisper twijfelde (zekerheid {round(100 * p)}%)")
            elif kind == "S":
                info[i]["fouten"].append(f"Whisper verstond „{b}”")
            else:
                info[i]["fouten"].append("Whisper hoorde dit woord niet")
            i += 1
            j += kind != "D"
    variants = read_phone_variants().get(SCORE_PHONES)
    words_sv = res.get("klanken", {}).get(SCORE_PHONES, {}).get("per_woord") or []
    if len(words_sv) == len(expected):
        for i, w in enumerate(words_sv):
            if w["score"] is None or not w["fouten"]:
                continue
            status, text = judge_phones(w, variants)
            if text:
                (info[i]["fouten"] if status == "fout" else info[i]["let_op"]).append(text)
    for i, k in choices_by_position(expected, res):
        target = target_variant(k["woord"])
        if k["gekozen"] != target:
            explanation = EXPLANATIONS.get((k["woord"], k["gekozen"]), k["gekozen"])
            info[i]["fouten"].append(
                f"klonk als {explanation}; bedoeld: {EXPLANATIONS.get((k['woord'], target), target)}"
            )
    result, i = [], 0
    for text, ws in zip(shown, normal_words):
        parts = info[i : i + len(ws)]
        i += len(ws)
        errors = [x for d in parts for x in d["fouten"]]
        attention = [x for d in parts for x in d["let_op"]]
        result.append(
            {
                "tekst": text,
                "status": "fout" if errors else "let_op" if attention else "goed",
                "uitleg": errors + attention,
            }
        )
    return result


def sound_messages(sound):
    result = []
    if sound.get("zacht"):
        result.append("De opname is erg zacht: spreek wat luider of zet de microfoon harder.")
    if sound.get("veel_brom"):
        result.append(
            f"Veel laag bromgeluid in de opname ({sound['brom_db']} dB, je stem {sound['spraak_db']} dB): "
            "dat maakt de analyse onbetrouwbaar. Houd de microfoon iets opzij van je mond en zet "
            "ventilatoren uit."
        )
    return result


def analyse(user, name):
    """Analyses a recording (the three APIs one after the other); stores <name>.json and the verdict in the index."""
    m = folder_of(user)
    meta = json.loads((m / f"{name}.meta.json").read_text(encoding="utf-8"))
    piece = {"id": meta["stuk"], "tekst": meta["tekst"]}
    wav = m / f"{name}-16k.wav"
    t0 = time.perf_counter()
    res = {}
    for api in API:
        QUEUE.current = {"gebruiker": user, "naam": name, "stap": api}
        res[api] = ask(api, wav, piece)
    r = row(piece)
    score = score_of(piece["id"], res)
    wh = res.get("whisper", {})
    try:
        words = judge_words(piece["id"], r, res)
    except Exception:  # noqa: BLE001 — the details per word are an extra
        traceback.print_exc()
        words = []
    try:
        tips = (
            []
            if nothing_heard(wh, meta.get("geluid"))
            else choose_tips(piece["id"], r, res, EXPLANATIONS, patterns(recent_analyses(user)))
        )
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        tips = []
    heading, sentence, kind = verdict(score, wh if "fout" not in wh else None, tips, meta.get("geluid"))
    result = {
        "naam": name,
        "stuk": piece["id"],
        "tekst": piece["tekst"],
        "tijd": time_of(name),
        "eindoordeel": {"kop": heading, "zin": sentence, "soort": kind},
        "tips": tips,
        "score": score,
        "woorden": words,
        "meldingen": sound_messages(meta.get("geluid") or {}),
        "fouten": [v["fout"] for v in res.values() if isinstance(v, dict) and "fout" in v],
        "microfoon": meta.get("microfoon"),
        "resultaten": res,
        "sec": round(time.perf_counter() - t0, 1),
    }
    write_json(m / f"{name}.json", result)
    update_index(
        user,
        name,
        {
            "stuk": piece["id"],
            "klaar": True,
            "kop": heading,
            "soort": kind,
            "schaal": score.get("gelijkenis"),
            "tijd": time_of(name),
        },
    )
    print(f"[analysis] {user}/{name}: {heading} ({score.get('gelijkenis')}) in {result['sec']} s", flush=True)


def with_audio(user, d):
    """A stored analysis, completed with the word times of the example (which may be made later) and the addresses
    of the audio."""
    piece = {"id": d["stuk"], "tekst": d["tekst"]}
    present = TEXTS.piece(d["stuk"])
    example_wav, example_times = example(present) if present and present["tekst"] == d["tekst"] else (None, [])
    times = word_times(row(piece), d.get("resultaten", {}), example_times)
    if len(times) == len(d.get("woorden") or []):
        d["woorden"] = [dict(w, **t) for w, t in zip(d["woorden"], times)]
    d["audio"] = {
        "eigen": f"/api/{user}/audio/{d['naam']}-16k.wav",
        "voorbeeld": f"/api/voorbeeld/{d['stuk']}" if example_wav else None,
    }
    d.pop("resultaten", None)  # large, and the page does not need it
    return d


class AnalysisQueue:
    """One analysis at a time. After a restart, recordings without analysis are queued again."""

    def __init__(self):
        self.q, self.pending, self.current, self.lock = queue.Queue(), [], None, threading.Lock()

    def add(self, user, name):
        with self.lock:
            if (user, name) not in self.pending:
                self.pending.append((user, name))
                self.q.put((user, name))

    def position(self, user, name):
        with self.lock:
            return self.pending.index((user, name)) + 1 if (user, name) in self.pending else None

    def work(self):
        while True:
            user, name = self.q.get()
            try:
                analyse(user, name)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                try:
                    update_index(user, name, {"klaar": False, "fout": repr(e)})
                except OSError:  # such as a full disk; the queue must go on
                    traceback.print_exc()
            finally:
                with self.lock:
                    self.pending.remove((user, name))
                    self.current = None

    def resume(self):
        """Queues recordings without analysis again, for example after a restart. Not the failed ones: those wait until
        someone presses 'Opnieuw analyseren', or they would run again at every restart."""
        for g in USERS:
            m, idx = folder_of(g), read_index(g)
            for meta in sorted(m.glob("*.meta.json")):
                name = meta.name[: -len(".meta.json")]
                if not (m / f"{name}.json").exists() and not idx.get(name, {}).get("fout"):
                    self.add(g, name)


QUEUE = AnalysisQueue()


# ---------- http ----------

CERTIFICATE_PAGE = """<!doctype html><html lang="nl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Certificaat</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:40rem;margin:0 auto;padding:1rem}
a.knop{display:inline-block;padding:.6rem 1rem;background:#2463eb;color:#fff;border-radius:.4rem;text-decoration:none}
li{margin:.3rem 0}</style>
<h1>Certificaat vertrouwen (eenmalig per apparaat)</h1>
<p>De trainer draait met een eigen certificaat. Browsers geven de microfoon alleen vrij op een beveiligde
(https) pagina, en vertrouwen dit certificaat pas als je het één keer installeert.</p>
<p><a class="knop" href="/certificaat/root.crt">Certificaat downloaden</a></p>
<h2>iPhone / iPad</h2><ol><li>Open deze pagina in <b>Safari</b> en download het certificaat; kies <i>Sta toe</i>.</li>
<li>Instellingen → <i>Profiel gedownload</i> → Installeer.</li>
<li>Instellingen → Algemeen → Info → <b>Certificaatvertrouwen</b> → zet het certificaat aan.</li></ol>
<h2>Android</h2><ol><li>Download het certificaat.</li>
<li>Instellingen → Beveiliging (en privacy) → Meer beveiligingsinstellingen → Versleuteling en inloggegevens →
<b>Certificaat installeren</b> → CA-certificaat → kies het bestand. (De namen verschillen per toestel; zoek
in Instellingen op „certificaat”.)</li></ol>
<h2>Windows</h2><ol><li>Download en open het bestand → Certificaat installeren → Huidige gebruiker →
Alle certificaten in het volgende archief plaatsen → <b>Vertrouwde basiscertificeringsinstanties</b>.</li>
<li>Herstart de browser.</li></ol>
<h2>macOS</h2><ol><li>Open het bestand (Sleutelhangertoegang) → dubbelklik op het certificaat →
Vertrouw → <b>Altijd vertrouwen</b>.</li></ol>
<p>Firefox gebruikt een eigen lijst: Instellingen → Privacy en beveiliging → Certificaten bekijken → Autoriteiten →
Importeren.</p><p><a href="/">← naar de trainer</a></p></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, kind="application/json; charset=utf-8", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, kind):
        return (
            self._send(200, path.read_bytes(), kind)
            if path and path.exists()
            else self._send(404, {"fout": "niet gevonden"})
        )

    def do_GET(self):
        url = urlparse(self.path)
        path, q = url.path, parse_qs(url.query)
        if path in ("/", "/index.html"):
            return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/certificaat":
            return self._send(200, CERTIFICATE_PAGE.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/certificaat/root.crt":
            if not CADDY_ROOT.exists():
                return self._send(404, {"fout": "nog geen certificaat (start Caddy eerst)"})
            return self._send(
                200,
                CADDY_ROOT.read_bytes(),
                "application/x-x509-ca-cert",
                {"Content-Disposition": 'attachment; filename="uitspraak-root.crt"'},
            )
        if path == "/api/gebruikers":
            return self._send(200, [{"id": k, "naam": v} for k, v in USERS.items()])
        if path == "/api/teksten":
            TEXTS.refresh()
            return self._send(200, TEXTS.data)
        if path == "/api/status":
            result = {}
            for name, address in API.items():
                try:
                    urllib.request.urlopen(address, timeout=2).read()
                    result[name] = True
                except Exception:  # noqa: BLE001
                    result[name] = False
            return self._send(
                200, {"analyses": result, "voorbeeld": example_progress(), "wachtrij": len(QUEUE.pending)}
            )
        if path == "/api/wachtrij":  # for the example task, which waits while there is an analysis
            return self._send(200, {"lengte": len(QUEUE.pending), "bezig": QUEUE.current is not None})
        if m := re.fullmatch(r"/api/voorbeeld/([A-Za-z0-9-]+)", path):
            piece = TEXTS.piece(m.group(1))
            return self._send_file(example(piece)[0] if piece else None, "audio/wav")
        if m := re.fullmatch(r"/api/([a-z0-9-]+)/(.*)", path):
            user, rest = m.groups()
            if user not in USERS:
                return self._send(404, {"fout": "onbekende gebruiker"})
            return self.user_get(user, rest, q)
        return self._send(404, {"fout": "niet gevonden"})

    def user_get(self, g, rest, q):
        if rest == "voortgang":
            # Per piece the verdict of the latest recording.
            result = {}
            for name, v in sorted(read_index(g).items()):
                if v.get("klaar"):
                    result[v["stuk"]] = {
                        "kop": v["kop"],
                        "soort": v["soort"],
                        "schaal": v.get("schaal"),
                        "tijd": v["tijd"],
                    }
            return self._send(200, result)
        if rest == "patronen":
            return self._send(200, patterns(recent_analyses(g)))
        if m := re.fullmatch(r"geschiedenis/([A-Za-z0-9-]+)", rest):
            idx = read_index(g)
            return self._send(
                200, [dict(v, naam=n) for n, v in sorted(idx.items(), reverse=True) if v.get("stuk") == m.group(1)]
            )
        if m := re.fullmatch(r"analyse/(" + NAME.pattern + ")", rest):
            name = m.group(1)
            f = folder_of(g) / f"{name}.json"
            if f.exists():
                return self._send(200, dict(with_audio(g, json.loads(f.read_text(encoding="utf-8"))), status="klaar"))
            if not (folder_of(g) / f"{name}.meta.json").exists():
                return self._send(404, {"fout": "onbekende opname"})
            position = QUEUE.position(g, name)
            if position is None:
                return self._send(200, {"status": "mislukt", "fout": read_index(g).get(name, {}).get("fout", "")})
            current = QUEUE.current or {}
            step = current.get("stap") if current.get("naam") == name and current.get("gebruiker") == g else None
            return self._send(200, {"status": "bezig" if step else "wachtrij", "plek": position, "stap": step})
        if m := re.fullmatch(r"audio/(" + NAME.pattern + r"-16k\.wav)", rest):
            return self._send_file(folder_of(g) / m.group(1), "audio/wav")
        return self._send(404, {"fout": "niet gevonden"})

    def _refuse(self, code, error):
        """Answers without reading the rest of the request; the connection cannot be used after that."""
        self.close_connection = True
        return self._send(code, {"fout": error}, extra={"Connection": "close"})

    def do_POST(self):
        # Another website that is open in the same browser may not store or analyse anything here.
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc.lower() != self.headers.get("Host", "").lower():
            return self._refuse(403, "verzoek van een andere website geweigerd")
        url = urlparse(self.path)
        q = parse_qs(url.query)
        g = q.get("gebruiker", [""])[0]
        if g not in USERS:
            return self._send(400, {"fout": "kies eerst wie je bent"})
        if m := re.fullmatch(r"/api/opnieuw/(" + NAME.pattern + ")", url.path):
            name = m.group(1)
            if not (folder_of(g) / f"{name}.meta.json").exists():
                return self._send(404, {"fout": "onbekende opname"})
            (folder_of(g) / f"{name}.json").unlink(missing_ok=True)
            # Drop the old verdict or error: until the new analysis is ready, the recording counts as busy.
            meta = json.loads((folder_of(g) / f"{name}.meta.json").read_text(encoding="utf-8"))
            update_index(g, name, {"stuk": meta["stuk"], "klaar": False, "tijd": time_of(name)}, replace_all=True)
            QUEUE.add(g, name)
            return self._send(200, {"naam": name, "status": "wachtrij", "plek": QUEUE.position(g, name)})
        if url.path != "/api/opname":
            return self._send(404, {"fout": "niet gevonden"})
        piece = TEXTS.piece(q.get("stuk", [""])[0])
        if not piece:
            return self._send(400, {"fout": "onbekend oefenstuk"})
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]+", length):
            return self._refuse(411, "lengte van de opname ontbreekt")
        if int(length) > MAX_RECORDING:
            return self._refuse(413, "opname is te lang")
        audio = self.rfile.read(int(length))
        if len(audio) < 1000:
            return self._send(400, {"fout": "opname is leeg"})
        try:
            microphone = json.loads(unquote(self.headers.get("X-Microfoon", "")) or "{}")
        except ValueError:
            microphone = {}
        ext = EXT.get(self.headers.get("Content-Type", "").split(";")[0].strip(), "webm")
        name, source = new_recording(g, piece["id"], ext, audio)
        m = folder_of(g)
        try:
            sound = convert(source, m / f"{name}-16k.wav")  # 16 kHz mono without pop and hum (also from mp4 of Safari)
        except Exception as e:  # noqa: BLE001
            source.unlink(missing_ok=True)
            (m / f"{name}-16k.wav").unlink(missing_ok=True)
            return self._send(400, {"fout": f"kon de opname niet omzetten ({ext}): {e}"})
        (m / f"{name}.meta.json").write_text(
            json.dumps(
                {"stuk": piece["id"], "tekst": piece["tekst"], "microfoon": microphone, "geluid": sound},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        update_index(g, name, {"stuk": piece["id"], "klaar": False, "tijd": time_of(name)})
        QUEUE.add(g, name)
        self._send(200, {"naam": name, "status": "wachtrij", "plek": QUEUE.position(g, name)})

    def log_message(self, fmt, *args):
        if not re.search(r"/analyse/|/api/wachtrij|/api/status", str(args[0] if args else "")):  # do not log polling
            print(self.address_string(), fmt % args, flush=True)


if __name__ == "__main__":
    TEXTS.refresh()
    threading.Thread(target=QUEUE.work, daemon=True).start()
    QUEUE.resume()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("POORT", 8080))), Handler)
    print(f"Trainer on port {server.server_port} (users: {', '.join(USERS.values())})", flush=True)
    server.serve_forever()
