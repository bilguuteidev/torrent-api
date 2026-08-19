"""Database access for the media API.

No ORM and no generic repository layer: every query below is a plain,
explicit SQL statement written against the schema in
`migrations/0001_init.sql`. Concurrency safety comes from the partial unique
index `assets_one_live_reservation`, not from application-level locking -- a
plain `INSERT` that collides with a live reservation raises a unique
violation, which `create_reservation` turns into `ReservationConflict` so the
caller can attach to the winner instead of starting a second download.

`Database` is a Protocol so the catalog and playback services never talk to
asyncpg directly. `AsyncpgDatabase` is the real implementation; `FakeDatabase`
is an in-memory stand-in used by unit tests that faithfully reproduces the
same unique-constraint behaviour.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

import asyncpg
from media_contracts import AssetState, MediaType, PlaybackState


class ReservationConflict(Exception):
    """A live (non-terminal) reservation already exists for this media item
    and quality profile. The caller must call `find_live_reservation` to
    attach to the row that won instead of creating a second one."""

    def __init__(self, media_item_id: uuid.UUID, quality_profile: str) -> None:
        super().__init__(
            f"live reservation already exists for media_item_id={media_item_id} "
            f"quality_profile={quality_profile}"
        )
        self.media_item_id = media_item_id
        self.quality_profile = quality_profile


@dataclass(frozen=True, slots=True)
class MediaItemRecord:
    id: uuid.UUID
    media_type: MediaType
    tmdb_id: int
    series_tmdb_id: int | None
    season_number: int | None
    episode_number: int | None
    media_key: str
    title: str
    original_title: str | None
    release_year: int | None
    metadata: dict[str, Any]
    metadata_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AssetRecord:
    id: uuid.UUID
    media_item_id: uuid.UUID
    quality_profile: str
    info_hash: str | None
    selected_file_index: int | None
    selected_file_name: str | None
    size_bytes: int | None
    container: str
    video_codec: str
    audio_codec: str
    state: AssetState
    worker_id: str | None
    s3_bucket: str | None
    s3_key: str | None
    last_accessed_at: datetime
    pinned: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PlaybackRecord:
    id: uuid.UUID
    asset_id: uuid.UUID
    user_id: uuid.UUID
    state: PlaybackState
    delivery: str | None
    current_offset: int
    last_heartbeat_at: datetime
    expires_at: datetime
    created_at: datetime


ACTIVE_ASSET_STATES = (AssetState.METADATA, AssetState.DOWNLOADING, AssetState.READY_EBS)
LIVE_ASSET_STATES = frozenset(AssetState) - {AssetState.FAILED, AssetState.EVICTED}


class Database(Protocol):
    """Query surface the catalog and playback services depend on."""

    async def get_movie_item(self, tmdb_id: int) -> MediaItemRecord | None: ...

    async def upsert_movie_item(
        self,
        *,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord: ...

    async def get_episode_item(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> MediaItemRecord | None: ...

    async def upsert_episode_item(
        self,
        *,
        series_tmdb_id: int,
        season_number: int,
        episode_number: int,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord: ...

    async def get_media_item(self, media_item_id: uuid.UUID) -> MediaItemRecord | None: ...

    async def find_ready_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None: ...

    async def find_active_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None: ...

    async def create_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord:
        """Insert a bare `reserved` asset row. Raises `ReservationConflict`
        if a live reservation already exists for this key."""
        ...

    async def find_live_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None: ...

    async def finalize_reservation(
        self,
        asset_id: uuid.UUID,
        *,
        info_hash: str,
        selected_file_index: int | None,
        selected_file_name: str | None,
        size_bytes: int | None,
        container: str,
        video_codec: str,
        audio_codec: str,
        idempotency_key: str,
        command_type: str,
        payload: dict[str, Any],
    ) -> AssetRecord:
        """Move a reservation to `metadata` and write the outbox row for the
        download command in one transaction."""
        ...

    async def mark_asset_failed(self, asset_id: uuid.UUID, failure_code: str) -> AssetRecord: ...

    async def get_asset(self, asset_id: uuid.UUID) -> AssetRecord | None: ...

    async def touch_asset_access(self, asset_id: uuid.UUID) -> None: ...

    async def create_playback_session(
        self,
        *,
        asset_id: uuid.UUID,
        user_id: uuid.UUID,
        state: PlaybackState,
        delivery: str | None,
        expires_at: datetime,
    ) -> PlaybackRecord: ...

    async def get_playback(self, playback_id: uuid.UUID) -> PlaybackRecord | None: ...

    async def update_playback_heartbeat(
        self,
        playback_id: uuid.UUID,
        *,
        current_offset: int,
        state: PlaybackState,
        last_heartbeat_at: datetime,
    ) -> PlaybackRecord | None: ...

    async def update_playback_state(
        self, playback_id: uuid.UUID, state: PlaybackState
    ) -> PlaybackRecord | None: ...

    async def publish_outbox_batch(self, limit: int = 50) -> int:
        """Move up to `limit` unpublished outbox rows into `job_queue` and
        stamp `published_at`. Returns the number of rows published."""
        ...


def _load_json(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return json.loads(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _to_media_item(row: Mapping[str, Any]) -> MediaItemRecord:
    return MediaItemRecord(
        id=row["id"],
        media_type=MediaType(row["media_type"]),
        tmdb_id=row["tmdb_id"],
        series_tmdb_id=row["series_tmdb_id"],
        season_number=row["season_number"],
        episode_number=row["episode_number"],
        media_key=row["media_key"],
        title=row["title"],
        original_title=row["original_title"],
        release_year=row["release_year"],
        metadata=_load_json(row["metadata"]),
        metadata_expires_at=row["metadata_expires_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _to_asset(row: Mapping[str, Any]) -> AssetRecord:
    return AssetRecord(
        id=row["id"],
        media_item_id=row["media_item_id"],
        quality_profile=row["quality_profile"],
        info_hash=row["info_hash"],
        selected_file_index=row["selected_file_index"],
        selected_file_name=row["selected_file_name"],
        size_bytes=row["size_bytes"],
        container=row["container"],
        video_codec=row["video_codec"],
        audio_codec=row["audio_codec"],
        state=AssetState(row["state"]),
        worker_id=row["worker_id"],
        s3_bucket=row["s3_bucket"],
        s3_key=row["s3_key"],
        last_accessed_at=row["last_accessed_at"],
        pinned=row["pinned"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _to_playback(row: Mapping[str, Any]) -> PlaybackRecord:
    return PlaybackRecord(
        id=row["id"],
        asset_id=row["asset_id"],
        user_id=row["user_id"],
        state=PlaybackState(row["state"]),
        delivery=row["delivery"],
        current_offset=row["current_offset"],
        last_heartbeat_at=row["last_heartbeat_at"],
        expires_at=row["expires_at"],
        created_at=row["created_at"],
    )


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class AsyncpgDatabase:
    """Real Postgres-backed implementation of `Database`."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, database_url: str) -> AsyncpgDatabase:
        pool = await asyncpg.create_pool(database_url, init=_init_connection)
        return cls(pool)

    async def close(self) -> None:
        await self._pool.close()

    async def get_movie_item(self, tmdb_id: int) -> MediaItemRecord | None:
        row = await self._pool.fetchrow(
            "SELECT * FROM media_items WHERE media_type = 'movie' AND tmdb_id = $1",
            tmdb_id,
        )
        return _to_media_item(row) if row else None

    async def upsert_movie_item(
        self,
        *,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord:
        row = await self._pool.fetchrow(
            """
            INSERT INTO media_items
                (media_type, tmdb_id, media_key, title, original_title, release_year,
                 metadata, metadata_expires_at)
            VALUES ('movie', $1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (tmdb_id) WHERE media_type = 'movie'
            DO UPDATE SET
                title = EXCLUDED.title,
                original_title = EXCLUDED.original_title,
                release_year = EXCLUDED.release_year,
                metadata = EXCLUDED.metadata,
                metadata_expires_at = EXCLUDED.metadata_expires_at,
                updated_at = now()
            RETURNING *
            """,
            tmdb_id,
            f"movie:{tmdb_id}",
            title,
            original_title,
            release_year,
            metadata,
            metadata_expires_at,
        )
        return _to_media_item(row)

    async def get_episode_item(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> MediaItemRecord | None:
        row = await self._pool.fetchrow(
            """
            SELECT * FROM media_items
             WHERE media_type = 'episode' AND series_tmdb_id = $1
               AND season_number = $2 AND episode_number = $3
            """,
            series_tmdb_id,
            season_number,
            episode_number,
        )
        return _to_media_item(row) if row else None

    async def upsert_episode_item(
        self,
        *,
        series_tmdb_id: int,
        season_number: int,
        episode_number: int,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord:
        media_key = f"tv:{series_tmdb_id}:s{season_number:02d}:e{episode_number:02d}"
        row = await self._pool.fetchrow(
            """
            INSERT INTO media_items
                (media_type, tmdb_id, series_tmdb_id, season_number, episode_number,
                 media_key, title, original_title, release_year, metadata, metadata_expires_at)
            VALUES ('episode', $1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            ON CONFLICT (series_tmdb_id, season_number, episode_number) WHERE media_type = 'episode'
            DO UPDATE SET
                tmdb_id = EXCLUDED.tmdb_id,
                title = EXCLUDED.title,
                original_title = EXCLUDED.original_title,
                release_year = EXCLUDED.release_year,
                metadata = EXCLUDED.metadata,
                metadata_expires_at = EXCLUDED.metadata_expires_at,
                updated_at = now()
            RETURNING *
            """,
            tmdb_id,
            series_tmdb_id,
            season_number,
            episode_number,
            media_key,
            title,
            original_title,
            release_year,
            metadata,
            metadata_expires_at,
        )
        return _to_media_item(row)

    async def get_media_item(self, media_item_id: uuid.UUID) -> MediaItemRecord | None:
        row = await self._pool.fetchrow("SELECT * FROM media_items WHERE id = $1", media_item_id)
        return _to_media_item(row) if row else None

    async def find_ready_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        row = await self._pool.fetchrow(
            """
            SELECT * FROM assets
             WHERE media_item_id = $1 AND quality_profile = $2 AND state = 'ready_s3'
             ORDER BY created_at DESC LIMIT 1
            """,
            media_item_id,
            quality_profile,
        )
        return _to_asset(row) if row else None

    async def find_active_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        row = await self._pool.fetchrow(
            """
            SELECT * FROM assets
             WHERE media_item_id = $1 AND quality_profile = $2
               AND state IN ('metadata', 'downloading', 'ready_ebs')
             ORDER BY created_at LIMIT 1
            """,
            media_item_id,
            quality_profile,
        )
        return _to_asset(row) if row else None

    async def create_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord:
        try:
            row = await self._pool.fetchrow(
                """
                INSERT INTO assets (media_item_id, quality_profile, state)
                VALUES ($1, $2, 'reserved')
                RETURNING *
                """,
                media_item_id,
                quality_profile,
            )
        except asyncpg.UniqueViolationError as exc:
            raise ReservationConflict(media_item_id, quality_profile) from exc
        return _to_asset(row)

    async def find_live_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        row = await self._pool.fetchrow(
            """
            SELECT * FROM assets
             WHERE media_item_id = $1 AND quality_profile = $2
               AND state NOT IN ('failed', 'evicted')
             ORDER BY created_at LIMIT 1
            """,
            media_item_id,
            quality_profile,
        )
        return _to_asset(row) if row else None

    async def finalize_reservation(
        self,
        asset_id: uuid.UUID,
        *,
        info_hash: str,
        selected_file_index: int | None,
        selected_file_name: str | None,
        size_bytes: int | None,
        container: str,
        video_codec: str,
        audio_codec: str,
        idempotency_key: str,
        command_type: str,
        payload: dict[str, Any],
    ) -> AssetRecord:
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE assets
                   SET info_hash = $2, selected_file_index = $3, selected_file_name = $4,
                       size_bytes = $5, container = $6, video_codec = $7, audio_codec = $8,
                       state = 'metadata', updated_at = now()
                 WHERE id = $1
                 RETURNING *
                """,
                asset_id,
                info_hash,
                selected_file_index,
                selected_file_name,
                size_bytes,
                container,
                video_codec,
                audio_codec,
            )
            await conn.execute(
                """
                INSERT INTO outbox (idempotency_key, command_type, payload)
                VALUES ($1, $2, $3)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                idempotency_key,
                command_type,
                payload,
            )
        return _to_asset(row)

    async def mark_asset_failed(self, asset_id: uuid.UUID, failure_code: str) -> AssetRecord:
        row = await self._pool.fetchrow(
            """
            UPDATE assets SET state = 'failed', failure_code = $2, updated_at = now()
             WHERE id = $1
             RETURNING *
            """,
            asset_id,
            failure_code,
        )
        return _to_asset(row)

    async def get_asset(self, asset_id: uuid.UUID) -> AssetRecord | None:
        row = await self._pool.fetchrow("SELECT * FROM assets WHERE id = $1", asset_id)
        return _to_asset(row) if row else None

    async def touch_asset_access(self, asset_id: uuid.UUID) -> None:
        await self._pool.execute(
            "UPDATE assets SET last_accessed_at = now() WHERE id = $1", asset_id
        )

    async def create_playback_session(
        self,
        *,
        asset_id: uuid.UUID,
        user_id: uuid.UUID,
        state: PlaybackState,
        delivery: str | None,
        expires_at: datetime,
    ) -> PlaybackRecord:
        row = await self._pool.fetchrow(
            """
            INSERT INTO playback_sessions (asset_id, user_id, state, delivery, expires_at)
            VALUES ($1, $2, $3, $4, $5)
            RETURNING *
            """,
            asset_id,
            user_id,
            state.value,
            delivery,
            expires_at,
        )
        return _to_playback(row)

    async def get_playback(self, playback_id: uuid.UUID) -> PlaybackRecord | None:
        row = await self._pool.fetchrow(
            "SELECT * FROM playback_sessions WHERE id = $1", playback_id
        )
        return _to_playback(row) if row else None

    async def update_playback_heartbeat(
        self,
        playback_id: uuid.UUID,
        *,
        current_offset: int,
        state: PlaybackState,
        last_heartbeat_at: datetime,
    ) -> PlaybackRecord | None:
        row = await self._pool.fetchrow(
            """
            UPDATE playback_sessions
               SET current_offset = $2, state = $3, last_heartbeat_at = $4
             WHERE id = $1
             RETURNING *
            """,
            playback_id,
            current_offset,
            state.value,
            last_heartbeat_at,
        )
        return _to_playback(row) if row else None

    async def update_playback_state(
        self, playback_id: uuid.UUID, state: PlaybackState
    ) -> PlaybackRecord | None:
        row = await self._pool.fetchrow(
            "UPDATE playback_sessions SET state = $2 WHERE id = $1 RETURNING *",
            playback_id,
            state.value,
        )
        return _to_playback(row) if row else None

    async def publish_outbox_batch(self, limit: int = 50) -> int:
        async with self._pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                """
                SELECT id, idempotency_key, payload FROM outbox
                 WHERE published_at IS NULL
                 ORDER BY id
                 LIMIT $1
                 FOR UPDATE SKIP LOCKED
                """,
                limit,
            )
            for row in rows:
                await conn.execute(
                    "INSERT INTO job_queue (idempotency_key, payload) VALUES ($1, $2)",
                    row["idempotency_key"],
                    row["payload"],
                )
                await conn.execute(
                    "UPDATE outbox SET published_at = now() WHERE id = $1", row["id"]
                )
            return len(rows)


class FakeDatabase:
    """In-memory `Database` for unit tests.

    Reproduces the two invariants that matter for correctness: only one live
    (non-terminal) reservation exists per (media_item_id, quality_profile),
    and an outbox row is written at most once per idempotency key. The
    `asyncio.Lock` around the reservation critical section stands in for the
    atomicity Postgres gives for free via the partial unique index.
    """

    def __init__(self) -> None:
        self._media_items: dict[uuid.UUID, MediaItemRecord] = {}
        self._movie_index: dict[int, uuid.UUID] = {}
        self._episode_index: dict[tuple[int, int, int], uuid.UUID] = {}
        self.assets: dict[uuid.UUID, AssetRecord] = {}
        self._playbacks: dict[uuid.UUID, PlaybackRecord] = {}
        self.outbox: list[dict[str, Any]] = []
        self.job_queue: list[dict[str, Any]] = []
        self._outbox_keys: set[str] = set()
        self._lock = asyncio.Lock()

    async def get_movie_item(self, tmdb_id: int) -> MediaItemRecord | None:
        item_id = self._movie_index.get(tmdb_id)
        return self._media_items.get(item_id) if item_id else None

    async def upsert_movie_item(
        self,
        *,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord:
        async with self._lock:
            now = datetime.now(UTC)
            existing_id = self._movie_index.get(tmdb_id)
            item_id = existing_id or uuid.uuid4()
            created_at = self._media_items[existing_id].created_at if existing_id else now
            record = MediaItemRecord(
                id=item_id,
                media_type=MediaType.MOVIE,
                tmdb_id=tmdb_id,
                series_tmdb_id=None,
                season_number=None,
                episode_number=None,
                media_key=f"movie:{tmdb_id}",
                title=title,
                original_title=original_title,
                release_year=release_year,
                metadata=metadata,
                metadata_expires_at=metadata_expires_at,
                created_at=created_at,
                updated_at=now,
            )
            self._media_items[item_id] = record
            self._movie_index[tmdb_id] = item_id
            return record

    async def get_episode_item(
        self, series_tmdb_id: int, season_number: int, episode_number: int
    ) -> MediaItemRecord | None:
        item_id = self._episode_index.get((series_tmdb_id, season_number, episode_number))
        return self._media_items.get(item_id) if item_id else None

    async def upsert_episode_item(
        self,
        *,
        series_tmdb_id: int,
        season_number: int,
        episode_number: int,
        tmdb_id: int,
        title: str,
        original_title: str | None,
        release_year: int | None,
        metadata: dict[str, Any],
        metadata_expires_at: datetime,
    ) -> MediaItemRecord:
        async with self._lock:
            now = datetime.now(UTC)
            key = (series_tmdb_id, season_number, episode_number)
            existing_id = self._episode_index.get(key)
            item_id = existing_id or uuid.uuid4()
            created_at = self._media_items[existing_id].created_at if existing_id else now
            record = MediaItemRecord(
                id=item_id,
                media_type=MediaType.EPISODE,
                tmdb_id=tmdb_id,
                series_tmdb_id=series_tmdb_id,
                season_number=season_number,
                episode_number=episode_number,
                media_key=f"tv:{series_tmdb_id}:s{season_number:02d}:e{episode_number:02d}",
                title=title,
                original_title=original_title,
                release_year=release_year,
                metadata=metadata,
                metadata_expires_at=metadata_expires_at,
                created_at=created_at,
                updated_at=now,
            )
            self._media_items[item_id] = record
            self._episode_index[key] = item_id
            return record

    async def get_media_item(self, media_item_id: uuid.UUID) -> MediaItemRecord | None:
        return self._media_items.get(media_item_id)

    async def find_ready_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        candidates = [
            a
            for a in self.assets.values()
            if a.media_item_id == media_item_id
            and a.quality_profile == quality_profile
            and a.state == AssetState.READY_S3
        ]
        return max(candidates, key=lambda a: a.created_at, default=None)

    async def find_active_asset(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        candidates = [
            a
            for a in self.assets.values()
            if a.media_item_id == media_item_id
            and a.quality_profile == quality_profile
            and a.state in ACTIVE_ASSET_STATES
        ]
        return min(candidates, key=lambda a: a.created_at, default=None)

    async def create_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord:
        async with self._lock:
            for asset in self.assets.values():
                if (
                    asset.media_item_id == media_item_id
                    and asset.quality_profile == quality_profile
                    and asset.state in LIVE_ASSET_STATES
                ):
                    raise ReservationConflict(media_item_id, quality_profile)
            now = datetime.now(UTC)
            asset = AssetRecord(
                id=uuid.uuid4(),
                media_item_id=media_item_id,
                quality_profile=quality_profile,
                info_hash=None,
                selected_file_index=None,
                selected_file_name=None,
                size_bytes=None,
                container="unknown",
                video_codec="unknown",
                audio_codec="unknown",
                state=AssetState.RESERVED,
                worker_id=None,
                s3_bucket=None,
                s3_key=None,
                last_accessed_at=now,
                pinned=False,
                created_at=now,
                updated_at=now,
            )
            self.assets[asset.id] = asset
            return asset

    async def find_live_reservation(
        self, media_item_id: uuid.UUID, quality_profile: str
    ) -> AssetRecord | None:
        candidates = [
            a
            for a in self.assets.values()
            if a.media_item_id == media_item_id
            and a.quality_profile == quality_profile
            and a.state in LIVE_ASSET_STATES
        ]
        return min(candidates, key=lambda a: a.created_at, default=None)

    async def finalize_reservation(
        self,
        asset_id: uuid.UUID,
        *,
        info_hash: str,
        selected_file_index: int | None,
        selected_file_name: str | None,
        size_bytes: int | None,
        container: str,
        video_codec: str,
        audio_codec: str,
        idempotency_key: str,
        command_type: str,
        payload: dict[str, Any],
    ) -> AssetRecord:
        async with self._lock:
            asset = self.assets[asset_id]
            updated = replace(
                asset,
                info_hash=info_hash,
                selected_file_index=selected_file_index,
                selected_file_name=selected_file_name,
                size_bytes=size_bytes,
                container=container,
                video_codec=video_codec,
                audio_codec=audio_codec,
                state=AssetState.METADATA,
                updated_at=datetime.now(UTC),
            )
            self.assets[asset_id] = updated
            if idempotency_key not in self._outbox_keys:
                self._outbox_keys.add(idempotency_key)
                self.outbox.append(
                    {
                        "idempotency_key": idempotency_key,
                        "command_type": command_type,
                        "payload": payload,
                    }
                )
            return updated

    async def mark_asset_failed(self, asset_id: uuid.UUID, failure_code: str) -> AssetRecord:
        asset = self.assets[asset_id]
        updated = replace(asset, state=AssetState.FAILED, updated_at=datetime.now(UTC))
        self.assets[asset_id] = updated
        return updated

    async def get_asset(self, asset_id: uuid.UUID) -> AssetRecord | None:
        return self.assets.get(asset_id)

    async def touch_asset_access(self, asset_id: uuid.UUID) -> None:
        asset = self.assets.get(asset_id)
        if asset is not None:
            self.assets[asset_id] = replace(asset, last_accessed_at=datetime.now(UTC))

    async def create_playback_session(
        self,
        *,
        asset_id: uuid.UUID,
        user_id: uuid.UUID,
        state: PlaybackState,
        delivery: str | None,
        expires_at: datetime,
    ) -> PlaybackRecord:
        now = datetime.now(UTC)
        record = PlaybackRecord(
            id=uuid.uuid4(),
            asset_id=asset_id,
            user_id=user_id,
            state=state,
            delivery=delivery,
            current_offset=0,
            last_heartbeat_at=now,
            expires_at=expires_at,
            created_at=now,
        )
        self._playbacks[record.id] = record
        return record

    async def get_playback(self, playback_id: uuid.UUID) -> PlaybackRecord | None:
        return self._playbacks.get(playback_id)

    async def update_playback_heartbeat(
        self,
        playback_id: uuid.UUID,
        *,
        current_offset: int,
        state: PlaybackState,
        last_heartbeat_at: datetime,
    ) -> PlaybackRecord | None:
        record = self._playbacks.get(playback_id)
        if record is None:
            return None
        updated = replace(
            record,
            current_offset=current_offset,
            state=state,
            last_heartbeat_at=last_heartbeat_at,
        )
        self._playbacks[playback_id] = updated
        return updated

    async def update_playback_state(
        self, playback_id: uuid.UUID, state: PlaybackState
    ) -> PlaybackRecord | None:
        record = self._playbacks.get(playback_id)
        if record is None:
            return None
        updated = replace(record, state=state)
        self._playbacks[playback_id] = updated
        return updated

    async def publish_outbox_batch(self, limit: int = 50) -> int:
        published = 0
        for entry in self.outbox[:limit]:
            self.job_queue.append(entry)
            published += 1
        return published
