"""Catalog contract. Normalized TMDB metadata; no TMDB response shape leaks out."""

from datetime import date

from pydantic import BaseModel, Field

from .enums import CatalogKind


class CatalogItem(BaseModel):
    media_type: CatalogKind
    """`movie` or `series`. Never `episode` — episodes are reached through a
    season, not through catalog search."""
    tmdb_id: int
    media_key: str
    title: str
    original_title: str | None = None
    overview: str | None = None
    release_year: int | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    vote_average: float | None = None


class EpisodeSummary(BaseModel):
    tmdb_id: int
    media_key: str
    series_tmdb_id: int
    season_number: int
    episode_number: int
    title: str
    overview: str | None = None
    air_date: date | None = None
    runtime_minutes: int | None = None
    still_url: str | None = None


class SeasonDetail(BaseModel):
    series_tmdb_id: int
    season_number: int
    title: str
    overview: str | None = None
    poster_url: str | None = None
    episodes: list[EpisodeSummary] = Field(default_factory=list)


class MovieDetail(CatalogItem):
    runtime_minutes: int | None = None
    genres: list[str] = Field(default_factory=list)


class SeriesDetail(CatalogItem):
    genres: list[str] = Field(default_factory=list)
    season_numbers: list[int] = Field(default_factory=list)


class CatalogSearchResponse(BaseModel):
    query: str
    results: list[CatalogItem] = Field(default_factory=list)
    attribution: str = "This product uses the TMDB API but is not endorsed or certified by TMDB."
