/**
 * Series detail. A series is not playable -- only an episode is -- so this page
 * routes into seasons and never renders a player.
 */

import type { Metadata } from "next";
import Link from "next/link";

import { Backdrop } from "@/components/backdrop";
import { Notice } from "@/components/notice";
import { Poster } from "@/components/poster";
import { getSeries } from "@/lib/media-api";
import { formatScore, metaLine } from "@/lib/format";
import { parseTmdbId } from "@/lib/params";

// Next requires a literal here, so this cannot reference
// DETAIL_REVALIDATE_SECONDS directly. 86400 seconds = 24 hours, matching
// the media API's own DEFAULT_DETAIL_TTL.
export const revalidate = 86400;

interface SeriesPageProps {
  params: Promise<{ tmdbId: string }>;
}

export async function generateMetadata({ params }: SeriesPageProps): Promise<Metadata> {
  const series = await getSeries(parseTmdbId((await params).tmdbId));
  return {
    title: metaLine(series.title, series.release_year ? String(series.release_year) : null),
    description: series.overview ?? undefined,
    openGraph: {
      title: series.title,
      description: series.overview ?? undefined,
      images: series.backdrop_url ? [series.backdrop_url] : undefined,
      type: "video.tv_show",
    },
  };
}

export default async function SeriesPage({ params }: SeriesPageProps) {
  const tmdbId = parseTmdbId((await params).tmdbId);
  const series = await getSeries(tmdbId);

  const meta = metaLine(
    series.release_year ? String(series.release_year) : null,
    series.season_numbers.length > 0
      ? `${series.season_numbers.length} season${series.season_numbers.length === 1 ? "" : "s"}`
      : null,
    formatScore(series.vote_average),
  );

  return (
    <div className="relative">
      <Backdrop url={series.backdrop_url} />

      <div className="grid gap-8 lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)] lg:gap-12">
        <Poster
          url={series.poster_url}
          alt={`${series.title}${series.release_year ? ` (${series.release_year})` : ""}`}
          sizes="(max-width: 1024px) 45vw, 15rem"
          priority
          className="aspect-2/3 w-40 sm:w-52 lg:w-full"
        />

        <div className="space-y-6">
          <header className="space-y-3">
            <p className="eyebrow">Series</p>
            <h1 className="text-4xl leading-[1.1] sm:text-5xl">{series.title}</h1>
            {series.original_title && series.original_title !== series.title && (
              <p className="font-display text-lg text-mute">{series.original_title}</p>
            )}
            {meta && <p className="text-sm text-soft">{meta}</p>}
          </header>

          {series.genres.length > 0 && (
            <ul aria-label="Genres" className="flex flex-wrap gap-2">
              {series.genres.map((genre) => (
                <li
                  key={genre}
                  className="rounded-full border border-line px-3 py-1 text-xs text-mute"
                >
                  {genre}
                </li>
              ))}
            </ul>
          )}

          {series.overview && (
            <p className="max-w-prose leading-relaxed text-soft">{series.overview}</p>
          )}
        </div>
      </div>

      <section aria-labelledby="seasons-heading" className="rule mt-12 space-y-5 pt-10">
        <h2 id="seasons-heading" className="text-2xl">
          Seasons
        </h2>

        {series.season_numbers.length === 0 ? (
          <Notice tone="warn" title="No seasons">
            The catalog has no seasons listed for this series yet, so there is nothing to play.
          </Notice>
        ) : (
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {series.season_numbers.map((season) => (
              <li key={season}>
                <Link
                  href={`/series/${series.tmdb_id}/season/${season}`}
                  className="panel group flex items-center justify-between gap-3 px-4 py-3.5 transition-colors duration-200 ease-(--ease-out-soft) hover:border-lamp/60"
                >
                  <span className="text-sm text-bright group-hover:text-lamp">
                    {season === 0 ? "Specials" : `Season ${season}`}
                  </span>
                  <span
                    aria-hidden="true"
                    className="text-mute transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-lamp"
                  >
                    &rarr;
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
