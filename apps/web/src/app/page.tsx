/**
 * Search. A server component: the query goes to media-api from inside the
 * compose network, TMDB credentials never leave that network, and the results
 * arrive as HTML rather than as a loading spinner the browser has to fill in.
 */

import type { Metadata } from "next";
import { Suspense } from "react";

import { CatalogGrid } from "@/components/catalog-grid";
import { Notice } from "@/components/notice";
import { SearchForm } from "@/components/search-form";
import { MediaApiError, SEARCH_REVALIDATE_SECONDS, searchCatalog } from "@/lib/media-api";

export const metadata: Metadata = {
  title: "Search",
};

interface HomeProps {
  searchParams: Promise<{ q?: string | string[] }>;
}

function firstValue(value: string | string[] | undefined): string {
  if (Array.isArray(value)) return value[0] ?? "";
  return value ?? "";
}

export default async function Home({ searchParams }: HomeProps) {
  const query = firstValue((await searchParams).q).trim();

  return (
    <div className="space-y-10">
      <section className="max-w-2xl space-y-4">
        <p className="eyebrow">Authorized content only</p>
        <h1 className="text-4xl leading-[1.1] sm:text-5xl">
          Find a title. Watch it while it arrives.
        </h1>
        <p className="text-base leading-relaxed text-mute">
          Metadata comes from TMDB. Playback starts as soon as enough of a compatible source
          exists — you do not wait for a complete download unless the release needs one.
        </p>
        <div className="max-w-lg pt-2">
          <SearchForm defaultQuery={query} />
        </div>
      </section>

      <div className="rule pt-10">
        {query ? (
          <Suspense key={query} fallback={<ResultsSkeleton />}>
            <Results query={query} />
          </Suspense>
        ) : (
          <Notice title="Start here">
            Search for a public-domain or openly licensed title — <em>Sintel</em>,{" "}
            <em>Big Buck Bunny</em> and <em>Night of the Living Dead</em> are good first queries.
          </Notice>
        )}
      </div>
    </div>
  );
}

async function Results({ query }: { query: string }) {
  try {
    const response = await searchCatalog(query);

    if (response.results.length === 0) {
      return (
        <Notice tone="warn" title="No matches">
          Nothing in the catalog matches <strong className="text-bright">{query}</strong>. Try a
          different spelling, or the original-language title.
        </Notice>
      );
    }

    return (
      <section aria-labelledby="results-heading" className="space-y-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h2 id="results-heading" className="text-2xl">
            {response.results.length} result{response.results.length === 1 ? "" : "s"} for{" "}
            <span className="text-lamp">{response.query}</span>
          </h2>
          <p className="text-xs text-mute">
            Cached for {Math.round(SEARCH_REVALIDATE_SECONDS / 60)} minutes
          </p>
        </div>
        <CatalogGrid items={response.results} />
        {/* The attribution string travels with the response, per TMDB's terms. */}
        <p className="text-xs text-mute">{response.attribution}</p>
      </section>
    );
  } catch (error) {
    if (error instanceof MediaApiError) {
      return (
        <Notice tone="error" title="Search unavailable">
          {error.status === 502
            ? "The catalog upstream (TMDB) is not responding. Search should recover shortly."
            : error.message}
        </Notice>
      );
    }
    throw error;
  }
}

function ResultsSkeleton() {
  return (
    <div className="space-y-6" aria-hidden="true">
      <div className="h-8 w-64 rounded bg-raised" />
      <ul className="grid grid-cols-2 gap-x-5 gap-y-8 sm:grid-cols-3 lg:grid-cols-5">
        {Array.from({ length: 10 }, (_, index) => (
          <li key={index} className="space-y-3">
            <div className="aspect-2/3 w-full rounded-lg bg-raised" />
            <div className="h-4 w-3/4 rounded bg-raised" />
            <div className="h-3 w-1/2 rounded bg-raised" />
          </li>
        ))}
      </ul>
    </div>
  );
}
