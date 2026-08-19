"""A pure-Python torrent session used by tests and local dev (`TORRENT_BACKEND=fake`).

`libtorrent` has no wheel for the Python 3.14 venv this repository develops in,
so nothing above the `TorrentSession` Protocol may depend on it directly. This
module simulates a swarm well enough to exercise every behavior the real
worker needs to get right:

- pieces arrive out of order, the way real peers deliver them;
- priority and deadlines change which piece arrives next;
- a file is only readable, piece by piece, once its covering pieces verify;
- resume data written on shutdown lets a fresh session skip straight to
  "already downloaded" on restart, without re-simulating arrival.

Content is either read from a fixture file on disk (byte-exact, for tests
that assert on the streamed bytes) or synthesized deterministically from the
info hash (for tests that only care about timing and priority, not content).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import shutil
import time
from pathlib import Path

from .session import (
    PieceNotVerifiedError,
    Priority,
    TorrentFile,
    TorrentHandle,
    TorrentProgress,
    TorrentSpec,
    TorrentState,
)

DEFAULT_TICK_INTERVAL = 0.005
SIMULATED_PEERS = 6


def _resume_path(data_root: Path, info_hash: str) -> Path:
    return data_root / "resume" / f"{info_hash}.fastresume"


def _payload_path(data_root: Path, info_hash: str, file: TorrentFile) -> Path:
    return data_root / "payloads" / info_hash / file.path


class FakeTorrentHandle:
    """Simulates one swarm's piece arrival, priorities, and deadlines."""

    def __init__(
        self,
        spec: TorrentSpec,
        data_root: Path,
        content: bytes,
        *,
        tick_interval: float,
        rng: random.Random,
        verified: list[bool] | None,
    ) -> None:
        self.info_hash = spec.info_hash
        self.files = spec.files
        self.piece_length = spec.piece_length
        self.num_pieces = spec.num_pieces
        self._total_length = spec.total_length
        self._content = content
        self._data_root = data_root
        self._tick_interval = tick_interval
        self._rng = rng

        self._verified: list[bool] = (
            list(verified) if verified is not None else [False] * self.num_pieces
        )
        if len(self._verified) != self.num_pieces:
            raise ValueError("resume verification bitmap does not match piece count")

        self._piece_priority: list[Priority] = [Priority.NORMAL] * self.num_pieces
        self._file_priority: list[Priority] = [Priority.NORMAL] * len(self.files)
        self._deadlines: dict[int, float] = {}
        self._events: list[asyncio.Event] = []
        for verified_flag in self._verified:
            event = asyncio.Event()
            if verified_flag:
                event.set()
            self._events.append(event)

        self._file_written = [False] * len(self.files)
        self._closed = False
        self._download_rate = 0
        self._last_tick_bytes = self._downloaded_bytes()

        for file_index in range(len(self.files)):
            self._flush_file_if_complete(file_index)

        self._task: asyncio.Task | None = None
        if not all(self._verified):
            self._task = asyncio.ensure_future(self._arrival_loop())

    # -- TorrentHandle protocol -------------------------------------------------

    def is_piece_verified(self, piece_index: int) -> bool:
        return self._verified[piece_index]

    async def wait_for_piece(self, piece_index: int, timeout: float) -> bool:
        if self._verified[piece_index]:
            return True
        try:
            await asyncio.wait_for(self._events[piece_index].wait(), timeout=timeout)
        except TimeoutError:
            return False
        return True

    def set_file_priority(self, file_index: int, priority: Priority) -> None:
        self._file_priority[file_index] = priority
        first, last = self._file_piece_range(file_index)
        for piece_index in range(first, last + 1):
            if priority is Priority.SKIP:
                # Only skip a piece if every file it belongs to is also skipped.
                if self._piece_priority_floor(piece_index, exclude=file_index) is Priority.SKIP:
                    self._piece_priority[piece_index] = Priority.SKIP
            else:
                self._piece_priority[piece_index] = max(self._piece_priority[piece_index], priority)

    def set_piece_priority(self, piece_index: int, priority: Priority) -> None:
        self._piece_priority[piece_index] = priority

    def set_piece_deadline(self, piece_index: int, deadline_ms: int) -> None:
        self._deadlines[piece_index] = time.monotonic() + deadline_ms / 1000

    def clear_piece_deadline(self, piece_index: int) -> None:
        self._deadlines.pop(piece_index, None)

    def read_file_range(self, file_index: int, offset: int, length: int) -> bytes:
        file = self.files[file_index]
        if offset < 0 or length < 0 or offset + length > file.length:
            raise ValueError("requested range is outside the file bounds")
        global_start = file.offset + offset
        global_end = global_start + length - 1
        first_piece = global_start // self.piece_length
        last_piece = global_end // self.piece_length if length else first_piece
        for piece_index in range(first_piece, last_piece + 1):
            if not self._verified[piece_index]:
                raise PieceNotVerifiedError(piece_index)
        return self._content[global_start : global_start + length]

    def progress(self) -> TorrentProgress:
        downloaded = self._downloaded_bytes()
        state = TorrentState.FINISHED if all(self._verified) else TorrentState.DOWNLOADING
        return TorrentProgress(
            state=state,
            total_bytes=self._total_length,
            downloaded_bytes=downloaded,
            download_rate=self._download_rate,
            upload_rate=0,
            peers=SIMULATED_PEERS if state is TorrentState.DOWNLOADING else 0,
        )

    async def save_resume_data(self) -> bytes:
        payload = json.dumps({"verified": self._verified}).encode()
        path = _resume_path(self._data_root, self.info_hash)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, payload)
        return payload

    async def close(self) -> None:
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    # -- test helpers -------------------------------------------------------

    def piece_priority(self, piece_index: int) -> Priority:
        """Test helper: inspect a piece's current priority."""
        return self._piece_priority[piece_index]

    def piece_deadline(self, piece_index: int) -> float | None:
        """Test helper: inspect a piece's current deadline, as a monotonic timestamp."""
        return self._deadlines.get(piece_index)

    async def wait_until_complete(self, timeout: float = 5.0) -> None:
        """Test convenience: block until every piece has verified."""
        deadline = time.monotonic() + timeout
        while not all(self._verified):
            if time.monotonic() > deadline:
                raise TimeoutError("torrent did not finish downloading in time")
            await asyncio.sleep(self._tick_interval)

    # -- internals ------------------------------------------------------------

    def _downloaded_bytes(self) -> int:
        if not self._verified:
            return 0
        if all(self._verified):
            return self._total_length
        count = sum(1 for v in self._verified if v)
        return min(self._total_length, count * self.piece_length)

    def _file_piece_range(self, file_index: int) -> tuple[int, int]:
        file = self.files[file_index]
        if file.length == 0:
            first = file.offset // self.piece_length
            return first, first
        first = file.offset // self.piece_length
        last = (file.offset + file.length - 1) // self.piece_length
        return first, last

    def _piece_priority_floor(self, piece_index: int, *, exclude: int) -> Priority:
        floor = Priority.SKIP
        for other_index, file in enumerate(self.files):
            if other_index == exclude:
                continue
            first, last = self._file_piece_range(other_index)
            if first <= piece_index <= last:
                floor = max(floor, self._file_priority[other_index])
        return floor

    def _flush_file_if_complete(self, file_index: int) -> None:
        if self._file_written[file_index]:
            return
        first, last = self._file_piece_range(file_index)
        if all(self._verified[first : last + 1]):
            self._write_file_to_disk(file_index)
            self._file_written[file_index] = True

    def _write_file_to_disk(self, file_index: int) -> None:
        file = self.files[file_index]
        path = _payload_path(self._data_root, self.info_hash, file)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self._content[file.offset : file.offset + file.length]
        path.write_bytes(data)

    async def _arrival_loop(self) -> None:
        try:
            while not self._closed and not all(self._verified):
                pending = [
                    index
                    for index, verified in enumerate(self._verified)
                    if not verified and self._piece_priority[index] > Priority.SKIP
                ]
                if not pending:
                    await asyncio.sleep(self._tick_interval)
                    continue

                def sort_key(index: int) -> tuple:
                    deadline = self._deadlines.get(index)
                    has_deadline = 0 if deadline is not None else 1
                    return (
                        has_deadline,
                        deadline if deadline is not None else 0.0,
                        -int(self._piece_priority[index]),
                        self._rng.random(),
                    )

                pending.sort(key=sort_key)
                piece_index = pending[0]
                await asyncio.sleep(self._tick_interval)
                if self._closed:
                    break
                self._mark_verified(piece_index)
        except asyncio.CancelledError:
            raise

    def _mark_verified(self, piece_index: int) -> None:
        if self._verified[piece_index]:
            return
        self._verified[piece_index] = True
        self._events[piece_index].set()
        self._deadlines.pop(piece_index, None)
        self._download_rate = int(self.piece_length / max(self._tick_interval, 1e-6))
        for file_index in range(len(self.files)):
            self._flush_file_if_complete(file_index)


