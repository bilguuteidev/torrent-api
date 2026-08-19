"use client";

/**
 * The playback state machine, ported from `apps/player/app.js`.
 *
 * The shape is deliberately imperative rather than a web of `useEffect`s. A
 * playback is one long-lived run with its own timers, its own abort signal and
 * its own idea of which URL is currently attached to the `<video>` element;
 * modelling that as derived state means fighting React to express "poll until
 * the status changes, then swap the source in place without losing the
 * position". So a run lives in a ref, React owns only what is rendered, and
 * every callback re-checks `run.cancelled` after each await.
 *
 * The sequence:
 *
 *   POST /v1/playbacks              -> playback_id
 *   GET  /v1/playbacks/{id}         -> poll while created | buffering
 *   <video>.src = stream_url        -> once one appears
 *   POST /v1/playbacks/{id}/heartbeat with current_offset, while playing
 *   DELETE /v1/playbacks/{id}       -> on unmount
 *
 * The one rule that is easy to get wrong: **delivery can change mid-session.**
 * A playback that starts as `active` (byte-exact passthrough from the torrent
 * worker) may be superseded by a `remux` delivery once the asset completes, and
 * a `remux` origin has no relationship between client byte offsets and torrent
 * piece indexes (SYSTEM_DESIGN.md section 15). So the first `stream_url` is
 * never assumed to stay valid: both the live monitor and the `<video>` error
 * handler re-read the playback and swap the source at the current position.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import type {
  AssetProgress,
  ClientCapabilities,
  CreatePlaybackRequest,
  Delivery,
  MediaType,
  PlaybackResponse,
} from "@/lib/contracts";
import { probeClientCapabilities } from "@/components/player/capabilities";
import {
  createPlayback,
  deletePlayback,
  describePlaybackError,
  readPlayback,
  sendHeartbeat,
} from "@/components/player/playback-client";

const POLL_BASE_MS = 2000;
const POLL_MAX_MS = 15000;
const POLL_MAX_FAILURES = 6;
const LIVE_MONITOR_INTERVAL_MS = 10000;

/** What to play. The capabilities are probed here, not supplied by the caller. */
export interface PlaybackTarget {
  media_type: MediaType;
  tmdb_id: number;
  season?: number;
  episode?: number;
}

export type PlaybackPhase =
  | "idle"
  | "requesting"
  | "created"
  | "buffering"
  | "playing"
  | "ended"
  | "expired"
  | "failed";

export interface PlaybackView {
  phase: PlaybackPhase;
  message: string;
  isError: boolean;
  progress: AssetProgress | null;
  delivery: Delivery | null;
  /** True once a stream URL has been attached to the video element. */
  streaming: boolean;
  /** How many times the delivery URL has been swapped during this session. */
  deliveryChanges: number;
  expiresAt: string | null;
  capabilities: ClientCapabilities | null;
}

interface Run {
  cancelled: boolean;
  playbackId: string | null;
  pollTimer: number | null;
  monitorTimer: number | null;
  failures: number;
  attachedUrl: string | null;
  delivery: Delivery | null;
  deliveryChanges: number;
  abort: AbortController;
}

const IDLE_VIEW: PlaybackView = {
  phase: "idle",
  message: "",
  isError: false,
  progress: null,
  delivery: null,
  streaming: false,
  deliveryChanges: 0,
  expiresAt: null,
  capabilities: null,
};

/** A terminal status ends the session; nothing more will change server-side. */
function isTerminal(status: PlaybackResponse["status"]): boolean {
  return status === "ended" || status === "expired" || status === "failed";
}

export interface UsePlaybackResult {
  view: PlaybackView;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  start: () => void;
  stop: () => void;
  /** Stop and return the UI to its pre-playback state. */
  reset: () => void;
  /** Wire to the `<video>` element's `onError`. */
  onStreamError: () => void;
}

