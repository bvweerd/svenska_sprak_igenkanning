FROM python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
# Whisper writes some numbers in digits; the texts have them in words.
WORKDIR /app
COPY web/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY common/shared.py services/mfa/variants.tsv web/server.py web/coach.py web/index.html ./
EXPOSE 8080
CMD ["python", "server.py"]
