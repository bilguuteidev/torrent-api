"""Consumes `job_queue` commands with leases and idempotent, at-least-once processing.

SYSTEM_DESIGN.md section 16 sets the order every command follows:

1. read the command's stable idempotency key;
2. check the current asset and job state;
3. acquire or renew the worker lease;
4. perform only the missing transition;
5. persist progress and resume data;
6. delete the message after durable success.

`job_queue` is the local stand-in for SQS and shares its at-least-once
semantics, so idempotency here is a property of *state*, not of having "not
seen this message before": every step below asks PostgreSQL what already
happened and only performs the transition that is still missing. That is
also what makes a season pack's second episode attach to the one active job
instead of starting a second download (SYSTEM_DESIGN.md section 11, "Season
packs").
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol

from media_contracts import (
    ASSET_TRANSITIONS,
    JOB_TRANSITIONS,
    AssetState,
    CommandType,
    JobState,
    WorkerCommand,
    check_transition,
    redact_info_hash,
)

from .config import Settings
from .repository import QueueMessage, Repository
from .selection import SelectionError, select_file
from .session import Priority, TorrentHandle, TorrentSession, TorrentSpec

logger = logging.getLogger(__name__)

DEFAULT_VISIBILITY_TIMEOUT = timedelta(seconds=60)
DEFAULT_DLQ_ATTEMPT_LIMIT = 5


class TorrentMetadataSource(Protocol):
    """Resolves a command's magnet/info hash to a torrent's file layout.

    A real deployment fetches this from the swarm (libtorrent's
    metadata-received alert); `FakeTorrentSession` has no swarm to ask, so
    tests and local dev supply it directly through `StaticMetadataSource`.
    """

    async def get_spec(self, command: WorkerCommand) -> TorrentSpec: ...


class StaticMetadataSource:
    """Looks up a pre-registered `TorrentSpec` by info hash."""

    def __init__(self, specs: dict[str, TorrentSpec] | None = None) -> None:
        self._specs = dict(specs or {})

    def register(self, spec: TorrentSpec) -> None:
        self._specs[spec.info_hash] = spec

    async def get_spec(self, command: WorkerCommand) -> TorrentSpec:
        try:
            return self._specs[command.info_hash]
        except KeyError:
            raise MetadataUnavailableError(
                f"no torrent metadata registered for {redact_info_hash(command.info_hash)}"
            ) from None


class MetadataUnavailableError(RuntimeError):
    """Raised when a command's torrent metadata (file list) cannot be resolved."""


