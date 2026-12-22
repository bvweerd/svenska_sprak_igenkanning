"""Montreal Forced Aligner as internal API: aligns one recording, returns word boundaries and chosen variants.

POST {"wav": path, "id": piece id, "tekst": text[, "alleen_tijden": true]} → {"woorden": [...], "keuze": [...]}
- woorden: start and duration per word (standard alignment), for "Luister en vergelijk" and the word times of the
  example ('alleen_tijden': nothing else);
- keuze: for the words of variants.tsv (sju, kök, tack …) which variant MFA chose (a second alignment, only when the
  text has such a word).
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

from alignment import chosen_pronunciation, read_variants, word_boundaries
from shared import DATA, extra_dictionary, normalise, row_of_request, serve

MFA_DICTIONARY = Path(os.environ["MFA_ROOT_DIR"]) / "pretrained_models" / "dictionary" / "swedish_mfa.dict"
FOLDER = DATA / "werk" / "mfa"  # overwritten by every recording


def with_extra(name, base, addition=""):
    """The dictionary plus the G2P pronunciations of words that it lacks."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / name
    extra = "".join(f"{w}\t{u}\n" for w, u in extra_dictionary())
    content = base + addition + extra
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
    return path


def variant_lines():
    lines = [
        r.split("\t")
        for r in Path("/app/variants.tsv").read_text(encoding="utf-8").splitlines()
        if r.strip() and not r.startswith("#")
    ]
    return "".join(f"{r[0]}\t{r[2]}\n" for r in lines)


def variants_dictionary():
    return with_extra("woordenboek_varianten.dict", MFA_DICTIONARY.read_text(encoding="utf-8"), variant_lines())


def align(wav, text, dictionary, name):
    """First 'mfa align_one' (fast); when that fails 'mfa align' on a corpus of one file."""
    work = FOLDER / name
    shutil.rmtree(work, ignore_errors=True)
    corpus = work / "corpus" / "web"
    corpus.mkdir(parents=True)
    shutil.copy(wav, corpus / "opname.wav")
    (corpus / "opname.lab").write_text(text + "\n", encoding="utf-8")
    tg = work / "opname.TextGrid"
    p = subprocess.run(
        [
            "mfa",
            "align_one",
            str(corpus / "opname.wav"),
            str(corpus / "opname.lab"),
            str(dictionary),
            "swedish_mfa",
            str(tg),
            "--beam",
            "100",
            "--retry_beam",
            "400",
        ],
        capture_output=True,
        text=True,
    )
    if tg.exists():
        return tg, "align_one"
    print("align_one failed, falling back to align:", p.stderr[-500:], flush=True)
    subprocess.run(
        [
            "mfa",
            "align",
            str(work / "corpus"),
            str(dictionary),
            "swedish_mfa",
            str(work / "uit"),
            "--clean",
            "--overwrite",
            "--beam",
            "100",
            "--retry_beam",
            "400",
            "--output_format",
            "long_textgrid",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    found = list((work / "uit").rglob("opname.TextGrid"))
    if not found:
        raise RuntimeError("MFA gave no TextGrid")
    return found[0], "align"


def main():
    subprocess.run(["mfa", "server", "start"], capture_output=True)
    variants = read_variants()
    base_dictionary = MFA_DICTIONARY.read_text(encoding="utf-8")

    def analyse(v):
        t0 = time.perf_counter()
        r = row_of_request(v)
        tg_s, method = align(
            v["wav"], r["zweeds"], with_extra("woordenboek_standaard.dict", base_dictionary), "standaard"
        )
        result = {"woorden": word_boundaries(tg_s), "keuze": [], "methode": method}
        # The second alignment (with variants) only when the text has a word of variants.tsv: on a slow server that
        # saves half of the time.
        if not v.get("alleen_tijden") and set(normalise(r["zweeds"]).split()) & set(variants):
            tg_v, _ = align(v["wav"], r["zweeds"], variants_dictionary(), "varianten")
            result["keuze"] = chosen_pronunciation(tg_v, variants)
        return dict(result, sec=round(time.perf_counter() - t0, 1))

    serve(analyse, 8003)


if __name__ == "__main__":
    main()
