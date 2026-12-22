"""While building: fetches the two phone recognisers and the example voice (MMS-TTS Swedish)."""

from huggingface_hub import snapshot_download

# Fixed revisions: the calibration of the score belongs to exactly these models.
MODELS = {
    "facebook/wav2vec2-xlsr-53-espeak-cv-ft": ("2c733782da5604684829819a5eb744c193fe9398", "pytorch_model.bin"),
    "patrickvonplaten/wav2vec2-xls-r-phoneme-300m-sv": (
        "54e90f03f604b5231ec29b0a218008c4304e728c",
        "pytorch_model.bin",
    ),
    "facebook/mms-tts-swe": ("62c98ce783f0a4c127d35300bca120dbdf03ad93", "model.safetensors"),
}

for repo, (revision, weights) in MODELS.items():
    snapshot_download(
        repo, revision=revision, local_dir=f"/models/{repo.split('/')[1]}", allow_patterns=["*.json", weights]
    )
    print("downloaded:", repo)