class FakeTorrentSession:
    """Pure-Python stand-in for a libtorrent session. See module docstring."""

    def __init__(
        self,
        data_root: Path,
        *,
        tick_interval: float = DEFAULT_TICK_INTERVAL,
        seed: int | str | None = None,
    ) -> None:
        self._data_root = Path(data_root)
        self._tick_interval = tick_interval
        self._rng = random.Random(seed)
        self._handles: dict[str, FakeTorrentHandle] = {}
        for sub in ("payloads", "resume", "temporary"):
            (self._data_root / sub).mkdir(parents=True, exist_ok=True)

    async def add_torrent(
        self,
        spec: TorrentSpec,
        *,
        resume_data: bytes | None = None,
        source_path: Path | None = None,
    ) -> TorrentHandle:
        existing = self._handles.get(spec.info_hash)
        if existing is not None:
            return existing

        content = self._load_or_generate_content(spec, source_path)
        verified = self._load_verified_bitmap(spec, resume_data)
        handle = FakeTorrentHandle(
            spec,
            self._data_root,
            content,
            tick_interval=self._tick_interval,
            rng=self._rng,
            verified=verified,
        )
        self._handles[spec.info_hash] = handle
        return handle

    def get_handle(self, info_hash: str) -> TorrentHandle | None:
        return self._handles.get(info_hash)

    async def remove_torrent(self, info_hash: str, *, delete_files: bool = False) -> None:
        handle = self._handles.pop(info_hash, None)
        if handle is not None:
            await handle.close()
        if delete_files:
            shutil.rmtree(self._data_root / "payloads" / info_hash, ignore_errors=True)

    async def close(self) -> None:
        for handle in list(self._handles.values()):
            await handle.close()

    def _load_or_generate_content(self, spec: TorrentSpec, source_path: Path | None) -> bytes:
        if source_path is not None:
            data = Path(source_path).read_bytes()
            if len(data) != spec.total_length:
                raise ValueError(
                    f"fixture {source_path} is {len(data)} bytes, "
                    f"but the torrent spec declares {spec.total_length}"
                )
            return data
        rng = random.Random(spec.info_hash)
        return bytes(rng.randrange(256) for _ in range(spec.total_length))

    def _load_verified_bitmap(
        self, spec: TorrentSpec, resume_data: bytes | None
    ) -> list[bool] | None:
        if resume_data is not None:
            payload = json.loads(resume_data)
            return list(payload["verified"])
        path = _resume_path(self._data_root, spec.info_hash)
        if path.exists():
            payload = json.loads(path.read_bytes())
            bitmap = list(payload["verified"])
            if len(bitmap) == spec.num_pieces:
                return bitmap
        return None
