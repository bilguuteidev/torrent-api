/** Small formatting helpers shared by the catalog pages and the player. */

export function formatRate(bytesPerSecond: number): string {
  if (!bytesPerSecond) return "0 KB/s";
  const kb = bytesPerSecond / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB/s`;
  return `${(kb / 1024).toFixed(1)} MB/s`;
}

export function formatBytes(bytes: number | null): string | null {
  if (bytes === null || bytes <= 0) return null;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 && unit > 0 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

export function formatRuntime(minutes: number | null): string | null {
  if (!minutes || minutes <= 0) return null;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${rest} min`;
  return rest === 0 ? `${hours} hr` : `${hours} hr ${rest} min`;
}

export function formatAirDate(isoDate: string | null): string | null {
  if (!isoDate) return null;
  // The contract sends a plain `YYYY-MM-DD`; parsing it as UTC avoids the
  // off-by-one day that local-timezone parsing produces west of Greenwich.
  const parsed = new Date(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function formatEpisodeCode(season: number, episode: number): string {
  return `S${String(season).padStart(2, "0")}E${String(episode).padStart(2, "0")}`;
}

export function formatScore(voteAverage: number | null): string | null {
  if (voteAverage === null || voteAverage <= 0) return null;
  return `${voteAverage.toFixed(1)} / 10`;
}

/** Join non-empty metadata fragments with the middot separator used throughout. */
export function metaLine(...parts: (string | null | undefined)[]): string {
  return parts.filter((part): part is string => Boolean(part)).join(" · ");
}
