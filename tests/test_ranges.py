"""HTTP Range parsing and byte-range -> piece-index mapping.

SYSTEM_DESIGN.md section 15 calls out the file-offset-within-torrent mapping
as where off-by-one bugs live, so this exercises it directly against a file
that does not start on a piece boundary.
"""

import pytest
from torrent_worker.ranges import (
    ByteRange,
    RangeNotSatisfiable,
    parse_range_header,
    piece_range_for_bytes,
)


class TestParseRangeHeader:
    def test_no_header_requests_the_whole_file(self) -> None:
        assert parse_range_header(None, 1000) == ByteRange(0, 999)

    def test_explicit_range(self) -> None:
        assert parse_range_header("bytes=100-199", 1000) == ByteRange(100, 199)

    def test_open_ended_range(self) -> None:
        assert parse_range_header("bytes=900-", 1000) == ByteRange(900, 999)

    def test_suffix_range(self) -> None:
        assert parse_range_header("bytes=-100", 1000) == ByteRange(900, 999)

    def test_suffix_larger_than_file_clamps_to_whole_file(self) -> None:
        assert parse_range_header("bytes=-5000", 1000) == ByteRange(0, 999)

    def test_end_beyond_size_is_clamped_not_rejected(self) -> None:
        assert parse_range_header("bytes=900-999999", 1000) == ByteRange(900, 999)

    def test_single_byte_range(self) -> None:
        assert parse_range_header("bytes=0-0", 1000) == ByteRange(0, 0)
        assert parse_range_header("bytes=999-999", 1000) == ByteRange(999, 999)

    @pytest.mark.parametrize(
        "header",
        [
            "chunks=0-100",  # wrong unit
            "bytes=",  # empty
            "bytes=-",  # empty on both sides
            "bytes=abc-def",  # non-numeric
            "bytes=500-100",  # end before start
            "bytes=0",  # missing dash
            "bytes=-0",  # zero-length suffix
        ],
    )
    def test_malformed_headers_are_not_satisfiable(self, header: str) -> None:
        with pytest.raises(RangeNotSatisfiable):
            parse_range_header(header, 1000)

    def test_start_beyond_file_size_is_not_satisfiable(self) -> None:
        with pytest.raises(RangeNotSatisfiable):
            parse_range_header("bytes=1000-1005", 1000)

    def test_range_against_empty_file_is_not_satisfiable(self) -> None:
        with pytest.raises(RangeNotSatisfiable):
            parse_range_header("bytes=0-0", 0)
        with pytest.raises(RangeNotSatisfiable):
            parse_range_header(None, 0)


class TestPieceRangeForBytes:
    PIECE_LENGTH = 1024

    def test_range_within_a_single_piece(self) -> None:
        first, last = piece_range_for_bytes(0, ByteRange(10, 20), self.PIECE_LENGTH)
        assert (first, last) == (0, 0)

    def test_range_spanning_multiple_pieces(self) -> None:
        first, last = piece_range_for_bytes(0, ByteRange(1000, 2100), self.PIECE_LENGTH)
        assert (first, last) == (0, 2)

    def test_file_offset_within_the_torrent_shifts_piece_indexes(self) -> None:
        # A second file starting mid-piece at torrent offset 1536 (piece 1,
        # halfway through). Its own byte 0 is therefore torrent piece 1, not
        # piece 0 -- the exact mistake a naive "file-relative-only" mapping
        # makes for any file that is not the first in a multi-file torrent.
        file_offset = 1536
        first, last = piece_range_for_bytes(file_offset, ByteRange(0, 10), self.PIECE_LENGTH)
        assert (first, last) == (1, 1)

    def test_file_offset_range_crossing_a_piece_boundary(self) -> None:
        file_offset = 1536  # piece 1, halfway through (pieces are 1024 bytes)
        # File-relative bytes 0..600 span torrent bytes 1536..2136, i.e. piece
        # 1 (1024-2047) through piece 2 (2048-3071).
        first, last = piece_range_for_bytes(file_offset, ByteRange(0, 600), self.PIECE_LENGTH)
        assert (first, last) == (1, 2)

    def test_last_byte_of_file_maps_to_the_final_piece(self) -> None:
        file_length = 5000
        first, last = piece_range_for_bytes(
            0, ByteRange(file_length - 1, file_length - 1), self.PIECE_LENGTH
        )
        assert last == (file_length - 1) // self.PIECE_LENGTH

    def test_single_byte_range_at_a_piece_boundary(self) -> None:
        # Byte 1023 is the last byte of piece 0; byte 1024 is the first byte
        # of piece 1. Off-by-one here would put both in the same piece.
        first, last = piece_range_for_bytes(0, ByteRange(1023, 1023), self.PIECE_LENGTH)
        assert (first, last) == (0, 0)
        first, last = piece_range_for_bytes(0, ByteRange(1024, 1024), self.PIECE_LENGTH)
        assert (first, last) == (1, 1)
