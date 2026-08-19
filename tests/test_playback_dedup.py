"""Playback creation and the dedup order from SYSTEM_DESIGN.md section 9.

Everything here runs against `FakeDatabase`, `FakeTmdbClient`, and
`FakeSearchClient` -- no network, no Postgres. `FakeDatabase.create_reservation`
faithfully reproduces the partial unique index `assets_one_live_reservation`:
only one live reservation can exist per (media_item_id, quality_profile), and
the loser of a race attaches to the winner instead of enqueuing a second
download.
"""

import asyncio
from dataclasses import replace

import pytest
from media_api.catalog import CatalogService
from media_api.db import AssetState, FakeDatabase
from media_api.playback import PlaybackService
from media_api.search_client import FakeSearchClient
from media_api.tmdb import FakeTmdbClient
from media_contracts import (
    AudioCodec,
    CatalogKind,
    Container,
    CreatePlaybackRequest,
    Delivery,
    MediaType,
    MovieDetail,
    PlaybackMode,
    QualityProfile,
    ReleaseCandidate,
    SearchResponse,
    VideoCodec,
)

MOVIE_TMDB_ID = 157336
INFO_HASH = "a" * 40


def _movie_detail() -> MovieDetail:
    return MovieDetail(
        media_type=CatalogKind.MOVIE,
        tmdb_id=MOVIE_TMDB_ID,
        media_key=f"movie:{MOVIE_TMDB_ID}",
        title="Interstellar",
        release_year=2014,
    )


def _candidate(info_hash: str = INFO_HASH, score: float = 90.0) -> ReleaseCandidate:
    return ReleaseCandidate(
        release_name="Interstellar.2014.1080p.BluRay.x264",
        seeders=42,
        playback_mode=PlaybackMode.DIRECT_PLAY,
        score=score,
        info_hash=info_hash,
        magnet_url=f"magnet:?xt=urn:btih:{info_hash}",
        container=Container.MP4,
        video_codec=VideoCodec.H264,
        audio_codec=AudioCodec.AAC,
    )


def _movie_request(**overrides) -> CreatePlaybackRequest:
    defaults = dict(
        media_type=MediaType.MOVIE,
        tmdb_id=MOVIE_TMDB_ID,
        quality_profile=QualityProfile.P1080_DIRECT,
    )
    defaults.update(overrides)
    return CreatePlaybackRequest(**defaults)


def _build(tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase) -> PlaybackService:
    catalog = CatalogService(db, tmdb)
    return PlaybackService(
        db,
        catalog,
        search,
        stream_token_secret="unit-test-secret",
        worker_base_url="http://torrent-worker.internal:8002",
        playback_ttl_seconds=3600,
    )


@pytest.fixture
def tmdb() -> FakeTmdbClient:
    client = FakeTmdbClient()
    client.movies[MOVIE_TMDB_ID] = _movie_detail()
    return client


@pytest.fixture
def search() -> FakeSearchClient:
    client = FakeSearchClient()
    client.default_response = SearchResponse(query="Interstellar", candidates=[_candidate()])
    return client


@pytest.fixture
def db() -> FakeDatabase:
    return FakeDatabase()


async def test_two_concurrent_requests_create_one_asset_and_one_outbox_row(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)

    responses = await asyncio.gather(
        service.create_playback(_movie_request()),
        service.create_playback(_movie_request()),
    )

    assert len(db.assets) == 1
    assert len(db.outbox) == 1
    assert len(search.calls) == 1
    for response in responses:
        assert response.delivery is Delivery.ACTIVE
        assert response.status.value == "buffering"

    asset = next(iter(db.assets.values()))
    assert asset.state is AssetState.METADATA
    assert asset.info_hash == INFO_HASH


async def test_many_concurrent_requests_still_create_exactly_one_asset(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)

    await asyncio.gather(*(service.create_playback(_movie_request()) for _ in range(8)))

    assert len(db.assets) == 1
    assert len(db.outbox) == 1
    assert len(search.calls) == 1


async def test_ready_asset_yields_direct_delivery_and_never_calls_search(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)
    media_item = await service.catalog.resolve_movie(MOVIE_TMDB_ID)
    reserved = await db.create_reservation(media_item.id, QualityProfile.P1080_DIRECT.value)
    ready = await db.finalize_reservation(
        reserved.id,
        info_hash=INFO_HASH,
        selected_file_index=0,
        selected_file_name="Interstellar.mkv",
        size_bytes=123,
        container=Container.MP4.value,
        video_codec=VideoCodec.H264.value,
        audio_codec=AudioCodec.AAC.value,
        idempotency_key="start_download:pretend-already-done",
        command_type="start_download",
        payload={},
    )
    db.assets[ready.id] = replace(ready, state=AssetState.READY_S3, worker_id=None)

    response = await service.create_playback(_movie_request())

    assert response.delivery is Delivery.DIRECT
    assert len(search.calls) == 0
    # Only the earlier finalize_reservation call wrote an outbox row; the
    # direct-delivery request itself must not enqueue anything.
    assert len(db.outbox) == 1


async def test_active_asset_attaches_second_viewer_without_second_command(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)

    first = await service.create_playback(_movie_request())
    assert len(db.outbox) == 1
    assert len(search.calls) == 1

    second = await service.create_playback(_movie_request())

    assert len(db.assets) == 1
    assert len(db.outbox) == 1
    assert len(search.calls) == 1
    assert first.playback_id != second.playback_id
    assert second.delivery is Delivery.ACTIVE


async def test_invalid_media_type_rejected_by_pydantic() -> None:
    with pytest.raises(Exception):
        CreatePlaybackRequest(media_type="documentary", tmdb_id=1)


async def test_episode_request_missing_season_is_rejected(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)
    request = CreatePlaybackRequest(
        media_type=MediaType.EPISODE,
        tmdb_id=1396,
        episode=5,
        quality_profile=QualityProfile.P1080_DIRECT,
    )

    with pytest.raises(ValueError, match="season"):
        await service.create_playback(request)


async def test_no_response_ever_leaks_a_magnet_token_or_path(
    tmdb: FakeTmdbClient, search: FakeSearchClient, db: FakeDatabase
) -> None:
    service = _build(tmdb, search, db)

    response = await service.create_playback(_movie_request())

    payload = response.model_dump_json()
    assert "magnet:" not in payload
    assert INFO_HASH not in payload
    assert "/data/" not in payload
    assert "s3://" not in payload
