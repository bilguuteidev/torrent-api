/**
 * Server-side media API client.
 *
 * Everything in this module runs on the server only. That is the whole reason
 * this app is Next.js rather than another static bundle: the catalog is
 * TMDB-backed, and fetching it here means the TMDB bearer token stays inside
 * media-api's process and its network, the browser never sees an API origin it
 * could be pointed at, and the catalog pages are real HTML on first paint.
 *
 * Cache policy mirrors the server's own, from
 * `services/media-api/media_api/catalog.py`:
 *
 *   DEFAULT_SEARCH_TTL = 15 minutes
 *   DEFAULT_DETAIL_TTL = 24 hours
 *
 * There is no point revalidating faster than the origin's own cache turns
 * over: a shorter TTL here just re-fetches the same cached bytes. Revalidation
 * is expressed with `next.revalidate` (stable in Next 15) rather than
 * `cacheLife`, which requires the experimental `dynamicIO` flag on this
 * release; the semantics we need — per-fetch TTL plus tags for invalidation —
 * are the same either way.
 */

import { notFound } from "next/navigation";

import type {
  CatalogSearchResponse,
  MovieDetail,
  SeasonDetail,
  SeriesDetail,
} from "@/lib/contracts";

/** Seconds. Matches `DEFAULT_SEARCH_TTL`. */
export const SEARCH_REVALIDATE_SECONDS = 15 * 60;
/** Seconds. Matches `DEFAULT_DETAIL_TTL`. */
export const DETAIL_REVALIDATE_SECONDS = 24 * 60 * 60;

/**
 * Server-side base URL. Defaults to the compose service name because server
 * components call media-api over the compose network. The browser cannot
 * resolve `media-api`, which is why the client half of the app uses a separate
 * `NEXT_PUBLIC_MEDIA_API_URL` instead of this value.
 */
function serverBaseUrl(): string {
  return (process.env.MEDIA_API_URL ?? "http://media-api:8000").replace(/\/+$/, "");
}

export class MediaApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number, options?: ErrorOptions) {
    super(message, options);
    this.name = "MediaApiError";
    this.status = status;
  }
}

/** True when the catalog is reachable but the upstream (TMDB) is not. */
export function isUpstreamUnavailable(error: unknown): boolean {
  return error instanceof MediaApiError && (error.status === 502 || error.status === 0);
}

interface GetOptions {
  revalidate: number;
  tags: string[];
}

async function getJson<T>(path: string, { revalidate, tags }: GetOptions): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${serverBaseUrl()}${path}`, {
      headers: { Accept: "application/json" },
      next: { revalidate, tags },
    });
  } catch (cause) {
    // Connection refused, DNS failure, timeout: media-api is down or the
    // MEDIA_API_URL is wrong. Status 0 distinguishes it from an HTTP error.
    throw new MediaApiError(
      "The media API could not be reached. Check that the media-api service is running.",
      0,
      { cause },
    );
  }

  if (!response.ok) {
    let detail: string | null = null;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body) {
        const raw = (body as { detail: unknown }).detail;
        if (typeof raw === "string") detail = raw;
      }
    } catch {
      // Non-JSON error body; fall back to the status code below.
    }
    throw new MediaApiError(detail ?? `Request failed (HTTP ${response.status})`, response.status);
  }

  return (await response.json()) as T;
}

/**
 * Translate a 404 from the catalog into Next's not-found rendering. Any other
 * failure keeps propagating so `error.tsx` can distinguish "this title does
 * not exist" from "the catalog is broken".
 */
async function getJsonOr404<T>(path: string, options: GetOptions): Promise<T> {
  try {
    return await getJson<T>(path, options);
  } catch (error) {
    if (error instanceof MediaApiError && error.status === 404) notFound();
    throw error;
  }
}

export function searchCatalog(query: string): Promise<CatalogSearchResponse> {
  return getJson<CatalogSearchResponse>(
    `/v1/catalog/search?query=${encodeURIComponent(query)}`,
    { revalidate: SEARCH_REVALIDATE_SECONDS, tags: ["catalog", "catalog:search"] },
  );
}

export function getMovie(tmdbId: number): Promise<MovieDetail> {
  return getJsonOr404<MovieDetail>(`/v1/catalog/movies/${tmdbId}`, {
    revalidate: DETAIL_REVALIDATE_SECONDS,
    tags: ["catalog", `catalog:movie:${tmdbId}`],
  });
}

export function getSeries(tmdbId: number): Promise<SeriesDetail> {
  return getJsonOr404<SeriesDetail>(`/v1/catalog/series/${tmdbId}`, {
    revalidate: DETAIL_REVALIDATE_SECONDS,
    tags: ["catalog", `catalog:series:${tmdbId}`],
  });
}

export function getSeason(tmdbId: number, season: number): Promise<SeasonDetail> {
  return getJsonOr404<SeasonDetail>(`/v1/catalog/series/${tmdbId}/seasons/${season}`, {
    revalidate: DETAIL_REVALIDATE_SECONDS,
    tags: ["catalog", `catalog:series:${tmdbId}`, `catalog:season:${tmdbId}:${season}`],
  });
}
