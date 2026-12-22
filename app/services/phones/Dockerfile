FROM python:3.14-slim
# The tokenizer of the espeak phone model (Wav2Vec2PhonemeCTCTokenizer) does not load without espeak-ng and
# phonemizer, although the API converts no text to phones.
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY services/phones/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/phones/download.py ./
RUN python download.py
ADD --chmod=755 https://github.com/MontrealCorpusTools/mfa-models/releases/download/dictionary-swedish_mfa-v2.0.0a/swedish_mfa.dict /models/
# The same dictionary and additions as in the MFA image.
COPY common/extra_pronunciation.dict /tmp/
RUN cat /tmp/extra_pronunciation.dict >> /models/swedish_mfa.dict
# Used by two services: klanken-api (phones_api.py) and voorbeeld (make_examples.py, a background task).
COPY common/shared.py services/phones/phones_api.py services/phones/example_voice.py example/make_examples.py ./
ENV HF_HOME=/tmp/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
CMD ["python", "phones_api.py"]
