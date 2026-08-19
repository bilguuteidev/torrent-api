from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel


class VideoQuality(StrEnum):
    P1080 = "1080p"
    P720 = "720p"


@dataclass(frozen=True, slots=True)
class TorrentCandidate:
    id: str
    filename: str
    size: str
    seeders: int
    leechers: int
    source: str | None
    magnet_url: str | None = None


class BestTorrentResponse(BaseModel):
    query: str
    filename: str
    quality: VideoQuality
    size: str
    size_bytes: int
    seeders: int
    leechers: int
    source: str | None
    magnet_url: str


class HealthResponse(BaseModel):
    status: str = "ok"
