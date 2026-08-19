import asyncio
from collections.abc import Sequence

import httpx
import pytest

from torrent_api import main
from torrent_api.main import app, get_provider
from torrent_api.models import TorrentCandidate


class FakeProvider:
    def __init__(
        self,
        candidates: Sequence[TorrentCandidate] = (),
        links: dict[str, str | None] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.candidates = list(candidates)
        self.links = links or {}
        self.error = error
        self.resolved: list[str] = []

    async def search(self, query: str, limit: int) -> list[TorrentCandidate]:
        if self.error:
            raise self.error
        return self.candidates[:limit]

    async def resolve(self, torrent_id: str) -> str | None:
        self.resolved.append(torrent_id)
        return self.links.get(torrent_id)


class SlowProvider(FakeProvider):
    async def search(self, query: str, limit: int) -> list[TorrentCandidate]:
        await asyncio.sleep(1)
        return []


def item(
    item_id: str,
    filename: str,
    size: str,
    seeders: int,
    magnet: str | None = None,
) -> TorrentCandidate:
    return TorrentCandidate(
        id=item_id,
        filename=filename,
        size=size,
        seeders=seeders,
        leechers=3,
        source="example.test",
        magnet_url=magnet,
    )


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


async def test_health(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_returns_smallest_healthy_magnet(client: httpx.AsyncClient) -> None:
    provider = FakeProvider(
        candidates=[
            item("large", "Movie.1080p.x264", "4 GB", 100, "magnet:?xt=large"),
            item("small", "Movie.1080p.x265", "2 GB", 40),
        ],
        links={"small": "magnet:?xt=small"},
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.get("/v1/torrents/best", params={"query": "  Example   Movie "})

    assert response.status_code == 200
    assert response.json()["filename"] == "Movie.1080p.x265"
    assert response.json()["magnet_url"] == "magnet:?xt=small"
    assert provider.resolved == ["small"]


async def test_skips_torrent_file_and_falls_back_to_720p(client: httpx.AsyncClient) -> None:
    provider = FakeProvider(
        candidates=[
            item("no-magnet", "Movie.1080p", "1 GB", 50),
            item("fallback", "Movie.720p", "700 MB", 60),
        ],
        links={
            "no-magnet": "/tmp/movie.torrent",
            "fallback": "magnet:?xt=fallback",
        },
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.get("/v1/torrents/best", params={"query": "Example Movie"})

    assert response.status_code == 200
    assert response.json()["quality"] == "720p"
    assert provider.resolved == ["no-magnet", "fallback"]


async def test_returns_404_when_no_match_exists(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: FakeProvider()
    response = await client.get("/v1/torrents/best", params={"query": "missing"})
    assert response.status_code == 404


async def test_returns_502_for_provider_failure(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: FakeProvider(error=RuntimeError("offline"))
    response = await client.get("/v1/torrents/best", params={"query": "example"})
    assert response.status_code == 502
    assert response.json() == {"detail": "Torrent provider search failed"}


async def test_returns_504_for_provider_timeout(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "UPSTREAM_TIMEOUT_SECONDS", 0.01)
    app.dependency_overrides[get_provider] = lambda: SlowProvider()

    response = await client.get("/v1/torrents/best", params={"query": "example"})

    assert response.status_code == 504
    assert response.json() == {"detail": "Torrent providers timed out"}


async def test_validates_query_parameters(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: FakeProvider()
    response = await client.get(
        "/v1/torrents/best",
        params={"query": "x", "quality": "4k", "min_seeders": -1},
    )
    assert response.status_code == 422


async def test_rejects_whitespace_only_query(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: FakeProvider()
    response = await client.get("/v1/torrents/best", params={"query": "   "})
    assert response.status_code == 422
