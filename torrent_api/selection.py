import math
import re
from collections.abc import Iterable

from .models import TorrentCandidate, VideoQuality

_SIZE_PATTERN = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>TiB|TB|GiB|GB|MiB|MB|KiB|KB|B)\b",
    re.IGNORECASE,
)
_QUALITY_PATTERN = re.compile(r"(?<!\d)(2160|1080|720)p(?!\d)", re.IGNORECASE)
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


def parse_size(size: str) -> int | None:
    """Convert a human-readable torrent size to bytes."""
    match = _SIZE_PATTERN.search(size)
    if not match:
        return None

    value = float(match.group("value").replace(",", "."))
    return round(value * _UNIT_MULTIPLIERS[match.group("unit").upper()])


def detect_quality(filename: str) -> VideoQuality | None:
    """Extract supported video quality from a release name."""
    match = _QUALITY_PATTERN.search(filename)
    if not match:
        return None

    quality = f"{match.group(1)}p"
    return VideoQuality(quality) if quality in VideoQuality else None


def rank_candidates(
    candidates: Iterable[TorrentCandidate],
    preferred_quality: VideoQuality,
    min_seeders: int,
    max_size_bytes: int | None,
) -> list[tuple[TorrentCandidate, VideoQuality, int]]:
    """Rank healthy candidates by quality tier, then size and seeders."""
    prepared: list[tuple[TorrentCandidate, VideoQuality, int]] = []
    for candidate in candidates:
        quality = detect_quality(candidate.filename)
        size_bytes = parse_size(candidate.size)
        if quality is None or size_bytes is None or candidate.seeders < min_seeders:
            continue
        if max_size_bytes is not None and size_bytes > max_size_bytes:
            continue
        prepared.append((candidate, quality, size_bytes))

    tiers = [preferred_quality]
    if preferred_quality is VideoQuality.P1080:
        tiers.append(VideoQuality.P720)

    ranked: list[tuple[TorrentCandidate, VideoQuality, int]] = []
    for quality in tiers:
        tier = [item for item in prepared if item[1] is quality]
        if not tier:
            continue

        highest_seeders = max(item[0].seeders for item in tier)
        healthy_floor = max(min_seeders, math.ceil(highest_seeders * 0.25))
        healthy = [item for item in tier if item[0].seeders >= healthy_floor]
        ranked.extend(
            sorted(
                healthy,
                key=lambda item: (item[2], -item[0].seeders, item[0].filename.casefold()),
            )
        )

    return ranked
