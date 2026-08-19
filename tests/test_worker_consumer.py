"""Consumer idempotency, leases, and season-pack attachment.

Backed by an in-memory `FakeRepository` (implementing the same `Repository`
protocol `AsyncpgRepository` does) and `FakeTorrentSession`, so none of this
touches a real PostgreSQL instance or swarm.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from media_contracts import AssetState, CommandType, FileSelector, JobState, WorkerCommand
from torrent_worker.config import Settings
from torrent_worker.consumer import Consumer, StaticMetadataSource
from torrent_worker.fake_session import FakeTorrentSession
from torrent_worker.repository import AssetRecord, JobRecord, QueueMessage
from torrent_worker.session import TorrentSpec, layout_files

WORKER_A = "worker-a"
WORKER_B = "worker-b"


# -- an in-memory Repository, mirroring migrations/0001_init.sql's CAS rules --


@dataclass
class _JobRow:
    info_hash: str
    state: JobState = JobState.QUEUED
    magnet_url: str | None = None
    display_name: str | None = None
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    progress_bytes: int = 0
    total_bytes: int | None = None
    download_rate: int = 0
    upload_rate: int = 0
    peers: int = 0
    attempt_count: int = 0


@dataclass
class _AssetRow:
    id: str
    media_item_id: str
    quality_profile: str
    info_hash: str | None = None
    selected_file_index: int | None = None
    selected_file_name: str | None = None
    size_bytes: int | None = None
    state: AssetState = AssetState.RESERVED
    worker_id: str | None = None
    payload_path: str | None = None
    failure_code: str | None = None


class FakeRepository:
    """In-memory stand-in for AsyncpgRepository, same compare-and-set rules."""

    def __init__(self) -> None:
        self.jobs: dict[str, _JobRow] = {}
        self.assets: dict[str, _AssetRow] = {}
        self.queue: list[dict[str, Any]] = []
        self.dlq: list[dict[str, Any]] = []
        self._next_message_id = 1

    # -- test setup helpers ---------------------------------------------------

    def seed_asset(self, asset: _AssetRow) -> None:
        self.assets[asset.id] = asset

    def enqueue(self, command: WorkerCommand) -> None:
        self.queue.append(
            {
                "id": self._next_message_id,
                "idempotency_key": command.idempotency_key,
                "payload": command.model_dump(mode="json"),
                "visible_at": datetime.now(UTC),
                "receipt": None,
                "receive_count": 0,
            }
        )
        self._next_message_id += 1

    def expire_lease(self, info_hash: str) -> None:
        self.jobs[info_hash].lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    # -- Repository protocol ---------------------------------------------------

    async def claim_message(self, *, visibility: timedelta) -> QueueMessage | None:
        now = datetime.now(UTC)
        for row in self.queue:
            if row["visible_at"] <= now:
                row["visible_at"] = now + visibility
                row["receipt"] = uuid.uuid4()
                row["receive_count"] += 1
                return QueueMessage(
                    id=row["id"],
                    idempotency_key=row["idempotency_key"],
                    payload=row["payload"],
                    receipt=row["receipt"],
                    receive_count=row["receive_count"],
                )
        return None

    async def delete_message(self, message_id: int, receipt) -> None:
        self.queue = [
            row for row in self.queue if not (row["id"] == message_id and row["receipt"] == receipt)
        ]

    async def move_to_dlq(self, message: QueueMessage, reason: str) -> None:
        self.dlq.append({"idempotency_key": message.idempotency_key, "reason": reason})
        self.queue = [row for row in self.queue if row["id"] != message.id]

    async def get_job(self, info_hash: str) -> JobRecord | None:
        row = self.jobs.get(info_hash)
        return self._to_job_record(row) if row else None

    async def create_job_if_missing(
        self, info_hash: str, *, magnet_url: str | None, display_name: str | None
    ) -> JobRecord:
        if info_hash not in self.jobs:
            self.jobs[info_hash] = _JobRow(
                info_hash=info_hash, magnet_url=magnet_url, display_name=display_name
            )
        return self._to_job_record(self.jobs[info_hash])

    async def claim_job_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool:
        row = self.jobs.get(info_hash)
        if row is None:
            return False
        now = datetime.now(UTC)
        can_claim = (
            row.worker_id is None
            or row.lease_expires_at is None
            or row.lease_expires_at < now
            or row.worker_id == worker_id
        )
        if not can_claim:
            return False
        row.worker_id = worker_id
        row.lease_expires_at = now + timedelta(seconds=lease_seconds)
        return True

    async def renew_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool:
        return await self.claim_job_lease(info_hash, worker_id, lease_seconds)

    async def set_job_state(
        self, info_hash: str, worker_id: str, state: JobState, **fields: Any
    ) -> bool:
        row = self.jobs.get(info_hash)
        if row is None or row.worker_id != worker_id:
            return False
        row.state = state
        for key, value in fields.items():
            setattr(row, key, value)
        return True

    async def list_jobs_owned_by(self, worker_id: str) -> list[JobRecord]:
        claimable = (JobState.QUEUED, JobState.ACTIVE, JobState.PAUSED)
        return [
            self._to_job_record(row)
            for row in self.jobs.values()
            if row.worker_id == worker_id and row.state in claimable
        ]

    async def get_asset(self, asset_id: str) -> AssetRecord | None:
        row = self.assets.get(asset_id)
        return self._to_asset_record(row) if row else None

    async def set_asset_state(self, asset_id: str, state: AssetState, **fields: Any) -> bool:
        row = self.assets.get(asset_id)
        if row is None:
            return False
        row.state = state
        for key, value in fields.items():
            setattr(row, key, value)
        return True

    async def get_asset_for_stream(self, asset_id: str):
        raise NotImplementedError("not needed for consumer tests")

    def _to_job_record(self, row: _JobRow) -> JobRecord:
        return JobRecord(
            info_hash=row.info_hash,
            state=row.state,
            worker_id=row.worker_id,
            lease_expires_at=row.lease_expires_at,
            progress_bytes=row.progress_bytes,
            total_bytes=row.total_bytes,
            download_rate=row.download_rate,
            upload_rate=row.upload_rate,
            peers=row.peers,
            attempt_count=row.attempt_count,
        )

    def _to_asset_record(self, row: _AssetRow) -> AssetRecord:
        return AssetRecord(
            id=row.id,
            media_item_id=row.media_item_id,
            quality_profile=row.quality_profile,
            info_hash=row.info_hash,
            selected_file_index=row.selected_file_index,
            selected_file_name=row.selected_file_name,
            size_bytes=row.size_bytes,
            state=row.state,
            worker_id=row.worker_id,
            payload_path=row.payload_path,
        )


class SpySession:
    """Wraps a real TorrentSession and counts add_torrent calls."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.add_torrent_calls = 0

    async def add_torrent(self, spec, **kwargs):
        self.add_torrent_calls += 1
        return await self._inner.add_torrent(spec, **kwargs)

    def get_handle(self, info_hash: str):
        return self._inner.get_handle(info_hash)

    async def remove_torrent(self, info_hash: str, *, delete_files: bool = False) -> None:
        await self._inner.remove_torrent(info_hash, delete_files=delete_files)

    async def close(self) -> None:
        await self._inner.close()


