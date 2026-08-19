"""Signed stream tokens.

A stream token binds a playback session to the one worker allowed to serve
it. It is minted here (media-api) and verified by the torrent worker before
it opens a Range request against local/EBS storage, so `verify_stream_token`
is written to be import-safe for that consumer: stdlib only, no FastAPI or
database dependency.

The token is `base64url(json_payload) + "." + base64url(hmac_sha256(payload))`.
It is opaque to the browser: it carries no magnet URL, info hash, filesystem
path, or credential, only the three IDs and an expiry needed for worker-owned
routing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime


class InvalidStreamToken(Exception):
    """Raised for a malformed, tampered, or expired stream token."""


@dataclass(frozen=True, slots=True)
class StreamTokenClaims:
    playback_id: str
    asset_id: str
    worker_id: str
    expires_at: datetime


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _signature(secret: str, body: str) -> bytes:
    return hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()


def mint_stream_token(
    secret: str,
    *,
    playback_id: str,
    asset_id: str,
    worker_id: str,
    expires_at: datetime,
) -> str:
    """Mint an HMAC-SHA256 stream token bound to a playback, asset, and the
    worker that owns the asset's info hash."""
    payload = {
        "playback_id": playback_id,
        "asset_id": asset_id,
        "worker_id": worker_id,
        "exp": int(expires_at.timestamp()),
    }
    body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _b64url_encode(_signature(secret, body))
    return f"{body}.{signature}"


def verify_stream_token(
    secret: str, token: str, *, now: datetime | None = None
) -> StreamTokenClaims:
    """Verify a stream token's signature and expiry.

    Raises `InvalidStreamToken` for a malformed token, a tampered signature,
    or an expired token. Uses `hmac.compare_digest` so verification time does
    not leak how much of the signature matched.
    """
    try:
        body, signature_b64 = token.split(".", 1)
        expected_signature = _signature(secret, body)
        given_signature = _b64url_decode(signature_b64)
    except (ValueError, TypeError) as exc:
        raise InvalidStreamToken("malformed token") from exc

    if not hmac.compare_digest(expected_signature, given_signature):
        raise InvalidStreamToken("signature mismatch")

    try:
        payload = json.loads(_b64url_decode(body))
        playback_id = str(payload["playback_id"])
        asset_id = str(payload["asset_id"])
        worker_id = str(payload["worker_id"])
        expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise InvalidStreamToken("malformed payload") from exc

    now = now or datetime.now(UTC)
    if now >= expires_at:
        raise InvalidStreamToken("token expired")

    return StreamTokenClaims(
        playback_id=playback_id, asset_id=asset_id, worker_id=worker_id, expires_at=expires_at
    )
