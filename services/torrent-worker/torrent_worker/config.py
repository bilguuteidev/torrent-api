"""Environment-driven configuration for the torrent worker.

Every field is read from an environment variable of the same name (matching is
case-insensitive, following pydantic-settings defaults). See `.env.example` at
the repository root for the variables a deployment must set.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    worker_id: str = "worker-1"
    data_root: Path = Path("/data")
    database_url: str = "postgresql://media:media@localhost:5432/media"
    torrent_backend: str = "fake"
    lease_seconds: int = Field(default=60, gt=0)
    stream_token_secret: str = "change-me-in-any-real-deployment"
    max_download_rate: int = Field(default=0, ge=0)

    @field_validator("torrent_backend")
    @classmethod
    def _validate_backend(cls, value: str) -> str:
        allowed = {"fake", "libtorrent"}
        if value not in allowed:
            raise ValueError(f"TORRENT_BACKEND must be one of {sorted(allowed)}, got {value!r}")
        return value

    @property
    def payloads_dir(self) -> Path:
        return self.data_root / "payloads"

    @property
    def resume_dir(self) -> Path:
        return self.data_root / "resume"

    @property
    def temporary_dir(self) -> Path:
        return self.data_root / "temporary"

    def ensure_layout(self) -> None:
        """Create the hot-tier directory layout. See SYSTEM_DESIGN.md section 13.1."""
        for directory in (self.payloads_dir, self.resume_dir, self.temporary_dir):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
