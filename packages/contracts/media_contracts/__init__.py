"""Shared contracts for the media platform.

Request and response schemas are treated as contracts between the media API,
the search API and the torrent worker. Change them deliberately.
"""

from .capabilities import (
    BROWSER_BASELINE,
    ClientCapabilities,
    PlaybackMode,
    classify_playback,
)
from .catalog import (
    CatalogItem,
    CatalogSearchResponse,
    EpisodeSummary,
    MovieDetail,
    SeasonDetail,
    SeriesDetail,
)
from .commands import CommandType, FileSelector, WorkerCommand
from .enums import (
    ASSET_TRANSITIONS,
    BYTE_EXACT_DELIVERIES,
    JOB_TRANSITIONS,
    PLAYBACK_TRANSITIONS,
    AssetState,
    AudioCodec,
    CatalogKind,
    Container,
    Delivery,
    InvalidTransition,
    JobState,
    MediaType,
    PlaybackState,
    QualityProfile,
    VideoCodec,
    VideoQuality,
    check_transition,
)
from .keys import MediaKey, episode_key, movie_key, parse_media_key, redact_info_hash
from .playback import (
    AssetProgress,
    CreatePlaybackRequest,
    HealthResponse,
    PlaybackHeartbeat,
    PlaybackResponse,
)
from .search import (
    LOW_QUALITY_MARKERS,
    ReleaseCandidate,
    SearchRequest,
    SearchResponse,
)

__all__ = [
    "ASSET_TRANSITIONS",
    "BROWSER_BASELINE",
    "BYTE_EXACT_DELIVERIES",
    "JOB_TRANSITIONS",
    "LOW_QUALITY_MARKERS",
    "PLAYBACK_TRANSITIONS",
    "AssetProgress",
    "AssetState",
    "AudioCodec",
    "CatalogItem",
    "CatalogKind",
    "CatalogSearchResponse",
    "ClientCapabilities",
    "CommandType",
    "Container",
    "CreatePlaybackRequest",
    "Delivery",
    "EpisodeSummary",
    "FileSelector",
    "HealthResponse",
    "InvalidTransition",
    "JobState",
    "MediaKey",
    "MediaType",
    "MovieDetail",
    "PlaybackHeartbeat",
    "PlaybackMode",
    "PlaybackResponse",
    "PlaybackState",
    "QualityProfile",
    "ReleaseCandidate",
    "SearchRequest",
    "SearchResponse",
    "SeasonDetail",
    "SeriesDetail",
    "VideoCodec",
    "VideoQuality",
    "WorkerCommand",
    "check_transition",
    "classify_playback",
    "episode_key",
    "movie_key",
    "parse_media_key",
    "redact_info_hash",
]
