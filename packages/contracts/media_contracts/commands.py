"""Worker command envelope.

Commands travel through the transactional outbox and, in production, SQS. SQS
standard queues deliver at least once, so every consumer must be idempotent on
`idempotency_key`.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from .enums import QualityProfile


class CommandType(StrEnum):
    START_DOWNLOAD = "start_download"
    ATTACH_ASSET = "attach_asset"
    PAUSE_JOB = "pause_job"
    RELEASE_ASSET = "release_asset"


class FileSelector(BaseModel):
    """How the worker picks one file out of a possibly multi-file torrent.

    A season pack holds many episodes, so the selector is matched against file
    names rather than assuming the largest file is the requested one.
    """

    season: int | None = None
    episode: int | None = None
    title_hint: str | None = None
    min_size_bytes: int = 50 * 1024 * 1024


class WorkerCommand(BaseModel):
    command_type: CommandType
    idempotency_key: str = Field(min_length=1)
    asset_id: str
    media_key: str
    info_hash: str
    magnet_url: str | None = None
    quality_profile: QualityProfile = QualityProfile.P1080_DIRECT
    selector: FileSelector = Field(default_factory=FileSelector)
    issued_at: datetime
    attempt: int = 0
