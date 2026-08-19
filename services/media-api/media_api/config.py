"""Runtime configuration for the media API.

Values are read from the environment (or a local `.env` file); nothing here
is hardcoded for a specific deployment. See `.env.example` at the repo root
for the full variable list.
"""

from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    tmdb_bearer_token: str = Field(
        validation_alias=AliasChoices("TMDB_BEARER_TOKEN", "TMDB_API_READ_TOKEN"),
    )
    """TMDB calls this an "API Read Access Token" in its own UI, so accept that
    name too rather than failing on a plausible spelling."""
    search_api_url: str
    worker_base_url: str
    cdn_base_url: str | None = None
    """Signed-delivery origin for completed assets.

    Completed assets must be served from object storage through the CDN, never
    proxied through an application server or a torrent worker (SYSTEM_DESIGN.md
    section 21). Unset in the local stack, where no S3 tier exists yet; see the
    fallback in playback._render.
    """

    stream_token_secret: str
    playback_ttl_seconds: int = 14400
    tmdb_image_base: str = "https://image.tmdb.org/t/p/w500"


def get_settings() -> Settings:
    return Settings()
