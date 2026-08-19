"""Deterministic, pure parsing of release-name and size metadata.

Nothing here does I/O. Every function takes a string and returns a value; the
same input always produces the same output. Ranking (``ranking.py``) is the
only consumer that turns these fields into a score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from media_contracts import AudioCodec, Container, VideoCodec, VideoQuality

_SIZE_PATTERN = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>TiB|TB|GiB|GB|MiB|MB|KiB|KB|B)\b",
    re.IGNORECASE,
)
_UNIT_MULTIPLIERS = {
    "B": 1,
    "KB": 1024,
    "KIB": 1024,
    "MB": 1024**2,
    "MIB": 1024**2,
    "GB": 1024**3,
    "GIB": 1024**3,
    "TB": 1024**4,
    "TIB": 1024**4,
}

_QUALITY_PATTERN = re.compile(r"(?<!\d)(2160|1080|720)p(?!\d)", re.IGNORECASE)

_CONTAINER_TOKENS: dict[str, Container] = {
    "mkv": Container.MKV,
    "mp4": Container.MP4,
    "avi": Container.AVI,
    "webm": Container.WEBM,
}
_CONTAINER_PATTERN = re.compile(r"(?<![a-z0-9])(mkv|mp4|avi|webm)(?![a-z0-9])", re.IGNORECASE)

_VIDEO_CODEC_PATTERNS: list[tuple[VideoCodec, re.Pattern[str]]] = [
    (VideoCodec.H265, re.compile(r"\b(x265|h\.?265|hevc)\b", re.IGNORECASE)),
    (VideoCodec.H264, re.compile(r"\b(x264|h\.?264|avc)\b", re.IGNORECASE)),
    (VideoCodec.VP9, re.compile(r"\bvp9\b", re.IGNORECASE)),
    (VideoCodec.AV1, re.compile(r"\bav1\b", re.IGNORECASE)),
]

_AUDIO_CODEC_PATTERNS: list[tuple[AudioCodec, re.Pattern[str]]] = [
    # eac3/ddp must be checked before ac3/dd so "ddp5.1" doesn't match dd/ac3.
    (AudioCodec.EAC3, re.compile(r"\b(eac3|e-?ac-?3|ddp\d?(?:\.\d)?)\b", re.IGNORECASE)),
    (AudioCodec.AC3, re.compile(r"\b(ac3|dd\d(?:\.\d)?|dolby-?digital)\b", re.IGNORECASE)),
    (AudioCodec.DTS, re.compile(r"\bdts(?:-?hd)?\b", re.IGNORECASE)),
    (AudioCodec.FLAC, re.compile(r"\bflac\b", re.IGNORECASE)),
    (AudioCodec.OPUS, re.compile(r"\bopus\b", re.IGNORECASE)),
    (AudioCodec.MP3, re.compile(r"\bmp3\b", re.IGNORECASE)),
    (AudioCodec.AAC, re.compile(r"\baac\d?\b", re.IGNORECASE)),
]

# Ordered so a more specific tag (e.g. "hdcam") is tested before a token that
# could otherwise be mistaken for it; word boundaries already keep "cam" from
# matching inside "hdcam", but the explicit order documents intent.
_RELEASE_TYPE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("remux", re.compile(r"\bremux\b", re.IGNORECASE)),
    ("bluray", re.compile(r"\b(blu-?ray|bdrip|bd-?r)\b", re.IGNORECASE)),
    ("web-dl", re.compile(r"\bweb-?dl\b", re.IGNORECASE)),
    ("webrip", re.compile(r"\bwebrip\b", re.IGNORECASE)),
    ("hdtv", re.compile(r"\bhdtv\b", re.IGNORECASE)),
    ("hdcam", re.compile(r"\bhdcam\b", re.IGNORECASE)),
    ("cam", re.compile(r"\bcam\b", re.IGNORECASE)),
    ("screener", re.compile(r"\b(screener|scr)\b", re.IGNORECASE)),
    ("ts", re.compile(r"\b(ts|telesync)\b", re.IGNORECASE)),
    ("pre", re.compile(r"\bpre\b", re.IGNORECASE)),
]

_SEASON_EPISODE_PATTERN = re.compile(r"\bS(\d{1,2})E(\d{1,3})\b", re.IGNORECASE)
_X_EPISODE_PATTERN = re.compile(r"\b(\d{1,2})x(\d{1,3})\b")
_SEASON_ONLY_PATTERN = re.compile(r"\bS(\d{1,2})\b", re.IGNORECASE)
_SEASON_WORD_PATTERN = re.compile(r"\bSeason[.\s_]?(\d{1,2})\b", re.IGNORECASE)
_COMPLETE_PATTERN = re.compile(r"\bComplete\b", re.IGNORECASE)


def parse_size(size: str) -> int | None:
    """Convert a human-readable torrent size to bytes.

    Handles comma decimals (``"1,25 GiB"``) because several trackers report
    sizes with a comma as the decimal separator.
    """
    match = _SIZE_PATTERN.search(size)
    if not match:
        return None

    value = float(match.group("value").replace(",", "."))
    return round(value * _UNIT_MULTIPLIERS[match.group("unit").upper()])


def detect_quality(release_name: str) -> VideoQuality | None:
    """Extract a supported video quality tag from a release name.

    Only 1080p and 720p are recognised qualities in this platform; 2160p and
    anything else returns ``None`` rather than being guessed at.
    """
    match = _QUALITY_PATTERN.search(release_name)
    if not match:
        return None

    quality = f"{match.group(1)}p"
    return VideoQuality(quality) if quality in VideoQuality else None


def detect_container(release_name: str) -> Container:
    """Extract the container from a file extension or container token.

    Returns ``Container.UNKNOWN`` when no container is mentioned. We do not
    guess a container from a codec or release-type tag.
    """
    match = _CONTAINER_PATTERN.search(release_name)
    if not match:
        return Container.UNKNOWN
    return _CONTAINER_TOKENS[match.group(1).lower()]


def detect_video_codec(release_name: str) -> VideoCodec:
    for codec, pattern in _VIDEO_CODEC_PATTERNS:
        if pattern.search(release_name):
            return codec
    return VideoCodec.UNKNOWN


def detect_audio_codec(release_name: str) -> AudioCodec:
    for codec, pattern in _AUDIO_CODEC_PATTERNS:
        if pattern.search(release_name):
            return codec
    return AudioCodec.UNKNOWN


def detect_release_type(release_name: str) -> str | None:
    """Return a canonical release-type tag, or ``None`` if none is present.

    The returned strings line up with ``media_contracts.LOW_QUALITY_MARKERS``
    for the low-quality tags (cam/ts/hdcam/screener/pre).
    """
    for name, pattern in _RELEASE_TYPE_PATTERNS:
        if pattern.search(release_name):
            return name
    return None


@dataclass(frozen=True, slots=True)
class SeasonEpisode:
    season: int | None = None
    episode: int | None = None
    is_season_pack: bool = False


def parse_season_episode(release_name: str) -> SeasonEpisode:
    """Extract season/episode information, including season-pack detection.

    A season pack is a release that covers a whole season rather than one
    episode: ``S01`` with no accompanying ``E##``, ``Season 1``, or a bare
    ``Complete`` tag. Season packs are never validated by "largest file" here
    -- that happens in the worker via filename matching against the episode.
    """
    if match := _SEASON_EPISODE_PATTERN.search(release_name):
        return SeasonEpisode(season=int(match.group(1)), episode=int(match.group(2)))

    if match := _X_EPISODE_PATTERN.search(release_name):
        return SeasonEpisode(season=int(match.group(1)), episode=int(match.group(2)))

    if match := _SEASON_ONLY_PATTERN.search(release_name):
        return SeasonEpisode(season=int(match.group(1)), is_season_pack=True)

    if match := _SEASON_WORD_PATTERN.search(release_name):
        return SeasonEpisode(season=int(match.group(1)), is_season_pack=True)

    if _COMPLETE_PATTERN.search(release_name):
        return SeasonEpisode(is_season_pack=True)

    return SeasonEpisode()
