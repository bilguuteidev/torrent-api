"""Upstream torrent source adapters.

Every adapter implements :class:`TorrentProvider` so ranking and the API layer
never depend on a concrete transport. Unit tests use
:class:`StaticTorrentProvider`, which never touches the network.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

_INFO_HASH_PATTERN = re.compile(r"btih:([a-fA-F0-9]{40}|[A-Za-z2-7]{32})")


@dataclass(frozen=True, slots=True)
class RawTorrent:
    """An unparsed candidate exactly as an upstream source returned it."""

    id: str
    release_name: str
    size: str
    seeders: int
    leechers: int
    source: str | None
    magnet_url: str | None = None
    info_hash: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderSearchResult:
    candidates: list[RawTorrent] = field(default_factory=list)
    failed_sources: list[str] = field(default_factory=list)
    """Sources that failed during this search, so callers can distinguish a
    genuinely empty result from a degraded one."""


def extract_info_hash(magnet_url: str | None) -> str | None:
    """Pull the BTIH info hash out of a magnet URI, if present."""
    if not magnet_url:
        return None
    match = _INFO_HASH_PATTERN.search(magnet_url)
    return match.group(1).lower() if match else None


class TorrentProvider(Protocol):
    async def search(self, query: str, limit: int) -> ProviderSearchResult: ...

    async def resolve(self, torrent_id: str) -> str | None: ...


class UpstreamTorrentProvider:
    """Adapter around torrent-search-mcp's public Python API."""

    def __init__(self) -> None:
        from torrent_search import torrent_search_api

        self._client = torrent_search_api

    async def search(self, query: str, limit: int) -> ProviderSearchResult:
        results = await self._client.search_torrents(query, max_items=limit)
        candidates = [
            RawTorrent(
                id=item.id,
                release_name=item.filename,
                size=item.size,
                seeders=item.seeders,
                leechers=item.leechers,
                source=item.source,
                magnet_url=item.magnet_link,
                info_hash=extract_info_hash(item.magnet_link),
            )
            for item in results
        ]
        return ProviderSearchResult(candidates=candidates)

    async def resolve(self, torrent_id: str) -> str | None:
        return await self._client.get_torrent(torrent_id)


SAMPLE_TORRENTS: tuple[RawTorrent, ...] = (
    RawTorrent(
        id="sample-1080p-mp4-direct",
        release_name="Sample.Movie.2020.1080p.WEB-DL.x264-GROUP.mp4",
        size="2.10 GiB",
        seeders=84,
        leechers=6,
        source="sample",
        magnet_url="magnet:?xt=urn:btih:1111111111111111111111111111111111111111&dn=sample",
        info_hash="1111111111111111111111111111111111111111",
    ),
    RawTorrent(
        id="sample-1080p-mkv-remux",
        release_name="Sample.Movie.2020.1080p.BluRay.x264-GROUP.mkv",
        size="1.40 GiB",
        seeders=210,
        leechers=12,
        source="sample",
        magnet_url="magnet:?xt=urn:btih:2222222222222222222222222222222222222222&dn=sample",
        info_hash="2222222222222222222222222222222222222222",
    ),
    RawTorrent(
        id="sample-720p-fallback",
        release_name="Sample.Movie.2020.720p.WEBRip.x264-GROUP.mp4",
        size="900 MiB",
        seeders=45,
        leechers=3,
        source="sample",
        magnet_url="magnet:?xt=urn:btih:3333333333333333333333333333333333333333&dn=sample",
        info_hash="3333333333333333333333333333333333333333",
    ),
)
"""Local-dev fixture used by StaticTorrentProvider when no candidates are given."""


class StaticTorrentProvider:
    """Fixture-backed provider for tests and local development.

    Never performs network I/O. ``candidates=None`` (the default) serves
    :data:`SAMPLE_TORRENTS` for convenient local development; pass an explicit
    (possibly empty) sequence to control exactly what a test sees.
    """

    def __init__(
        self,
        candidates: Sequence[RawTorrent] | None = None,
        magnet_links: dict[str, str] | None = None,
        failed_sources: Sequence[str] = (),
        error: Exception | None = None,
    ) -> None:
        self.candidates: list[RawTorrent] = (
            list(SAMPLE_TORRENTS) if candidates is None else list(candidates)
        )
        self.magnet_links = magnet_links or {}
        self.failed_sources = list(failed_sources)
        self.error = error
        self.resolved: list[str] = []

    async def search(self, query: str, limit: int) -> ProviderSearchResult:
        if self.error:
            raise self.error
        return ProviderSearchResult(
            candidates=self.candidates[:limit],
            failed_sources=list(self.failed_sources),
        )

    async def resolve(self, torrent_id: str) -> str | None:
        self.resolved.append(torrent_id)
        return self.magnet_links.get(torrent_id)
