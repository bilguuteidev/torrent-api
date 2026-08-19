"""File selection: picking the right file out of a (possibly multi-file) torrent.

Deliberately adversarial: several fixtures are built so the "just take the
largest file" heuristic would pick the wrong episode, to prove selection
actually reads the filename instead of guessing from size.
"""

import pytest
from media_contracts import FileSelector
from torrent_worker.selection import SelectionError, extract_season_episode, select_file
from torrent_worker.session import layout_files


def _files(entries: list[tuple[str, int]]):
    return layout_files(entries)


class TestExtractSeasonEpisode:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Show.S01E05.1080p.mkv", (1, 5)),
            ("Show.S1E5.mkv", (1, 5)),
            ("Show.s01.e05.WEB.mkv", (1, 5)),
            ("Show.s01-e05.mkv", (1, 5)),
            ("Show.1x05.mkv", (1, 5)),
            ("Show.12x144.mkv", (12, 144)),
            ("Show/Season 01/105.mkv", (1, 5)),
            ("Show.201.mkv", (2, 1)),
        ],
    )
    def test_recognizes_common_patterns(self, name: str, expected: tuple[int, int]) -> None:
        assert extract_season_episode(name) == expected

    @pytest.mark.parametrize(
        "name",
        [
            "Movie.2024.1080p.WEB-DL.mkv",  # a year, not season/episode
            "Movie.1080p.x264.mkv",  # a resolution, not season/episode
            "Movie.mkv",
        ],
    )
    def test_does_not_false_positive(self, name: str) -> None:
        assert extract_season_episode(name) is None


class TestSelectEpisode:
    def test_picks_the_requested_episode_not_the_largest_file(self) -> None:
        # E01 is a bonus-feature-padded 2 GB file; the actually requested
        # E05 is a normal, much smaller episode. A "pick the largest file"
        # heuristic would return E01 here, which is wrong.
        files = _files(
            [
                ("Pack/Show.S01E01.1080p.mkv", 2_000_000_000),
                ("Pack/Show.S01E02.1080p.mkv", 700_000_000),
                ("Pack/Show.S01E03.1080p.mkv", 705_000_000),
                ("Pack/Show.S01E04.1080p.mkv", 690_000_000),
                ("Pack/Show.S01E05.1080p.mkv", 710_000_000),
            ]
        )
        largest = max(files, key=lambda f: f.length)
        assert largest.path == "Pack/Show.S01E01.1080p.mkv", "fixture must make the heuristic wrong"

        result = select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000))

        assert result.file_name == "Pack/Show.S01E05.1080p.mkv"
        assert result.file_index != largest.index
        assert result.size_bytes == 710_000_000

    def test_fails_cleanly_when_episode_is_absent(self) -> None:
        files = _files(
            [
                ("Pack/Show.S01E01.mkv", 700_000_000),
                ("Pack/Show.S01E02.mkv", 700_000_000),
            ]
        )
        with pytest.raises(SelectionError, match="season 01 episode 09"):
            select_file(files, FileSelector(season=1, episode=9, min_size_bytes=1_000))

    def test_picks_largest_among_multiple_matches(self) -> None:
        # A pack occasionally ships a duplicate/extended cut of one episode.
        files = _files(
            [
                ("Pack/Show.S01E05.mkv", 700_000_000),
                ("Pack/Show.S01E05.EXTENDED.mkv", 900_000_000),
            ]
        )
        result = select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000))
        assert result.file_name == "Pack/Show.S01E05.EXTENDED.mkv"


class TestIgnoredEntries:
    def test_rejects_samples_trailers_subtitles_and_nfo(self) -> None:
        files = _files(
            [
                ("Pack/Sample/Show.S01E05.sample.mkv", 50_000_000),
                ("Pack/Show.S01E05.trailer.mkv", 50_000_000),
                ("Pack/Extras/Show.S01E05.mkv", 50_000_000),
                ("Pack/Show.S01E05.srt", 10_000),
                ("Pack/Show.nfo", 1_000),
                ("Pack/Show.S01E05.mkv", 700_000_000),
            ]
        )
        result = select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000))
        assert result.file_name == "Pack/Show.S01E05.mkv"

    def test_rejects_path_traversal_and_absolute_paths(self) -> None:
        files = _files(
            [
                ("../../etc/Show.S01E05.mkv", 700_000_000),
            ]
        )
        # Manually smuggle an absolute path in too -- layout_files does not
        # validate, selection must.
        files.append(
            type(files[0])(
                index=len(files), path="/etc/Show.S01E05.mkv", length=700_000_000, offset=0
            )
        )
        with pytest.raises(SelectionError):
            select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000))

    def test_rejects_files_below_min_size(self) -> None:
        files = _files([("Pack/Show.S01E05.mkv", 1_000)])
        with pytest.raises(SelectionError):
            select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000_000))

    def test_rejects_unsupported_extensions(self) -> None:
        files = _files([("Pack/Show.S01E05.rar", 700_000_000)])
        with pytest.raises(SelectionError):
            select_file(files, FileSelector(season=1, episode=5, min_size_bytes=1_000))


class TestSelectMovie:
    def test_picks_largest_eligible_file(self) -> None:
        files = _files(
            [
                ("Movie/sample.mkv", 40_000_000),
                ("Movie/Movie.2024.1080p.mkv", 4_000_000_000),
                ("Movie/Movie.2024.1080p.srt", 5_000),
            ]
        )
        result = select_file(files, FileSelector(min_size_bytes=50_000_000))
        assert result.file_name == "Movie/Movie.2024.1080p.mkv"

    def test_fails_when_nothing_is_eligible(self) -> None:
        files = _files([("Movie/sample.mkv", 40_000_000), ("Movie/notes.nfo", 100)])
        with pytest.raises(SelectionError):
            select_file(files, FileSelector(min_size_bytes=50_000_000))
