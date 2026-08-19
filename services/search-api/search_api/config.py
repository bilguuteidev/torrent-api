"""Environment configuration for search-api.

Settings are read once per process (see :func:`get_settings`) and overridden
in tests via FastAPI's dependency override mechanism, never by mutating
process environment mid-test.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    default_min_seeders: int = 5
    """Operational floor for seeder health. The effective minimum seeders for
    a request is ``max(request.min_seeders, default_min_seeders)`` so a
    deployment can enforce a floor even if a caller asks for less."""

    candidate_limit: int = 50
    """How many raw candidates to request from the upstream provider before
    ranking and rejection."""

    upstream_timeout_seconds: float = 30.0
    """Timeout for a single upstream provider search call."""

    exclude_sources: Annotated[frozenset[str], NoDecode] = frozenset()
    """Lower-cased source names to drop before ranking, e.g. sources that are
    unreliable or excluded for policy reasons.

    `NoDecode` is required: without it pydantic-settings JSON-decodes complex
    fields before validators run, so the ordinary empty value `EXCLUDE_SOURCES=`
    raises a parse error instead of meaning "exclude nothing". The validator
    below accepts a comma-separated list."""

    include_links: bool = True
    """Whether responses carry ``magnet_url``/``info_hash``. The media API is
    an internal, trusted caller and needs them; set to false to run the
    service in a mode that only ever returns metadata."""

    @field_validator("exclude_sources", mode="before")
    @classmethod
    def _parse_exclude_sources(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(item.strip().lower() for item in value.split(",") if item.strip())
        if isinstance(value, list | tuple | set | frozenset):
            return frozenset(str(item).strip().lower() for item in value if str(item).strip())
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
