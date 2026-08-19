"""The active HTTP Range streaming origin. SYSTEM_DESIGN.md section 15.

This endpoint is byte-exact passthrough ONLY. It never remuxes or transcodes:
doing so would rewrite the container and break the byte-offset-to-piece
mapping the whole design rests on (section 15, "Byte-range integrity and the
remux boundary"). A complete, hash-verified asset that needs a different
container is served by a different origin entirely.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from .config import Settings, get_settings
from .ranges import ByteRange, RangeNotSatisfiable, parse_range_header, piece_range_for_bytes
from .repository import AssetStreamInfo, Repository
from .session import Priority, TorrentHandle, TorrentSession

logger = logging.getLogger(__name__)

router = APIRouter()

# A read-ahead window bounded in pieces, not bytes, so it scales with whatever
# piece size the torrent actually uses.
READ_AHEAD_PIECES = 8
HEAD_TAIL_PIECES = 4
PIECE_WAIT_TIMEOUT_SECONDS = 15.0
STREAM_CHUNK_MAX_BYTES = 1024 * 1024


class TokenError(ValueError):
    """The stream token failed verification: missing, malformed, expired, or forged."""


@dataclass(frozen=True, slots=True)
class StreamClaims:
    playback_id: str
    asset_id: str
    worker_id: str
    expires_at: datetime


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def sign_stream_token(
    secret: str,
    *,
    playback_id: str,
    asset_id: str,
    worker_id: str,
    expires_at: datetime,
) -> str:
    """Sign a stream token binding a playback to the single worker that may serve it.

    Wire-compatible with `media_api.tokens.mint_stream_token`, which is the
    service that actually mints these in production: same field names, same
    `base64url(json) + "." + base64url(hmac_sha256_digest)` framing. The two
    are kept as separate stdlib-only implementations, one per side of the
    trust boundary, rather than one service importing the other's module.
    """
    payload = {
        "playback_id": playback_id,
        "asset_id": asset_id,
        "worker_id": worker_id,
        "exp": int(expires_at.timestamp()),
    }
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), encoded_payload.encode(), hashlib.sha256).digest()
    return f"{encoded_payload}.{_b64url_encode(signature)}"


def verify_stream_token(token: str, *, secret: str, expected_worker_id: str) -> StreamClaims:
    """Verify a stream token. Raises TokenError if it is bad, expired, or names another worker.

    Never logged: callers must not include the raw token in log lines.
    """
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        given_signature = _b64url_decode(encoded_signature)
    except (ValueError, TypeError) as exc:
        raise TokenError("malformed token") from exc

    expected_signature = hmac.new(
        secret.encode(), encoded_payload.encode(), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(given_signature, expected_signature):
        raise TokenError("bad token signature")

    try:
        payload = json.loads(_b64url_decode(encoded_payload))
        claims = StreamClaims(
            playback_id=str(payload["playback_id"]),
            asset_id=str(payload["asset_id"]),
            worker_id=str(payload["worker_id"]),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise TokenError("malformed token payload") from exc

    if datetime.now(UTC) >= claims.expires_at:
        raise TokenError("expired token")

    if claims.worker_id != expected_worker_id:
        # Only the owning worker may serve this asset's active stream.
        raise TokenError("token names a different worker")

    return claims


def prioritize_head_and_tail(
    handle: TorrentHandle, file_index: int, *, pieces: int = HEAD_TAIL_PIECES
) -> None:
    """Raise priority on the start and end of a file.

    Some containers keep their index (moov atom, EBML seek head, ...) near the
    end of the file, so a naive sequential-only downloader cannot start
    playback at all. This runs once per stream open, not per byte range.
    """
    file = handle.files[file_index]
    if file.length == 0:
        return
    first_piece = file.offset // handle.piece_length
    last_piece = (file.offset + file.length - 1) // handle.piece_length

    for piece_index in range(first_piece, min(first_piece + pieces, last_piece + 1)):
        handle.set_piece_priority(piece_index, Priority.HIGH)
        handle.set_piece_deadline(piece_index, 500)
    for piece_index in range(max(last_piece - pieces + 1, first_piece), last_piece + 1):
        handle.set_piece_priority(piece_index, Priority.HIGH)
        handle.set_piece_deadline(piece_index, 1500)


def prioritize_for_range(
    handle: TorrentHandle,
    file_index: int,
    byte_range: ByteRange,
    *,
    read_ahead_pieces: int = READ_AHEAD_PIECES,
) -> tuple[int, int]:
    """Raise priority on the requested range plus a bounded read-ahead window.

    Also cancels obsolete priority elsewhere in the file, so a seek does not
    leave the previously requested region racing the new one for bandwidth.
    Returns the inclusive `(first_piece, last_piece)` that must be verified
    before the requested bytes can be served, including read-ahead.
    """
    file = handle.files[file_index]
    file_first_piece = file.offset // handle.piece_length
    file_last_piece = (file.offset + max(file.length, 1) - 1) // handle.piece_length

    first_piece, last_piece = piece_range_for_bytes(file.offset, byte_range, handle.piece_length)
    read_ahead_last = min(file_last_piece, last_piece + read_ahead_pieces)

    for piece_index in range(file_first_piece, file_last_piece + 1):
        if piece_index < first_piece or piece_index > read_ahead_last:
            if not handle.is_piece_verified(piece_index):
                handle.set_piece_priority(piece_index, Priority.LOW)
            handle.clear_piece_deadline(piece_index)

    urgency_span = max(read_ahead_last - first_piece, 1)
    for piece_index in range(first_piece, read_ahead_last + 1):
        handle.set_piece_priority(piece_index, Priority.MAXIMUM)
        distance = piece_index - first_piece
        deadline_ms = 200 + int(4000 * distance / urgency_span)
        handle.set_piece_deadline(piece_index, deadline_ms)

    return first_piece, last_piece


async def _iter_verified_bytes(
    handle: TorrentHandle,
    file_index: int,
    byte_range: ByteRange,
    *,
    piece_wait_timeout: float = PIECE_WAIT_TIMEOUT_SECONDS,
) -> AsyncIterator[bytes]:
    """Yield only hash-verified bytes covering `byte_range`, piece by piece.

    Never buffers the whole range in memory: each chunk is at most one piece.
    """
    file = handle.files[file_index]
    position = byte_range.start
    while position <= byte_range.end:
        torrent_offset = file.offset + position
        piece_index = torrent_offset // handle.piece_length
        piece_end_in_file = (piece_index + 1) * handle.piece_length - 1 - file.offset
        piece_end_offset = min(piece_end_in_file, byte_range.end)

        arrived = await handle.wait_for_piece(piece_index, piece_wait_timeout)
        if not arrived:
            logger.warning("timed out waiting for piece %s to hash-verify", piece_index)
            return

        chunk_length = piece_end_offset - position + 1
        chunk = handle.read_file_range(file_index, position, chunk_length)
        # Sub-chunk large pieces so a single yield never holds more than
        # STREAM_CHUNK_MAX_BYTES in memory, independent of the torrent's
        # actual piece size.
        for sub_start in range(0, len(chunk), STREAM_CHUNK_MAX_BYTES):
            yield chunk[sub_start : sub_start + STREAM_CHUNK_MAX_BYTES]
        position += chunk_length


def get_session(request: Request) -> TorrentSession:
    return request.app.state.torrent_session


def get_repository(request: Request) -> Repository:
    return request.app.state.repository


@router.get("/v1/streams/{worker_id}/{playback_id}")
async def stream(
    worker_id: str,
    playback_id: str,
    token: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    session: TorrentSession = Depends(get_session),
    repository: Repository = Depends(get_repository),
) -> Response:
    # The worker id is in the path because a load balancer must route a stream to
    # the one worker that owns the payload, and it cannot read a signed token to
    # decide. Checking it here too means a misrouted request fails cleanly rather
    # than being answered by a worker that has no handle for the asset.
    if worker_id != settings.worker_id:
        raise HTTPException(status_code=409, detail="request routed to the wrong worker")

    try:
        claims = verify_stream_token(
            token, secret=settings.stream_token_secret, expected_worker_id=settings.worker_id
        )
    except TokenError:
        raise HTTPException(status_code=403, detail="invalid or expired stream token") from None

    if claims.playback_id != playback_id:
        raise HTTPException(status_code=403, detail="token does not match playback id")

    stream_info: AssetStreamInfo | None = await repository.get_asset_for_stream(claims.asset_id)
    if stream_info is None or stream_info.worker_id != settings.worker_id:
        raise HTTPException(status_code=409, detail="this worker does not own the asset")

    handle = session.get_handle(stream_info.info_hash)
    if handle is None:
        raise HTTPException(status_code=409, detail="asset is not active on this worker")

    size = stream_info.size_bytes
    range_header = request.headers.get("range")

    if size == 0:
        return Response(
            status_code=200,
            headers={"Accept-Ranges": "bytes", "Cache-Control": "no-store", "Content-Length": "0"},
        )

    try:
        byte_range = parse_range_header(range_header, size)
    except RangeNotSatisfiable:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )

    prioritize_head_and_tail(handle, stream_info.file_index)
    prioritize_for_range(handle, stream_info.file_index, byte_range)

    headers = {
        "Content-Range": f"bytes {byte_range.start}-{byte_range.end}/{size}",
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
        "Content-Length": str(byte_range.length),
    }
    status_code = 206 if range_header is not None else 200
    return StreamingResponse(
        _iter_verified_bytes(handle, stream_info.file_index, byte_range),
        status_code=status_code,
        media_type="application/octet-stream",
        headers=headers,
    )
