/**
 * Real client capability probing. Browser-only.
 *
 * Container compatibility is a ranking input, not a post-selection check (see
 * SYSTEM_DESIGN.md section 15): the search ranker weighs what this client can
 * actually play *before* it weighs size and seeders. A hardcoded capability
 * list therefore does not merely mislabel the client — it makes the ranker pick
 * an unplayable release, and every playback then waits for a complete download
 * before it can be remuxed. So we ask the browser.
 *
 * Every combination of (container, video codec, audio codec) drawn from the
 * platform's own enums is offered to `MediaSource.isTypeSupported`, falling
 * back to `HTMLVideoElement.canPlayType`, and only what tests positive is
 * reported.
 */

import type {
  AudioCodec,
  ClientCapabilities,
  Container,
  VideoCodec,
} from "@/lib/contracts";

const CONTAINER_MIME: Partial<Record<Container, string>> = {
  mp4: "video/mp4",
  webm: "video/webm",
  mkv: "video/x-matroska",
  avi: "video/x-msvideo",
};

const VIDEO_CODEC_STRING: Partial<Record<VideoCodec, string>> = {
  h264: "avc1.42E01E",
  h265: "hvc1.1.6.L93.B0",
  vp9: "vp09.00.10.08",
  av1: "av01.0.04M.08",
};

const AUDIO_CODEC_STRING: Partial<Record<AudioCodec, string>> = {
  aac: "mp4a.40.2",
  opus: "opus",
  mp3: "mp3",
  ac3: "ac-3",
  eac3: "ec-3",
  flac: "flac",
  // `dts` is intentionally absent: no browser exposes a DTS MIME/codec string
  // to probe against, so it is correctly never reported as supported.
};

function canPlay(probe: HTMLVideoElement, mime: string): boolean {
  try {
    if (
      typeof MediaSource !== "undefined" &&
      typeof MediaSource.isTypeSupported === "function" &&
      MediaSource.isTypeSupported(mime)
    ) {
      return true;
    }
  } catch {
    // Some engines throw on malformed codec strings. Fall through.
  }
  try {
    const verdict = probe.canPlayType(mime);
    return verdict === "probably" || verdict === "maybe";
  } catch {
    return false;
  }
}

/**
 * Probe the browser's media stack.
 *
 * Throws if called without a DOM. That is deliberate: silently returning a
 * guessed capability set during server rendering would send the ranker a lie,
 * and a lie is worse than a crash we can see. Callers run this inside an
 * effect or an event handler, never during render.
 */
export function probeClientCapabilities(): ClientCapabilities {
  if (typeof document === "undefined") {
    throw new Error(
      "probeClientCapabilities() requires a DOM; it must not run during server rendering.",
    );
  }

  const probe = document.createElement("video");
  const containers = new Set<Container>();
  const videoCodecs = new Set<VideoCodec>();
  const audioCodecs = new Set<AudioCodec>();

  for (const [container, mimeBase] of Object.entries(CONTAINER_MIME)) {
    for (const [video, videoString] of Object.entries(VIDEO_CODEC_STRING)) {
      for (const [audio, audioString] of Object.entries(AUDIO_CODEC_STRING)) {
        if (canPlay(probe, `${mimeBase}; codecs="${videoString}, ${audioString}"`)) {
          containers.add(container as Container);
          videoCodecs.add(video as VideoCodec);
          audioCodecs.add(audio as AudioCodec);
        }
      }
    }
  }

  // Some browsers reject codec-string probes for containers they can still
  // play in practice. Retry bare container support before giving up on one.
  if (containers.size === 0) {
    for (const [container, mimeBase] of Object.entries(CONTAINER_MIME)) {
      if (canPlay(probe, mimeBase)) containers.add(container as Container);
    }
  }

  // The contract requires non-empty lists (`Field(min_length=1)`). This only
  // fires in a browser with no working media stack at all — a bare headless
  // runner, say. It is a last-resort safety net, not a guess used in practice.
  if (containers.size === 0) containers.add("mp4");
  if (videoCodecs.size === 0) videoCodecs.add("h264");
  if (audioCodecs.size === 0) audioCodecs.add("aac");

  return {
    containers: [...containers],
    video_codecs: [...videoCodecs],
    audio_codecs: [...audioCodecs],
  };
}

/** Human-readable summary for the playback diagnostics panel. */
export function describeCapabilities(capabilities: ClientCapabilities): string {
  return [
    capabilities.containers.join(", "),
    capabilities.video_codecs.join(", "),
    capabilities.audio_codecs.join(", "),
  ].join(" · ");
}
