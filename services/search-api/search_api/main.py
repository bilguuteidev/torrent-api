"""Internal, stateless ranked-shortlist search API.

Reachable only on the private service network (see AGENTS.md and
SYSTEM_DESIGN.md). Its responses carry magnet URLs and info hashes for the
media API to hand to the torrent worker; those fields must never reach a
browser and must never be written to a log line. Use
``media_contracts.redact_info_hash`` if an identifier ever needs to appear in
a log message.
"""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from media_contracts import HealthResponse, SearchRequest, SearchResponse

from .config import Settings, get_settings
from .provider import TorrentProvider, UpstreamTorrentProvider, extract_info_hash
from .ranking import rank_candidates

logger = logging.getLogger(__name__)

app = FastAPI(
    title="search-api",
    version="0.1.0",
    description=(
        "Internal ranked torrent shortlist service. Container compatibility "
        "is a ranking input: a compatible but larger/less-seeded release can "
        "outrank an incompatible one that would otherwise require a "
        "transcode before it is watchable."
    ),
)


@lru_cache(maxsize=1)
def get_provider() -> TorrentProvider:
    return UpstreamTorrentProvider()


@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health() -> HealthResponse:
    return HealthResponse(service="search-api")


@app.post("/v1/search", response_model=SearchResponse, tags=["Search"])
async def search(
    request: SearchRequest,
    provider: Annotated[TorrentProvider, Depends(get_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SearchResponse:
    normalized_query = " ".join(request.query.split())
    if not normalized_query:
        raise HTTPException(status_code=422, detail="Query must not be blank")

    # DEFAULT_MIN_SEEDERS is an operator-set floor: a caller may ask for a
    # lower bar, but the deployment can still enforce a minimum.
    effective_min_seeders = max(request.min_seeders, settings.default_min_seeders)
    if effective_min_seeders != request.min_seeders:
        request = request.model_copy(update={"min_seeders": effective_min_seeders})

    try:
        result = await asyncio.wait_for(
            provider.search(normalized_query, settings.candidate_limit),
            timeout=settings.upstream_timeout_seconds,
        )
    except TimeoutError as exc:
        logger.warning("search timed out query_length=%d", len(normalized_query))
        raise HTTPException(status_code=504, detail="Upstream torrent search timed out") from exc
    except Exception as exc:
        logger.exception("provider search failed query_length=%d", len(normalized_query))
        raise HTTPException(status_code=502, detail="Torrent provider search failed") from exc

    exclude = settings.exclude_sources
    filtered_candidates = [
        raw for raw in result.candidates if not exclude or (raw.source or "").lower() not in exclude
    ]

    ranked = rank_candidates(filtered_candidates, request)
    top = ranked.accepted[: request.limit]

    candidates = []
    for ranked_candidate in top:
        candidate = ranked_candidate.candidate
        if settings.include_links:
            if not candidate.magnet_url or not candidate.magnet_url.startswith("magnet:?"):
                resolved = await provider.resolve(ranked_candidate.raw_id)
                if resolved and resolved.startswith("magnet:?"):
                    candidate = candidate.model_copy(
                        update={
                            "magnet_url": resolved,
                            "info_hash": extract_info_hash(resolved),
                        }
                    )
        else:
            candidate = candidate.model_copy(update={"magnet_url": None, "info_hash": None})
        candidates.append(candidate)

    return SearchResponse(
        query=request.query,
        candidates=candidates,
        rejected_count=ranked.rejected_count,
        partial_sources=result.failed_sources,
    )
