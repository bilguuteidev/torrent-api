"""Catalog routes and metadata caching.

Movie and episode detail are cached in `media_items.metadata` /
`metadata_expires_at` because those are the only two identities the schema
gives a row to (see `db.py`'s module docstring). Series and season detail
have no such row -- a whole TV series is never reserved or downloaded as one
unit -- so they are cached in an in-process dict here instead. Both caches
implement stale-if-error: if TMDB fails and a previous response exists (even
an expired one), it is served rather than surfacing the failure.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query
from media_contracts import (
    CatalogSearchResponse,
    MovieDetail,
    SeasonDetail,
    SeriesDetail,
)

from .db import Database, MediaItemRecord
from .tmdb import TmdbClient, TmdbError, TmdbNotFoundError

logger = logging.getLogger(__name__)

DEFAULT_SEARCH_TTL = timedelta(minutes=15)
DEFAULT_DETAIL_TTL = timedelta(hours=24)


@dataclass(slots=True)
class _CacheEntry:
    value: object
    expires_at: datetime


def _is_fresh(record: MediaItemRecord | None, now: datetime) -> bool:
    return (
        record is not None
        and record.metadata_expires_at is not None
        and record.metadata_expires_at > now
    )


class CatalogService:
    """Resolves catalog data from cache, then TMDB, with stale-if-error.

    `search_ttl` and `detail_ttl` are constructor parameters (rather than
    hardcoded durations) so tests can force near-immediate expiry without
    monkeypatching the clock.
    """

    def __init__(
        self,
        db: Database,
        tmdb: TmdbClient,
        *,
        search_ttl: timedelta = DEFAULT_SEARCH_TTL,
        detail_ttl: timedelta = DEFAULT_DETAIL_TTL,
    ) -> None:
        self.db = db
        self.tmdb = tmdb
        self._search_ttl = search_ttl
        self._detail_ttl = detail_ttl
        self._search_cache: dict[str, _CacheEntry] = {}
        self._series_cache: dict[int, _CacheEntry] = {}
        self._season_cache: dict[tuple[int, int], _CacheEntry] = {}

    async def search(self, query: str) -> CatalogSearchResponse:
        now = datetime.now(UTC)
        cached = self._search_cache.get(query)
        if cached is not None and cached.expires_at > now:
            return cached.value  # type: ignore[return-value]
        try:
            items = await self.tmdb.search(query)
        except TmdbError:
            if cached is not None:
                logger.warning("tmdb search failed for %r; serving stale cache", query)
                return cached.value  # type: ignore[return-value]
            raise
        response = CatalogSearchResponse(query=query, results=items)
        self._search_cache[query] = _CacheEntry(response, now + self._search_ttl)
        return response

    async def resolve_movie(self, tmdb_id: int) -> MediaItemRecord:
        """Upsert and return the `media_items` row for a movie, using the
        cached row when fresh and falling back to a stale row if TMDB
        fails."""
        now = datetime.now(UTC)
        cached = await self.db.get_movie_item(tmdb_id)
        if _is_fresh(cached, now):
            return cached
        try:
            detail = await self.tmdb.get_movie(tmdb_id)
        except TmdbError:
            if cached is not None:
                logger.warning("tmdb movie lookup failed for %s; serving stale cache", tmdb_id)
                return cached
            raise
        return await self.db.upsert_movie_item(
            tmdb_id=tmdb_id,
            title=detail.title,
            original_title=detail.original_title,
            release_year=detail.release_year,
            metadata=detail.model_dump(mode="json"),
            metadata_expires_at=now + self._detail_ttl,
        )

    async def get_movie(self, tmdb_id: int) -> MovieDetail:
        record = await self.resolve_movie(tmdb_id)
        return MovieDetail.model_validate(record.metadata)

    async def resolve_episode(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> MediaItemRecord:
        """Upsert and return the `media_items` row for one leaf episode."""
        now = datetime.now(UTC)
        cached = await self.db.get_episode_item(series_tmdb_id, season_number, episode_number)
        if _is_fresh(cached, now):
            return cached
        try:
            episode = await self.tmdb.get_episode(series_tmdb_id, season_number, episode_number)
        except TmdbError:
            if cached is not None:
                logger.warning(
                    "tmdb episode lookup failed for series=%s s%se%s; serving stale cache",
                    series_tmdb_id,
                    season_number,
                    episode_number,
                )
                return cached
            raise
        return await self.db.upsert_episode_item(
            series_tmdb_id=series_tmdb_id,
            season_number=season_number,
            episode_number=episode_number,
            tmdb_id=episode.tmdb_id,
            title=episode.title,
            original_title=None,
            release_year=episode.air_date.year if episode.air_date else None,
            metadata=episode.model_dump(mode="json"),
            metadata_expires_at=now + self._detail_ttl,
        )

    async def get_series(self, tmdb_id: int) -> SeriesDetail:
        now = datetime.now(UTC)
        cached = self._series_cache.get(tmdb_id)
        if cached is not None and cached.expires_at > now:
            return cached.value  # type: ignore[return-value]
        try:
            detail = await self.tmdb.get_series(tmdb_id)
        except TmdbNotFoundError:
            raise
        except TmdbError:
            if cached is not None:
                logger.warning("tmdb series lookup failed for %s; serving stale cache", tmdb_id)
                return cached.value  # type: ignore[return-value]
            raise
        self._series_cache[tmdb_id] = _CacheEntry(detail, now + self._detail_ttl)
        return detail

    async def get_season(self, series_tmdb_id: int, season_number: int) -> SeasonDetail:
        now = datetime.now(UTC)
        key = (series_tmdb_id, season_number)
        cached = self._season_cache.get(key)
        if cached is not None and cached.expires_at > now:
            return cached.value  # type: ignore[return-value]
        try:
            detail = await self.tmdb.get_season(series_tmdb_id, season_number)
        except TmdbNotFoundError:
            raise
        except TmdbError:
            if cached is not None:
                logger.warning("tmdb season lookup failed for %s; serving stale cache", key)
                return cached.value  # type: ignore[return-value]
            raise
        self._season_cache[key] = _CacheEntry(detail, now + self._detail_ttl)
        return detail


def build_router(get_catalog: Callable[[], CatalogService]) -> APIRouter:
    """Build the `/v1/catalog` router.

    Takes a zero-argument getter rather than a `CatalogService` instance so
    the production app (see `main.py`) can construct the real service inside
    its `lifespan` -- after the event loop is running -- while the router
    itself is wired up at import time. Tests that call `create_app` directly
    can just pass `lambda: my_service`.
    """
    router = APIRouter(prefix="/v1/catalog", tags=["catalog"])

    @router.get("/search", response_model=CatalogSearchResponse)
    async def search_catalog(query: str = Query(min_length=1)) -> CatalogSearchResponse:
        try:
            return await get_catalog().search(query)
        except TmdbError as exc:
            raise HTTPException(status_code=502, detail="catalog search is unavailable") from exc

    @router.get("/movies/{tmdb_id}", response_model=MovieDetail)
    async def get_movie(tmdb_id: int) -> MovieDetail:
        try:
            return await get_catalog().get_movie(tmdb_id)
        except TmdbNotFoundError as exc:
            raise HTTPException(status_code=404, detail="movie not found") from exc
        except TmdbError as exc:
            raise HTTPException(status_code=502, detail="catalog is unavailable") from exc

    @router.get("/series/{tmdb_id}", response_model=SeriesDetail)
    async def get_series(tmdb_id: int) -> SeriesDetail:
        try:
            return await get_catalog().get_series(tmdb_id)
        except TmdbNotFoundError as exc:
            raise HTTPException(status_code=404, detail="series not found") from exc
        except TmdbError as exc:
            raise HTTPException(status_code=502, detail="catalog is unavailable") from exc

    @router.get("/series/{tmdb_id}/seasons/{season}", response_model=SeasonDetail)
    async def get_season(tmdb_id: int, season: int) -> SeasonDetail:
        try:
            return await get_catalog().get_season(tmdb_id, season)
        except TmdbNotFoundError as exc:
            raise HTTPException(status_code=404, detail="season not found") from exc
        except TmdbError as exc:
            raise HTTPException(status_code=502, detail="catalog is unavailable") from exc

    return router
