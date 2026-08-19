"""Pick the one file a `FileSelector` describes out of a (possibly multi-file) torrent.

Pure and deterministic on purpose: no I/O, no session, nothing that requires a
running swarm. A season pack backs many assets from one job (SYSTEM_DESIGN.md
section 11, "Season packs"), so this module never assumes the largest file is
the wanted one -- it matches the filename against the requested season and
episode and fails loudly when nothing matches, rather than guessing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from media_contracts import FileSelector

from .session import TorrentFile

VIDEO_EXTENSIONS = frozenset({".mkv", ".mp4", ".avi", ".m4v", ".webm", ".mov", ".ts"})
IGNORED_PATH_SEGMENTS = frozenset({"sample", "trailer", "extras"})
IGNORED_EXTENSIONS = frozenset({".nfo", ".srt", ".sub", ".ass", ".vtt", ".idx"})

# S01E05, S1E5, s01.e05, s01-e05, s01_e05
_SEASON_EPISODE_RE = re.compile(r"[sS](?P<season>\d{1,2})[._\-\s]?[eE](?P<episode>\d{1,3})")
# 1x05
_X_FORMAT_RE = re.compile(r"(?<!\d)(?P<season>\d{1,2})[xX](?P<episode>\d{1,3})(?!\d)")
# 105 meaning season 1, episode 05 -- only ever used as a last resort, and only
# as an isolated three-digit token (bounded by non-word characters on both
# sides, not merely non-digits) so it never matches "1080p", a year, or the
# "264"/"265" inside an x264/x265/h264/h265 codec tag.
_COMPACT_RE = re.compile(r"(?<!\w)(?P<season>[1-9])(?P<episode>\d{2})(?!\w)")


class SelectionError(ValueError):
    """Raised when no file in the torrent satisfies the selector."""


@dataclass(frozen=True, slots=True)
class SelectedFile:
    file_index: int
    file_name: str
    size_bytes: int


def _is_safe_path(path: str) -> bool:
    """Reject path traversal and absolute paths outright."""
    if not path:
        return False
    if path.startswith("/") or path.startswith("\\"):
        return False
    pure = PurePosixPath(path.replace("\\", "/"))
    if pure.is_absolute():
        return False
    return ".." not in pure.parts


def _path_segments(path: str) -> set[str]:
    return {segment.casefold() for segment in PurePosixPath(path.replace("\\", "/")).parts}


def _extension(path: str) -> str:
    return PurePosixPath(path).suffix.casefold()


def _is_ignored(path: str) -> bool:
    if _path_segments(path) & IGNORED_PATH_SEGMENTS:
        return True
    return _extension(path) in IGNORED_EXTENSIONS


def _is_video(path: str) -> bool:
    return _extension(path) in VIDEO_EXTENSIONS


def extract_season_episode(name: str) -> tuple[int, int] | None:
    """Extract a (season, episode) pair from a filename, or None if absent.

    Tries the unambiguous patterns first (`S01E05`, `1x05`) and only falls
    back to the compact `105` style -- which is easy to confuse with a
    resolution or a year -- when nothing more specific matched.
    """
    for pattern in (_SEASON_EPISODE_RE, _X_FORMAT_RE):
        if match := pattern.search(name):
            return int(match["season"]), int(match["episode"])
    if match := _COMPACT_RE.search(name):
        return int(match["season"]), int(match["episode"])
    return None


def _eligible_video_files(files: Sequence[TorrentFile], min_size_bytes: int) -> list[TorrentFile]:
    eligible = []
    for file in files:
        if not _is_safe_path(file.path):
            continue
        if _is_ignored(file.path):
            continue
        if not _is_video(file.path):
            continue
        if file.length < min_size_bytes:
            continue
        eligible.append(file)
    return eligible


def select_file(files: Sequence[TorrentFile], selector: FileSelector) -> SelectedFile:
    """Pick exactly one file, or raise SelectionError with a clear reason."""
    candidates = _eligible_video_files(files, selector.min_size_bytes)
    if not candidates:
        raise SelectionError(
            "no eligible video file found "
            f"(all {len(files)} entries were samples, subtitles, too small, "
            "an unsupported extension, or an unsafe path)"
        )

    if selector.season is not None and selector.episode is not None:
        return _select_episode(candidates, selector.season, selector.episode)

    return _select_movie(candidates)


def _select_movie(candidates: Sequence[TorrentFile]) -> SelectedFile:
    largest = max(candidates, key=lambda f: f.length)
    return SelectedFile(file_index=largest.index, file_name=largest.path, size_bytes=largest.length)


def _select_episode(candidates: Sequence[TorrentFile], season: int, episode: int) -> SelectedFile:
    matches = []
    for file in candidates:
        parsed = extract_season_episode(file.path)
        if parsed == (season, episode):
            matches.append(file)

    if not matches:
        raise SelectionError(
            f"no file matches season {season:02d} episode {episode:02d} "
            f"among {len(candidates)} candidate video files"
        )

    best = max(matches, key=lambda f: f.length)
    return SelectedFile(file_index=best.index, file_name=best.path, size_bytes=best.length)