def _command(
    *,
    command_type=CommandType.START_DOWNLOAD,
    idempotency_key: str,
    asset_id: str,
    info_hash: str,
    selector: FileSelector | None = None,
) -> WorkerCommand:
    return WorkerCommand(
        command_type=command_type,
        idempotency_key=idempotency_key,
        asset_id=asset_id,
        media_key="movie:1",
        info_hash=info_hash,
        magnet_url=f"magnet:?xt=urn:btih:{info_hash}",
        selector=selector or FileSelector(min_size_bytes=1_000),
        issued_at=datetime.now(UTC),
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        worker_id=WORKER_A, data_root=tmp_path, lease_seconds=60, torrent_backend="fake"
    )


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


class TestDuplicateDelivery:
    async def test_duplicate_message_does_no_duplicate_work(
        self, settings, repo, tmp_path: Path
    ) -> None:
        info_hash = "movie-hash"
        repo.seed_asset(
            _AssetRow(id="asset-1", media_item_id="mi-1", quality_profile="1080p-direct")
        )

        files = layout_files([("Movie/Movie.2024.mkv", 5000)])
        spec = TorrentSpec(info_hash=info_hash, files=files, piece_length=1024)
        metadata = StaticMetadataSource({info_hash: spec})

        session = SpySession(FakeTorrentSession(tmp_path, tick_interval=0.001, seed="dup"))
        consumer = Consumer(repo, session, settings, metadata)

        command = _command(idempotency_key="k1", asset_id="asset-1", info_hash=info_hash)

        await consumer.handle_command(command)
        await consumer.handle_command(command)  # redelivered

        assert session.add_torrent_calls == 1
        asset = repo.assets["asset-1"]
        assert asset.state is AssetState.DOWNLOADING
        assert asset.selected_file_index == 0
        job = repo.jobs[info_hash]
        assert job.state is JobState.ACTIVE
        assert job.worker_id == WORKER_A

    async def test_second_asset_attaches_to_active_job_without_second_download(
        self, settings, repo, tmp_path: Path
    ) -> None:
        info_hash = "pack-hash"
        repo.seed_asset(
            _AssetRow(id="asset-e1", media_item_id="mi-e1", quality_profile="1080p-direct")
        )
        repo.seed_asset(
            _AssetRow(id="asset-e2", media_item_id="mi-e2", quality_profile="1080p-direct")
        )

        files = layout_files(
            [
                ("Pack/Show.S01E01.mkv", 5000),
                ("Pack/Show.S01E02.mkv", 5200),
            ]
        )
        spec = TorrentSpec(info_hash=info_hash, files=files, piece_length=1024)
        metadata = StaticMetadataSource({info_hash: spec})

        session = SpySession(FakeTorrentSession(tmp_path, tick_interval=0.001, seed="pack"))
        consumer = Consumer(repo, session, settings, metadata)

        command1 = _command(
            command_type=CommandType.START_DOWNLOAD,
            idempotency_key="k-e1",
            asset_id="asset-e1",
            info_hash=info_hash,
            selector=FileSelector(season=1, episode=1, min_size_bytes=1_000),
        )
        command2 = _command(
            command_type=CommandType.ATTACH_ASSET,
            idempotency_key="k-e2",
            asset_id="asset-e2",
            info_hash=info_hash,
            selector=FileSelector(season=1, episode=2, min_size_bytes=1_000),
        )

        await consumer.handle_command(command1)
        await consumer.handle_command(command2)

        assert session.add_torrent_calls == 1, "the second episode must not start a new download"

        asset_e1 = repo.assets["asset-e1"]
        asset_e2 = repo.assets["asset-e2"]
        assert asset_e1.state is AssetState.DOWNLOADING
        assert asset_e2.state is AssetState.DOWNLOADING
        assert asset_e1.selected_file_index == 0
        assert asset_e2.selected_file_index == 1
        assert asset_e1.info_hash == asset_e2.info_hash == info_hash


