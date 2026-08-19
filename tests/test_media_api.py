"""End-to-end-ish tests for the media API's FastAPI app.

Everything is wired through `media_api.main.create_app` with fakes
(`FakeDatabase`, `FakeTmdbClient`, `FakeSearchClient`); nothing here touches
a network or a real Postgres instance.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from media_api.catalog import CatalogService
from media_api.db import FakeDatabase
from media_api.main import create_app
from media_api.search_client import FakeSearchClient
from media_api.tmdb import FakeTmdbClient, TmdbError
from media_contracts import (
    AudioCodec,
    CatalogItem,
    CatalogKind,
    Container,
    EpisodeSummary,
    MovieDetail,
    PlaybackMode,
    ReleaseCandidate,
    SearchResponse,
    SeasonDetail,
    SeriesDetail,
    VideoCodec,
)

MOVIE_TMDB_ID = 157336
SERIES_TMDB_ID = 1396


def _movie_detail() -> MovieDetail:
    return MovieDetail(
        media_type=CatalogKind.MOVIE,
        tmdb_id=MOVIE_TMDB_ID,
        media_key=f"movie:{MOVIE_TMDB_ID}",
        title="Interstellar",
        release_year=2014,
    )


def _series_detail() -> SeriesDetail:
    return SeriesDetail(
        media_type=CatalogKind.SERIES,
        tmdb_id=SERIES_TMDB_ID,
        media_key=f"tv:{SERIES_TMDB_ID}",
        title="Breaking Bad",
        season_numbers=[1, 2],
    )


def _season_detail() -> SeasonDetail:
    return SeasonDetail(
        series_tmdb_id=SERIES_TMDB_ID,
        season_number=1,
        title="Season 1",
        episodes=[
            EpisodeSummary(
                tmdb_id=62085,
                media_key=f"tv:{SERIES_TMDB_ID}:s01:e01",
                series_tmdb_id=SERIES_TMDB_ID,
                season_number=1,
                episode_number=1,
                title="Pilot",
            )
        ],
    )


def _build_app(tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase):
    return create_app(
        db=db,
        tmdb_client=tmdb,
        search_client=search,
        stream_token_secret="unit-test-secret",
        worker_base_url="http://torrent-worker.internal:8002",
        playback_ttl_seconds=3600,
    )


@pytest.fixture
def tmdb() -> FakeTmdbClient:
    client = FakeTmdbClient()
    client.movies[MOVIE_TMDB_ID] = _movie_detail()
    client.series[SERIES_TMDB_ID] = _series_detail()
    client.seasons[(SERIES_TMDB_ID, 1)] = _season_detail()
    client.search_results["interstellar"] = [
        CatalogItem(
            media_type=CatalogKind.MOVIE,
            tmdb_id=MOVIE_TMDB_ID,
            media_key=f"movie:{MOVIE_TMDB_ID}",
            title="Interstellar",
        )
    ]
    return client


@pytest.fixture
def search() -> FakeSearchClient:
    client = FakeSearchClient()
    client.default_response = None
    return client


@pytest.fixture
def db() -> FakeDatabase:
    return FakeDatabase()


@pytest.fixture
def client(tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase) -> TestClient:
    app = _build_app(tmdb, search, db)
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "media-api"


def test_catalog_search_returns_normalized_items(client: TestClient, tmdb: FakeTmdbClient) -> None:
    response = client.get("/v1/catalog/search", params={"query": "interstellar"})
    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "interstellar"
    assert body["results"][0]["media_type"] == "movie"
    assert "TMDB" in body["attribution"]


def test_catalog_search_is_cached(client: TestClient, tmdb: FakeTmdbClient) -> None:
    client.get("/v1/catalog/search", params={"query": "interstellar"})
    client.get("/v1/catalog/search", params={"query": "interstellar"})

    assert tmdb.search_calls == ["interstellar"]


def test_catalog_search_missing_query_is_rejected(client: TestClient) -> None:
    response = client.get("/v1/catalog/search")
    assert response.status_code == 422


def test_get_movie_detail(client: TestClient) -> None:
    response = client.get(f"/v1/catalog/movies/{MOVIE_TMDB_ID}")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Interstellar"
    assert body["media_type"] == "movie"


def test_movie_detail_is_cached(client: TestClient, tmdb: FakeTmdbClient) -> None:
    client.get(f"/v1/catalog/movies/{MOVIE_TMDB_ID}")
    client.get(f"/v1/catalog/movies/{MOVIE_TMDB_ID}")

    assert tmdb.movie_calls == [MOVIE_TMDB_ID]


def test_movie_not_found(client: TestClient) -> None:
    response = client.get("/v1/catalog/movies/999999")
    assert response.status_code == 404


def test_get_series_detail(client: TestClient) -> None:
    response = client.get(f"/v1/catalog/series/{SERIES_TMDB_ID}")
    assert response.status_code == 200
    body = response.json()
    assert body["media_type"] == "series"
    assert body["title"] == "Breaking Bad"


def test_get_season_detail(client: TestClient) -> None:
    response = client.get(f"/v1/catalog/series/{SERIES_TMDB_ID}/seasons/1")
    assert response.status_code == 200
    body = response.json()
    assert body["season_number"] == 1
    assert body["episodes"][0]["episode_number"] == 1


async def test_movie_detail_stale_if_error() -> None:
    tmdb = FakeTmdbClient()
    tmdb.movies[MOVIE_TMDB_ID] = _movie_detail()
    db = FakeDatabase()
    catalog = CatalogService(db, tmdb, detail_ttl=timedelta(seconds=0))

    first = await catalog.get_movie(MOVIE_TMDB_ID)
    assert first.title == "Interstellar"

    tmdb.fail_next = TmdbError("tmdb is down")
    second = await catalog.get_movie(MOVIE_TMDB_ID)

    assert second.title == "Interstellar"


async def test_search_stale_if_error() -> None:
    tmdb = FakeTmdbClient()
    db = FakeDatabase()
    catalog = CatalogService(db, tmdb, search_ttl=timedelta(seconds=0))
    tmdb.search_results["dune"] = [
        CatalogItem(media_type=CatalogKind.MOVIE, tmdb_id=1, media_key="movie:1", title="Dune")
    ]

    first = await catalog.search("dune")
    assert first.results[0].title == "Dune"

    tmdb.fail_next = TmdbError("tmdb is down")
    second = await catalog.search("dune")

    assert second.results[0].title == "Dune"


async def test_search_with_no_cache_and_tmdb_down_raises() -> None:
    tmdb = FakeTmdbClient()
    db = FakeDatabase()
    catalog = CatalogService(db, tmdb)
    tmdb.fail_next = TmdbError("tmdb is down")

    with pytest.raises(TmdbError):
        await catalog.search("nothing-cached-yet")


def test_create_playback_movie_direct_flow(client: TestClient, search: FakeSearchClient) -> None:
    search.default_response = _search_response()

    response = client.post(
        "/v1/playbacks",
        json={"media_type": "movie", "tmdb_id": MOVIE_TMDB_ID, "quality_profile": "1080p-direct"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "buffering"
    assert body["media_key"] == f"movie:{MOVIE_TMDB_ID}"
    assert "playback_id" in body


def _search_response() -> SearchResponse:
    return SearchResponse(
        query="Interstellar 2014 1080p",
        candidates=[
            ReleaseCandidate(
                release_name="Interstellar.2014.1080p.BluRay.x264",
                seeders=42,
                playback_mode=PlaybackMode.DIRECT_PLAY,
                score=95.0,
                info_hash="b" * 40,
                magnet_url=f"magnet:?xt=urn:btih:{'b' * 40}",
                container=Container.MP4,
                video_codec=VideoCodec.H264,
                audio_codec=AudioCodec.AAC,
            )
        ],
    )


def test_playback_lifecycle_get_heartbeat_delete(
    client: TestClient, search: FakeSearchClient
) -> None:
    search.default_response = _search_response()

    create_response = client.post(
        "/v1/playbacks",
        json={"media_type": "movie", "tmdb_id": MOVIE_TMDB_ID, "quality_profile": "1080p-direct"},
    )
    assert create_response.status_code == 201
    playback_id = create_response.json()["playback_id"]

    get_response = client.get(f"/v1/playbacks/{playback_id}")
    assert get_response.status_code == 200
    assert get_response.json()["playback_id"] == playback_id

    heartbeat_response = client.post(
        f"/v1/playbacks/{playback_id}/heartbeat",
        json={"current_offset": 120, "state": "playing"},
    )
    assert heartbeat_response.status_code == 200
    assert heartbeat_response.json()["status"] == "playing"

    delete_response = client.delete(f"/v1/playbacks/{playback_id}")
    assert delete_response.status_code == 204

    # DELETE is idempotent: ending an already-ended session is not an error.
    second_delete = client.delete(f"/v1/playbacks/{playback_id}")
    assert second_delete.status_code == 204


def test_get_unknown_playback_is_404(client: TestClient) -> None:
    response = client.get("/v1/playbacks/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_create_playback_rejects_unknown_media_type(client: TestClient) -> None:
    response = client.post(
        "/v1/playbacks", json={"media_type": "documentary", "tmdb_id": MOVIE_TMDB_ID}
    )
    assert response.status_code == 422


def test_create_playback_rejects_episode_missing_season(client: TestClient) -> None:
    response = client.post(
        "/v1/playbacks",
        json={"media_type": "episode", "tmdb_id": SERIES_TMDB_ID, "episode": 1},
    )
    assert response.status_code == 400


def test_playback_response_never_leaks_internal_identifiers(
    client: TestClient, search: FakeSearchClient
) -> None:
    search.default_response = _search_response()

    response = client.post(
        "/v1/playbacks",
        json={"media_type": "movie", "tmdb_id": MOVIE_TMDB_ID, "quality_profile": "1080p-direct"},
    )
    raw = response.text

    assert "magnet:" not in raw
    assert "b" * 40 not in raw
    assert "worker_id" not in raw
    assert "s3_key" not in raw
    assert "/data/" not in raw
