"""Shared state and media enumerations.

Every service imports these instead of defining its own strings. State machines
are declared here as well so that invalid transitions are rejected identically
in the media API and in the torrent worker.
"""

from enum import StrEnum


class MediaType(StrEnum):
    """What a *playable* thing is. A series is not playable; an episode is."""

    MOVIE = "movie"
    EPISODE = "episode"


class CatalogKind(StrEnum):
    """What a *browsable* catalog entry is.

    Deliberately distinct from MediaType. Catalog search returns movies and
    series; it never returns bare episodes, and a series can never be the
    subject of a playback. Collapsing the two enums leaves a series unable to
    identify itself in a search result.
    """

    MOVIE = "movie"
    SERIES = "series"


class QualityProfile(StrEnum):
    P1080_DIRECT = "1080p-direct"
    P720_DIRECT = "720p-direct"


class VideoQuality(StrEnum):
    P1080 = "1080p"
    P720 = "720p"


class Container(StrEnum):
    MP4 = "mp4"
    WEBM = "webm"
    MKV = "mkv"
    AVI = "avi"
    UNKNOWN = "unknown"


class VideoCodec(StrEnum):
    H264 = "h264"
    H265 = "h265"
    VP9 = "vp9"
    AV1 = "av1"
    UNKNOWN = "unknown"


class AudioCodec(StrEnum):
    AAC = "aac"
    AC3 = "ac3"
    EAC3 = "eac3"
    DTS = "dts"
    OPUS = "opus"
    FLAC = "flac"
    MP3 = "mp3"
    UNKNOWN = "unknown"


class AssetState(StrEnum):
    RESERVED = "reserved"
    METADATA = "metadata"
    DOWNLOADING = "downloading"
    READY_EBS = "ready_ebs"
    PROMOTING = "promoting"
    READY_S3 = "ready_s3"
    FAILED = "failed"
    EVICTING = "evicting"
    EVICTED = "evicted"


class JobState(StrEnum):
    QUEUED = "queued"
    ACTIVE = "active"
    PAUSED = "paused"
    SEEDING = "seeding"
    COMPLETE = "complete"
    FAILED = "failed"


class PlaybackState(StrEnum):
    CREATED = "created"
    BUFFERING = "buffering"
    PLAYING = "playing"
    ENDED = "ended"
    EXPIRED = "expired"
    FAILED = "failed"


class Delivery(StrEnum):
    """How bytes reach the player.

    Only byte-exact deliveries may stream from an incomplete asset. See
    SYSTEM_DESIGN.md section 15, "Byte-range integrity and the remux boundary".
    """

    ACTIVE = "active"
    DIRECT = "direct"
    REMUX = "remux"
    TRANSCODE = "transcode"


BYTE_EXACT_DELIVERIES = frozenset({Delivery.ACTIVE, Delivery.DIRECT})

ASSET_TRANSITIONS: dict[AssetState, frozenset[AssetState]] = {
    AssetState.RESERVED: frozenset({AssetState.METADATA, AssetState.FAILED}),
    AssetState.METADATA: frozenset({AssetState.DOWNLOADING, AssetState.FAILED}),
    AssetState.DOWNLOADING: frozenset({AssetState.READY_EBS, AssetState.FAILED}),
    AssetState.READY_EBS: frozenset({AssetState.PROMOTING, AssetState.EVICTING, AssetState.FAILED}),
    AssetState.PROMOTING: frozenset({AssetState.READY_S3, AssetState.READY_EBS, AssetState.FAILED}),
    AssetState.READY_S3: frozenset({AssetState.EVICTING}),
    AssetState.EVICTING: frozenset({AssetState.EVICTED, AssetState.READY_EBS}),
    AssetState.EVICTED: frozenset(),
    AssetState.FAILED: frozenset({AssetState.RESERVED}),
}

JOB_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.ACTIVE, JobState.FAILED}),
    JobState.ACTIVE: frozenset(
        {JobState.PAUSED, JobState.COMPLETE, JobState.SEEDING, JobState.FAILED}
    ),
    JobState.PAUSED: frozenset({JobState.ACTIVE, JobState.FAILED}),
    JobState.COMPLETE: frozenset({JobState.SEEDING, JobState.PAUSED}),
    JobState.SEEDING: frozenset({JobState.PAUSED, JobState.COMPLETE}),
    JobState.FAILED: frozenset({JobState.QUEUED}),
}

PLAYBACK_TRANSITIONS: dict[PlaybackState, frozenset[PlaybackState]] = {
    PlaybackState.CREATED: frozenset(
        {PlaybackState.BUFFERING, PlaybackState.PLAYING, PlaybackState.FAILED}
    ),
    PlaybackState.BUFFERING: frozenset(
        {PlaybackState.PLAYING, PlaybackState.ENDED, PlaybackState.EXPIRED, PlaybackState.FAILED}
    ),
    PlaybackState.PLAYING: frozenset(
        {PlaybackState.BUFFERING, PlaybackState.ENDED, PlaybackState.EXPIRED}
    ),
    PlaybackState.ENDED: frozenset(),
    PlaybackState.EXPIRED: frozenset(),
    PlaybackState.FAILED: frozenset(),
}


class InvalidTransition(ValueError):
    """Raised when a state machine is asked for a transition it does not allow."""


def check_transition(table: dict, current, target) -> None:
    allowed = table.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransition(f"{current} -> {target} is not permitted")
