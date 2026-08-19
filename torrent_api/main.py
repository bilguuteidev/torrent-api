import asyncio
import logging
import os
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query

from .models import BestTorrentResponse, HealthResponse, VideoQuality
from .provider import TorrentProvider, UpstreamTorrentProvider
from .selection import rank_candidates

logger = logging.getLogger(__name__)

CANDIDATE_LIMIT = int(os.getenv("CANDIDATE_LIMIT", "50"))
DEFAULT_MIN_SEEDERS = int(os.getenv("DEFAULT_MIN_SEEDERS", "5"))
UPSTREAM_TIMEOUT_SECONDS = float(os.getenv("UPSTREAM_TIMEOUT_SECONDS", "30"))

app = FastAPI(
    title="Smart Torrent Magnet API",
    version="0.1.0",
    description="Selects a healthy, compact video torrent and returns its magnet URL.",
)


@lru_cache(maxsize=1)
def get_provider() -> TorrentProvider:
    return UpstreamTorrentProvider()


async def _find_best(
    provider: TorrentProvider,
    query: str,
    quality: VideoQuality,
    min_seeders: int,
    max_size_bytes: int | None,
) -> BestTorrentResponse | None:
    candidates = await provider.search(query, CANDIDATE_LIMIT)
    ranked = rank_candidates(candidates, quality, min_seeders, max_size_bytes)

    for candidate, detected_quality, size_bytes in ranked:
        magnet_url = candidate.magnet_url
        if not magnet_url or not magnet_url.startswith("magnet:?"):
            magnet_url = await provider.resolve(candidate.id)
        if not magnet_url or not magnet_url.startswith("magnet:?"):
            continue

        return BestTorrentResponse(
            query=query,
            filename=candidate.filename,
            quality=detected_quality,
            size=candidate.size,
            size_bytes=size_bytes,
            seeders=candidate.seeders,
            leechers=candidate.leechers,
            source=candidate.source,
            magnet_url=magnet_url,
        )

    return None


@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health() -> HealthResponse:
    return HealthResponse()


@app.get("/v1/torrents/best", response_model=BestTorrentResponse, tags=["Torrents"])
async def best_torrent(
    query: Annotated[str, Query(min_length=2, max_length=200)],
    quality: VideoQuality = VideoQuality.P1080,
    min_seeders: Annotated[int, Query(ge=0, le=1_000_000)] = DEFAULT_MIN_SEEDERS,
    max_size_mb: Annotated[int | None, Query(gt=0)] = None,
    provider: TorrentProvider = Depends(get_provider),
) -> BestTorrentResponse:
    normalized_query = " ".join(query.split())
    if len(normalized_query) < 2:
        raise HTTPException(status_code=422, detail="Query must contain at least 2 characters")
    max_size_bytes = max_size_mb * 1024**2 if max_size_mb is not None else None

    try:
        result = await asyncio.wait_for(
            _find_best(provider, normalized_query, quality, min_seeders, max_size_bytes),
            timeout=UPSTREAM_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        logger.warning("Torrent search timed out for query length=%d", len(normalized_query))
        raise HTTPException(status_code=504, detail="Torrent providers timed out") from exc
    except Exception as exc:
        logger.exception("Torrent provider failed for query length=%d", len(normalized_query))
        raise HTTPException(status_code=502, detail="Torrent provider search failed") from exc

    if result is None:
        raise HTTPException(status_code=404, detail="No suitable magnet found")
    return result
