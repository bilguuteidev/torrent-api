from media_contracts import (
    BROWSER_BASELINE,
    MediaType,
    PlaybackMode,
    SearchRequest,
    VideoQuality,
)
from search_api.provider import RawTorrent
from search_api.ranking import rank_candidates


def raw(
    id: str,
    release_name: str,
    size: str = "2 GiB",
    seeders: int = 50,
    leechers: int = 5,
    source: str | None = "test",
) -> RawTorrent:
    return RawTorrent(
        id=id,
        release_name=release_name,
        size=size,
        seeders=seeders,
        leechers=leechers,
        source=source,
    )


def test_compatible_mp4_outranks_smaller_better_seeded_mkv() -> None:
    """A direct-playable release must win even against a smaller, hotter swarm.

    The mkv candidate is smaller and has far more seeders, but a browser
    cannot play Matroska, so it can only ever be remuxed. The mp4 candidate
    must still rank first.
    """
    mp4_direct = raw(
        "mp4",
        "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4",
        size="4 GiB",
        seeders=20,
    )
    mkv_remux = raw(
        "mkv",
        "Movie.2020.1080p.BluRay.x264.AAC-GROUP.mkv",
        size="1 GiB",
        seeders=5000,
    )
    request = SearchRequest(query="movie", capabilities=BROWSER_BASELINE)

    result = rank_candidates([mkv_remux, mp4_direct], request)

    assert [r.raw_id for r in result.accepted] == ["mp4", "mkv"]
    assert result.accepted[0].candidate.playback_mode is PlaybackMode.DIRECT_PLAY
    assert result.accepted[1].candidate.playback_mode is PlaybackMode.REMUX
    assert result.accepted[0].candidate.score > result.accepted[1].candidate.score


def test_playback_mode_classification_all_three_modes() -> None:
    direct = raw("direct", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4")
    remux = raw("remux", "Movie.2020.1080p.BluRay.x264.AAC-GROUP.mkv")
    transcode = raw("transcode", "Movie.2020.1080p.BluRay.x265.DTS-GROUP.mkv")
    request = SearchRequest(query="movie", capabilities=BROWSER_BASELINE)

    result = rank_candidates([direct, remux, transcode], request)
    modes = {r.raw_id: r.candidate.playback_mode for r in result.accepted}

    assert modes["direct"] is PlaybackMode.DIRECT_PLAY
    assert modes["remux"] is PlaybackMode.REMUX
    assert modes["transcode"] is PlaybackMode.TRANSCODE


def test_low_quality_marker_rejected_by_default() -> None:
    cam = raw("cam", "Movie.2020.1080p.CAM.x264-GROUP.mp4")
    request = SearchRequest(query="movie")

    result = rank_candidates([cam], request)

    assert result.accepted == []
    assert result.rejected_count == 1


def test_low_quality_marker_allowed_when_requested() -> None:
    cam = raw("cam", "Movie.2020.1080p.CAM.x264-GROUP.mp4")
    request = SearchRequest(query="movie", allow_low_quality=True)

    result = rank_candidates([cam], request)

    assert [r.raw_id for r in result.accepted] == ["cam"]
    assert result.rejected_count == 0


def test_max_size_mb_is_a_hard_filter() -> None:
    small = raw("small", "Movie.2020.1080p.WEB-DL.x264-GROUP.mp4", size="500 MiB")
    large = raw("large", "Movie.2020.1080p.WEB-DL.x264-GROUP.mp4", size="5 GiB")
    request = SearchRequest(query="movie", max_size_mb=1024)

    result = rank_candidates([small, large], request)

    assert [r.raw_id for r in result.accepted] == ["small"]
    assert result.rejected_count == 1


def test_min_seeders_filter() -> None:
    quiet = raw("quiet", "Movie.2020.1080p.WEB-DL.x264-GROUP.mp4", seeders=2)
    healthy = raw("healthy", "Movie.2020.1080p.WEB-DL.x264-GROUP.mp4", seeders=20)
    request = SearchRequest(query="movie", min_seeders=5)

    result = rank_candidates([quiet, healthy], request)

    assert [r.raw_id for r in result.accepted] == ["healthy"]
    assert result.rejected_count == 1


def test_requested_quality_beats_fallback_tier() -> None:
    p1080 = raw("1080", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", seeders=5)
    p720 = raw("720", "Movie.2020.720p.WEB-DL.x264.AAC-GROUP.mp4", seeders=1000)
    request = SearchRequest(query="movie", quality=VideoQuality.P1080)

    result = rank_candidates([p1080, p720], request)

    assert [r.raw_id for r in result.accepted] == ["1080", "720"]


def test_smaller_size_is_a_mild_preference_not_a_filter() -> None:
    small = raw("small", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", size="1 GiB", seeders=50)
    large = raw("large", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", size="8 GiB", seeders=50)
    request = SearchRequest(query="movie")

    result = rank_candidates([large, small], request)

    assert [r.raw_id for r in result.accepted] == ["small", "large"]
    # Both still direct play; the size difference must not exclude "large".
    assert len(result.accepted) == 2


def test_unknown_container_and_codec_are_penalised_and_warned() -> None:
    known = raw("known", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4")
    unknown = raw("unknown", "Movie.2020.1080p.WEB-DL-GROUP")
    request = SearchRequest(query="movie")

    result = rank_candidates([known, unknown], request)
    by_id = {r.raw_id: r.candidate for r in result.accepted}

    assert by_id["known"].score > by_id["unknown"].score
    assert any("unknown" in warning for warning in by_id["unknown"].warnings)


def test_season_pack_is_accepted_for_episode_request_with_warning() -> None:
    pack = raw("pack", "Show.Name.S01.1080p.WEB-DL.x264.AAC-GROUP.mp4")
    request = SearchRequest(
        query="show name",
        media_type=MediaType.EPISODE,
        season=1,
        episode=5,
    )

    result = rank_candidates([pack], request)

    assert [r.raw_id for r in result.accepted] == ["pack"]
    assert any("season pack" in warning for warning in result.accepted[0].candidate.warnings)


def test_score_reasons_explain_the_outcome() -> None:
    direct = raw("direct", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", seeders=84)
    request = SearchRequest(query="movie")

    result = rank_candidates([direct], request)
    reasons = result.accepted[0].candidate.score_reasons

    assert any("direct play" in reason for reason in reasons)
    assert any("seeders: 84" in reason for reason in reasons)


def test_seeder_health_uses_saturating_curve() -> None:
    """A 100x seeder difference should not produce a 100x score gap."""
    low = raw("low", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", seeders=10)
    high = raw("high", "Movie.2020.1080p.WEB-DL.x264.AAC-GROUP.mp4", seeders=1000)
    request = SearchRequest(query="movie")

    result = rank_candidates([low, high], request)
    by_id = {r.raw_id: r.candidate.score for r in result.accepted}

    assert by_id["high"] > by_id["low"]
    assert (by_id["high"] - by_id["low"]) < 300
