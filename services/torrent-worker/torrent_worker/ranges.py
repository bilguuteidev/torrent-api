"""HTTP Range header parsing and byte-range -> piece-index mapping.

Pure functions, no I/O. SYSTEM_DESIGN.md section 15 calls out step 2 --
"convert the requested file byte range into torrent piece indexes" -- as where
off-by-one bugs live, because a file rarely starts at a piece boundary inside
a multi-file torrent. Every offset here is relative to the *file* unless it is
explicitly named `torrent_offset`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RANGE_RE = re.compile(r"^bytes=(?P<start>\d*)-(?P<end>\d*)$")


class RangeNotSatisfiable(ValueError):
    """The Range header could not be satisfied against a file of `size` bytes."""

    def __init__(self, size: int, reason: str = "malformed or unsatisfiable range") -> None:
        super().__init__(reason)
        self.size = size


@dataclass(frozen=True, slots=True)
class ByteRange:
    """An inclusive byte range, `[start, end]`, within one file."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError("invalid byte range")

    @property
    def length(self) -> int:
        return self.end - self.start + 1


def parse_range_header(header: str | None, size: int) -> ByteRange:
    """Parse a `Range: bytes=...` header for a file of `size` bytes.

    Supports `bytes=START-END`, the open-ended `bytes=START-`, and the suffix
    `bytes=-N` forms. A missing header is treated as a request for the whole
    file. Anything else -- a different unit, a comma-separated multi-range, a
    non-numeric bound, an out-of-bounds start, or a suffix of zero -- raises
    `RangeNotSatisfiable` so the caller can answer 416.
    """
    if size < 0:
        raise ValueError("size cannot be negative")

    if header is None:
        if size == 0:
            raise RangeNotSatisfiable(size, "file is empty")
        return ByteRange(0, size - 1)

    match = _RANGE_RE.match(header.strip())
    if not match:
        raise RangeNotSatisfiable(size, f"unsupported Range header: {header!r}")

    raw_start, raw_end = match["start"], match["end"]

    if raw_start == "" and raw_end == "":
        raise RangeNotSatisfiable(size, "empty Range header")

    if size == 0:
        raise RangeNotSatisfiable(size, "file is empty")

    if raw_start == "":
        # Suffix form: bytes=-N -- the last N bytes.
        suffix_length = int(raw_end)
        if suffix_length <= 0:
            raise RangeNotSatisfiable(size, "suffix length must be positive")
        start = max(0, size - suffix_length)
        end = size - 1
        return ByteRange(start, end)

    start = int(raw_start)
    if start >= size:
        raise RangeNotSatisfiable(size, f"range start {start} is beyond file size {size}")

    if raw_end == "":
        # Open-ended: bytes=START-
        return ByteRange(start, size - 1)

    end = int(raw_end)
    if end < start:
        raise RangeNotSatisfiable(size, "range end precedes range start")
    end = min(end, size - 1)
    return ByteRange(start, end)


def piece_index_for_offset(torrent_offset: int, piece_length: int) -> int:
    """The piece index covering one absolute byte offset within the torrent."""
    if torrent_offset < 0:
        raise ValueError("torrent_offset cannot be negative")
    if piece_length <= 0:
        raise ValueError("piece_length must be positive")
    return torrent_offset // piece_length


def piece_range_for_bytes(
    file_offset: int, byte_range: ByteRange, piece_length: int
) -> tuple[int, int]:
    """Map a file-relative byte range to an inclusive `(first_piece, last_piece)`.

    `file_offset` is the file's own offset within the concatenated torrent, so
    a file that does not start on a piece boundary is handled correctly --
    this is the exact case a "pick the largest file" or a sequential-only
    downloader gets wrong.
    """
    if file_offset < 0:
        raise ValueError("file_offset cannot be negative")
    torrent_start = file_offset + byte_range.start
    torrent_end = file_offset + byte_range.end
    first_piece = piece_index_for_offset(torrent_start, piece_length)
    last_piece = piece_index_for_offset(torrent_end, piece_length)
    return first_piece, last_piece
