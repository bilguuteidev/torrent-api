# Build context is the repository root: the root pyproject.toml declares
# every package (contracts + all services), so the whole repo is copied in.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# The root pyproject.toml lists every service package (including ones that
# need extras this image never installs, e.g. libtorrent for the worker), so
# the full repo tree must be present for hatchling to resolve it.
COPY . .

# The torrent index client pulls a large scientific dependency chain; give pip
# room to retry rather than failing the whole image on one slow mirror read.
RUN pip install --no-cache-dir --timeout 120 --retries 10 '.[search]'

# crawl4ai, pulled in transitively by torrent-search-mcp, creates a cache
# directory under $HOME at IMPORT time. A user without a home directory makes
# the provider unimportable, so give this one a real, owned home.
RUN groupadd --system search-api \
    && useradd --system --gid search-api --create-home --home-dir /home/search-api search-api \
    && chown -R search-api:search-api /home/search-api
ENV HOME=/home/search-api

# torrent-search-mcp scrapes index sources through crawl4ai, which drives a
# headless Chromium via Playwright. Install it into a shared, world-readable
# path so the non-root runtime user can launch it. This is the single largest
# contributor to this image's size; see docs/decisions/0002.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# torrent-search-mcp also creates a RELATIVE "torrents" directory in the working
# directory at import time. /app is root-owned, so pre-create it for the runtime
# user rather than letting the import fail.
RUN mkdir -p /app/torrents && chown -R search-api:search-api /app/torrents
USER search-api

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=3)"

CMD ["uvicorn", "search_api.main:app", "--host", "0.0.0.0", "--port", "8001"]
