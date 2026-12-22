import json
import re
import time

import pytest

from conftest import TEXT, TEXTS, wait_until, write_wav


def test_recording_is_analysed_and_kept(trainer, models):
    name = trainer.record().json()["naam"]
    result = trainer.result(name)
    assert result["eindoordeel"]["kop"] == "Uitstekend"
    assert [w["tekst"] for w in result["woorden"]] == TEXT.split()
    assert {w["status"] for w in result["woorden"]} == {"goed"}
    assert result["woorden"][1]["eigen"] == [0.1, 0.19]
    assert [name for name, _ in models.requests] == ["whisper", "klanken", "mfa"], (
        "one after the other, to spare the server"
    )
    assert trainer.get(result["audio"]["eigen"]).content[:4] == b"RIFF"

    assert trainer.get("/api/anna/voortgang").json()["A-H01-huset-1"]["kop"] == "Uitstekend"
    assert [r["naam"] for r in trainer.get("/api/anna/geschiedenis/A-H01-huset-1").json()] == [name]
    assert trainer.get("/api/bjorn/voortgang").json() == {}, "recordings are separate for each user"


def test_word_understood_differently_gives_a_tip(trainer, models):
    models.heard = TEXT.replace("stort", "svart")
    models.wrong_phones = {4}
    result = trainer.result(trainer.record().json()["naam"])
    assert result["tips"][0]["titel"] == "„stort” werd „svart” verstaan"
    assert result["woorden"][4]["status"] == "fout"


def test_repeated_word_marks_the_right_occurrence(trainer, models):
    models.choices = [{"woord": "hus", "gekozen": "goed"}, {"woord": "hus", "gekozen": "fout"}]
    result = trainer.result(trainer.record().json()["naam"])
    assert [i for i, w in enumerate(result["woorden"]) if w["status"] == "fout"] == [6]
    assert result["tips"][0]["titel"] == "Uitspraak van „hus”" and result["tips"][0]["woord"] == 6


def test_two_recordings_in_the_same_second(trainer, models):
    names = {trainer.record().json()["naam"] for _ in range(3)}
    assert len(names) == 3
    for name in names:
        assert trainer.result(name)["status"] == "klaar"


def test_failed_service_is_reported_and_can_be_repeated(trainer, models):
    models.fail = {"klanken"}
    name = trainer.record().json()["naam"]
    assert trainer.result(name)["fouten"][0].startswith("klanken:")
    models.fail = set()
    assert trainer.post(f"/api/opnieuw/{name}?gebruiker=anna").status_code == 200
    assert trainer.result(name)["fouten"] == []


def test_queue_continues_after_an_analysis_that_fails(trainer, models):
    models.go.clear()
    first, second = trainer.record().json()["naam"], trainer.record("A-H01-huset-2").json()["naam"]
    (trainer.data / "opnames/anna" / f"{second}.meta.json").write_text("{", encoding="utf-8")
    third = trainer.record("A-H01-huset-3").json()["naam"]
    models.go.set()
    assert trainer.result(first)["status"] == "klaar"
    assert trainer.result(second)["status"] == "mislukt"
    assert trainer.result(third)["status"] == "klaar"


def test_unfinished_recording_is_analysed_after_a_restart(trainer, models):
    models.go.clear()
    name = trainer.record().json()["naam"]
    wait_until(lambda: models.requests)
    trainer.process.kill()
    trainer.process.wait()
    models.go.set()
    trainer.start()
    assert trainer.result(name)["status"] == "klaar"


def test_new_texts_are_read_and_unreadable_ones_ignored(trainer):
    assert trainer.get("/api/teksten").json() == TEXTS
    trainer.texts.write_text('{"teksten": [', encoding="utf-8")
    assert trainer.get("/api/teksten").json() == TEXTS
    assert trainer.record().status_code == 200
    time.sleep(0.02)
    trainer.texts.write_text(json.dumps({"teksten": TEXTS["teksten"][:1]}), encoding="utf-8")
    assert len(trainer.get("/api/teksten").json()["teksten"]) == 1


def test_example_voice_only_for_the_current_text(trainer):
    folder = trainer.data / "voorbeeld"
    folder.mkdir(parents=True)
    write_wav(folder / "A-H01-huset-1.wav")
    info = folder / "A-H01-huset-1.json"
    info.write_text(json.dumps({"tekst": TEXT, "woorden": [[0.0, 0.2, "hej"], [0.2, 0.4, "mitt"]]}), encoding="utf-8")
    assert trainer.get("/api/voorbeeld/A-H01-huset-1").status_code == 200
    result = trainer.result(trainer.record().json()["naam"])
    assert result["woorden"][1]["voorbeeld"] == [0.2, 0.4]
    info.write_text(json.dumps({"tekst": "Something else", "woorden": []}), encoding="utf-8")
    assert trainer.get("/api/voorbeeld/A-H01-huset-1").status_code == 404


def test_other_website_cannot_send_anything(trainer):
    other = {"Origin": "https://evil.example"}
    name = trainer.record().json()["naam"]
    assert trainer.record(headers=other).status_code == 403
    assert trainer.post(f"/api/opnieuw/{name}?gebruiker=anna", headers=other).status_code == 403
    assert trainer.record(headers={"Origin": trainer.url}).status_code == 200


@pytest.mark.parametrize("length, code", [("-1", 411), ("abc", 411), ("", 411), (str(60 * 1024 * 1024), 413)])
def test_wrong_length_is_refused(trainer, length, code):
    import http.client

    connection = http.client.HTTPConnection(trainer.url.removeprefix("http://"), timeout=5)
    connection.putrequest("POST", "/api/opname?gebruiker=anna&stuk=A-H01-huset-1")
    connection.putheader("Content-Length", length)
    connection.endheaders()
    assert connection.getresponse().status == code


def test_no_audio_is_refused(trainer):
    url = "/api/opname?gebruiker=anna&stuk=A-H01-huset-1"
    assert trainer.post(url, data=b"x").status_code == 400
    assert trainer.post(url, data=b"x" * 5000, headers={"Content-Type": "audio/webm"}).status_code == 400
    assert not [f for f in (trainer.data / "opnames/anna").glob("*") if f.name != "index.json"], (
        "nothing is left behind"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/api/anna/audio/..%2F..%2Fx",
        "/api/anna/audio/index.json",
        "/api/nobody/voortgang",
        "/server.py",
        "/certificaat/root.crt",
        "/api/voorbeeld/unknown",
        "/api/anna/analyse/A__20260101-000000",
    ],
)
def test_unknown_paths(trainer, path):
    assert trainer.get(path).status_code == 404


def test_status(trainer):
    status = trainer.get("/api/status").json()
    assert status == {
        "analyses": {"whisper": True, "klanken": True, "mfa": True},
        "voorbeeld": {"klaar": 0, "totaal": 4},
        "wachtrij": 0,
    }
    assert re.search("Certificaat downloaden", trainer.get("/certificaat").text)
