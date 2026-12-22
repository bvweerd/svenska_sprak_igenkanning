FROM python:3.11-slim
RUN pip install --no-cache-dir faster-whisper==1.2.1 "av<16" huggingface_hub
WORKDIR /app
COPY services/whisper/download.py ./
RUN python download.py small
# Whisper writes some numbers in digits; the texts have them in words.
RUN pip install --no-cache-dir num2words==0.5.14
COPY common/shared.py services/whisper/whisper_api.py ./
ENV HF_HOME=/tmp/hf HF_HUB_OFFLINE=1
CMD ["python", "whisper_api.py"]
