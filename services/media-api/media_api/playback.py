"""Playback creation, dedup, reservation, and the transactional outbox.

This module implements the decision order from SYSTEM_DESIGN.md section 9,
in this exact sequence, because that order is what prevents repeated
downloads:

1. Resolve the canonical media item from TMDB (via `CatalogService`).
2. Look for a completed compatible asset (`ready_s3`) -> `delivery=direct`.
3. Otherwise look for a compatible active asset -> attach, `delivery=active`.
4. Otherwise atomically reserve exactly one new asset row.
5. Call the search API for candidates.
6. Enqueue one download command (asset update + outbox row, one transaction).
7. Every concurrent viewer attaches to whichever asset row exists by step 4.

Step 4's atomicity comes from `assets_one_live_reservation`, a partial
unique index on (media_item_id, quality_profile). `db.create_reservation`
performs a plain INSERT that Postgres rejects with a unique violation if a
live reservation already exists; that violation surfaces here as
`ReservationConflict`, and the loser re-selects and attaches to the winner
instead of calling the search API or enqueuing a second command.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from media_contracts import (
    ASSET_TRANSITIONS,
    PLAYBACK_TRANSITIONS,
    AssetProgress,
    AssetState,
    CommandType,
    CreatePlaybackRequest,
    Delivery,
    FileSelector,
    InvalidTransition,
    MediaType,
    PlaybackHeartbeat,
    PlaybackResponse,
    PlaybackState,
    SearchRequest,
    VideoQuality,
    WorkerCommand,
    check_transition,
    redact_info_hash,
)

from .catalog import CatalogService
from .db import AssetRecord, Database, MediaItemRecord, PlaybackRecord, ReservationConflict
from .search_client import SearchClient, SearchClientError
from .tmdb import TmdbError
from .tokens import mint_stream_token

logger = logging.getLogger(__name__)


class NoReleaseFoundError(Exception):
    """Raised when the search API returns no usable candidate for a newly
    reserved asset. The reservation is marked `failed` so a later request
    can retry with a fresh reservation."""

    def __init__(self, media_key: str) -> None:
        super().__init__(f"no compatible release found for {media_key}")
        self.media_key = media_key


class PlaybackNotFoundError(Exception):
    """Raised when a playback id does not correspond to any session."""


class PlaybackService:
    def __init__(
        self,
        db: Database,
        catalog: CatalogService,
        search_client: SearchClient,
        *,
        stream_token_secret: str,
        worker_base_url: str,
        cdn_base_url: str | None = None,
        playback_ttl_seconds: int,
        clock=None,
    ) -> None:
        self.db = db
        self.catalog = catalog
        self.search_client = search_client
        self.stream_token_secret = stream_token_secret
        self.worker_base_url = worker_base_url.rstrip("/")
        self.cdn_base_url = cdn_base_url.rstrip("/") if cdn_base_url else None
        self.playback_ttl_seconds = playback_ttl_seconds
        self._clock = clock or (lambda: datetime.now(UTC))

    async def create_playback(self, request: CreatePlaybackRequest) -> PlaybackResponse:
        if request.media_type is MediaType.EPISODE and (
            request.season is None or request.episode is None
        ):
            raise ValueError("season and episode are required for an episode playback request")

        media_item = await self._resolve_media_item(request)
        quality_profile = request.quality_profile.value

        # Step 2: a completed asset always wins, regardless of anything active.
        ready = await self.db.find_ready_asset(media_item.id, quality_profile)
        if ready is not None:
            return await self._attach(ready, media_item)

        # Step 3: an in-flight asset gets a new viewer, not a new download.
        active = await self.db.find_active_asset(media_item.id, quality_profile)
        if active is not None:
            return await self._attach(active, media_item)

        # Step 4: reserve exactly one asset row. The unique index decides the
        # winner; the loser attaches to whatever the winner created.
        try:
            asset = await self.db.create_reservation(media_item.id, quality_profile)
            won_reservation = True
        except ReservationConflict:
            asset = await self.db.find_live_reservation(media_item.id, quality_profile)
            won_reservation = False
            if asset is None:
                # Vanishingly unlikely: the winner's row was already evicted
                # or failed between the conflict and this re-select. Surface
                # the conflict rather than silently reserving twice.
                raise

        # Steps 5-6: only the winner searches and enqueues.
        if won_reservation:
            asset = await self._search_and_enqueue(asset, media_item, request)

        # Step 7: everyone (winner and every loser) attaches here.
        return await self._attach(asset, media_item)

    async def _resolve_media_item(self, request: CreatePlaybackRequest) -> MediaItemRecord:
        if request.media_type is MediaType.MOVIE:
            return await self.catalog.resolve_movie(request.tmdb_id)
        return await self.catalog.resolve_episode(request.tmdb_id, request.season, request.episode)

    async def _search_and_enqueue(
        self, asset: AssetRecord, media_item: MediaItemRecord, request: CreatePlaybackRequest
    ) -> AssetRecord:
        check_transition(ASSET_TRANSITIONS, AssetState.RESERVED, AssetState.METADATA)

        is_1080p = "1080" in request.quality_profile.value
        quality = VideoQuality.P1080 if is_1080p else VideoQuality.P720
        title_hint = media_item.title
        if request.media_type is MediaType.EPISODE:
            try:
                series = await self.catalog.get_series(request.tmdb_id)
                title_hint = series.title
            except TmdbError:
                logger.warning(
                    "series title lookup failed for %s; using episode title", request.tmdb_id
                )
            query = f"{title_hint} S{request.season:02d}E{request.episode:02d} {quality.value}"
        else:
            year = f" {media_item.release_year}" if media_item.release_year else ""
            query = f"{title_hint}{year} {quality.value}"

        search_request = SearchRequest(
            query=query,
            media_type=request.media_type,
            season=request.season,
            episode=request.episode,
            quality=quality,
            capabilities=request.client_capabilities,
        )
        response = await self.search_client.search(search_request)
        candidate = max(response.candidates, key=lambda c: c.score, default=None)
        if candidate is None or candidate.info_hash is None:
            await self.db.mark_asset_failed(asset.id, "no_candidates")
            raise NoReleaseFoundError(media_item.media_key)

        idempotency_key = f"{CommandType.START_DOWNLOAD.value}:{asset.id}"
        command = WorkerCommand(
            command_type=CommandType.START_DOWNLOAD,
            idempotency_key=idempotency_key,
            asset_id=str(asset.id),
            media_key=media_item.media_key,
            info_hash=candidate.info_hash,
            magnet_url=candidate.magnet_url,
            quality_profile=request.quality_profile,
            selector=FileSelector(
                season=request.season, episode=request.episode, title_hint=title_hint
            ),
            issued_at=self._clock(),
        )
        logger.info(
            "enqueuing %s for asset=%s media_key=%s info_hash=%s",
            command.command_type,
            asset.id,
            media_item.media_key,
            redact_info_hash(candidate.info_hash),
        )
        return await self.db.finalize_reservation(
            asset.id,
            info_hash=candidate.info_hash,
            selected_file_index=None,
            selected_file_name=None,
            size_bytes=candidate.size_bytes,
            container=candidate.container.value,
            video_codec=candidate.video_codec.value,
            audio_codec=candidate.audio_codec.value,
            idempotency_key=idempotency_key,
            command_type=CommandType.START_DOWNLOAD.value,
            payload=command.model_dump(mode="json"),
        )

    async def _attach(self, asset: AssetRecord, media_item: MediaItemRecord) -> PlaybackResponse:
        now = self._clock()
        expires_at = now + timedelta(seconds=self.playback_ttl_seconds)
        delivery = Delivery.DIRECT if asset.state is AssetState.READY_S3 else Delivery.ACTIVE
        session = await self.db.create_playback_session(
            asset_id=asset.id,
            user_id=uuid.uuid4(),
            state=PlaybackState.BUFFERING,
            delivery=delivery.value,
            expires_at=expires_at,
        )
        await self.db.touch_asset_access(asset.id)
        return self._render(session, asset, media_item)

    async def get_playback(self, playback_id: uuid.UUID) -> PlaybackResponse:
        session = await self.db.get_playback(playback_id)
        if session is None:
            raise PlaybackNotFoundError(str(playback_id))
        asset = await self.db.get_asset(session.asset_id)
        media_item = await self.db.get_media_item(asset.media_item_id) if asset else None
        return self._render(session, asset, media_item)

    async def heartbeat(self, playback_id: uuid.UUID, body: PlaybackHeartbeat) -> PlaybackResponse:
        session = await self.db.get_playback(playback_id)
        if session is None:
            raise PlaybackNotFoundError(str(playback_id))
        if body.state != session.state:
            check_transition(PLAYBACK_TRANSITIONS, session.state, body.state)
        updated = await self.db.update_playback_heartbeat(
            playback_id,
            current_offset=body.current_offset,
            state=body.state,
            last_heartbeat_at=self._clock(),
        )
        asset = await self.db.get_asset(updated.asset_id)
        if asset is not None:
            await self.db.touch_asset_access(asset.id)
        media_item = await self.db.get_media_item(asset.media_item_id) if asset else None
        return self._render(updated, asset, media_item)

    async def end_playback(self, playback_id: uuid.UUID) -> None:
        session = await self.db.get_playback(playback_id)
        if session is None:
            raise PlaybackNotFoundError(str(playback_id))
        if session.state is PlaybackState.ENDED:
            return
        check_transition(PLAYBACK_TRANSITIONS, session.state, PlaybackState.ENDED)
        await self.db.update_playback_state(playback_id, PlaybackState.ENDED)

    def _render(
        self,
        session: PlaybackRecord,
        asset: AssetRecord | None,
        media_item: MediaItemRecord | None,
    ) -> PlaybackResponse:
        delivery = Delivery(session.delivery) if session.delivery else None
        stream_url = None
        message = None

        if asset is None:
            message = "playback has no asset"
        elif delivery is Delivery.DIRECT and self.cdn_base_url and asset.s3_key:
            # Completed assets are served from object storage through the CDN.
            # No worker is involved, which is what lets popular titles scale
            # past any single worker's disk and network limits.
            stream_url = f"{self.cdn_base_url}/{asset.s3_key.lstrip('/')}"
        elif asset.worker_id:
            token = mint_stream_token(
                self.stream_token_secret,
                playback_id=str(session.id),
                asset_id=str(asset.id),
                worker_id=asset.worker_id,
                expires_at=session.expires_at,
            )
            # The worker id is a path segment so the load balancer can route to the
            # owning worker without inspecting the token. See the ALB listener rules
            # in infra/terraform/modules/torrent-worker-capacity.
            stream_url = (
                f"{self.worker_base_url}/v1/streams/{asset.worker_id}/{session.id}?token={token}"
            )
        elif delivery is Delivery.DIRECT:
            # A promoted asset whose hot copy was evicted has no owning worker.
            # Without a CDN origin there is nothing left that can serve it, so
            # say so rather than reporting an indefinite buffer.
            message = "completed asset is unavailable: no delivery origin is configured"
        else:
            message = "buffering: waiting for a worker to claim this download"

        playable = asset is not None and asset.state in (AssetState.READY_EBS, AssetState.READY_S3)
        return PlaybackResponse(
            playback_id=str(session.id),
            status=session.state,
            delivery=delivery,
            stream_url=stream_url,
            events_url=None,
            expires_at=session.expires_at,
            media_key=media_item.media_key if media_item else "",
            title=media_item.title if media_item else None,
            progress=AssetProgress(playable=playable),
            message=message,
        )


def build_router(get_service: Callable[[], PlaybackService]) -> APIRouter:
    """Build the `/v1/playbacks` router.

    Takes a zero-argument getter rather than a `PlaybackService` instance so
    the production app can construct the real service inside its `lifespan`
    (see `main.py`) while the router is wired up at import time. Tests that
    call `create_app` directly can just pass `lambda: my_service`.
    """
    router = APIRouter(prefix="/v1/playbacks", tags=["playback"])

    @router.post("", response_model=PlaybackResponse, status_code=201)
    async def create_playback(request: CreatePlaybackRequest) -> PlaybackResponse:
        try:
            return await get_service().create_playback(request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except NoReleaseFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (TmdbError, SearchClientError) as exc:
            raise HTTPException(status_code=502, detail="upstream service unavailable") from exc

    @router.get("/{playback_id}", response_model=PlaybackResponse)
    async def get_playback(playback_id: uuid.UUID) -> PlaybackResponse:
        try:
            return await get_service().get_playback(playback_id)
        except PlaybackNotFoundError as exc:
            raise HTTPException(status_code=404, detail="playback not found") from exc

    @router.delete("/{playback_id}", status_code=204)
    async def delete_playback(playback_id: uuid.UUID) -> None:
        try:
            await get_service().end_playback(playback_id)
        except PlaybackNotFoundError as exc:
            raise HTTPException(status_code=404, detail="playback not found") from exc
        except InvalidTransition:
            # Already terminal (ended/expired/failed): DELETE is idempotent.
            return

    @router.post("/{playback_id}/heartbeat", response_model=PlaybackResponse)
    async def heartbeat(playback_id: uuid.UUID, body: PlaybackHeartbeat) -> PlaybackResponse:
        try:
            return await get_service().heartbeat(playback_id, body)
        except PlaybackNotFoundError as exc:
            raise HTTPException(status_code=404, detail="playback not found") from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return router
