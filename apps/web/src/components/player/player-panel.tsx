"use client";

/**
 * The player. One client component, and the only one in the app.
 *
 * Everything around it -- search, detail, seasons -- is server-rendered because
 * it is data with a stable shape and a cache policy. This is not: it is a
 * session with timers, capability negotiation, an origin that can move
 * mid-stream, and no useful pre-rendered first paint. Server rendering it would
 * buy nothing and cost the ability to probe the browser.
 */

import type { Delivery } from "@/lib/contracts";
import { describeCapabilities } from "@/components/player/capabilities";
import { usePlayback, type PlaybackTarget } from "@/components/player/use-playback";
import { ProgressReadout } from "@/components/player/progress-readout";

/** What each delivery means for the viewer, in one line. */
const DELIVERY_NOTE: Record<Delivery, string> = {
  active: "Streaming from the download in progress (byte-exact passthrough).",
  direct: "Streaming the completed file from durable storage.",
  remux: "Streaming a repackaged copy — same video and audio, new container.",
  transcode: "Streaming a re-encoded copy because the original codec is unsupported here.",
};

const DELIVERY_LABEL: Record<Delivery, string> = {
  active: "Active",
  direct: "Direct",
  remux: "Remux",
  transcode: "Transcode",
};

export function PlayerPanel({
  target,
  label,
  autoStart = false,
}: {
  target: PlaybackTarget;
  /** Human-readable name of what is being played, for labels and headings. */
  label: string;
  autoStart?: boolean;
}) {
  const { view, videoRef, start, reset, onStreamError } = usePlayback(target, { autoStart });

  const busy = view.phase === "requesting" || view.phase === "created" || view.phase === "buffering";
  const finished = view.phase === "ended" || view.phase === "expired" || view.phase === "failed";

  return (
    <section aria-labelledby="player-heading" className="panel overflow-hidden">
      <h2 id="player-heading" className="sr-only">
        Playback — {label}
      </h2>

      <div className="relative aspect-video w-full bg-void">
        {/*
          The element stays mounted for the whole session so the state machine
          can swap `src` in place on a delivery change without losing position.
          The browser issues its own Range requests against whatever URL is
          attached; we never fetch byte ranges ourselves.
        */}
        <video
          ref={videoRef}
          controls
          playsInline
          preload="metadata"
          onError={onStreamError}
          aria-label={`Video player — ${label}`}
          className={`h-full w-full bg-void ${view.streaming ? "" : "invisible"}`}
        />

        {!view.streaming && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-5 px-6 text-center">
            {view.phase === "idle" ? (
              <>
                <p className="max-w-sm text-sm leading-relaxed text-mute">
                  Playback probes this browser&rsquo;s codec support, then asks the platform for a
                  source it can actually play.
                </p>
                <button
                  type="button"
                  onClick={start}
                  className="rounded-full bg-lamp px-7 py-3 text-sm font-semibold text-void transition-transform duration-200 ease-(--ease-out-soft) hover:bg-lamp-dim hover:scale-[1.03]"
                >
                  Play {label}
                </button>
              </>
            ) : (
              <>
                {busy && (
                  <span
                    aria-hidden="true"
                    className="h-8 w-8 animate-spin rounded-full border-2 border-line border-t-lamp"
                  />
                )}
                <p className={`max-w-md text-sm leading-relaxed ${view.isError ? "text-alert" : "text-soft"}`}>
                  {view.message}
                </p>
                {finished && (
                  <button
                    type="button"
                    onClick={start}
                    className="rounded-full border border-lamp/60 px-6 py-2.5 text-sm font-semibold text-lamp transition-colors duration-200 hover:bg-lamp-wash"
                  >
                    Try again
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>

      <div className="space-y-4 border-t border-line p-5">
        {/*
          One live region for the whole session. Assistive technology hears
          every transition -- buffering, playing, delivery changed, expired --
          without the message being duplicated on screen.
        */}
        <p
          role="status"
          aria-live="polite"
          className={`text-sm leading-relaxed ${view.isError ? "text-alert" : "text-soft"}`}
        >
          {view.phase === "idle" ? "Ready to play." : view.message}
        </p>

        {view.progress && (view.phase === "buffering" || view.phase === "playing" || view.phase === "created") && (
          <ProgressReadout progress={view.progress} />
        )}

        {(view.delivery || view.capabilities) && (
          <dl className="grid gap-x-6 gap-y-3 border-t border-line pt-4 text-xs sm:grid-cols-2">
            {view.delivery && (
              <div className="space-y-1">
                <dt className="eyebrow">Delivery</dt>
                <dd className="text-soft">
                  <span className="font-semibold text-lamp">{DELIVERY_LABEL[view.delivery]}</span>{" "}
                  — {DELIVERY_NOTE[view.delivery]}
                  {view.deliveryChanges > 0 && (
                    <>
                      {" "}
                      <span className="text-mute">
                        (source switched {view.deliveryChanges}{" "}
                        {view.deliveryChanges === 1 ? "time" : "times"} this session)
                      </span>
                    </>
                  )}
                </dd>
              </div>
            )}
            {view.capabilities && (
              <div className="space-y-1">
                <dt className="eyebrow">Reported to the ranker</dt>
                <dd className="font-mono leading-relaxed break-words text-mute">
                  {describeCapabilities(view.capabilities)}
                </dd>
              </div>
            )}
          </dl>
        )}

        {view.phase !== "idle" && (
          <div className="flex flex-wrap gap-3 border-t border-line pt-4">
            <button
              type="button"
              onClick={reset}
              className="rounded-md border border-line px-4 py-2 text-xs font-semibold text-soft transition-colors duration-200 hover:border-line-bright hover:text-bright"
            >
              End playback
            </button>
            {view.expiresAt && (
              <p className="self-center text-xs text-mute">
                Session expires{" "}
                <time dateTime={view.expiresAt}>
                  {new Date(view.expiresAt).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
