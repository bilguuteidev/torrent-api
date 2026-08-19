"""HTTP client for the internal search API.

The search API is only reachable on the private service network. It is the
only place `ReleaseCandidate.magnet_url` and `.info_hash` legitimately exist
outside the worker; the media API reads them just long enough to build one
`WorkerCommand` and never forwards them to a browser.
"""

from __future__ import annotations

from typing import Protocol

import httpx
from media_contracts import SearchRequest, SearchResponse


class SearchClientError(Exception):
    """Raised when the search API cannot be reached or returns an error."""


class SearchClient(Protocol):
    async def search(self, request: SearchRequest) -> SearchResponse: ...


class SearchApiClient:
    """Real `SearchClient` backed by `POST {base_url}/v1/search`."""

    def __init__(
        self,
        base_url: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, request: SearchRequest) -> SearchResponse:
        try:
            response = await self._client.post(
                f"{self._base_url}/v1/search",
                json=request.model_dump(mode="json"),
            )
        except httpx.HTTPError as exc:
            raise SearchClientError("search API request failed") from exc
        if response.is_error:
            raise SearchClientError(f"search API returned {response.status_code}")
        return SearchResponse.model_validate(response.json())


class FakeSearchClient:
    """In-memory `SearchClient` for tests. Never touches the network."""

    def __init__(self) -> None:
        self.calls: list[SearchRequest] = []
        self.responses: dict[str, SearchResponse] = {}
        self.default_response: SearchResponse | None = None
        self.error: Exception | None = None

    async def search(self, request: SearchRequest) -> SearchResponse:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        if request.query in self.responses:
            return self.responses[request.query]
        if self.default_response is not None:
            return self.default_response
        return SearchResponse(query=request.query, candidates=[])