export function usePlayback(
  target: PlaybackTarget,
  { autoStart = false }: { autoStart?: boolean } = {},
): UsePlaybackResult {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const runRef = useRef<Run | null>(null);
  const [view, setView] = useState<PlaybackView>(IDLE_VIEW);

  const patch = useCallback((next: Partial<PlaybackView>) => {
    setView((current) => ({ ...current, ...next }));
  }, []);

  const clearTimers = useCallback((run: Run) => {
    if (run.pollTimer !== null) {
      window.clearTimeout(run.pollTimer);
      run.pollTimer = null;
    }
    if (run.monitorTimer !== null) {
      window.clearInterval(run.monitorTimer);
      run.monitorTimer = null;
    }
  }, []);

  const detachVideo = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    video.pause();
    video.removeAttribute("src");
    // Force the element to forget the old resource, otherwise a later
    // `src` assignment can be ignored while the previous load is pending.
    video.load();
  }, []);

  const stop = useCallback(() => {
    const run = runRef.current;
    runRef.current = null;
    if (!run) return;
    run.cancelled = true;
    clearTimers(run);
    run.abort.abort();
    if (run.playbackId) deletePlayback(run.playbackId);
    detachVideo();
  }, [clearTimers, detachVideo]);

  /**
   * Point the `<video>` at `stream_url`, preserving the current position.
   *
   * Called both for the first attach and for every mid-session delivery
   * change. The browser issues its own Range requests against the URL; we
   * never fetch byte ranges ourselves.
   */
  const attachStream = useCallback(
    (run: Run, response: PlaybackResponse) => {
      const video = videoRef.current;
      if (!video) return;

      if (!response.stream_url) {
        patch({
          message: "Playback is ready but the media API did not provide a stream URL.",
          isError: true,
        });
        return;
      }
      if (response.stream_url === run.attachedUrl) return; // Already on this delivery.

      const isSwap = run.attachedUrl !== null;
      const resumeAt = video.currentTime || 0;

      run.attachedUrl = response.stream_url;
      run.delivery = response.delivery;
      if (isSwap) run.deliveryChanges += 1;

      const onLoadedMetadata = () => {
        video.removeEventListener("loadedmetadata", onLoadedMetadata);
        // A remux or transcode derivative is an independent Range origin, so
        // the offset is re-seeked by time rather than carried over as bytes.
        if (resumeAt > 0) {
          try {
            video.currentTime = resumeAt;
          } catch {
            // Seeking before the derivative is seekable is not fatal.
          }
        }
      };
      video.addEventListener("loadedmetadata", onLoadedMetadata);

      video.src = response.stream_url;
      void video.play().catch(() => {
        // Autoplay is commonly blocked until the user interacts with the page.
        // The native controls let them press play, so this is not an error.
      });

      patch({
        streaming: true,
        delivery: response.delivery,
        deliveryChanges: run.deliveryChanges,
      });
    },
    [patch],
  );

  // `handleResponse` and `poll` are mutually recursive, so the ref breaks the
  // definition cycle without recreating either callback on every render.
  const handleResponseRef = useRef<(run: Run, response: PlaybackResponse) => void>(() => {});

  const poll = useCallback(
    async (run: Run) => {
      if (run.cancelled || !run.playbackId) return;
      try {
        const response = await readPlayback(run.playbackId, run.abort.signal);
        if (run.cancelled) return;
        run.failures = 0;
        handleResponseRef.current(run, response);
      } catch (error) {
        if (run.cancelled) return;
        if (error instanceof DOMException && error.name === "AbortError") return;
        run.failures += 1;
        if (run.failures >= POLL_MAX_FAILURES) {
          clearTimers(run);
          patch({
            message: `Lost contact with the media API: ${describePlaybackError(error)}`,
            isError: true,
          });
          return;
        }
        patch({ message: "Having trouble reaching the media API — retrying…", isError: true });
        const backoff = Math.min(POLL_MAX_MS, POLL_BASE_MS * 2 ** run.failures);
        run.pollTimer = window.setTimeout(() => void poll(run), backoff);
      }
    },
    [clearTimers, patch],
  );

  /**
   * Once playing, keep the server informed and keep watching for a delivery
   * change. Both halves are best-effort: a failed tick is retried by the next
   * one rather than tearing down a working stream.
   */
  const startMonitor = useCallback(
    (run: Run) => {
      run.monitorTimer = window.setInterval(async () => {
        if (run.cancelled || !run.playbackId) return;
        const video = videoRef.current;

        try {
          await sendHeartbeat(
            run.playbackId,
            {
              current_offset: Math.floor(video?.currentTime ?? 0),
              state: "playing",
            },
            run.abort.signal,
          );
        } catch {
          // Non-fatal. The next tick tries again; the server expires the
          // lease on its own if the heartbeats stop for good.
        }

        if (run.cancelled) return;
        try {
          const response = await readPlayback(run.playbackId, run.abort.signal);
          if (run.cancelled) return;
          handleResponseRef.current(run, response);
        } catch {
          // Transient lookup failure: hold the current stream and retry.
        }
      }, LIVE_MONITOR_INTERVAL_MS);
    },
    [],
  );

  const handleResponse = useCallback(
    (run: Run, response: PlaybackResponse) => {
      // Every status re-arms exactly the timers it needs, so clearing first
      // keeps this idempotent no matter which path called it.
      clearTimers(run);
      patch({
        phase: response.status,
        progress: response.progress,
        expiresAt: response.expires_at,
        delivery: response.delivery ?? run.delivery,
      });

      switch (response.status) {
        case "created":
          patch({ message: response.message ?? "Preparing playback…", isError: false });
          run.pollTimer = window.setTimeout(() => void poll(run), POLL_BASE_MS);
          break;

        case "buffering":
          patch({
            message:
              response.message ??
              "Buffering — locating a compatible source and downloading enough of it to start.",
            isError: false,
          });
          // If a source is already attached, leave it playing; the asset is
          // simply still filling in behind the playhead.
          if (response.stream_url && response.progress.playable) attachStream(run, response);
          run.pollTimer = window.setTimeout(() => void poll(run), POLL_BASE_MS);
          break;

        case "playing":
          patch({ message: response.message ?? "Playing.", isError: false });
          attachStream(run, response);
          startMonitor(run);
          break;

        case "ended":
          patch({ message: "Playback ended.", isError: false });
          break;

        case "expired":
          patch({
            message: "This playback session expired. Start it again to get a fresh stream.",
            isError: true,
          });
          break;

        case "failed":
          patch({
            message:
              response.message ??
              "Playback failed. No compatible source could be prepared — there may be no candidate releases, no peers, or no codec this browser supports.",
            isError: true,
          });
          break;
      }
    },
    [attachStream, clearTimers, patch, poll, startMonitor],
  );

  handleResponseRef.current = handleResponse;

  const start = useCallback(() => {
    stop();

    const run: Run = {
      cancelled: false,
      playbackId: null,
      pollTimer: null,
      monitorTimer: null,
      failures: 0,
      attachedUrl: null,
      delivery: null,
      deliveryChanges: 0,
      abort: new AbortController(),
    };
    runRef.current = run;

    setView({
      ...IDLE_VIEW,
      phase: "requesting",
      message: "Probing this browser's codec support and requesting playback…",
    });

    void (async () => {
      let capabilities: ClientCapabilities;
      try {
        capabilities = probeClientCapabilities();
      } catch (error) {
        if (run.cancelled) return;
        patch({
          phase: "failed",
          message: `Could not determine this browser's playback capabilities: ${
            error instanceof Error ? error.message : String(error)
          }`,
          isError: true,
        });
        return;
      }
      if (run.cancelled) return;
      patch({ capabilities });

      const body: CreatePlaybackRequest = {
        media_type: target.media_type,
        tmdb_id: target.tmdb_id,
        ...(target.season !== undefined ? { season: target.season } : {}),
        ...(target.episode !== undefined ? { episode: target.episode } : {}),
        client_capabilities: capabilities,
      };

      try {
        const response = await createPlayback(body, run.abort.signal);
        if (run.cancelled) {
          // Unmounted while the request was in flight: release the lease.
          deletePlayback(response.playback_id);
          return;
        }
        run.playbackId = response.playback_id;
        handleResponseRef.current(run, response);
      } catch (error) {
        if (run.cancelled) return;
        if (error instanceof DOMException && error.name === "AbortError") return;
        patch({ phase: "failed", message: describePlaybackError(error), isError: true });
      }
    })();
  }, [patch, stop, target.episode, target.media_type, target.season, target.tmdb_id]);

  /**
   * A stream error is the other signal that delivery may have moved. The old
   * URL fails closed when a lease migrates to a different worker, so re-read
   * the playback before concluding anything is actually broken.
   */
  const onStreamError = useCallback(() => {
    const run = runRef.current;
    // An error on an element with nothing attached is the detach itself.
    if (!run || !run.attachedUrl || !run.playbackId) return;

    patch({ message: "Stream error — checking for an updated source…", isError: true });

    void (async () => {
      try {
        const response = await readPlayback(run.playbackId!, run.abort.signal);
        if (run.cancelled) return;
        if (isTerminal(response.status)) {
          handleResponseRef.current(run, response);
          return;
        }
        if (response.stream_url && response.stream_url !== run.attachedUrl) {
          patch({ message: "Delivery changed — switching to the updated source…", isError: false });
          attachStream(run, response);
          return;
        }
        patch({
          message:
            "The stream is currently unavailable. It may recover if peers are scarce, or the selected release may not be playable in this browser.",
          isError: true,
        });
      } catch (error) {
        if (run.cancelled) return;
        if (error instanceof DOMException && error.name === "AbortError") return;
        patch({
          message: `Stream error, and the media API is unreachable: ${describePlaybackError(error)}`,
          isError: true,
        });
      }
    })();
  }, [attachStream, patch]);

  // Auto-start when the caller navigated here explicitly to play something.
  useEffect(() => {
    if (autoStart) start();
    // `stop` on cleanup is what guarantees the DELETE: unmount, navigation
    // away, and React's development-mode double-invoke all go through here.
    return () => stop();
  }, [autoStart, start, stop]);

  // A backstop for tab close and reload, where unmount cleanup does not run.
  useEffect(() => {
    const onPageHide = () => stop();
    window.addEventListener("pagehide", onPageHide);
    return () => window.removeEventListener("pagehide", onPageHide);
  }, [stop]);

  const reset = useCallback(() => {
    stop();
    setView(IDLE_VIEW);
  }, [stop]);

  return { view, videoRef, start, stop, reset, onStreamError };
}
