"""Container-aware ranking of parsed torrent candidates.

Container compatibility is a ranking input, not a post-selection filter.
Browsers cannot play Matroska, most 1080p releases are x264/x265 in ``.mkv``,
and a release that cannot direct-play cannot be watched until it has fully
downloaded. So this ranker deliberately spends bytes (accepting a larger,
better-seeded but container-incompatible release lower) to save CPU (avoiding
a transcode). See SYSTEM_DESIGN.md section 15, "Direct play is the exception,
not the default".

Ordering weight, highest first:

1. Playback mode (direct play >> remux >> transcode) -- dominant by
   construction; see ``_PLAYBACK_MODE_SCORE``.
2. Requested quality match, with 720p as a fallback tier below 1080p.
3. Seeder health, on a saturating (log) curve so a swarm of thousands of
   seeders cannot swamp every other signal.
4. Smaller size, as a mild preference (a hard filter only when the caller
   sets ``max_size_mb``, which is enforced before scoring).
5. A penalty for unknown container/codec, because we cannot promise playback
   for a release we could not classify.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from media_contracts import (
    LOW_QUALITY_MARKERS,
    AudioCodec,
    Container,
    MediaType,
    PlaybackMode,
    ReleaseCandidate,
    SearchRequest,
    VideoCodec,
    VideoQuality,
    classify_playback,
)

from .parsing import (
    detect_audio_codec,
    detect_container,
    detect_quality,
    detect_release_type,
    detect_video_codec,
    parse_season_episode,
    parse_size,
)
from .provider import RawTorrent

# The gap between playback-mode tiers dwarfs the combined maximum of every
# other bonus below (quality ~300 + seeders ~230 capped, size is a penalty,
# unknown-codec penalties are small) so no combination of size/seeder bonuses
# can invert the playback-mode ordering.
_PLAYBACK_MODE_SCORE: dict[PlaybackMode, float] = {
    PlaybackMode.DIRECT_PLAY: 10_000.0,
    PlaybackMode.REMUX: 5_000.0,
    PlaybackMode.TRANSCODE: 0.0,
}

_QUALITY_EXACT_MATCH_SCORE = 300.0
_QUALITY_FALLBACK_SCORE = 100.0

_SEEDER_SCALE = 20.0
"""log1p(seeders) * scale. At 100k seeders this is ~230 -- far below the
5,000-point gap between playback-mode tiers."""

_SIZE_PENALTY_PER_GB = 2.0
_SIZE_PENALTY_CAP = 200.0

_UNKNOWN_CONTAINER_PENALTY = 50.0
_UNKNOWN_VIDEO_CODEC_PENALTY = 30.0
_UNKNOWN_AUDIO_CODEC_PENALTY = 30.0

_GIB = 1024**3


@dataclass(frozen=True, slots=True)
class RankedCandidate:
    raw_id: str
    """The provider's id for this candidate, used to resolve a magnet link
    for only the candidates that are actually returned."""
    candidate: ReleaseCandidate


@dataclass(frozen=True, slots=True)
class RankResult:
    accepted: list[RankedCandidate]
    rejected_count: int


def rank_candidates(raw_candidates: Iterable[RawTorrent], request: SearchRequest) -> RankResult:
    accepted: list[RankedCandidate] = []
    rejected_count = 0

    for raw in raw_candidates:
        size_bytes = parse_size(raw.size)
        quality = detect_quality(raw.release_name)
        container = detect_container(raw.release_name)
        video_codec = detect_video_codec(raw.release_name)
        audio_codec = detect_audio_codec(raw.release_name)
        release_type = detect_release_type(raw.release_name)
        season_episode = parse_season_episode(raw.release_name)

        if raw.seeders < request.min_seeders:
            rejected_count += 1
            continue
        if (
            request.max_size_mb is not None
            and size_bytes is not None
            and size_bytes > request.max_size_mb * 1024 * 1024
        ):
            rejected_count += 1
            continue
        if release_type in LOW_QUALITY_MARKERS and not request.allow_low_quality:
            rejected_count += 1
            continue

        playback_mode = classify_playback(container, video_codec, audio_codec, request.capabilities)

        reasons: list[str] = [_playback_reason(playback_mode, container, video_codec, audio_codec)]
        warnings: list[str] = []
        score = _PLAYBACK_MODE_SCORE[playback_mode]

        if quality is not None:
            if quality == request.quality:
                score += _QUALITY_EXACT_MATCH_SCORE
                reasons.append(f"quality match: {quality.value}")
            elif request.quality is VideoQuality.P1080 and quality is VideoQuality.P720:
                score += _QUALITY_FALLBACK_SCORE
                reasons.append(f"quality fallback: {quality.value}")
        else:
            warnings.append("quality could not be determined from the release name")

        seeder_bonus = math.log1p(max(raw.seeders, 0)) * _SEEDER_SCALE
        score += seeder_bonus
        reasons.append(f"seeders: {raw.seeders}")

        if size_bytes is not None:
            size_gb = size_bytes / _GIB
            size_penalty = min(size_gb * _SIZE_PENALTY_PER_GB, _SIZE_PENALTY_CAP)
            score -= size_penalty
            reasons.append(f"size: {size_gb:.2f} GiB")
        else:
            warnings.append("size could not be parsed")

        if container is Container.UNKNOWN:
            score -= _UNKNOWN_CONTAINER_PENALTY
            warnings.append("container unknown; playback cannot be guaranteed")
        if video_codec is VideoCodec.UNKNOWN:
            score -= _UNKNOWN_VIDEO_CODEC_PENALTY
            warnings.append("video codec unknown; playback cannot be guaranteed")
        if audio_codec is AudioCodec.UNKNOWN:
            score -= _UNKNOWN_AUDIO_CODEC_PENALTY
            warnings.append("audio codec unknown; playback cannot be guaranteed")

        if season_episode.is_season_pack:
            # A season pack is an acceptable candidate for an episode request;
            # it is never rejected here. The worker selects the right file by
            # matching the episode's filename once the pack has downloaded.
            warnings.append(
                "season pack: episode will be selected by filename match at download time"
            )
        elif (
            request.media_type is MediaType.EPISODE
            and request.season is not None
            and request.episode is not None
            and season_episode.season is not None
            and season_episode.episode is not None
            and (
                season_episode.season != request.season or season_episode.episode != request.episode
            )
        ):
            warnings.append("release does not match the requested season/episode")

        candidate = ReleaseCandidate(
            release_name=raw.release_name,
            source=raw.source,
            size=raw.size,
            size_bytes=size_bytes,
            seeders=raw.seeders,
            leechers=raw.leechers,
            quality=quality,
            container=container,
            video_codec=video_codec,
            audio_codec=audio_codec,
            release_type=release_type,
            playback_mode=playback_mode,
            score=score,
            score_reasons=reasons,
            warnings=warnings,
            info_hash=raw.info_hash,
            magnet_url=raw.magnet_url,
        )
        accepted.append(RankedCandidate(raw_id=raw.id, candidate=candidate))

    accepted.sort(
        key=lambda ranked: (
            -ranked.candidate.score,
            ranked.candidate.size_bytes if ranked.candidate.size_bytes is not None else 0,
            ranked.candidate.release_name.casefold(),
        )
    )
    return RankResult(accepted=accepted, rejected_count=rejected_count)


def _playback_reason(
    playback_mode: PlaybackMode,
    container: Container,
    video_codec: VideoCodec,
    audio_codec: AudioCodec,
) -> str:
    codecs = f"{container.value}/{video_codec.value}/{audio_codec.value}"
    if playback_mode is PlaybackMode.DIRECT_PLAY:
        return f"direct play: {codecs}"
    if playback_mode is PlaybackMode.REMUX:
        return f"container {container.value} requires remux: {codecs}"
    return f"transcode required: {codecs}"
