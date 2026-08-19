import type { Metadata, Viewport } from "next";
import Link from "next/link";

import { TMDB_ATTRIBUTION } from "@/lib/contracts";
import { SearchForm } from "@/components/search-form";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Reel — authorized media, streamed while it downloads",
    template: "%s — Reel",
  },
  description:
    "Search TMDB metadata and watch authorized, openly licensed titles. Playback begins as soon as enough of the source exists.",
  applicationName: "Reel",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#08080a",
  colorScheme: "dark",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="flex min-h-dvh flex-col antialiased">
        <a href="#main" className="skip-link">
          Skip to main content
        </a>

        <header className="rule border-t-0 border-b border-b-line/80 bg-ink/70 backdrop-blur">
          <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-5 py-5 sm:flex-row sm:items-center sm:gap-8 sm:px-8">
            <Link
              href="/"
              className="group flex shrink-0 items-baseline gap-2.5 rounded-sm"
              aria-label="Reel — go to search"
            >
              <span
                aria-hidden="true"
                className="h-2.5 w-2.5 rounded-full bg-lamp shadow-[0_0_18px_2px] shadow-lamp/40 transition-transform duration-300 ease-(--ease-out-soft) group-hover:scale-125"
              />
              <span className="font-display text-2xl leading-none tracking-tight text-bright">
                Reel
              </span>
            </Link>

            <div className="sm:ml-auto sm:w-full sm:max-w-md">
              <SearchForm compact />
            </div>
          </div>
        </header>

        <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-5 py-10 sm:px-8 sm:py-14">
          {children}
        </main>

        <footer className="rule mt-auto bg-ink/60">
          <div className="mx-auto flex w-full max-w-6xl flex-col gap-2 px-5 py-8 sm:px-8">
            {/* Required by the TMDB terms of use. Never conditionally rendered. */}
            <p className="text-xs leading-relaxed text-mute">{TMDB_ATTRIBUTION}</p>
            <p className="text-xs leading-relaxed text-mute">
              For public-domain, openly licensed, or otherwise authorized content only.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
