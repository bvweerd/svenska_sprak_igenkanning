"""While building: fetches KB-Whisper models (CTranslate2 format, model.bin)."""

import os
import sys

from huggingface_hub import snapshot_download

for size in sys.argv[1:]:
    snapshot_download(
        f"KBLab/kb-whisper-{size}",
        local_dir=f"/models/kb-whisper-{size}",
        allow_patterns=[
            "model.bin",
            "config.json",
            "tokenizer.json",
            "vocabulary.json",
            "vocabulary.txt",
            "preprocessor_config.json",
            "added_tokens.json",
            "merges.txt",
            "vocab.json",
            "normalizer.json",
            "special_tokens_map.json",
            "tokenizer_config.json",
            "generation_config.json",
        ],
    )
    print("downloaded:", size, os.listdir(f"/models/kb-whisper-{size}"))
