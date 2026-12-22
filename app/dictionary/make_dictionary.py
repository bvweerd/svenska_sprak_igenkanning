"""Pronunciation of words in the texts that the MFA dictionary lacks (mostly names), with MFA's own G2P model
(swedish_mfa) → teksten/woordenboek_extra.dict (in git, next to the texts). The MFA and phones APIs read it at every
analysis; without it such words are neither aligned nor judged.

  python make_dictionary.py      (in the MFA image, after the import)
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from shared import normalise

MFA_DICTIONARY = Path(os.environ["MFA_ROOT_DIR"]) / "pretrained_models" / "dictionary" / "swedish_mfa.dict"
TEXTS_FILE = Path(os.environ.get("TEKSTEN", "/teksten/teksten.json"))
OUTPUT = Path(os.environ.get("WOORDENBOEK_EXTRA", "/teksten/woordenboek_extra.dict"))


def main():
    texts = json.loads(TEXTS_FILE.read_text(encoding="utf-8"))["teksten"]
    words = {w for t in texts for s in t["stukken"] for w in normalise(s["tekst"]).split()}
    known = {r.split("\t", 1)[0] for r in MFA_DICTIONARY.read_text(encoding="utf-8").splitlines() if r.strip()}
    missing = sorted(w for w in words - known if w.isalpha())
    print(f"{len(words)} different words, {len(missing)} not in the dictionary")
    if not missing:
        OUTPUT.write_text("", encoding="utf-8")
        return
    with tempfile.TemporaryDirectory() as tmp:
        pending, result = Path(tmp) / "words.txt", Path(tmp) / "pronunciations.txt"
        pending.write_text("\n".join(missing) + "\n", encoding="utf-8")
        subprocess.run(["mfa", "g2p", str(pending), "swedish_mfa", str(result), "--clean"], check=True)
        # Sorted: MFA writes in varying order, and the file is in git.
        lines = sorted({r for r in result.read_text(encoding="utf-8").splitlines() if "\t" in r})
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"→ {OUTPUT} ({len(lines)} words), such as: " + "; ".join(lines[:5]))


if __name__ == "__main__":
    main()
