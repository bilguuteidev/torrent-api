import asyncio

import httpx
import pytest
from media_contracts import SearchRequest
from search_api.config import Settings, get_settings
from search_api.main import app, get_provider
from search_api.provider import RawTorrent, StaticTorrentProvider


class SlowProvider(StaticTorrentProvider):
    async def search(self, query: str, limit: int):
        await asyncio.sleep(1)
        return await super().search(query, limit)


def torrent(
    id: str,
    release_name: str,
    size: str = "2 GiB",
    seeders: int = 50,
    leechers: int = 3,
    source: str | None = "example.test",
    magnet_url: str | None = None,
) -> RawTorrent:
    return RawTorrent(
        id=id,
        release_name=release_name,
        size=size,
        seeders=seeders,
        leechers=leechers,
        source=source,
        magnet_url=magnet_url,
    )


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


def override_settings(client_settings: Settings) -> None:
    app.dependency_overrides[get_settings] = lambda: client_settings


async def test_health(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "search-api"}


async def test_search_returns_ranked_shortlist_with_resolved_magnet(
    client: httpx.AsyncClient,
) -> None:
    provider = StaticTorrentProvider(
        candidates=[
            torrent(
                "mp4-direct",
                "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4",
                magnet_url="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            ),
            torrent("mkv-remux", "Movie.2020.1080p.BluRay.x264.AAC-GROUP.mkv"),
        ],
        magnet_links={"mkv-remux": "magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "example movie"})

    assert response.status_code == 200
    body = response.json()
    assert [c["release_name"] for c in body["candidates"]] == [
        "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4",
        "Movie.2020.1080p.BluRay.x264.AAC-GROUP.mkv",
    ]
    assert body["candidates"][0]["playback_mode"] == "direct_play"
    assert body["candidates"][0]["magnet_url"].startswith("magnet:?")
    # The mkv candidate's magnet wasn't inline, so it had to be resolved.
    assert body["candidates"][1]["magnet_url"] == (
        "magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    )
    assert provider.resolved == ["mkv-remux"]
    assert body["rejected_count"] == 0
    assert body["partial_sources"] == []


async def test_search_rejects_low_quality_and_reports_count(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(
        candidates=[torrent("cam", "Movie.2020.1080p.CAM.x264-GROUP.mp4")],
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 200
    body = response.json()
    assert body["candidates"] == []
    assert body["rejected_count"] == 1


async def test_search_empty_result_without_failed_sources(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(candidates=[])
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "nonexistent movie"})

    assert response.status_code == 200
    body = response.json()
    assert body["candidates"] == []
    assert body["rejected_count"] == 0
    assert body["partial_sources"] == []


async def test_search_degraded_source_is_distinguishable_from_empty(
    client: httpx.AsyncClient,
) -> None:
    provider = StaticTorrentProvider(
        candidates=[torrent("mp4-direct", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4")],
        failed_sources=["flaky-tracker"],
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 200
    body = response.json()
    assert len(body["candidates"]) == 1
    assert body["partial_sources"] == ["flaky-tracker"]


async def test_search_returns_502_for_provider_failure(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(error=RuntimeError("offline"))
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 502


async def test_search_returns_504_for_provider_timeout(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: SlowProvider(candidates=[])
    override_settings(Settings(upstream_timeout_seconds=0.01))

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 504


async def test_search_validates_request_body(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: StaticTorrentProvider(candidates=[])
    response = await client.post("/v1/search", json={"query": "movie", "quality": "4k"})
    assert response.status_code == 422


async def test_search_rejects_blank_query(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_provider] = lambda: StaticTorrentProvider(candidates=[])
    response = await client.post("/v1/search", json={"query": "   "})
    assert response.status_code == 422


async def test_search_excludes_configured_sources(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(
        candidates=[
            torrent("good", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", source="good-tracker"),
            torrent("bad", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", source="bad-tracker"),
        ]
    )
    app.dependency_overrides[get_provider] = lambda: provider
    override_settings(Settings(exclude_sources=frozenset({"bad-tracker"})))

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 200
    sources = [c["source"] for c in response.json()["candidates"]]
    assert sources == ["good-tracker"]


async def test_search_without_include_links_omits_magnet_and_hash(
    client: httpx.AsyncClient,
) -> None:
    provider = StaticTorrentProvider(
        candidates=[
            torrent(
                "mp4-direct",
                "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4",
                magnet_url="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]
    )
    app.dependency_overrides[get_provider] = lambda: provider
    override_settings(Settings(include_links=False))

    response = await client.post("/v1/search", json={"query": "movie"})

    assert response.status_code == 200
    candidate = response.json()["candidates"][0]
    assert candidate["magnet_url"] is None
    assert candidate["info_hash"] is None


async def test_search_enforces_default_min_seeders_floor(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(
        candidates=[torrent("quiet", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", seeders=3)]
    )
    app.dependency_overrides[get_provider] = lambda: provider
    override_settings(Settings(default_min_seeders=10))

    response = await client.post("/v1/search", json={"query": "movie", "min_seeders": 0})

    body = response.json()
    assert body["candidates"] == []
    assert body["rejected_count"] == 1


async def test_search_respects_limit(client: httpx.AsyncClient) -> None:
    provider = StaticTorrentProvider(
        candidates=[
            torrent(f"c{i}", f"Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.{i}.mp4", seeders=10 + i)
            for i in range(5)
        ]
    )
    app.dependency_overrides[get_provider] = lambda: provider

    response = await client.post("/v1/search", json={"query": "movie", "limit": 2})

    assert response.status_code == 200
    assert len(response.json()["candidates"]) == 2


def test_search_request_contract_defaults() -> None:
    request = SearchRequest(query="movie")
    assert request.min_seeders == 5
    assert request.limit == 10
