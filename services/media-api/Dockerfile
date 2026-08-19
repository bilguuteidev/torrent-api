# Build context is the repo root: docker build -f services/media-api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --system media-api && useradd --system --gid media-api --create-home media-api

WORKDIR /app

# pyproject.toml's [tool.hatch.build.targets.wheel] lists all four service
# packages as one distribution, so hatchling needs every one of them present
# on disk to build the wheel even though this image only runs media-api.
COPY pyproject.toml README.md ./
COPY packages ./packages
COPY services ./services

RUN pip install --no-cache-dir .

USER media-api

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "media_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
