"""The active HTTP Range streaming origin, against FakeTorrentSession only.

No real swarm, no real database: `FakeRepository` below is an in-memory stand-in
implementing just the one Repository method streaming.py needs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from torrent_worker import streaming
from torrent_worker.config import Settings
from torrent_worker.fake_session import FakeTorrentSession
from torrent_worker.repository import AssetStreamInfo
from torrent_worker.session import Priority, TorrentSpec, layout_files

SECRET = "test-stream-secret"
WORKER_ID = "worker-1"


class FakeRepository:
    def __init__(self) -> None:
        self._streams: dict[str, AssetStreamInfo] = {}

    def register(self, info: AssetStreamInfo) -> None:
        self._streams[info.asset_id] = info

    async def get_asset_for_stream(self, asset_id: str) -> AssetStreamInfo | None:
        return self._streams.get(asset_id)


def _make_app(settings: Settings, session, repository) -> FastAPI:
    app = FastAPI()
    app.include_router(streaming.router)
    app.dependency_overrides[streaming.get_session] = lambda: session
    app.dependency_overrides[streaming.get_repository] = lambda: repository
    from torrent_worker.config import get_settings

    app.dependency_overrides[get_settings] = lambda: settings
    return app


def _sign(
    settings: Settings,
    *,
    playback_id: str,
    asset_id: str,
    worker_id: str,
    ttl_seconds: int = 300,
) -> str:
    return streaming.sign_stream_token(
        settings.stream_token_secret,
        playback_id=playback_id,
        asset_id=asset_id,
        worker_id=worker_id,
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        worker_id=WORKER_ID,
        data_root=tmp_path,
        stream_token_secret=SECRET,
        torrent_backend="fake",
    )


@pytest.fixture
def fixture_content() -> bytes:
    # Deterministic, human-legible content so slices are easy to assert on.
    return bytes(i % 256 for i in range(20_000))


@pytest.fixture
async def wired_session(tmp_path: Path, fixture_content: bytes):
    session = FakeTorrentSession(tmp_path, tick_interval=0.001, seed="stream-test")
    fixture_path = tmp_path / "source.bin"
    fixture_path.write_bytes(fixture_content)
    files = layout_files([("Movie/Movie.2024.mkv", len(fixture_content))])
    spec = TorrentSpec(info_hash="feedface", files=files, piece_length=1024)
    handle = await session.add_torrent(spec, source_path=fixture_path)
    yield session, handle
    await session.close()


@pytest.fixture
def repository(wired_session) -> FakeRepository:
    _, handle = wired_session
    repo = FakeRepository()
    repo.register(
        AssetStreamInfo(
            asset_id="asset-1",
            info_hash=handle.info_hash,
            file_index=0,
            file_name=handle.files[0].path,
            size_bytes=handle.files[0].length,
            worker_id=WORKER_ID,
        )
    )
    return repo


@pytest.fixture
async def client(settings, wired_session, repository):
    session, _ = wired_session
    app = _make_app(settings, session, repository)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value


class TestTokenEnforcement:
    async def test_token_for_a_different_worker_is_rejected(self, client, settings) -> None:
        token = _sign(
            settings, playback_id="pb1", asset_id="asset-1", worker_id="some-other-worker"
        )
        response = await client.get("/v1/streams/worker-1/pb1", params={"token": token})
        assert response.status_code == 403

    async def test_expired_token_is_rejected(self, client, settings) -> None:
        token = _sign(
            settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID, ttl_seconds=-5
        )
        response = await client.get("/v1/streams/worker-1/pb1", params={"token": token})
        assert response.status_code == 403

    async def test_token_playback_id_mismatch_is_rejected(self, client, settings) -> None:
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get("/v1/streams/worker-1/pb-other", params={"token": token})
        assert response.status_code == 403

    async def test_unknown_asset_is_a_conflict(self, client, settings) -> None:
        token = _sign(settings, playback_id="pb1", asset_id="does-not-exist", worker_id=WORKER_ID)
        response = await client.get("/v1/streams/worker-1/pb1", params={"token": token})
        assert response.status_code == 409


class TestRangeResponses:
    async def test_no_range_header_returns_full_content(
        self, client, settings, wired_session, fixture_content
    ) -> None:
        _, handle = wired_session
        await handle.wait_until_complete(timeout=5)
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get("/v1/streams/worker-1/pb1", params={"token": token})
        assert response.status_code == 200
        assert response.headers["accept-ranges"] == "bytes"
        assert response.headers["cache-control"] == "no-store"
        assert response.content == fixture_content

    async def test_explicit_range_returns_206_with_correct_headers_and_bytes(
        self, client, settings, wired_session, fixture_content
    ) -> None:
        _, handle = wired_session
        await handle.wait_until_complete(timeout=5)
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get(
            "/v1/streams/worker-1/pb1", params={"token": token}, headers={"Range": "bytes=100-199"}
        )
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 100-199/{len(fixture_content)}"
        assert response.headers["content-length"] == "100"
        assert response.content == fixture_content[100:200]

    async def test_malformed_range_is_416(self, client, settings, wired_session) -> None:
        _, handle = wired_session
        size = handle.files[0].length
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get(
            "/v1/streams/worker-1/pb1",
            params={"token": token},
            headers={"Range": "bytes=99999999-1"},
        )
        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{size}"

    async def test_waits_for_pieces_and_returns_only_verified_bytes(
        self, client, settings, wired_session, fixture_content
    ) -> None:
        # Do not pre-wait for completion: the fake swarm is still "downloading"
        # when the request lands, so the endpoint must wait for the relevant
        # pieces (accelerated by priority/deadlines) instead of racing ahead
        # of what has actually hash-verified.
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get(
            "/v1/streams/worker-1/pb1",
            params={"token": token},
            headers={"Range": "bytes=5000-5999"},
        )
        assert response.status_code == 206
        assert response.content == fixture_content[5000:6000]


class TestPrioritization:
    async def test_prioritize_head_and_tail_raises_start_and_end_pieces(
        self, wired_session
    ) -> None:
        _, handle = wired_session
        for i in range(handle.num_pieces):
            handle.set_piece_priority(i, Priority.SKIP)
        streaming.prioritize_head_and_tail(handle, 0, pieces=2)
        assert handle.piece_priority(0) == Priority.HIGH
        assert handle.piece_priority(1) == Priority.HIGH
        assert handle.piece_priority(handle.num_pieces - 1) == Priority.HIGH
        assert handle.piece_priority(handle.num_pieces - 2) == Priority.HIGH
        middle = handle.num_pieces // 2
        assert handle.piece_priority(middle) == Priority.SKIP

    async def test_prioritize_for_range_deprioritizes_obsolete_region_on_seek(
        self, wired_session
    ) -> None:
        from torrent_worker.ranges import ByteRange

        _, handle = wired_session
        # First "play" near the start of the file.
        streaming.prioritize_for_range(handle, 0, ByteRange(0, 99), read_ahead_pieces=2)
        assert handle.piece_priority(0) == Priority.MAXIMUM

        # A seek far later in the file should cancel the earlier urgency.
        streaming.prioritize_for_range(handle, 0, ByteRange(15000, 15099), read_ahead_pieces=2)
        assert handle.piece_priority(0) != Priority.MAXIMUM
        new_piece = 15000 // handle.piece_length
        assert handle.piece_priority(new_piece) == Priority.MAXIMUM


class TestWorkerAddressedRouting:
    """The worker id is a routable path segment, not only a token claim.

    A load balancer cannot read a signed token, so it routes streams on the path
    prefix (see the ALB listener rules in the torrent-worker-capacity module). If
    the path and the token ever disagree, the request must fail rather than be
    answered by a worker that does not own the payload.
    """

    async def test_path_naming_another_worker_is_rejected(self, client, settings) -> None:
        token = _sign(settings, playback_id="pb1", asset_id="asset-1", worker_id=WORKER_ID)
        response = await client.get("/v1/streams/worker-2/pb1", params={"token": token})
        assert response.status_code == 409
