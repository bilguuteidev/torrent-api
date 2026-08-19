import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-lg space-y-5 py-16 text-center">
      <p className="eyebrow">404</p>
      <h1 className="text-3xl">Nothing catalogued here</h1>
      <p className="leading-relaxed text-mute">
        The catalog has no movie, series or season under that ID. Titles are identified by their
        TMDB ID, so a mistyped one names nothing.
      </p>
      <Link
        href="/"
        className="inline-block rounded-full bg-lamp px-6 py-2.5 text-sm font-semibold text-void transition-colors duration-200 hover:bg-lamp-dim"
      >
        Back to search
      </Link>
    </div>
  );
}
