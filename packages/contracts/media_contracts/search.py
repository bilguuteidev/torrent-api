"""Search API contract.

The search API is internal. Its magnet URLs never leave the private service
network and are never placed in a media API response.
"""

from pydantic import BaseModel, Field

from .capabilities import BROWSER_BASELINE, ClientCapabilities, PlaybackMode
from .enums import AudioCodec, Container, MediaType, VideoCodec, VideoQuality

LOW_QUALITY_MARKERS = frozenset({"cam", "ts", "telesync", "hdcam", "screener", "scr", "pre"})


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    media_type: MediaType | None = None
    season: int | None = Field(default=None, ge=0)
    episode: int | None = Field(default=None, ge=0)
    quality: VideoQuality = VideoQuality.P1080
    min_seeders: int = Field(default=5, ge=0)
    max_size_mb: int | None = Field(default=None, gt=0)
    allow_low_quality: bool = False
    capabilities: ClientCapabilities = BROWSER_BASELINE
    limit: int = Field(default=10, ge=1, le=50)


class ReleaseCandidate(BaseModel):
    release_name: str
    source: str | None = None
    size: str | None = None
    size_bytes: int | None = None
    seeders: int = 0
    leechers: int = 0
    quality: VideoQuality | None = None
    container: Container = Container.UNKNOWN
    video_codec: VideoCodec = VideoCodec.UNKNOWN
    audio_codec: AudioCodec = AudioCodec.UNKNOWN
    release_type: str | None = None
    playback_mode: PlaybackMode
    score: float
    score_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    info_hash: str | None = None
    magnet_url: str | None = None
    """Internal only. Must not be forwarded to a browser."""


class SearchResponse(BaseModel):
    query: str
    candidates: list[ReleaseCandidate] = Field(default_factory=list)
    rejected_count: int = 0
    partial_sources: list[str] = Field(default_factory=list)
    """Sources that failed, so callers can distinguish empty from degraded."""
