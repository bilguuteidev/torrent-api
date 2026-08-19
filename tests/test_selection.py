import pytest

from torrent_api.models import TorrentCandidate, VideoQuality
from torrent_api.selection import detect_quality, parse_size, rank_candidates


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("900 MB", 900 * 1024**2),
        ("1.5 GB", round(1.5 * 1024**3)),
        ("1,25 GiB", round(1.25 * 1024**3)),
        ("800 KiB", 800 * 1024),
        ("unknown", None),
    ],
)
def test_parse_size(raw: str, expected: int | None) -> None:
    assert parse_size(raw) == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Movie.2026.1080p.WEB-DL", VideoQuality.P1080),
        ("Movie 720P x265", VideoQuality.P720),
        ("Movie.2160p.UHD", None),
        ("Movie.WEBRip", None),
    ],
)
def test_detect_quality(filename: str, expected: VideoQuality | None) -> None:
    assert detect_quality(filename) == expected


def candidate(name: str, size: str, seeders: int) -> TorrentCandidate:
    return TorrentCandidate(
        id=name,
        filename=name,
        size=size,
        seeders=seeders,
        leechers=0,
        source="test",
    )


def test_ranking_prefers_smallest_healthy_1080p_then_720p() -> None:
    ranked = rank_candidates(
        [
            candidate("large.1080p", "4 GB", 100),
            candidate("tiny-but-unhealthy.1080p", "1 GB", 20),
            candidate("small-healthy.1080p", "2 GB", 30),
            candidate("fallback.720p", "700 MB", 200),
        ],
        preferred_quality=VideoQuality.P1080,
        min_seeders=5,
        max_size_bytes=None,
    )

    assert [item[0].id for item in ranked] == [
        "small-healthy.1080p",
        "large.1080p",
        "fallback.720p",
    ]


def test_ranking_applies_size_limit_and_minimum_seeders() -> None:
    ranked = rank_candidates(
        [
            candidate("too-large.1080p", "2 GB", 100),
            candidate("too-quiet.1080p", "900 MB", 2),
            candidate("valid.1080p", "950 MB", 20),
        ],
        preferred_quality=VideoQuality.P1080,
        min_seeders=5,
        max_size_bytes=1024**3,
    )

    assert [item[0].id for item in ranked] == ["valid.1080p"]
