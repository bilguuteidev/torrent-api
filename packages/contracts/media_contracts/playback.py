"""Public playback contract.

The browser never receives a magnet URL, filesystem path, S3 key, worker ID or
credential. Delivery is named in the playback state and may change during a
session, so the player re-reads its playback rather than assuming its first
stream URL stays valid.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from .capabilities import BROWSER_BASELINE, ClientCapabilities
from .enums import Delivery, MediaType, PlaybackState, QualityProfile


class CreatePlaybackRequest(BaseModel):
    media_type: MediaType
    tmdb_id: int = Field(gt=0)
    season: int | None = Field(default=None, ge=0)
    episode: int | None = Field(default=None, ge=0)
    quality_profile: QualityProfile = QualityProfile.P1080_DIRECT
    client_capabilities: ClientCapabilities = BROWSER_BASELINE


class AssetProgress(BaseModel):
    percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    download_rate: int = 0
    peers: int = 0
    playable: bool = False


class PlaybackResponse(BaseModel):
    playback_id: str
    status: PlaybackState
    delivery: Delivery | None = None
    stream_url: str | None = None
    events_url: str | None = None
    expires_at: datetime | None = None
    media_key: str
    title: str | None = None
    progress: AssetProgress = Field(default_factory=AssetProgress)
    message: str | None = None


class PlaybackHeartbeat(BaseModel):
    current_offset: int = Field(default=0, ge=0)
    state: PlaybackState = PlaybackState.PLAYING


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str
