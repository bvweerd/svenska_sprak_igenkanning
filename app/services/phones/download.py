"""While building: fetches the two phone recognisers and the example voice (MMS-TTS Swedish)."""

from huggingface_hub import snapshot_download

for repo in ["facebook/wav2vec2-xlsr-53-espeak-cv-ft", "patrickvonplaten/wav2vec2-xls-r-phoneme-300m-sv"]:
    snapshot_download(
        repo, local_dir=f"/models/{repo.split('/')[1]}", allow_patterns=["*.json", "pytorch_model.bin", "*.safetensors"]
    )
    print("downloaded:", repo)

snapshot_download(
    "facebook/mms-tts-swe", local_dir="/models/mms-tts-swe", allow_patterns=["*.json", "*.safetensors", "vocab.json"]
)
print("downloaded: facebook/mms-tts-swe")
