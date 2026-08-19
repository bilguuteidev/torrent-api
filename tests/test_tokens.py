"""Unit tests for media_api.tokens: mint/verify round trip, tampering, expiry."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from media_api.tokens import InvalidStreamToken, mint_stream_token, verify_stream_token

SECRET = "test-stream-secret"


def _mint(expires_at: datetime) -> str:
    return mint_stream_token(
        SECRET,
        playback_id="pb-1",
        asset_id="asset-1",
        worker_id="worker-1",
        expires_at=expires_at,
    )


def test_valid_token_round_trips() -> None:
    expires_at = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=5)
    token = _mint(expires_at)

    claims = verify_stream_token(SECRET, token)

    assert claims.playback_id == "pb-1"
    assert claims.asset_id == "asset-1"
    assert claims.worker_id == "worker-1"
    assert claims.expires_at == expires_at


def test_tampered_signature_is_rejected() -> None:
    expires_at = datetime.now(UTC) + timedelta(minutes=5)
    token = _mint(expires_at)
    body, signature = token.split(".", 1)

    # Flip a bit in the DECODED signature rather than editing a base64
    # character. The final base64url character of a 32-byte digest carries only
    # four significant bits, so substituting it can re-encode to the identical
    # digest and the "tampered" token would verify correctly.
    raw = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    flipped = bytes([raw[0] ^ 0x01]) + raw[1:]
    assert flipped != raw
    tampered = f"{body}.{base64.urlsafe_b64encode(flipped).rstrip(b'=').decode()}"

    with pytest.raises(InvalidStreamToken):
        verify_stream_token(SECRET, tampered)


def test_tampered_payload_is_rejected() -> None:
    expires_at = datetime.now(UTC) + timedelta(minutes=5)
    token = _mint(expires_at)
    body, signature = token.split(".", 1)
    flipped_char = "A" if body[-1] != "A" else "B"
    tampered = f"{body[:-1]}{flipped_char}.{signature}"

    with pytest.raises(InvalidStreamToken):
        verify_stream_token(SECRET, tampered)


def test_wrong_secret_is_rejected() -> None:
    expires_at = datetime.now(UTC) + timedelta(minutes=5)
    token = _mint(expires_at)

    with pytest.raises(InvalidStreamToken):
        verify_stream_token("a-different-secret", token)


def test_expired_token_is_rejected() -> None:
    expires_at = datetime.now(UTC) - timedelta(seconds=1)
    token = _mint(expires_at)

    with pytest.raises(InvalidStreamToken):
        verify_stream_token(SECRET, token)


def test_token_valid_just_before_expiry_and_invalid_after() -> None:
    expires_at = datetime.now(UTC) + timedelta(seconds=30)
    token = _mint(expires_at)

    verify_stream_token(SECRET, token, now=expires_at - timedelta(seconds=1))

    with pytest.raises(InvalidStreamToken):
        verify_stream_token(SECRET, token, now=expires_at)


@pytest.mark.parametrize("garbage", ["", "not-a-token", "onlyonepart", "a.b.c", "a." + "b" * 10])
def test_malformed_token_is_rejected(garbage: str) -> None:
    with pytest.raises(InvalidStreamToken):
        verify_stream_token(SECRET, garbage)
