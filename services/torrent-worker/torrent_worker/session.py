"""The torrent session Protocol boundary.

Everything above this module -- selection, range mapping, streaming, the
consumer -- talks to a `TorrentSession` and a `TorrentHandle` without knowing
whether pieces are moving through a real libtorrent session or a
`FakeTorrentSession` replaying a fixture file. This is what keeps the whole
service testable on a Python 3.14 venv that cannot install libtorrent: see
`fake_session.py` for the implementation used by tests and local dev, and
`libtorrent_session.py` for the real one, imported lazily.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from typing import Protocol, runtime_checkable


class Priority(IntEnum):
    """Piece/file priority. Higher is more urgent. Mirrors libtorrent's 0-7 scale."""

    SKIP = 0
    LOW = 1
    NORMAL = 4
    HIGH = 6
    MAXIMUM = 7


class TorrentState(StrEnum):
    DOWNLOADING = "downloading"
    SEEDING = "seeding"
    FINISHED = "finished"
    ERROR = "error"


class PieceNotVerifiedError(RuntimeError):
    """Raised when a read is attempted against a piece that has not hash-verified.

    Streaming must never surface bytes from an unverified piece, so this is a
    programming error in the caller (it should have awaited `wait_for_piece`
    first), not an expected control-flow outcome.
    """

    def __init__(self, piece_index: int) -> None:
        super().__init__(f"piece {piece_index} is not yet hash-verified")
        self.piece_index = piece_index


@dataclass(frozen=True, slots=True)
class TorrentFile:
    """One file inside a (possibly multi-file) torrent.

    `offset` is the byte offset of this file's first byte within the
    concatenated torrent blob -- files in a multi-file torrent are laid out
    back to back and pieces may straddle a file boundary, which is exactly
    where byte-range-to-piece-index bugs live.
    """

    index: int
    path: str
    length: int
    offset: int

    def __post_init__(self) -> None:
        if self.length < 0:
            raise ValueError("file length cannot be negative")
        if self.offset < 0:
            raise ValueError("file offset cannot be negative")


def layout_files(entries: Sequence[tuple[str, int]]) -> list[TorrentFile]:
    """Lay out files back to back the way a multi-file torrent concatenates them."""
    files: list[TorrentFile] = []
    offset = 0
    for index, (path, length) in enumerate(entries):
        files.append(TorrentFile(index=index, path=path, length=length, offset=offset))
        offset += length
    return files


@dataclass(frozen=True, slots=True)
class TorrentSpec:
    """What the worker asks the session to start (or attach to)."""

    info_hash: str
    files: list[TorrentFile]
    piece_length: int
    magnet_url: str | None = None
    display_name: str | None = None

    def __post_init__(self) -> None:
        if self.piece_length <= 0:
            raise ValueError("piece_length must be positive")
        if not self.files:
            raise ValueError("a torrent spec needs at least one file")

    @property
    def total_length(self) -> int:
        return sum(f.length for f in self.files)

    @property
    def num_pieces(self) -> int:
        total = self.total_length
        if total == 0:
            return 0
        return (total + self.piece_length - 1) // self.piece_length


@dataclass(frozen=True, slots=True)
class TorrentProgress:
    state: TorrentState
    total_bytes: int
    downloaded_bytes: int
    download_rate: int
    upload_rate: int
    peers: int

    @property
    def percent(self) -> float:
        if self.total_bytes == 0:
            return 100.0
        return round(100.0 * self.downloaded_bytes / self.total_bytes, 2)


@dataclass(slots=True)
class PieceMap:
    """A pure, backend-agnostic view of piece verification state.

    Kept separate from the handle so it can be constructed, compared, and
    asserted on in tests without touching a session at all.
    """

    num_pieces: int
    piece_length: int
    total_length: int
    verified: list[bool] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.verified:
            self.verified = [False] * self.num_pieces

    @property
    def verified_count(self) -> int:
        return sum(1 for v in self.verified if v)

    @property
    def downloaded_bytes(self) -> int:
        if self.num_pieces == 0:
            return 0
        if all(self.verified):
            return self.total_length
        return min(self.total_length, self.verified_count * self.piece_length)


@runtime_checkable
class TorrentHandle(Protocol):
    """A single active torrent (one swarm) inside a session."""

    info_hash: str
    files: list[TorrentFile]
    piece_length: int
    num_pieces: int

    def is_piece_verified(self, piece_index: int) -> bool: ...

    async def wait_for_piece(self, piece_index: int, timeout: float) -> bool:
        """Wait until a piece is hash-verified. Returns False on timeout."""
        ...

    def set_file_priority(self, file_index: int, priority: Priority) -> None: ...

    def set_piece_priority(self, piece_index: int, priority: Priority) -> None: ...

    def set_piece_deadline(self, piece_index: int, deadline_ms: int) -> None: ...

    def clear_piece_deadline(self, piece_index: int) -> None: ...

    def read_file_range(self, file_index: int, offset: int, length: int) -> bytes:
        """Return verified bytes from one file. Raises PieceNotVerifiedError otherwise."""
        ...

    def progress(self) -> TorrentProgress: ...

    async def save_resume_data(self) -> bytes:
        """Persist resume state so a restart does not redownload. See section 18."""
        ...

    async def close(self) -> None: ...


@runtime_checkable
class TorrentSession(Protocol):
    """One long-lived session per worker process, holding many active handles."""

    async def add_torrent(
        self, spec: TorrentSpec, *, resume_data: bytes | None = None
    ) -> TorrentHandle: ...

    def get_handle(self, info_hash: str) -> TorrentHandle | None: ...

    async def remove_torrent(self, info_hash: str, *, delete_files: bool = False) -> None: ...

    async def close(self) -> None: ...
