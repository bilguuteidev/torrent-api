/** Shown while a server component's catalog fetch is in flight. */
export default function Loading() {
  return (
    <div className="space-y-6 py-4" aria-busy="true" aria-live="polite">
      <p className="sr-only">Loading catalog data…</p>
      <div aria-hidden="true" className="space-y-6">
        <div className="h-10 w-2/3 max-w-md rounded bg-raised" />
        <div className="h-4 w-full max-w-xl rounded bg-raised" />
        <div className="h-4 w-3/4 max-w-lg rounded bg-raised" />
      </div>
    </div>
  );
}
