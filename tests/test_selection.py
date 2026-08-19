import pytest
from media_contracts import AudioCodec, Container, VideoCodec, VideoQuality
from search_api.parsing import (
    detect_audio_codec,
    detect_container,
    detect_quality,
    detect_release_type,
    detect_video_codec,
    parse_season_episode,
    parse_size,
)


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
    ("release_name", "expected"),
    [
        ("Movie.2026.1080p.WEB-DL", VideoQuality.P1080),
        ("Movie 720P x265", VideoQuality.P720),
        ("Movie.2160p.UHD", None),
        ("Movie.WEBRip", None),
    ],
)
def test_detect_quality(release_name: str, expected: VideoQuality | None) -> None:
    assert detect_quality(release_name) == expected


@pytest.mark.parametrize(
    ("release_name", "expected"),
    [
        ("Interstellar.2014.1080p.BluRay.x264-GROUP.mkv", Container.MKV),
        ("Movie.2020.1080p.WEB-DL.x264-GROUP.mp4", Container.MP4),
        ("Old.Movie.DVDRip.XviD.avi", Container.AVI),
        ("Clip.1080p.vp9-GROUP.webm", Container.WEBM),
        ("Movie.2020.1080p.WEB-DL.x264-GROUP", Container.UNKNOWN),
    ],
)
def test_detect_container(release_name: str, expected: Container) -> None:
    assert detect_container(release_name) == expected


@pytest.mark.parametrize(
    ("release_name", "expected"),
    [
        ("Movie.1080p.x264-GROUP", VideoCodec.H264),
        ("Movie.1080p.H.264-GROUP", VideoCodec.H264),
        ("Movie.1080p.AVC-GROUP", VideoCodec.H264),
        ("Movie.1080p.x265-GROUP", VideoCodec.H265),
        ("Movie.1080p.HEVC-GROUP", VideoCodec.H265),
        ("Clip.1080p.VP9-GROUP", VideoCodec.VP9),
        ("Clip.1080p.AV1-GROUP", VideoCodec.AV1),
        ("Movie.1080p.GROUP", VideoCodec.UNKNOWN),
    ],
)
def test_detect_video_codec(release_name: str, expected: VideoCodec) -> None:
    assert detect_video_codec(release_name) == expected


@pytest.mark.parametrize(
    ("release_name", "expected"),
    [
        ("Movie.1080p.x264.AAC-GROUP", AudioCodec.AAC),
        ("Movie.1080p.x264.AC3-GROUP", AudioCodec.AC3),
        ("Movie.1080p.x264.DD5.1-GROUP", AudioCodec.AC3),
        ("Movie.1080p.x264.EAC3-GROUP", AudioCodec.EAC3),
        ("Movie.1080p.x264.DDP5.1-GROUP", AudioCodec.EAC3),
        ("Movie.1080p.x264.DTS-GROUP", AudioCodec.DTS),
        ("Clip.1080p.OPUS-GROUP", AudioCodec.OPUS),
        ("Movie.1080p.x264.FLAC-GROUP", AudioCodec.FLAC),
        ("Movie.1080p.x264.MP3-GROUP", AudioCodec.MP3),
        ("Movie.1080p.x264-GROUP", AudioCodec.UNKNOWN),
    ],
)
def test_detect_audio_codec(release_name: str, expected: AudioCodec) -> None:
    assert detect_audio_codec(release_name) == expected


@pytest.mark.parametrize(
    ("release_name", "expected"),
    [
        ("Movie.2020.1080p.BluRay.x264-GROUP", "bluray"),
        ("Movie.2020.1080p.WEB-DL.x264-GROUP", "web-dl"),
        ("Movie.2020.1080p.WEBRip.x264-GROUP", "webrip"),
        ("Show.S01E01.1080p.HDTV.x264-GROUP", "hdtv"),
        ("Movie.2020.1080p.REMUX-GROUP", "remux"),
        ("Movie.2020.CAM-GROUP", "cam"),
        ("Movie.2020.HDCAM-GROUP", "hdcam"),
        ("Movie.2020.TS-GROUP", "ts"),
        ("Movie.2020.TELESYNC-GROUP", "ts"),
        ("Movie.2020.SCREENER-GROUP", "screener"),
        ("Movie.2020.SCR-GROUP", "screener"),
        ("Movie.2020.PRE-GROUP", "pre"),
        ("Movie.2020.x264-GROUP", None),
    ],
)
def test_detect_release_type(release_name: str, expected: str | None) -> None:
    assert detect_release_type(release_name) == expected


def test_parse_season_episode_standard() -> None:
    result = parse_season_episode("Show.Name.S01E05.1080p.WEB-DL.x264-GROUP")
    assert (result.season, result.episode, result.is_season_pack) == (1, 5, False)


def test_parse_season_episode_x_notation() -> None:
    result = parse_season_episode("Show.Name.1x05.1080p.WEB-DL.x264-GROUP")
    assert (result.season, result.episode, result.is_season_pack) == (1, 5, False)


def test_parse_season_episode_season_pack_s_notation() -> None:
    result = parse_season_episode("Show.Name.S01.1080p.WEB-DL.x264-GROUP")
    assert (result.season, result.episode, result.is_season_pack) == (1, None, True)


def test_parse_season_episode_season_pack_word() -> None:
    result = parse_season_episode("Show.Name.Season 1.1080p.WEB-DL.x264-GROUP")
    assert (result.season, result.episode, result.is_season_pack) == (1, None, True)


def test_parse_season_episode_complete_pack() -> None:
    result = parse_season_episode("Show.Name.Complete.1080p.WEB-DL.x264-GROUP")
    assert result.is_season_pack is True


def test_parse_season_episode_movie_has_none() -> None:
    result = parse_season_episode("Interstellar.2014.1080p.BluRay.x264-GROUP.mkv")
    assert (result.season, result.episode, result.is_season_pack) == (None, None, False)
