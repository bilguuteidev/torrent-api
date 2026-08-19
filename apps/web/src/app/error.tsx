"use client";

/**
 * Route-level error boundary. The message is deliberately about the platform,
 * not the browser: the failures that reach here are "media-api is not running"
 * and "the catalog upstream is down", and a viewer can tell those apart from a
 * missing title.
 */

import { useEffect } from "react";

export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Server-side details are already redacted by the time they reach the
    // client; log what remains so a developer sees it in the console.
    console.error("[web] route error", error);
  }, [error]);

  return (
    <div className="mx-auto max-w-lg space-y-5 py-16 text-center">
      <p className="eyebrow text-alert">Something broke</p>
      <h1 className="text-3xl">The catalog is not answering</h1>
      <p className="leading-relaxed text-mute">
        This page could not be built because the media API or its upstream metadata provider did
        not respond. Nothing is wrong with your browser.
      </p>
      <div className="flex justify-center gap-3">
        <button
          type="button"
          onClick={reset}
          className="rounded-full bg-lamp px-6 py-2.5 text-sm font-semibold text-void transition-colors duration-200 hover:bg-lamp-dim"
        >
          Try again
        </button>
        <a
          href="/"
          className="rounded-full border border-line px-6 py-2.5 text-sm font-semibold text-soft transition-colors duration-200 hover:border-line-bright hover:text-bright"
        >
          Back to search
        </a>
      </div>
      {error.digest && (
        <p className="font-mono text-xs text-mute">Reference: {error.digest}</p>
      )}
    </div>
  );
}
