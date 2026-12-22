FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
# Whisper writes some numbers in digits; the texts have them in words.
RUN pip install --no-cache-dir num2words==0.5.14
WORKDIR /app
COPY common/shared.py services/mfa/variants.tsv web/server.py web/coach.py web/index.html ./
EXPOSE 8080
CMD ["python", "server.py"]
