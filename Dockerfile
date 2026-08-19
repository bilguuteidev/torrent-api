FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INCLUDE_LINKS=true

WORKDIR /app

COPY pyproject.toml README.md ./
COPY torrent_api ./torrent_api

RUN pip install --no-cache-dir . \
    && python -m playwright install --with-deps chromium

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "torrent_api.main:app", "--host", "0.0.0.0", "--port", "8000"]

