/**
 * Movie detail. Server component, revalidated on the same 24-hour cadence the
 * media API caches detail metadata on -- fetching more often than the origin's
 * own TTL just re-reads the same cached bytes.
 */

import type { Metadata } from "next";

import { Backdrop } from "@/components/backdrop";
import { Poster } from "@/components/poster";
import { PlayerPanel } from "@/components/player/player-panel";
import { getMovie } from "@/lib/media-api";
import { formatRuntime, formatScore, metaLine } from "@/lib/format";
import { parseTmdbId } from "@/lib/params";

// Next requires a literal here, so this cannot reference
// DETAIL_REVALIDATE_SECONDS directly. 86400 seconds = 24 hours, matching
// the media API's own DEFAULT_DETAIL_TTL.
export const revalidate = 86400;

interface MoviePageProps {
  params: Promise<{ tmdbId: string }>;
}

export async function generateMetadata({ params }: MoviePageProps): Promise<Metadata> {
  const movie = await getMovie(parseTmdbId((await params).tmdbId));
  return {
    title: metaLine(movie.title, movie.release_year ? String(movie.release_year) : null),
    description: movie.overview ?? undefined,
    openGraph: {
      title: movie.title,
      description: movie.overview ?? undefined,
      images: movie.backdrop_url ? [movie.backdrop_url] : undefined,
      type: "video.movie",
    },
  };
}

export default async function MoviePage({ params }: MoviePageProps) {
  const tmdbId = parseTmdbId((await params).tmdbId);
  const movie = await getMovie(tmdbId);

  const meta = metaLine(
    movie.release_year ? String(movie.release_year) : null,
    formatRuntime(movie.runtime_minutes),
    formatScore(movie.vote_average),
  );

  return (
    <div className="relative">
      <Backdrop url={movie.backdrop_url} />

      <div className="grid gap-8 lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)] lg:gap-12">
        <Poster
          url={movie.poster_url}
          alt={`${movie.title}${movie.release_year ? ` (${movie.release_year})` : ""}`}
          sizes="(max-width: 1024px) 45vw, 15rem"
          priority
          className="aspect-2/3 w-40 sm:w-52 lg:w-full"
        />

        <div className="space-y-6">
          <header className="space-y-3">
            <p className="eyebrow">Film</p>
            <h1 className="text-4xl leading-[1.1] sm:text-5xl">{movie.title}</h1>
            {movie.original_title && movie.original_title !== movie.title && (
              <p className="font-display text-lg text-mute">{movie.original_title}</p>
            )}
            {meta && <p className="text-sm text-soft">{meta}</p>}
          </header>

          {movie.genres.length > 0 && (
            <ul aria-label="Genres" className="flex flex-wrap gap-2">
              {movie.genres.map((genre) => (
                <li
                  key={genre}
                  className="rounded-full border border-line px-3 py-1 text-xs text-mute"
                >
                  {genre}
                </li>
              ))}
            </ul>
          )}

          {movie.overview && (
            <p className="max-w-prose leading-relaxed text-soft">{movie.overview}</p>
          )}
        </div>
      </div>

      <div className="mt-12">
        <PlayerPanel target={{ media_type: "movie", tmdb_id: movie.tmdb_id }} label={movie.title} />
      </div>
    </div>
  );
}
