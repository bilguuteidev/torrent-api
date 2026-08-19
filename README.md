# Smart Torrent Magnet API

A small FastAPI service that searches through `torrent-search-mcp`, prefers a
healthy 1080p release, chooses the smallest healthy file, and returns its magnet
URL. If no usable 1080p magnet exists, it falls back to 720p.

Use this service only to locate content you are legally allowed to access.

## Run with Docker

```bash I What's that say?
docker compose up --build
```

Open the interactive API documentation at <http://localhost:8000/docs>.

## API

```bash
curl --get 'http://localhost:8000/v1/torrents/best' \
  --data-urlencode 'query=example movie' \
  --data-urlencode 'quality=1080p' \
  --data-urlencode 'min_seeders=5'
```

Example response:

```json
{
  "query": "example movie",
  "filename": "Example.Movie.1080p.x265",
  "quality": "1080p",
  "size": "1.8 GB",
  "size_bytes": 1932735283,
  "seeders": 84,
  "leechers": 3,
  "source": "example.test",
  "magnet_url": "magnet:?xt=urn:btih:..."
}
```

Query parameters:

- `query` is required.
- `quality` is `1080p` by default and can be set to `720p`.
- `min_seeders` defaults to `5`.
- `max_size_mb` is an optional strict size limit. Without it, smaller size is a
  preference rather than a hard cutoff.

Health check: `GET /health`.

## Local development

Python 3.12+ is required.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
pytest
uvicorn torrent_api.main:app --reload
```

Environment variables:

- `DEFAULT_MIN_SEEDERS` (default `5`)
- `CANDIDATE_LIMIT` (default `50`)
- `UPSTREAM_TIMEOUT_SECONDS` (default `30`)
- `EXCLUDE_SOURCES` (forwarded to `torrent-search-mcp`)
- `INCLUDE_LINKS` (set to `true` in Docker)

The service is unauthenticated and is intended for a trusted private network.