class TestLeaseCompareAndSet:
    async def test_expired_lease_can_be_reclaimed_by_another_worker(
        self, repo: FakeRepository
    ) -> None:
        info_hash = "lease-hash"
        await repo.create_job_if_missing(info_hash, magnet_url=None, display_name=None)
        assert await repo.claim_job_lease(info_hash, WORKER_A, 60) is True

        # WORKER_B cannot claim while WORKER_A's lease is still valid.
        assert await repo.claim_job_lease(info_hash, WORKER_B, 60) is False

        repo.expire_lease(info_hash)
        assert await repo.claim_job_lease(info_hash, WORKER_B, 60) is True

    async def test_stale_worker_update_fails_after_reclaim(self, repo: FakeRepository) -> None:
        info_hash = "lease-hash-2"
        await repo.create_job_if_missing(info_hash, magnet_url=None, display_name=None)
        assert await repo.claim_job_lease(info_hash, WORKER_A, 60) is True

        repo.expire_lease(info_hash)
        assert await repo.claim_job_lease(info_hash, WORKER_B, 60) is True

        # WORKER_A is now stale: its lease renewal and state updates must fail.
        assert await repo.renew_lease(info_hash, WORKER_A, 60) is False
        assert await repo.set_job_state(info_hash, WORKER_A, JobState.ACTIVE) is False
        assert await repo.set_job_state(info_hash, WORKER_B, JobState.ACTIVE) is True