class Consumer:
    """Polls `job_queue`, claims job leases, and drives asset/job transitions."""

    def __init__(
        self,
        repository: Repository,
        session: TorrentSession,
        settings: Settings,
        metadata_source: TorrentMetadataSource,
        *,
        visibility_timeout: timedelta = DEFAULT_VISIBILITY_TIMEOUT,
        dlq_attempt_limit: int = DEFAULT_DLQ_ATTEMPT_LIMIT,
    ) -> None:
        self._repository = repository
        self._session = session
        self._settings = settings
        self._metadata_source = metadata_source
        self._visibility_timeout = visibility_timeout
        self._dlq_attempt_limit = dlq_attempt_limit
        self._stopping = False

    def stop(self) -> None:
        self._stopping = True

    # -- startup / background loops ------------------------------------------

    async def reconcile(self) -> None:
        """On startup: re-claim jobs this worker still owns and verify payload state.

        This restores the lease and confirms the on-disk payload matches
        expectations; it never re-adds a torrent that is already fully
        downloaded and never starts a fresh download for one this worker
        already owns (SYSTEM_DESIGN.md section 18, "Torrent workers").
        """
        jobs = await self._repository.list_jobs_owned_by(self._settings.worker_id)
        for job in jobs:
            reclaimed = await self._repository.claim_job_lease(
                job.info_hash, self._settings.worker_id, self._settings.lease_seconds
            )
            if not reclaimed:
                continue
            if self._session.get_handle(job.info_hash) is not None:
                continue

            resume_path = self._settings.resume_dir / f"{job.info_hash}.fastresume"
            resume_data = resume_path.read_bytes() if resume_path.exists() else None
            payload_dir = self._settings.payloads_dir / job.info_hash
            if resume_data is None and not payload_dir.exists():
                logger.info(
                    "reconcile: no resume data or payload for %s; a fresh start_download "
                    "command will be needed to resume it",
                    redact_info_hash(job.info_hash),
                )
                continue

            try:
                spec = await self._metadata_source.get_spec(
                    WorkerCommand(
                        command_type=CommandType.START_DOWNLOAD,
                        idempotency_key=f"reconcile:{job.info_hash}",
                        asset_id="",
                        media_key="",
                        info_hash=job.info_hash,
                        issued_at=datetime.now(UTC),
                    )
                )
            except MetadataUnavailableError:
                logger.warning(
                    "reconcile: no metadata available to rebuild %s",
                    redact_info_hash(job.info_hash),
                )
                continue
            await self._session.add_torrent(spec, resume_data=resume_data)

    async def heartbeat_forever(self, *, interval: float | None = None) -> None:
        """Background task: renew the lease for every job this worker owns."""
        wait = interval if interval is not None else max(self._settings.lease_seconds / 3, 1)
        while not self._stopping:
            jobs = await self._repository.list_jobs_owned_by(self._settings.worker_id)
            for job in jobs:
                await self._repository.renew_lease(
                    job.info_hash, self._settings.worker_id, self._settings.lease_seconds
                )
                handle = self._session.get_handle(job.info_hash)
                if handle is not None:
                    await handle.save_resume_data()
            await asyncio.sleep(wait)

    async def run_forever(self, *, poll_interval: float = 1.0) -> None:
        while not self._stopping:
            handled = await self.poll_once()
            if not handled:
                await asyncio.sleep(poll_interval)

    # -- message processing ---------------------------------------------------

    async def poll_once(self) -> bool:
        message = await self._repository.claim_message(visibility=self._visibility_timeout)
        if message is None:
            return False
        await self._process_message(message)
        return True

    async def _process_message(self, message: QueueMessage) -> None:
        try:
            command = WorkerCommand.model_validate(message.payload)
        except Exception:
            logger.exception("dropping unparseable job_queue message %s", message.id)
            await self._repository.move_to_dlq(message, "unparseable command payload")
            return

        try:
            await self.handle_command(command)
        except Exception as exc:  # noqa: BLE001 - a bad command must not crash the consumer
            logger.exception(
                "failed to process %s for %s (attempt %s)",
                command.command_type,
                redact_info_hash(command.info_hash),
                message.receive_count,
            )
            if message.receive_count >= self._dlq_attempt_limit:
                await self._repository.move_to_dlq(message, str(exc))
            # Otherwise leave it in job_queue; it becomes visible again once
            # the visibility timeout expires and is retried.
            return

        await self._repository.delete_message(message.id, message.receipt)

    async def handle_command(self, command: WorkerCommand) -> None:
        if command.command_type in (CommandType.START_DOWNLOAD, CommandType.ATTACH_ASSET):
            await self._handle_start_or_attach(command)
        elif command.command_type is CommandType.PAUSE_JOB:
            await self._handle_pause(command)
        elif command.command_type is CommandType.RELEASE_ASSET:
            await self._handle_release(command)

    # -- command handlers -------------------------------------------------------

    async def _handle_start_or_attach(self, command: WorkerCommand) -> None:
        info_hash = command.info_hash
        worker_id = self._settings.worker_id

        # The lease CAS is an UPDATE, so the row must exist before it can be
        # claimed -- create it first (idempotent: a second delivery, or a
        # second episode from the same pack, just fetches the existing row).
        job = await self._repository.create_job_if_missing(
            info_hash, magnet_url=command.magnet_url, display_name=None
        )

        owned = await self._repository.claim_job_lease(
            info_hash, worker_id, self._settings.lease_seconds
        )
        if not owned:
            logger.info(
                "job %s is leased by another worker; no action taken",
                redact_info_hash(info_hash),
            )
            return

        handle = self._session.get_handle(info_hash)
        if handle is None:
            # This info hash has no active swarm on this worker yet: this is
            # either the first command for it, or a restart where reconcile()
            # has not yet rebuilt the handle. Either way, exactly one
            # add_torrent call happens per info hash per worker.
            try:
                spec = await self._metadata_source.get_spec(command)
            except MetadataUnavailableError as exc:
                await self._fail_asset(command.asset_id, str(exc))
                return
            handle = await self._session.add_torrent(spec)

        if job.state is JobState.QUEUED:
            check_transition(JOB_TRANSITIONS, job.state, JobState.ACTIVE)
            await self._repository.set_job_state(info_hash, worker_id, JobState.ACTIVE)

        await self._select_and_activate_asset(command, handle)

    async def _select_and_activate_asset(
        self, command: WorkerCommand, handle: TorrentHandle
    ) -> None:
        asset = await self._repository.get_asset(command.asset_id)
        if asset is None:
            logger.warning("asset %s referenced by command does not exist", command.asset_id)
            return

        try:
            selected = select_file(handle.files, command.selector)
        except SelectionError as exc:
            await self._fail_asset(command.asset_id, str(exc), current=asset.state)
            return

        handle.set_file_priority(selected.file_index, Priority.HIGH)

        state = asset.state
        if state is AssetState.RESERVED:
            await self._transition_asset(
                state,
                command.asset_id,
                AssetState.METADATA,
                selected_file_index=selected.file_index,
                selected_file_name=selected.file_name,
                size_bytes=selected.size_bytes,
                info_hash=command.info_hash,
                worker_id=self._settings.worker_id,
            )
            state = AssetState.METADATA

        if state is AssetState.METADATA:
            await self._transition_asset(
                state, command.asset_id, AssetState.DOWNLOADING, worker_id=self._settings.worker_id
            )

    async def _handle_pause(self, command: WorkerCommand) -> None:
        worker_id = self._settings.worker_id
        owned = await self._repository.claim_job_lease(
            command.info_hash, worker_id, self._settings.lease_seconds
        )
        if not owned:
            return
        job = await self._repository.get_job(command.info_hash)
        if job is not None and job.state is JobState.ACTIVE:
            check_transition(JOB_TRANSITIONS, job.state, JobState.PAUSED)
            await self._repository.set_job_state(command.info_hash, worker_id, JobState.PAUSED)

        handle = self._session.get_handle(command.info_hash)
        if handle is not None:
            for file_index in range(len(handle.files)):
                handle.set_file_priority(file_index, Priority.SKIP)

    async def _handle_release(self, command: WorkerCommand) -> None:
        # Releasing a playback's interest in an asset does not, by itself,
        # evict it -- eviction policy runs separately and respects `pinned`
        # and `last_accessed_at` (SYSTEM_DESIGN.md section 14). There is
        # nothing for the worker to do here beyond acknowledging the message.
        await self._repository.get_asset(command.asset_id)

    async def _transition_asset(
        self, current: AssetState, asset_id: str, target: AssetState, **fields
    ) -> None:
        check_transition(ASSET_TRANSITIONS, current, target)
        await self._repository.set_asset_state(asset_id, target, **fields)

    async def _fail_asset(
        self, asset_id: str, reason: str, *, current: AssetState = AssetState.RESERVED
    ) -> None:
        logger.warning("asset %s failed: %s", asset_id, reason)
        try:
            check_transition(ASSET_TRANSITIONS, current, AssetState.FAILED)
        except Exception:
            return
        await self._repository.set_asset_state(
            asset_id, AssetState.FAILED, failure_code=reason[:200]
        )
