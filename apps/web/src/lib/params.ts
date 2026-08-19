import { notFound } from "next/navigation";

/**
 * TMDB IDs are the canonical identity for every media item, so a route segment
 * that is not a positive integer does not name anything. Reject it here rather
 * than forwarding a malformed path to the catalog.
 */
export function parseTmdbId(raw: string): number {
  const value = Number(raw);
  if (!Number.isInteger(value) || value <= 0) notFound();
  return value;
}

/** Season 0 is legitimate on TMDB -- it is where specials live. */
export function parseSeasonNumber(raw: string): number {
  const value = Number(raw);
  if (!Number.isInteger(value) || value < 0) notFound();
  return value;
}

/** Episode selection arrives as a search param, so it may be absent or junk. */
export function parseEpisodeParam(raw: string | string[] | undefined): number | null {
  const first = Array.isArray(raw) ? raw[0] : raw;
  if (first === undefined || first === "") return null;
  const value = Number(first);
  return Number.isInteger(value) && value >= 0 ? value : null;
}
