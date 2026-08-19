# Build context is the repository root:
#   docker build -f services/torrent-worker/Dockerfile .
#
# python:3.12-slim, not 3.14: libtorrent publishes wheels for CPython 3.12,
# which is what makes TORRENT_BACKEND=libtorrent usable in a real deployment.
# The dev venv this repo is otherwise developed against is 3.14, which has no
# libtorrent wheel at all -- that split is exactly why the session sits behind
# a Protocol (see torrent_worker/session.py).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WORKER_ID=worker-1 \
    DATA_ROOT=/data \
    TORRENT_BACKEND=libtorrent

WORKDIR /app

COPY pyproject.toml README.md ./
COPY packages/contracts ./packages/contracts
COPY services/media-api/media_api ./services/media-api/media_api
COPY services/search-api/search_api ./services/search-api/search_api
COPY services/torrent-worker/torrent_worker ./services/torrent-worker/torrent_worker

# Prefer the prebuilt libtorrent wheel through the project's `worker` extra.
# If a future base image or architecture has no wheel on PyPI for it, fall
# back to Debian's packaged binding instead of failing the build:
#   apt-get update && apt-get install -y --no-install-recommends python3-libtorrent
# (left commented out below; uncomment only if `pip install .[worker]` stops
# resolving for the target platform).
RUN pip install --no-cache-dir -e '.[worker]'
# RUN apt-get update \
#     && apt-get install -y --no-install-recommends python3-libtorrent \
#     && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /usr/sbin/nologin worker \
    && mkdir -p /data/payloads /data/resume /data/temporary \
    && chown -R worker:worker /data /app

USER worker

VOLUME ["/data"]
EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=3)"

CMD ["uvicorn", "torrent_worker.main:app", "--host", "0.0.0.0", "--port", "8002"]
