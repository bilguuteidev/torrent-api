"""FastAPI app assembly for the media API.

`create_app` takes already-constructed adapters (a `Database`, a
`TmdbClient`, a `SearchClient`) so unit tests wire in fakes directly -- no
dependency overrides, no environment variables, no network or database
access. `app`, the module-level instance uvicorn serves in production, is
built by `create_production_app` from real `Settings` and constructs its
real adapters (asyncpg pool, HTTP TMDB client, HTTP search client) inside
`lifespan`, since an asyncpg pool must be created while an event loop is
already running.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI
from media_contracts import HealthResponse

from .catalog import CatalogService
from .catalog import build_router as build_catalog_router
from .config import Settings, get_settings
from .db import AsyncpgDatabase, Database
from .playback import PlaybackService
from .playback import build_router as build_playback_router
from .search_client import SearchApiClient, SearchClient
from .tmdb import HttpTmdbClient, TmdbClient

logger = logging.getLogger(__name__)

OUTBOX_PUBLISH_INTERVAL_SECONDS = 2.0


async def _publish_outbox_forever(db: Database, interval: float) -> None:
    """Background publisher: moves unpublished outbox rows into `job_queue`
    (the local stand-in for SQS) and stamps `published_at`. Runs forever
    until cancelled by `lifespan` on shutdown."""
    while True:
        try:
            published = await db.publish_outbox_batch()
            if published:
                logger.info("published %d outbox row(s) to job_queue", published)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("outbox publisher iteration failed")
        await asyncio.sleep(interval)


def create_app(
    *,
    db: Database,
    tmdb_client: TmdbClient,
    search_client: SearchClient,
    stream_token_secret: str,
    worker_base_url: str,
    cdn_base_url: str | None = None,
    playback_ttl_seconds: int = 14400,
    run_outbox_publisher: bool = False,
) -> FastAPI:
    """Build the FastAPI app from already-constructed adapters.

    This is the entry point unit tests use: pass `FakeDatabase`,
    `FakeTmdbClient`, and `FakeSearchClient` and the app never touches the
    network or a real database.
    """
    catalog_service = CatalogService(db, tmdb_client)
    playback_service = PlaybackService(
        db,
        catalog_service,
        search_client,
        stream_token_secret=stream_token_secret,
        worker_base_url=worker_base_url,
        cdn_base_url=cdn_base_url,
        playback_ttl_seconds=playback_ttl_seconds,
    )

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task: asyncio.Task | None = None
        if run_outbox_publisher:
            task = asyncio.create_task(_publish_outbox_forever(db, OUTBOX_PUBLISH_INTERVAL_SECONDS))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="Media API", version="0.1.0", lifespan=lifespan)
    app.state.db = db
    app.state.catalog_service = catalog_service
    app.state.playback_service = playback_service

    app.include_router(build_catalog_router(lambda: app.state.catalog_service))
    app.include_router(build_playback_router(lambda: app.state.playback_service))

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(service="media-api")

    return app


def create_production_app(settings: Settings | None = None) -> FastAPI:
    """Build the app uvicorn serves. Real adapters are constructed inside
    `lifespan`, because `asyncpg.create_pool` requires a running event loop
    and module import happens before uvicorn starts one."""
    settings = settings or get_settings()

    tmdb_client = HttpTmdbClient(settings.tmdb_bearer_token, image_base=settings.tmdb_image_base)
    search_client = SearchApiClient(settings.search_api_url)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = await AsyncpgDatabase.connect(settings.database_url)
        catalog_service = CatalogService(db, tmdb_client)
        playback_service = PlaybackService(
            db,
            catalog_service,
            search_client,
            stream_token_secret=settings.stream_token_secret,
            worker_base_url=settings.worker_base_url,
            cdn_base_url=settings.cdn_base_url,
            playback_ttl_seconds=settings.playback_ttl_seconds,
        )
        app.state.db = db
        app.state.catalog_service = catalog_service
        app.state.playback_service = playback_service

        publisher = asyncio.create_task(
            _publish_outbox_forever(db, OUTBOX_PUBLISH_INTERVAL_SECONDS)
        )
        try:
            yield
        finally:
            publisher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await publisher
            await db.close()
            await tmdb_client.aclose()
            await search_client.aclose()

    app = FastAPI(title="Media API", version="0.1.0", lifespan=lifespan)

    app.include_router(build_catalog_router(lambda: app.state.catalog_service))
    app.include_router(build_playback_router(lambda: app.state.playback_service))

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(service="media-api")

    return app


def __getattr__(name: str) -> FastAPI:
    """Lazily build the production `app` (PEP 562).

    `uvicorn media_api.main:app` resolves `app` via attribute access after
    import, so building it here -- rather than as a module-level assignment
    -- keeps `import media_api.main` (and `from media_api.main import
    create_app`, which is all the unit tests need) from requiring
    `DATABASE_URL`, `TMDB_BEARER_TOKEN`, and the rest of `Settings` to be
    present in the environment.
    """
    if name == "app":
        return create_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
