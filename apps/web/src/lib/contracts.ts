/**
 * TypeScript mirror of `packages/contracts/media_contracts`.
 *
 * These are the wire types, transcribed field-for-field from the Pydantic
 * models. Nothing here is invented: if a field is optional in Python it is
 * `| null` here, because FastAPI serializes `None` as `null` rather than
 * omitting the key.
 *
 * Note what is deliberately absent: there is no magnet URL, info hash,
 * filesystem path, S3 key or worker ID anywhere in this file. Those are
 * internal to media-api / search-api / torrent-worker and the browser must
 * never receive them. If a feature seems to need one, that is a design error
 * to report upstream, not something to route around here.
 */

/** `CatalogKind` — what a *browsable* entry is. Not `MediaType`. */
export type CatalogKind = "movie" | "series";

/** `MediaType` — what a *playable* thing is. A series is not playable. */
export type MediaType = "movie" | "episode";

export type QualityProfile = "1080p-direct" | "720p-direct";

export type Container = "mp4" | "webm" | "mkv" | "avi" | "unknown";

export type VideoCodec = "h264" | "h265" | "vp9" | "av1" | "unknown";

export type AudioCodec =
  | "aac"
  | "ac3"
  | "eac3"
  | "dts"
  | "opus"
  | "flac"
  | "mp3"
  | "unknown";

export type PlaybackState =
  | "created"
  | "buffering"
  | "playing"
  | "ended"
  | "expired"
  | "failed";

/** How bytes reach the player. Only `active` and `direct` are byte-exact. */
export type Delivery = "active" | "direct" | "remux" | "transcode";

export interface ClientCapabilities {
  containers: Container[];
  video_codecs: VideoCodec[];
  audio_codecs: AudioCodec[];
}

export interface CatalogItem {
  /** `"movie"` or `"series"` — route on this directly. */
  media_type: CatalogKind;
  tmdb_id: number;
  media_key: string;
  title: string;
  original_title: string | null;
  overview: string | null;
  release_year: number | null;
  poster_url: string | null;
  backdrop_url: string | null;
  vote_average: number | null;
}

export interface MovieDetail extends CatalogItem {
  runtime_minutes: number | null;
  genres: string[];
}

export interface SeriesDetail extends CatalogItem {
  genres: string[];
  season_numbers: number[];
}

export interface EpisodeSummary {
  tmdb_id: number;
  media_key: string;
  series_tmdb_id: number;
  season_number: number;
  episode_number: number;
  title: string;
  overview: string | null;
  /** ISO-8601 date string (`YYYY-MM-DD`). */
  air_date: string | null;
  runtime_minutes: number | null;
  still_url: string | null;
}

export interface SeasonDetail {
  series_tmdb_id: number;
  season_number: number;
  title: string;
  overview: string | null;
  poster_url: string | null;
  episodes: EpisodeSummary[];
}

export interface CatalogSearchResponse {
  query: string;
  results: CatalogItem[];
  /** Required by the TMDB terms of use. Always rendered. */
  attribution: string;
}

export interface CreatePlaybackRequest {
  media_type: MediaType;
  tmdb_id: number;
  season?: number | null;
  episode?: number | null;
  quality_profile?: QualityProfile;
  client_capabilities: ClientCapabilities;
}

export interface AssetProgress {
  percent: number;
  downloaded_bytes: number;
  total_bytes: number | null;
  download_rate: number;
  peers: number;
  playable: boolean;
}

export interface PlaybackResponse {
  playback_id: string;
  status: PlaybackState;
  delivery: Delivery | null;
  stream_url: string | null;
  events_url: string | null;
  /** ISO-8601 timestamp. */
  expires_at: string | null;
  media_key: string;
  title: string | null;
  progress: AssetProgress;
  message: string | null;
}

export interface PlaybackHeartbeat {
  current_offset: number;
  state: PlaybackState;
}

export const TMDB_ATTRIBUTION =
  "This product uses the TMDB API but is not endorsed or certified by TMDB.";
