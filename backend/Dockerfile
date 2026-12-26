FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8001

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl fonts-noto-core fontconfig \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 shortcut \
    && mkdir -p /data/storage \
    && chown -R shortcut:shortcut /data/storage

WORKDIR /app

COPY requirements.txt .
ARG INSTALL_NARRATION_ALIGNMENT=false
ARG INSTALL_VOICE_ISOLATION=false
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_NARRATION_ALIGNMENT" = "true" ]; then pip install --no-cache-dir "faster-whisper>=1.2,<2"; fi \
    && mkdir -p /data/model-cache && chown -R shortcut:shortcut /data/model-cache

COPY --chown=shortcut:shortcut . .

# Separate optional CPU environment: no model downloads during normal builds.
RUN if [ "$INSTALL_VOICE_ISOLATION" = "true" ]; then \
      python -m venv /opt/shortcut-voice \
      && /opt/shortcut-voice/bin/pip install --no-cache-dir torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cpu \
      && /opt/shortcut-voice/bin/pip install --no-cache-dir demucs==4.0.1 \
      && install -m 755 /app/optional/voice_isolation_runner.py /usr/local/bin/demucs \
      && /usr/local/bin/demucs --help >/dev/null; \
    fi

USER shortcut

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl --fail --silent "http://127.0.0.1:${PORT:-8001}/api/v1/live" >/dev/null || exit 1

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8001} --proxy-headers --forwarded-allow-ips='*'"]
