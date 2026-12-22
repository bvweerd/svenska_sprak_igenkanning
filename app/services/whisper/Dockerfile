FROM python:3.14-slim
WORKDIR /app
COPY services/whisper/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# onnxruntime, used by faster-whisper, reports usage to Microsoft by default; everything has to stay on this server.
ENV ORT_DISABLE_TELEMETRY=1
COPY services/whisper/download.py ./
RUN python download.py small
COPY common/shared.py services/whisper/whisper_api.py ./
ENV HF_HOME=/tmp/hf HF_HUB_OFFLINE=1
CMD ["python", "whisper_api.py"]