class TestQueueProcessing:
    async def test_poll_once_processes_and_acks_a_message(
        self, settings, repo, tmp_path: Path
    ) -> None:
        info_hash = "queue-hash"
        repo.seed_asset(
            _AssetRow(id="asset-q", media_item_id="mi-q", quality_profile="1080p-direct")
        )
        files = layout_files([("Movie/Movie.mkv", 5000)])
        spec = TorrentSpec(info_hash=info_hash, files=files, piece_length=1024)
        metadata = StaticMetadataSource({info_hash: spec})
        session = SpySession(FakeTorrentSession(tmp_path, tick_interval=0.001, seed="q"))
        consumer = Consumer(repo, session, settings, metadata)

        repo.enqueue(_command(idempotency_key="k-q", asset_id="asset-q", info_hash=info_hash))

        handled = await consumer.poll_once()
        assert handled is True
        assert repo.queue == []  # acked / deleted after durable success
        assert repo.assets["asset-q"].state is AssetState.DOWNLOADING

        assert await consumer.poll_once() is False  # nothing left to do

    async def test_unparseable_message_goes_straight_to_dlq(
        self, settings, repo, tmp_path: Path
    ) -> None:
        session = SpySession(FakeTorrentSession(tmp_path, tick_interval=0.001, seed="bad"))
        consumer = Consumer(repo, session, settings, StaticMetadataSource())
        repo.queue.append(
            {
                "id": 999,
                "idempotency_key": "bad-key",
                "payload": {"not": "a valid command"},
                "visible_at": datetime.now(UTC),
                "receipt": None,
                "receive_count": 0,
            }
        )
        handled = await consumer.poll_once()
        assert handled is True
        assert repo.queue == []
        assert len(repo.dlq) == 1


class TestReconciliation:
    async def test_restart_restores_state_without_redownloading(
        self, tmp_path: Path, repo: FakeRepository
    ) -> None:
        info_hash = "restart-hash"
        content = bytes(i % 256 for i in range(8_000))
        fixture_path = tmp_path / "src.bin"
        fixture_path.write_bytes(content)
        files = layout_files([("Movie/Movie.mkv", len(content))])
        spec = TorrentSpec(info_hash=info_hash, files=files, piece_length=1024)

        settings_a = Settings(
            worker_id=WORKER_A, data_root=tmp_path, lease_seconds=60, torrent_backend="fake"
        )

        # First "process": download to completion and persist resume data.
        session1 = FakeTorrentSession(tmp_path, tick_interval=0.001, seed="restart")
        handle1 = await session1.add_torrent(spec, source_path=fixture_path)
        await handle1.wait_until_complete(timeout=5)
        await handle1.save_resume_data()
        await repo.create_job_if_missing(info_hash, magnet_url=None, display_name=None)
        await repo.claim_job_lease(info_hash, WORKER_A, 60)
        await repo.set_job_state(info_hash, WORKER_A, JobState.ACTIVE)
        await session1.close()

        # Second "process": a fresh session and a fresh Consumer, same repo
        # and data_root, simulating a worker restart.
        session2 = SpySession(FakeTorrentSession(tmp_path, tick_interval=0.001, seed="restart"))
        metadata2 = StaticMetadataSource({info_hash: spec})
        consumer2 = Consumer(repo, session2, settings_a, metadata2)

        await consumer2.reconcile()

        handle2 = session2.get_handle(info_hash)
        assert handle2 is not None
        assert handle2.progress().percent == 100.0
        # reconcile() must not have re-simulated a fresh download from zero.
        assert handle2.progress().downloaded_bytes == len(content)
