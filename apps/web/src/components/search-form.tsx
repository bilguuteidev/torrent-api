"use client";

/**
 * The only interactive part of the catalog: a form that navigates to `/?q=…`.
 *
 * It is a client component purely so a pending state can be shown while the
 * server re-renders with results. The search itself still runs on the server,
 * which is what keeps the TMDB token out of the browser.
 *
 * `action="/"` with `method="get"` means this degrades to an ordinary form
 * submission without JavaScript; the handler below only upgrades it to a
 * client-side transition.
 */

import { useRouter } from "next/navigation";
import { useTransition } from "react";

export function SearchForm({
  compact = false,
  defaultQuery = "",
}: {
  compact?: boolean;
  defaultQuery?: string;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const inputId = compact ? "search-header" : "search-main";

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    const data = new FormData(event.currentTarget);
    const query = String(data.get("q") ?? "").trim();
    if (!query) return; // Let the browser's own `required` validation speak.
    event.preventDefault();
    startTransition(() => {
      router.push(`/?q=${encodeURIComponent(query)}`);
    });
  }

  return (
    <form action="/" method="get" onSubmit={onSubmit} role="search" className="flex flex-col gap-2">
      <label htmlFor={inputId} className={compact ? "sr-only" : "eyebrow"}>
        Search movies and series
      </label>
      <div className="flex gap-2">
        <input
          id={inputId}
          name="q"
          type="search"
          defaultValue={defaultQuery}
          required
          autoComplete="off"
          placeholder="Sintel, Big Buck Bunny, Night of the Living Dead…"
          className="min-w-0 flex-1 rounded-md border border-line bg-void/60 px-3.5 py-2 text-sm text-bright transition-colors duration-200 placeholder:text-mute/70 hover:border-line-bright focus:border-lamp"
        />
        <button
          type="submit"
          disabled={pending}
          className="shrink-0 rounded-md bg-lamp px-4 py-2 text-sm font-semibold text-void transition-colors duration-200 ease-(--ease-out-soft) hover:bg-lamp-dim disabled:cursor-progress disabled:opacity-70"
        >
          {pending ? "Searching…" : "Search"}
        </button>
      </div>
    </form>
  );
}
