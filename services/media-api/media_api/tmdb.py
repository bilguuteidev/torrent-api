"""TMDB client.

`TmdbClient` is a Protocol; `HttpTmdbClient` is the real bearer-token-authed
implementation and `FakeTmdbClient` is an in-memory stand-in for tests. Every
method returns `media_contracts.catalog` models -- no TMDB response shape
(field names, `media_type` discriminators, path fragments) leaks past this
module.

`CatalogItem.media_type` (and `MovieDetail`/`SeriesDetail`, which inherit it)
is typed `media_contracts.CatalogKind` (`movie` | `series`) -- what a
*browsable* catalog entry is -- which is distinct from
`media_contracts.MediaType` (`movie` | `episode`) -- what a *playable* thing
is. A series is browsable but never playable and never gets a `media_items`
row of its own; only movies and leaf episodes do. Catalog search therefore
never returns a bare episode: episodes are only reached through
`GET /v1/catalog/series/{tmdb_id}/seasons/{season}`.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

import httpx
from media_contracts import (
    CatalogItem,
    CatalogKind,
    EpisodeSummary,
    MovieDetail,
    SeasonDetail,
    SeriesDetail,
    episode_key,
)

DEFAULT_TMDB_BASE_URL = "https://api.themoviedb.org/3"
DEFAULT_TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"


class TmdbError(Exception):
    """Raised when TMDB cannot answer a request (network failure or 5xx)."""


class TmdbNotFoundError(TmdbError):
    """Raised when TMDB reports the requested id does not exist."""


class TmdbClient(Protocol):
    async def search(self, query: str) -> list[CatalogItem]: ...
    async def get_movie(self, tmdb_id: int) -> MovieDetail: ...
    async def get_series(self, tmdb_id: int) -> SeriesDetail: ...
    async def get_season(self, series_tmdb_id: int, season_number: int) -> SeasonDetail: ...
    async def get_episode(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> EpisodeSummary: ...


def _year_from(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        return int(raw[:4])
    except ValueError:
        return None


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


class HttpTmdbClient:
    """TMDB v3 client, authenticated with a bearer token."""

    def __init__(
        self,
        bearer_token: str,
        *,
        image_base: str = DEFAULT_TMDB_IMAGE_BASE,
        base_url: str = DEFAULT_TMDB_BASE_URL,
        client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._bearer_token = bearer_token
        self._image_base = image_base.rstrip("/")
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _image_url(self, path: str | None) -> str | None:
        return f"{self._image_base}{path}" if path else None

    async def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._bearer_token}", "Accept": "application/json"}
        try:
            response = await self._client.get(
                f"{self._base_url}{path}", params=params, headers=headers
            )
        except httpx.HTTPError as exc:
            raise TmdbError(f"TMDB request failed: {path}") from exc
        if response.status_code == 404:
            raise TmdbNotFoundError(f"TMDB has no resource at {path}")
        if response.is_error:
            raise TmdbError(f"TMDB returned {response.status_code} for {path}")
        return response.json()

    async def search(self, query: str) -> list[CatalogItem]:
        data = await self._get("/search/multi", {"query": query, "include_adult": "false"})
        items: list[CatalogItem] = []
        for raw in data.get("results", []):
            kind = raw.get("media_type")
            if kind == "movie":
                items.append(self._normalize_movie_item(raw))
            elif kind == "tv":
                items.append(self._normalize_series_item(raw))
        return items

    def _normalize_movie_item(self, raw: dict) -> CatalogItem:
        tmdb_id = raw["id"]
        return CatalogItem(
            media_type=CatalogKind.MOVIE,
            tmdb_id=tmdb_id,
            media_key=f"movie:{tmdb_id}",
            title=raw.get("title") or raw.get("name") or "",
            original_title=raw.get("original_title"),
            overview=raw.get("overview"),
            release_year=_year_from(raw.get("release_date")),
            poster_url=self._image_url(raw.get("poster_path")),
            backdrop_url=self._image_url(raw.get("backdrop_path")),
            vote_average=raw.get("vote_average"),
        )

    def _normalize_series_item(self, raw: dict) -> CatalogItem:
        tmdb_id = raw["id"]
        return CatalogItem(
            media_type=CatalogKind.SERIES,
            tmdb_id=tmdb_id,
            media_key=f"tv:{tmdb_id}",
            title=raw.get("name") or raw.get("title") or "",
            original_title=raw.get("original_name"),
            overview=raw.get("overview"),
            release_year=_year_from(raw.get("first_air_date")),
            poster_url=self._image_url(raw.get("poster_path")),
            backdrop_url=self._image_url(raw.get("backdrop_path")),
            vote_average=raw.get("vote_average"),
        )

    async def get_movie(self, tmdb_id: int) -> MovieDetail:
        raw = await self._get(f"/movie/{tmdb_id}")
        return MovieDetail(
            media_type=CatalogKind.MOVIE,
            tmdb_id=raw["id"],
            media_key=f"movie:{raw['id']}",
            title=raw.get("title") or "",
            original_title=raw.get("original_title"),
            overview=raw.get("overview"),
            release_year=_year_from(raw.get("release_date")),
            poster_url=self._image_url(raw.get("poster_path")),
            backdrop_url=self._image_url(raw.get("backdrop_path")),
            vote_average=raw.get("vote_average"),
            runtime_minutes=raw.get("runtime"),
            genres=[g["name"] for g in raw.get("genres", [])],
        )

    async def get_series(self, tmdb_id: int) -> SeriesDetail:
        raw = await self._get(f"/tv/{tmdb_id}")
        return SeriesDetail(
            media_type=CatalogKind.SERIES,
            tmdb_id=raw["id"],
            media_key=f"tv:{raw['id']}",
            title=raw.get("name") or "",
            original_title=raw.get("original_name"),
            overview=raw.get("overview"),
            release_year=_year_from(raw.get("first_air_date")),
            poster_url=self._image_url(raw.get("poster_path")),
            backdrop_url=self._image_url(raw.get("backdrop_path")),
            vote_average=raw.get("vote_average"),
            genres=[g["name"] for g in raw.get("genres", [])],
            season_numbers=[
                s["season_number"]
                for s in raw.get("seasons", [])
                if s.get("season_number") is not None
            ],
        )

    async def get_season(self, series_tmdb_id: int, season_number: int) -> SeasonDetail:
        raw = await self._get(f"/tv/{series_tmdb_id}/season/{season_number}")
        episodes = [
            self._normalize_episode(series_tmdb_id, season_number, ep)
            for ep in raw.get("episodes", [])
        ]
        return SeasonDetail(
            series_tmdb_id=series_tmdb_id,
            season_number=season_number,
            title=raw.get("name") or "",
            overview=raw.get("overview"),
            poster_url=self._image_url(raw.get("poster_path")),
            episodes=episodes,
        )

    async def get_episode(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> EpisodeSummary:
        raw = await self._get(
            f"/tv/{series_tmdb_id}/season/{season_number}/episode/{episode_number}"
        )
        return self._normalize_episode(series_tmdb_id, season_number, raw)

    def _normalize_episode(
        self, series_tmdb_id: int, season_number: int, raw: dict
    ) -> EpisodeSummary:
        episode_number = raw["episode_number"]
        return EpisodeSummary(
            tmdb_id=raw["id"],
            media_key=str(episode_key(series_tmdb_id, season_number, episode_number)),
            series_tmdb_id=series_tmdb_id,
            season_number=season_number,
            episode_number=episode_number,
            title=raw.get("name") or "",
            overview=raw.get("overview"),
            air_date=_parse_date(raw.get("air_date")),
            runtime_minutes=raw.get("runtime"),
            still_url=self._image_url(raw.get("still_path")),
        )


class FakeTmdbClient:
    """In-memory `TmdbClient` for tests. Never makes a network call.

    Populate `movies`, `series`, `seasons`, `episodes`, and `search_results`
    directly; set `fail_next` to an exception instance to make the next call
    raise it (consumed once), which is how tests exercise stale-if-error.
    """

    def __init__(self) -> None:
        self.movies: dict[int, MovieDetail] = {}
        self.series: dict[int, SeriesDetail] = {}
        self.seasons: dict[tuple[int, int], SeasonDetail] = {}
        self.episodes: dict[tuple[int, int, int], EpisodeSummary] = {}
        self.search_results: dict[str, list[CatalogItem]] = {}
        self.search_calls: list[str] = []
        self.movie_calls: list[int] = []
        self.series_calls: list[int] = []
        self.season_calls: list[tuple[int, int]] = []
        self.episode_calls: list[tuple[int, int, int]] = []
        self.fail_next: Exception | None = None

    def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            exc = self.fail_next
            self.fail_next = None
            raise exc

    async def search(self, query: str) -> list[CatalogItem]:
        self.search_calls.append(query)
        self._maybe_fail()
        return list(self.search_results.get(query, []))

    async def get_movie(self, tmdb_id: int) -> MovieDetail:
        self.movie_calls.append(tmdb_id)
        self._maybe_fail()
        if tmdb_id not in self.movies:
            raise TmdbNotFoundError(str(tmdb_id))
        return self.movies[tmdb_id]

    async def get_series(self, tmdb_id: int) -> SeriesDetail:
        self.series_calls.append(tmdb_id)
        self._maybe_fail()
        if tmdb_id not in self.series:
            raise TmdbNotFoundError(str(tmdb_id))
        return self.series[tmdb_id]

    async def get_season(self, series_tmdb_id: int, season_number: int) -> SeasonDetail:
        key = (series_tmdb_id, season_number)
        self.season_calls.append(key)
        self._maybe_fail()
        if key not in self.seasons:
            raise TmdbNotFoundError(str(key))
        return self.seasons[key]

    async def get_episode(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> EpisodeSummary:
        key = (series_tmdb_id, season_number, episode_number)
        self.episode_calls.append(key)
        self._maybe_fail()
        if key not in self.episodes:
            raise TmdbNotFoundError(str(key))
        return self.episodes[key]
