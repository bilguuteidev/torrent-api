"""Canonical media keys.

TMDB IDs are the identity of a media item; titles are never authoritative.
A media key is the stable string form used in logs, cache keys and reservations.

    movie:157336
    tv:1396:s01:e05
"""

import re
from dataclasses import dataclass

from .enums import MediaType

_MOVIE_RE = re.compile(r"^movie:(?P<tmdb_id>\d+)$")
_EPISODE_RE = re.compile(r"^tv:(?P<series>\d+):s(?P<season>\d{2,}):e(?P<episode>\d{2,})$")


@dataclass(frozen=True, slots=True)
class MediaKey:
    media_type: MediaType
    tmdb_id: int
    season: int | None = None
    episode: int | None = None

    def __post_init__(self) -> None:
        if self.media_type is MediaType.EPISODE and (self.season is None or self.episode is None):
            raise ValueError("episode keys require a season and an episode number")
        if self.media_type is MediaType.MOVIE and (
            self.season is not None or self.episode is not None
        ):
            raise ValueError("movie keys must not carry season or episode numbers")

    def __str__(self) -> str:
        if self.media_type is MediaType.MOVIE:
            return f"movie:{self.tmdb_id}"
        return f"tv:{self.tmdb_id}:s{self.season:02d}:e{self.episode:02d}"


def parse_media_key(raw: str) -> MediaKey:
    if match := _MOVIE_RE.match(raw):
        return MediaKey(MediaType.MOVIE, int(match["tmdb_id"]))
    if match := _EPISODE_RE.match(raw):
        return MediaKey(
            MediaType.EPISODE,
            int(match["series"]),
            int(match["season"]),
            int(match["episode"]),
        )
    raise ValueError(f"unrecognized media key: {raw!r}")


def movie_key(tmdb_id: int) -> MediaKey:
    return MediaKey(MediaType.MOVIE, tmdb_id)


def episode_key(series_tmdb_id: int, season: int, episode: int) -> MediaKey:
    return MediaKey(MediaType.EPISODE, series_tmdb_id, season, episode)


def redact_info_hash(info_hash: str) -> str:
    """Info hashes are logged truncated, never in full. See SYSTEM_DESIGN.md section 20."""
    return f"{info_hash[:8]}..." if len(info_hash) > 8 else "?"
