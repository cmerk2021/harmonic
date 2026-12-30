# syntax=docker/dockerfile:1.7
# Harmonic — single container, linux/amd64 only.

########## 1. Frontend build ##########
FROM --platform=linux/amd64 node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

########## 2. Essentia models ##########
FROM --platform=linux/amd64 alpine:3.20 AS models
RUN apk add --no-cache curl
WORKDIR /models
ARG ESSENTIA_MODELS=https://essentia.upf.edu/models
RUN set -eux; \
    curl -fsSLO "$ESSENTIA_MODELS/feature-extractors/discogs-effnet/discogs-effnet-bs64-1.pb"; \
    for head in mood_happy mood_sad mood_relaxed mood_aggressive mood_party danceability voice_instrumental genre_discogs400; do \
      curl -fsSLO "$ESSENTIA_MODELS/classification-heads/$head/$head-discogs-effnet-1.pb"; \
      curl -fsSLO "$ESSENTIA_MODELS/classification-heads/$head/$head-discogs-effnet-1.json"; \
    done

########## 3. Runtime ##########
FROM --platform=linux/amd64 python:3.12-slim-bookworm AS runtime

LABEL org.opencontainers.image.title="Harmonic" \
      org.opencontainers.image.description="Harmonic — an LLM DJ that learns your Navidrome library and builds playlists" \
      org.opencontainers.image.source="https://github.com/cmerk2021/harmonic" \
      org.opencontainers.image.url="https://github.com/cmerk2021/harmonic" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    PORT=8080 \
    STATIC_DIR=/app/static \
    MODELS_DIR=/opt/harmonic/models \
    TF_CPP_MIN_LOG_LEVEL=3

# cairo/pango for SVG rasterization (cairosvg), fonts for cover text, ffmpeg libs not required (Essentia wheel bundles decoders)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 \
      libffi8 shared-mime-info fonts-dejavu-core fonts-noto-core curl tini \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt \
 && pip install "essentia-tensorflow==2.1b6.dev1389"

COPY --from=models /models /opt/harmonic/models
COPY backend/app ./app
COPY --from=frontend /src/dist ./static

RUN useradd --system --uid 1000 --home /app harmonic \
 && mkdir -p /data && chown -R harmonic:harmonic /data
USER harmonic
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/healthz" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "app.main"]
