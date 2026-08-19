/**
 * Browser-side playback API client.
 *
 * The playback lifecycle is a state machine that lives entirely in the browser:
 * create, poll, attach, heartbeat, delete. Server rendering buys nothing here —
 * there is no meaningful first paint for "we are waiting on peers" — so this
 * half of the app talks to media-api directly.
 *
 * `NEXT_PUBLIC_MEDIA_API_URL` is a separate variable from the server's
 * `MEDIA_API_URL` because they name different things: the server resolves the
 * compose service name, the browser cannot.
 */

import type {
  CreatePlaybackRequest,
  PlaybackHeartbeat,
  PlaybackResponse,
} from "@/lib/contracts";

function browserBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_MEDIA_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
}

export class PlaybackApiError extends Error {
  /** HTTP status, or 0 when the request never reached the API. */
  readonly status: number;

  constructor(message: string, status: number, options?: ErrorOptions) {
    super(message, options);
    this.name = "PlaybackApiError";
    this.status = status;
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  /** Lets a DELETE survive page unload. */
  keepalive?: boolean;
  signal?: AbortSignal;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T | null> {
  const { method = "GET", body, keepalive = false, signal } = options;

  let response: Response;
  try {
    response = await fetch(`${browserBaseUrl()}${path}`, {
      method,
      headers: body === undefined ? { Accept: "application/json" } : {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      keepalive,
      signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new PlaybackApiError(
      "Could not reach the media API. Check that it is running and reachable from this browser.",
      0,
      { cause },
    );
  }

  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      // Non-JSON body; leave `data` null and let the status decide.
    }
  }

  if (!response.ok) {
    throw new PlaybackApiError(extractDetail(data, response.status), response.status);
  }

  // 204 No Content (DELETE) has no body.
  return (data as T | null) ?? null;
}

/** FastAPI reports errors as `detail`, either a string or a list of validation objects. */
function extractDetail(data: unknown, status: number): string {
  if (data && typeof data === "object" && "detail" in data) {
    const detail = (data as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const parts = detail.map((entry) =>
        entry && typeof entry === "object" && "msg" in entry
          ? String((entry as { msg: unknown }).msg)
          : JSON.stringify(entry),
      );
      if (parts.length > 0) return parts.join("; ");
    }
  }
  return `Request failed (HTTP ${status})`;
}

export async function createPlayback(
  body: CreatePlaybackRequest,
  signal?: AbortSignal,
): Promise<PlaybackResponse> {
  const response = await request<PlaybackResponse>("/v1/playbacks", {
    method: "POST",
    body,
    signal,
  });
  if (!response) throw new PlaybackApiError("The media API returned an empty playback.", 0);
  return response;
}

export async function readPlayback(
  playbackId: string,
  signal?: AbortSignal,
): Promise<PlaybackResponse> {
  const response = await request<PlaybackResponse>(`/v1/playbacks/${playbackId}`, { signal });
  if (!response) throw new PlaybackApiError("The media API returned an empty playback.", 0);
  return response;
}

export async function sendHeartbeat(
  playbackId: string,
  body: PlaybackHeartbeat,
  signal?: AbortSignal,
): Promise<PlaybackResponse | null> {
  return request<PlaybackResponse>(`/v1/playbacks/${playbackId}/heartbeat`, {
    method: "POST",
    body,
    signal,
  });
}

/**
 * End a playback. Fire-and-forget with `keepalive` so it still lands when the
 * component unmounts as part of a page navigation or tab close — an
 * un-deleted playback holds an asset lease open until it expires.
 */
export function deletePlayback(playbackId: string): void {
  void request(`/v1/playbacks/${playbackId}`, { method: "DELETE", keepalive: true }).catch(
    () => {
      // Nothing useful to do: the session is already gone from this page, and
      // the server expires the lease on its own.
    },
  );
}

/** Map a create-playback failure onto something a viewer can act on. */
export function describePlaybackError(error: unknown): string {
  if (!(error instanceof PlaybackApiError)) {
    return error instanceof Error ? error.message : "Unable to start playback.";
  }
  switch (true) {
    case error.status === 0:
      return error.message;
    case error.status === 404:
      return "No compatible source was found for this title. There may be no candidate releases, or none this browser can play.";
    case error.status === 409:
      return "This title is already being prepared. Try again in a moment.";
    case error.status === 400 || error.status === 422:
      return `The media API rejected this request: ${error.message}`;
    case error.status === 502:
      return "An upstream service (catalog or search) is unavailable. Please try again.";
    case error.status >= 500:
      return "The media API is temporarily unavailable. Please try again.";
    default:
      return error.message;
  }
}
