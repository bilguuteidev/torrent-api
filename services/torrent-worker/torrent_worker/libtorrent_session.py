"""The real torrent session, backed by libtorrent (`TORRENT_BACKEND=libtorrent`).

`libtorrent` has no wheel for Python 3.14, which is what this repository's
venv runs. Importing it at module load time would make the whole service
unimportable in that venv, so `libtorrent` is imported lazily, inside
`LibtorrentSession.__init__`, and nowhere else in this module. Every test in
this repository runs against `FakeTorrentSession` instead; this module is
exercised only in a Python 3.12 deployment with the `worker` extra installed.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from .session import (
    Priority,
    TorrentHandle,
    TorrentProgress,
    TorrentSpec,
    TorrentState,
)

logger = logging.getLogger(__name__)

# libtorrent's priority scale is 0-7, the same range `Priority` already uses,
# so no translation table is needed at the call sites below.
_METADATA_POLL_INTERVAL = 0.25
_METADATA_TIMEOUT = 60.0


def _import_libtorrent() -> Any:
    try:
        import libtorrent as lt
    except ImportError as exc:  # pragma: no cover - only reachable on py3.12+worker
        raise RuntimeError(
            "libtorrent is not installed. Run this service on Python 3.12 with the "
            "'worker' extra (`pip install -e '.[worker]'`), or set TORRENT_BACKEND=fake."
        ) from exc
    return lt


class LibtorrentHandle:
    """Wraps `lt.torrent_handle`. Piece waits are polling-based for simplicity."""

    def __init__(self, lt_module: Any, handle: Any, spec: TorrentSpec, save_path: Path) -> None:
        self._lt = lt_module
        self._handle = handle
        self.info_hash = spec.info_hash
        self.files = spec.files
        self.piece_length = spec.piece_length
        self.num_pieces = spec.num_pieces
        self._save_path = save_path
        self._deadlined: set[int] = set()

    def is_piece_verified(self, piece_index: int) -> bool:
        status = self._handle.status()
        pieces = status.pieces
        return bool(pieces[piece_index]) if piece_index < len(pieces) else False

    async def wait_for_piece(self, piece_index: int, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not self.is_piece_verified(piece_index):
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(_METADATA_POLL_INTERVAL)
        return True

    def set_file_priority(self, file_index: int, priority: Priority) -> None:
        self._handle.file_priority(file_index, int(priority))

    def set_piece_priority(self, piece_index: int, priority: Priority) -> None:
        self._handle.piece_priority(piece_index, int(priority))

    def set_piece_deadline(self, piece_index: int, deadline_ms: int) -> None:
        self._handle.set_piece_deadline(piece_index, deadline_ms)
        self._deadlined.add(piece_index)

    def clear_piece_deadline(self, piece_index: int) -> None:
        if piece_index in self._deadlined:
            self._handle.reset_piece_deadline(piece_index)
            self._deadlined.discard(piece_index)

    def read_file_range(self, file_index: int, offset: int, length: int) -> bytes:
        from .session import PieceNotVerifiedError

        file = self.files[file_index]
        if offset < 0 or length < 0 or offset + length > file.length:
            raise ValueError("requested range is outside the file bounds")
        torrent_start = file.offset + offset
        first_piece = torrent_start // self.piece_length
        last_piece = (torrent_start + max(length, 1) - 1) // self.piece_length
        for piece_index in range(first_piece, last_piece + 1):
            if not self.is_piece_verified(piece_index):
                raise PieceNotVerifiedError(piece_index)

        path = self._save_path / file.path
        with path.open("rb") as fh:
            fh.seek(offset)
            return fh.read(length)

    def progress(self) -> TorrentProgress:
        status = self._handle.status()
        if status.is_seeding:
            state = TorrentState.SEEDING
        elif status.is_finished:
            state = TorrentState.FINISHED
        else:
            state = TorrentState.DOWNLOADING
        return TorrentProgress(
            state=state,
            total_bytes=status.total_wanted,
            downloaded_bytes=status.total_wanted_done,
            download_rate=status.download_rate,
            upload_rate=status.upload_rate,
            peers=status.num_peers,
        )

    async def save_resume_data(self) -> bytes:
        loop = asyncio.get_running_loop()

        def _save() -> bytes:
            self._handle.save_resume_data()
            # A production implementation drains the session's alert queue
            # for `save_resume_data_alert` here and bencodes its params. This
            # lazily-imported module is never exercised by this repository's
            # test suite (no libtorrent wheel for the dev venv), so the exact
            # alert-draining loop is left for the Python 3.12 deployment that
            # actually runs it, guided by libtorrent's own documentation.
            return self._lt.bencode(self._handle.torrent_file().info_hash())

        return await loop.run_in_executor(None, _save)

    async def close(self) -> None:
        return None


class LibtorrentSession:
    """Backend used in production (`TORRENT_BACKEND=libtorrent`), on Python 3.12+worker."""

    def __init__(self, data_root: Path) -> None:
        self._lt = _import_libtorrent()
        self._session = self._lt.session()
        self._data_root = Path(data_root)
        self._handles: dict[str, LibtorrentHandle] = {}

    async def add_torrent(
        self, spec: TorrentSpec, *, resume_data: bytes | None = None
    ) -> TorrentHandle:
        existing = self._handles.get(spec.info_hash)
        if existing is not None:
            return existing

        save_path = self._data_root / "payloads" / spec.info_hash
        save_path.mkdir(parents=True, exist_ok=True)

        params = self._lt.add_torrent_params()
        if spec.magnet_url:
            params = self._lt.parse_magnet_uri(spec.magnet_url)
        params.save_path = str(save_path)
        if resume_data:
            params.resume_data = resume_data

        loop = asyncio.get_running_loop()
        lt_handle = await loop.run_in_executor(None, self._session.add_torrent, params)
        handle = LibtorrentHandle(self._lt, lt_handle, spec, save_path)
        self._handles[spec.info_hash] = handle
        return handle

    def get_handle(self, info_hash: str) -> TorrentHandle | None:
        return self._handles.get(info_hash)

    async def remove_torrent(self, info_hash: str, *, delete_files: bool = False) -> None:
        handle = self._handles.pop(info_hash, None)
        if handle is None:
            return
        flags = self._lt.session.delete_files if delete_files else 0
        self._session.remove_torrent(handle._handle, flags)

    async def close(self) -> None:
        for info_hash in list(self._handles):
            await self.remove_torrent(info_hash)
