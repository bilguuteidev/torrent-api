/**
 * Season detail, and the entry point for episode playback.
 *
 * The episode list stays server-rendered; only the player is a client
 * component. Which episode to play is expressed in the URL (`?play=5`) rather
 * than in client state, so an episode is linkable, survives a reload, and the
 * surrounding metadata is still delivered as HTML.
 */

import type { Metadata } from "next";
import Link from "next/link";

import { Notice } from "@/components/notice";
import { PlayerPanel } from "@/components/player/player-panel";
import { Poster } from "@/components/poster";
import { getSeason, getSeries } from "@/lib/media-api";
import { formatAirDate, formatEpisodeCode, formatRuntime, metaLine } from "@/lib/format";
import { parseEpisodeParam, parseSeasonNumber, parseTmdbId } from "@/lib/params";

// Next requires a literal here, so this cannot reference
// DETAIL_REVALIDATE_SECONDS directly. 86400 seconds = 24 hours, matching
// the media API's own DEFAULT_DETAIL_TTL.
export const revalidate = 86400;

interface SeasonPageProps {
  params: Promise<{ tmdbId: string; season: string }>;
  searchParams: Promise<{ play?: string | string[] }>;
}

function seasonLabel(season: number): string {
  return season === 0 ? "Specials" : `Season ${season}`;
}

export async function generateMetadata({ params }: SeasonPageProps): Promise<Metadata> {
  const { tmdbId: rawId, season: rawSeason } = await params;
  const tmdbId = parseTmdbId(rawId);
  const seasonNumber = parseSeasonNumber(rawSeason);
  const [series, season] = await Promise.all([
    getSeries(tmdbId),
    getSeason(tmdbId, seasonNumber),
  ]);
  return {
    title: `${series.title} — ${seasonLabel(seasonNumber)}`,
    description: season.overview ?? series.overview ?? undefined,
  };
}

export default async function SeasonPage({ params, searchParams }: SeasonPageProps) {
  const { tmdbId: rawId, season: rawSeason } = await params;
  const tmdbId = parseTmdbId(rawId);
  const seasonNumber = parseSeasonNumber(rawSeason);
  const requestedEpisode = parseEpisodeParam((await searchParams).play);

  const [series, season] = await Promise.all([
    getSeries(tmdbId),
    getSeason(tmdbId, seasonNumber),
  ]);

  const selected =
    requestedEpisode === null
      ? null
      : (season.episodes.find((episode) => episode.episode_number === requestedEpisode) ?? null);

  return (
    <div className="space-y-10">
      <nav aria-label="Breadcrumb" className="text-xs">
        <ol className="flex flex-wrap items-center gap-2 text-mute">
          <li>
            <Link href="/" className="hover:text-lamp">
              Search
            </Link>
          </li>
          <li aria-hidden="true">/</li>
          <li>
            <Link href={`/series/${series.tmdb_id}`} className="hover:text-lamp">
              {series.title}
            </Link>
          </li>
          <li aria-hidden="true">/</li>
          <li aria-current="page" className="text-soft">
            {seasonLabel(seasonNumber)}
          </li>
        </ol>
      </nav>

      <header className="grid gap-6 sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)] sm:gap-8">
        <Poster
          url={season.poster_url ?? series.poster_url}
          alt={`${series.title} ${seasonLabel(seasonNumber)}`}
          sizes="(max-width: 640px) 40vw, 9rem"
          priority
          className="aspect-2/3 w-32 sm:w-full"
        />
        <div className="space-y-3">
          <p className="eyebrow">{series.title}</p>
          <h1 className="text-3xl leading-tight sm:text-4xl">
            {season.title || seasonLabel(seasonNumber)}
          </h1>
          <p className="text-sm text-soft">
            {season.episodes.length} episode{season.episodes.length === 1 ? "" : "s"}
          </p>
          {season.overview && (
            <p className="max-w-prose text-sm leading-relaxed text-mute">{season.overview}</p>
          )}
        </div>
      </header>

      {requestedEpisode !== null && !selected && (
        <Notice tone="warn" title="Episode not in this season">
          Episode {requestedEpisode} is not listed under {seasonLabel(seasonNumber)}. Pick one from
          the list below.
        </Notice>
      )}

      {selected && (
        <PlayerPanel
          /* Re-keyed per episode so switching episodes tears the old session
             down -- including its DELETE -- instead of reusing its state. */
          key={`${tmdbId}-${seasonNumber}-${selected.episode_number}`}
          target={{
            media_type: "episode",
            tmdb_id: series.tmdb_id,
            season: seasonNumber,
            episode: selected.episode_number,
          }}
          label={`${formatEpisodeCode(seasonNumber, selected.episode_number)} — ${selected.title}`}
          autoStart
        />
      )}

      <section aria-labelledby="episodes-heading" className="rule space-y-4 pt-10">
        <h2 id="episodes-heading" className="text-2xl">
          Episodes
        </h2>

        {season.episodes.length === 0 ? (
          <Notice tone="warn" title="No episodes">
            The catalog has no episodes listed for this season, so there is nothing to play.
          </Notice>
        ) : (
          <ul className="divide-y divide-line">
            {season.episodes.map((episode) => {
              const isSelected = selected?.episode_number === episode.episode_number;
              return (
                <li key={episode.episode_number}>
                  <Link
                    href={`/series/${series.tmdb_id}/season/${seasonNumber}?play=${episode.episode_number}`}
                    aria-current={isSelected ? "true" : undefined}
                    className={`group flex gap-4 py-4 transition-colors duration-200 sm:gap-5 ${
                      isSelected ? "text-bright" : ""
                    }`}
                  >
                    <Poster
                      url={episode.still_url}
                      alt={`${episode.title} still`}
                      sizes="(max-width: 640px) 30vw, 10rem"
                      className={`aspect-video w-28 shrink-0 sm:w-40 ${
                        isSelected ? "border-lamp/60" : "group-hover:border-lamp/60"
                      }`}
                    />
                    <div className="min-w-0 space-y-1.5">
                      <p className="flex flex-wrap items-baseline gap-x-2.5">
                        <span className="font-mono text-xs text-lamp-dim">
                          {formatEpisodeCode(seasonNumber, episode.episode_number)}
                        </span>
                        <span className="text-base text-bright group-hover:text-lamp">
                          {episode.title}
                        </span>
                        {isSelected && <span className="eyebrow text-lamp">Now selected</span>}
                      </p>
                      <p className="text-xs text-mute">
                        {metaLine(
                          formatAirDate(episode.air_date),
                          formatRuntime(episode.runtime_minutes),
                        ) || "Air date unknown"}
                      </p>
                      {episode.overview && (
                        <p className="line-clamp-2 max-w-prose text-sm leading-relaxed text-mute">
                          {episode.overview}
                        </p>
                      )}
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
