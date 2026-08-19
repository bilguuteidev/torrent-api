from typing import Protocol

from .models import TorrentCandidate


class TorrentProvider(Protocol):
    async def search(self, query: str, limit: int) -> list[TorrentCandidate]: ...

    async def resolve(self, torrent_id: str) -> str | None: ...


class UpstreamTorrentProvider:
    """Small adapter around torrent-search-mcp's public Python API."""

    def __init__(self) -> None:
        from torrent_search import torrent_search_api

        self._client = torrent_search_api

    async def search(self, query: str, limit: int) -> list[TorrentCandidate]:
        results = await self._client.search_torrents(query, max_items=limit)
        return [
            TorrentCandidate(
                id=item.id,
                filename=item.filename,
                size=item.size,
                seeders=item.seeders,
                leechers=item.leechers,
                source=item.source,
                magnet_url=item.magnet_link,
            )
            for item in results
        ]

    async def resolve(self, torrent_id: str) -> str | None:
        return await self._client.get_torrent(torrent_id)
