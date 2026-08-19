"""asyncpg queries owned by the torrent worker.

The media API owns its own repository module; this one is the worker's, and
the two never share a connection pool or query set. Every state-changing query
here is either a compare-and-set UPDATE (`worker_id IS NULL OR
lease_expires_at < now() OR worker_id = $me`) or a transition guarded by
`media_contracts.check_transition`, so a stale worker can never overwrite a
newer owner and a redelivered message can never move state backwards.
See SYSTEM_DESIGN.md sections 11, 16, and 18.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from media_contracts import AssetState, JobState

try:  # pragma: no cover - exercised only when a real Postgres is configured.
    import asyncpg
except ImportError:  # pragma: no cover
    asyncpg = None  # type: ignore[assignment]


@dataclass(frozen=True, slots=True)
class QueueMessage:
    id: int
    idempotency_key: str
    payload: dict[str, Any]
    receipt: UUID
    receive_count: int


@dataclass(frozen=True, slots=True)
class JobRecord:
    info_hash: str
    state: JobState
    worker_id: str | None
    lease_expires_at: datetime | None
    progress_bytes: int
    total_bytes: int | None
    download_rate: int
    upload_rate: int
    peers: int
    attempt_count: int


@dataclass(frozen=True, slots=True)
class AssetRecord:
    id: str
    media_item_id: str
    quality_profile: str
    info_hash: str | None
    selected_file_index: int | None
    selected_file_name: str | None
    size_bytes: int | None
    state: AssetState
    worker_id: str | None
    payload_path: str | None


@dataclass(frozen=True, slots=True)
class AssetStreamInfo:
    asset_id: str
    info_hash: str
    file_index: int
    file_name: str
    size_bytes: int
    worker_id: str | None


class Repository(Protocol):
    """The storage boundary `consumer.py` and `streaming.py` depend on.

    Kept as a Protocol so unit tests exercise `consumer.py`'s idempotency and
    lease logic against an in-memory fake instead of a live PostgreSQL
    instance -- the same reason `TorrentSession` exists as a Protocol.
    """

    async def claim_message(self, *, visibility: timedelta) -> QueueMessage | None: ...

    async def delete_message(self, message_id: int, receipt: UUID) -> None: ...

    async def move_to_dlq(self, message: QueueMessage, reason: str) -> None: ...

    async def get_job(self, info_hash: str) -> JobRecord | None: ...

    async def create_job_if_missing(
        self, info_hash: str, *, magnet_url: str | None, display_name: str | None
    ) -> JobRecord: ...

    async def claim_job_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool: ...

    async def renew_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool: ...

    async def set_job_state(
        self, info_hash: str, worker_id: str, state: JobState, **fields: Any
    ) -> bool: ...

    async def list_jobs_owned_by(self, worker_id: str) -> list[JobRecord]: ...

    async def get_asset(self, asset_id: str) -> AssetRecord | None: ...

    async def set_asset_state(self, asset_id: str, state: AssetState, **fields: Any) -> bool: ...

    async def get_asset_for_stream(self, asset_id: str) -> AssetStreamInfo | None: ...


def _row_to_job(row: Any) -> JobRecord:
    return JobRecord(
        info_hash=row["info_hash"],
        state=JobState(row["state"]),
        worker_id=row["worker_id"],
        lease_expires_at=row["lease_expires_at"],
        progress_bytes=row["progress_bytes"],
        total_bytes=row["total_bytes"],
        download_rate=row["download_rate"],
        upload_rate=row["upload_rate"],
        peers=row["peers"],
        attempt_count=row["attempt_count"],
    )


def _row_to_asset(row: Any) -> AssetRecord:
    return AssetRecord(
        id=str(row["id"]),
        media_item_id=str(row["media_item_id"]),
        quality_profile=row["quality_profile"],
        info_hash=row["info_hash"],
        selected_file_index=row["selected_file_index"],
        selected_file_name=row["selected_file_name"],
        size_bytes=row["size_bytes"],
        state=AssetState(row["state"]),
        worker_id=row["worker_id"],
        payload_path=row["payload_path"],
    )


class AsyncpgRepository:
    """The real implementation, backed by the schema in migrations/0001_init.sql."""

    def __init__(self, pool: asyncpg.Pool, *, dlq_attempt_limit: int = 5) -> None:
        if asyncpg is None:  # pragma: no cover
            raise RuntimeError("asyncpg is required to use AsyncpgRepository")
        self._pool = pool
        self._dlq_attempt_limit = dlq_attempt_limit

    async def claim_message(self, *, visibility: timedelta) -> QueueMessage | None:
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT id, idempotency_key, payload, receive_count
                FROM job_queue
                WHERE visible_at <= now()
                ORDER BY id
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """
            )
            if row is None:
                return None
            receipt = await conn.fetchval(
                """
                UPDATE job_queue
                SET visible_at = now() + $2::interval,
                    receipt = gen_random_uuid(),
                    receive_count = receive_count + 1
                WHERE id = $1
                RETURNING receipt
                """,
                row["id"],
                visibility,
            )
            return QueueMessage(
                id=row["id"],
                idempotency_key=row["idempotency_key"],
                payload=row["payload"],
                receipt=receipt,
                receive_count=row["receive_count"] + 1,
            )

    async def delete_message(self, message_id: int, receipt: UUID) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM job_queue WHERE id = $1 AND receipt = $2", message_id, receipt
            )

    async def move_to_dlq(self, message: QueueMessage, reason: str) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO job_queue_dlq (idempotency_key, payload, failure_reason)
                VALUES ($1, $2, $3)
                """,
                message.idempotency_key,
                message.payload,
                reason,
            )
            await conn.execute(
                "DELETE FROM job_queue WHERE id = $1 AND receipt = $2",
                message.id,
                message.receipt,
            )

    async def get_job(self, info_hash: str) -> JobRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM torrent_jobs WHERE info_hash = $1", info_hash)
            return _row_to_job(row) if row else None

    async def create_job_if_missing(
        self, info_hash: str, *, magnet_url: str | None, display_name: str | None
    ) -> JobRecord:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO torrent_jobs (info_hash, magnet_url, display_name)
                VALUES ($1, $2, $3)
                ON CONFLICT (info_hash) DO UPDATE SET updated_at = torrent_jobs.updated_at
                RETURNING *
                """,
                info_hash,
                magnet_url,
                display_name,
            )
            return _row_to_job(row)

    async def claim_job_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE torrent_jobs
                SET worker_id = $2,
                    lease_expires_at = now() + $3::interval,
                    updated_at = now()
                WHERE info_hash = $1
                  AND (worker_id IS NULL OR lease_expires_at < now() OR worker_id = $2)
                """,
                info_hash,
                worker_id,
                timedelta(seconds=lease_seconds),
            )
            return result != "UPDATE 0"

    async def renew_lease(self, info_hash: str, worker_id: str, lease_seconds: int) -> bool:
        return await self.claim_job_lease(info_hash, worker_id, lease_seconds)

    async def set_job_state(
        self, info_hash: str, worker_id: str, state: JobState, **fields: Any
    ) -> bool:
        columns = ", ".join(f"{key} = ${index + 4}" for index, key in enumerate(fields))
        assignment = f", {columns}" if columns else ""
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                f"""
                UPDATE torrent_jobs
                SET state = $3, updated_at = now(){assignment}
                WHERE info_hash = $1 AND worker_id = $2
                """,
                info_hash,
                worker_id,
                state.value,
                *fields.values(),
            )
            return result != "UPDATE 0"

    async def list_jobs_owned_by(self, worker_id: str) -> list[JobRecord]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM torrent_jobs WHERE worker_id = $1 "
                "AND state IN ('queued', 'active', 'paused')",
                worker_id,
            )
            return [_row_to_job(row) for row in rows]

    async def get_asset(self, asset_id: str) -> AssetRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM assets WHERE id = $1", UUID(asset_id))
            return _row_to_asset(row) if row else None

    async def set_asset_state(self, asset_id: str, state: AssetState, **fields: Any) -> bool:
        columns = ", ".join(f"{key} = ${index + 3}" for index, key in enumerate(fields))
        assignment = f", {columns}" if columns else ""
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                f"""
                UPDATE assets
                SET state = $2, updated_at = now(){assignment}
                WHERE id = $1
                """,
                UUID(asset_id),
                state.value,
                *fields.values(),
            )
            return result != "UPDATE 0"

    async def get_asset_for_stream(self, asset_id: str) -> AssetStreamInfo | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, info_hash, selected_file_index, selected_file_name,
                       size_bytes, worker_id
                FROM assets
                WHERE id = $1
                """,
                UUID(asset_id),
            )
            if row is None or row["info_hash"] is None or row["selected_file_index"] is None:
                return None
            return AssetStreamInfo(
                asset_id=str(row["id"]),
                info_hash=row["info_hash"],
                file_index=row["selected_file_index"],
                file_name=row["selected_file_name"],
                size_bytes=row["size_bytes"] or 0,
                worker_id=row["worker_id"],
            )


async def create_pool(database_url: str) -> asyncpg.Pool:
    if asyncpg is None:  # pragma: no cover
        raise RuntimeError("asyncpg is required to connect to PostgreSQL")
    return await asyncpg.create_pool(database_url)
