"""Client capability negotiation.

Container compatibility is a ranking input, not a post-selection check. A
release that cannot direct-play cannot be watched until it has fully downloaded,
so the search ranker consults these rules before it weighs size or seeders.
See SYSTEM_DESIGN.md section 15, "Direct play is the exception, not the default".
"""

from enum import StrEnum

from pydantic import BaseModel, Field

from .enums import AudioCodec, Container, VideoCodec


class PlaybackMode(StrEnum):
    DIRECT_PLAY = "direct_play"
    REMUX = "remux"
    TRANSCODE = "transcode"


class ClientCapabilities(BaseModel):
    containers: list[Container] = Field(min_length=1)
    video_codecs: list[VideoCodec] = Field(min_length=1)
    audio_codecs: list[AudioCodec] = Field(min_length=1)


BROWSER_BASELINE = ClientCapabilities(
    containers=[Container.MP4, Container.WEBM],
    video_codecs=[VideoCodec.H264, VideoCodec.VP9],
    audio_codecs=[AudioCodec.AAC, AudioCodec.OPUS, AudioCodec.MP3],
)
"""What every current browser can play. Notably absent: Matroska."""


def classify_playback(
    container: Container,
    video_codec: VideoCodec,
    audio_codec: AudioCodec,
    capabilities: ClientCapabilities,
) -> PlaybackMode:
    """Decide how a release would have to be delivered to this client.

    Unknown codecs are treated as incompatible rather than optimistically
    accepted, because guessing wrong strands a playback mid-stream.
    """
    codecs_ok = (
        video_codec in capabilities.video_codecs and audio_codec in capabilities.audio_codecs
    )
    if codecs_ok and container in capabilities.containers:
        return PlaybackMode.DIRECT_PLAY
    if codecs_ok and container is not Container.UNKNOWN:
        # Codecs already play; only the container needs rewriting.
        return PlaybackMode.REMUX
    return PlaybackMode.TRANSCODE
