"""FastAPI app for the torrent worker: wires the session, repository, and consumer.

Endpoints:

- `GET /v1/streams/{worker_id}/{playback_id}` -- the active Range streaming origin.
- `GET /v1/jobs/{info_hash}` -- internal status: state, progress, peers, rates.
- `GET /health` -- liveness, including this process's `worker_id`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from media_contracts import HealthResponse, redact_info_hash

from .config import Settings, get_settings
from .consumer import Consumer, StaticMetadataSource
from .fake_session import FakeTorrentSession
from .repository import AsyncpgRepository, Repository, create_pool
from .session import TorrentSession
from .streaming import get_repository, get_session
from .streaming import router as streaming_router

logger = logging.getLogger(__name__)


def build_session(settings: Settings) -> TorrentSession:
    settings.ensure_layout()
    if settings.torrent_backend == "fake":
        return FakeTorrentSession(settings.data_root, seed=settings.worker_id)
    # Imported lazily: libtorrent has no wheel for every Python this repo
    # might run under, so nothing imports it unless TORRENT_BACKEND asks for it.
    from .libtorrent_session import LibtorrentSession

    return LibtorrentSession(settings.data_root)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.settings = settings
    app.state.torrent_session = build_session(settings)

    pool = await create_pool(settings.database_url)
    app.state.pool = pool
    app.state.repository = AsyncpgRepository(pool)
    app.state.metadata_source = StaticMetadataSource()
    consumer = Consumer(
        app.state.repository,
        app.state.torrent_session,
        settings,
        app.state.metadata_source,
    )
    app.state.consumer = consumer

    await consumer.reconcile()
    background_tasks = [
        asyncio.create_task(consumer.run_forever()),
        asyncio.create_task(consumer.heartbeat_forever()),
    ]

    try:
        yield
    finally:
        consumer.stop()
        for task in background_tasks:
            task.cancel()
        for task in background_tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await app.state.torrent_session.close()
        await pool.close()


app = FastAPI(title="torrent-worker", lifespan=lifespan)
app.include_router(streaming_router)


@app.get("/health")
async def health(settings: Settings = Depends(get_settings)) -> dict:
    response = HealthResponse(service="torrent-worker")
    return {**response.model_dump(), "worker_id": settings.worker_id}


@app.get("/v1/jobs/{info_hash}")
async def job_status(
    info_hash: str,
    repository: Repository = Depends(get_repository),
    session: TorrentSession = Depends(get_session),
) -> dict:
    job = await repository.get_job(info_hash)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown info hash")

    handle = session.get_handle(info_hash)
    progress = handle.progress() if handle is not None else None

    return {
        "info_hash": redact_info_hash(info_hash),
        "state": job.state.value,
        "progress_bytes": progress.downloaded_bytes if progress else job.progress_bytes,
        "total_bytes": progress.total_bytes if progress else job.total_bytes,
        "download_rate": progress.download_rate if progress else job.download_rate,
        "upload_rate": progress.upload_rate if progress else job.upload_rate,
        "peers": progress.peers if progress else job.peers,
        "worker_id": job.worker_id,
        "attempt_count": job.attempt_count,
    }
