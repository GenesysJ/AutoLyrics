FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    TMPDIR=/data/tmp

WORKDIR /app

COPY pyproject.toml README.md ./
COPY autolyrics ./autolyrics

RUN pip install --no-cache-dir . \
    && groupadd --system --gid 10001 autolyrics \
    && useradd --system --uid 10001 --gid 10001 \
       --home-dir /app --no-create-home --shell /usr/sbin/nologin autolyrics \
    && mkdir -p /data/jobs /data/tmp \
    && chown -R 10001:10001 /app /data

ARG APP_VERSION=2.4.0
LABEL org.opencontainers.image.title="AutoLyrics" \
      org.opencontainers.image.description="Self-hosted multi-user lyrics tagging application" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.source="https://github.com/GenesysJ/AutoLyrics" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

USER 10001:10001

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

STOPSIGNAL SIGTERM
CMD ["/bin/sh", "-c", "mkdir -p \"$TMPDIR\" && exec uvicorn autolyrics.web.app:app --host 0.0.0.0 --port 8000 --workers 1"]
