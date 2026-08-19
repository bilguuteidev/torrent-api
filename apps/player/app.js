// Browser player for the media platform. Vanilla ES module, no build step,
// no framework, no CDN — this file (plus index.html and styles.css) is
// served as-is from nginx in compose and from CloudFront in production.
//
// Hard rule enforced throughout this file: the player only ever talks to
// media-api (`window.MEDIA_API_BASE`) and to whatever `stream_url` media-api
// hands back in a PlaybackResponse. It never receives or constructs a
// magnet URL, info hash, filesystem path, or worker ID — those are internal
// to media-api/search-api/torrent-worker.

const API_BASE = window.MEDIA_API_BASE || "http://localhost:8000";

const POLL_BASE_MS = 2000;
const POLL_MAX_MS = 15000;
const POLL_MAX_FAILURES = 6;
const LIVE_MONITOR_INTERVAL_MS = 10000;

/* ------------------------------------------------------------------ *
 * DOM references
 * ------------------------------------------------------------------ */

const screens = {
  search: document.getElementById("screen-search"),
  detail: document.getElementById("screen-detail"),
  playback: document.getElementById("screen-playback"),
};

const searchForm = document.getElementById("search-form");
const searchInput = document.getElementById("search-input");
const searchStatusEl = document.getElementById("search-status");
const searchResultsEl = document.getElementById("search-results");

const detailContentEl = document.getElementById("detail-content");
const detailStatusEl = document.getElementById("detail-status");

const video = document.getElementById("video");
const playbackStatusEl = document.getElementById("playback-status");
const progressPanelEl = document.getElementById("playback-progress");
const progressBarEl = document.getElementById("progress-bar");
const progressBarFillEl = document.getElementById("progress-bar-fill");
const progressLabelEl = document.getElementById("progress-label");

const attributionEl = document.getElementById("attribution");

/* ------------------------------------------------------------------ *
 * Application state
 * ------------------------------------------------------------------ */

const state = {
  view: "search",
  detail: null, // { kind: 'movie' | 'series', data, selectedSeason, selectedEpisode }
  playback: null, // { id, pollTimer, liveTimer, failureCount, lastAttachedUrl, lastDelivery }
};

/* ------------------------------------------------------------------ *
 * API helper
 * ------------------------------------------------------------------ */

async function apiRequest(path, { method = "GET", body, keepalive = false } = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      keepalive,
    });
  } catch (cause) {
    const err = new Error("Could not reach the media API. Check that it is running.");
    err.cause = cause;
    throw err;
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      // Non-JSON body; leave data as null.
    }
  }

  if (!response.ok) {
    const detail = data && (data.detail || data.message);
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d) => d.msg || JSON.stringify(d)).join("; ")
          : `Request failed (HTTP ${response.status})`;
    const err = new Error(message);
    err.status = response.status;
    err.body = data;
    throw err;
  }

  return data;
}

/* ------------------------------------------------------------------ *
 * Client capability probing
 *
 * Real probing against the browser's actual media stack, not a hardcoded
 * guess. We build every (container, video codec, audio codec) combination
 * drawn from the platform's Container/VideoCodec/AudioCodec enums, ask the
 * browser whether it can play each one via MediaSource.isTypeSupported
 * (falling back to <video>.canPlayType), and report back only what tested
 * positive.
 * ------------------------------------------------------------------ */

const CONTAINER_MIME = {
  mp4: "video/mp4",
  webm: "video/webm",
  mkv: "video/x-matroska",
  avi: "video/x-msvideo",
};

const VIDEO_CODEC_STRING = {
  h264: "avc1.42E01E",
  h265: "hvc1.1.6.L93.B0",
  vp9: "vp09.00.10.08",
  av1: "av01.0.04M.08",
};

const AUDIO_CODEC_STRING = {
  aac: "mp4a.40.2",
  opus: "opus",
  mp3: "mp3",
  ac3: "ac-3",
  eac3: "ec-3",
  flac: "flac",
  // "dts" is intentionally omitted: no browser exposes a DTS MIME/codec
  // string to probe, so it is correctly never reported as supported.
};

function canPlay(mime) {
  try {
    if (
      window.MediaSource &&
      typeof MediaSource.isTypeSupported === "function" &&
      MediaSource.isTypeSupported(mime)
    ) {
      return true;
    }
  } catch {
    // fall through to canPlayType
  }
  try {
    const result = video.canPlayType(mime);
    return result === "probably" || result === "maybe";
  } catch {
    return false;
  }
}

function probeClientCapabilities() {
  const containers = new Set();
  const videoCodecs = new Set();
  const audioCodecs = new Set();

  for (const [container, mimeBase] of Object.entries(CONTAINER_MIME)) {
    for (const [vName, vCode] of Object.entries(VIDEO_CODEC_STRING)) {
      for (const [aName, aCode] of Object.entries(AUDIO_CODEC_STRING)) {
        if (canPlay(`${mimeBase}; codecs="${vCode}, ${aCode}"`)) {
          containers.add(container);
          videoCodecs.add(vName);
          audioCodecs.add(aName);
        }
      }
    }
  }

  // Some browsers reject codec-string probes for containers they can still
  // play in practice. Retry container support alone before giving up on it.
  if (containers.size === 0) {
    for (const [container, mimeBase] of Object.entries(CONTAINER_MIME)) {
      if (canPlay(mimeBase)) containers.add(container);
    }
  }

  // The contract requires non-empty lists. This only fires in a browser
  // with no working media stack at all (e.g. a bare headless runner); it is
  // a last-resort safety net, not a guess used in practice.
  if (containers.size === 0) containers.add("mp4");
  if (videoCodecs.size === 0) videoCodecs.add("h264");
  if (audioCodecs.size === 0) audioCodecs.add("aac");

  return {
    containers: [...containers],
    video_codecs: [...videoCodecs],
    audio_codecs: [...audioCodecs],
  };
}

/* ------------------------------------------------------------------ *
 * Small render helpers
 * ------------------------------------------------------------------ */

function setStatus(el, message, tone) {
  el.textContent = message || "";
  if (tone) {
    el.dataset.tone = tone;
  } else {
    delete el.dataset.tone;
  }
}

function setSearchStatus(message, tone) {
  setStatus(searchStatusEl, message, tone);
}

function setDetailStatus(message, tone) {
  setStatus(detailStatusEl, message, tone);
}

function setPlaybackStatus(message, tone) {
  setStatus(playbackStatusEl, message, tone);
}

function setAttribution(text) {
  if (text) attributionEl.textContent = text;
}

function formatRate(bytesPerSecond) {
  if (!bytesPerSecond) return "0 KB/s";
  const kb = bytesPerSecond / 1024;
  if (kb < 1024) return `${kb.toFixed(0)} KB/s`;
  return `${(kb / 1024).toFixed(1)} MB/s`;
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "className") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (value !== undefined && value !== null) {
      node.setAttribute(key, value);
    }
  }
  for (const child of children) {
    if (child) node.appendChild(child);
  }
  return node;
}

/* ------------------------------------------------------------------ *
 * Screen navigation
 * ------------------------------------------------------------------ */

function showScreen(name) {
  for (const [key, section] of Object.entries(screens)) {
    section.hidden = key !== name;
  }
  state.view = name;
  // Move focus to a stable, visible landmark on every screen change so
  // keyboard and screen reader users land somewhere sensible.
  if (name === "search") {
    searchInput.focus();
  } else {
    const target = screens[name].querySelector(".back-button");
    if (target) target.focus();
  }
}

function navigate(target) {
  if (state.view === "playback" && target !== "playback") {
    teardownPlayback({ deletePlayback: true });
  }
  showScreen(target);
}

document.querySelectorAll("[data-nav]").forEach((btn) => {
  btn.addEventListener("click", () => navigate(btn.dataset.nav));
});

/* ------------------------------------------------------------------ *
 * Search screen
 * ------------------------------------------------------------------ */

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const query = searchInput.value.trim();
  if (query) runSearch(query);
});

async function runSearch(query) {
  setSearchStatus("Searching…");
  searchResultsEl.replaceChildren();
  try {
    const response = await apiRequest(`/v1/catalog/search?query=${encodeURIComponent(query)}`);
    setAttribution(response.attribution);
    if (!response.results || response.results.length === 0) {
      setSearchStatus(`No matches found for "${query}".`);
      return;
    }
    setSearchStatus(`${response.results.length} result${response.results.length === 1 ? "" : "s"} for "${query}".`);
    renderResults(response.results);
  } catch (err) {
    setSearchStatus(err.message, "error");
  }
}

function renderResults(results) {
  const items = results.map((item) => {
    const posterAlt = `${item.title}${item.release_year ? ` (${item.release_year})` : ""} poster`;
    const poster = item.poster_url
      ? el("img", { className: "result-poster", src: item.poster_url, alt: posterAlt, loading: "lazy" })
      : el("div", { className: "result-poster-fallback", role: "img", "aria-label": posterAlt, text: "No poster available" });

    const button = el(
      "button",
      {
        type: "button",
        className: "result-card-button",
        onClick: () => openDetail(item),
      },
      [
        poster,
        el("div", { className: "result-meta" }, [
          el("p", { className: "result-title", text: item.title }),
          el("p", { className: "result-year", text: item.release_year ? String(item.release_year) : "Year unknown" }),
        ]),
      ]
    );

    return el("li", { className: "result-card" }, [button]);
  });
  searchResultsEl.replaceChildren(...items);
}

/* ------------------------------------------------------------------ *
 * Detail screen
 * ------------------------------------------------------------------ */

async function openDetail(item) {
  showScreen("detail");
  setDetailStatus("Loading…");
  detailContentEl.replaceChildren(el("h2", { id: "detail-heading", className: "visually-hidden", text: "Title details" }));

  try {
    // CatalogItem.media_type is a CatalogKind: "movie" or "series". Catalog
    // search never returns bare episodes, so these are the only two cases.
    // Older responses that omit the field fall back to probing the movie
    // endpoint and retrying as a series on a 404.
    let kind = item.media_type === "series" || item.media_type === "movie" ? item.media_type : null;
    let data;

    if (kind === "movie") {
      data = await apiRequest(`/v1/catalog/movies/${item.tmdb_id}`);
    } else if (kind === "series") {
      data = await apiRequest(`/v1/catalog/series/${item.tmdb_id}`);
    } else {
      try {
        data = await apiRequest(`/v1/catalog/movies/${item.tmdb_id}`);
        kind = "movie";
      } catch (err) {
        if (err.status === 404) {
          data = await apiRequest(`/v1/catalog/series/${item.tmdb_id}`);
          kind = "series";
        } else {
          throw err;
        }
      }
    }

    state.detail = { kind, data, selectedSeason: null, selectedEpisode: null, seasonDetail: null };
    setDetailStatus("");
    if (kind === "movie") renderMovieDetail(data);
    else renderSeriesDetail(data);
  } catch (err) {
    setDetailStatus(err.message, "error");
  }
}

function renderPosterAndMeta(data) {
  const posterAlt = `${data.title}${data.release_year ? ` (${data.release_year})` : ""} poster`;
  const poster = data.poster_url
    ? el("img", { className: "detail-poster", src: data.poster_url, alt: posterAlt })
    : el("div", { className: "result-poster-fallback", role: "img", "aria-label": posterAlt, text: "No poster available" });

  const genreList = (data.genres || []).length
    ? el(
        "ul",
        { className: "detail-genres", "aria-label": "Genres" },
        data.genres.map((genre) => el("li", { text: genre }))
      )
    : null;

  return { poster, genreList };
}

function renderMovieDetail(data) {
  const { poster, genreList } = renderPosterAndMeta(data);
  const subtitleParts = [];
  if (data.release_year) subtitleParts.push(String(data.release_year));
  if (data.runtime_minutes) subtitleParts.push(`${data.runtime_minutes} min`);

  const playButton = el("button", {
    type: "button",
    className: "primary-button",
    text: "Play",
    onClick: () =>
      startPlayback({
        media_type: "movie",
        tmdb_id: data.tmdb_id,
      }),
  });

  detailContentEl.replaceChildren(
    el("h2", { id: "detail-heading", className: "visually-hidden", text: "Title details" }),
    poster,
    el("div", {}, [
      el("h2", { className: "detail-title", text: data.title }),
      subtitleParts.length ? el("p", { className: "detail-subtitle", text: subtitleParts.join(" · ") }) : null,
      genreList,
      data.overview ? el("p", { className: "detail-overview", text: data.overview }) : null,
      playButton,
    ])
  );
}

function renderSeriesDetail(data) {
  const { poster, genreList } = renderPosterAndMeta(data);
  const subtitle = data.release_year ? String(data.release_year) : "";

  const seasonSelect = el("select", { id: "season-select" });
  seasonSelect.appendChild(el("option", { value: "", text: "Choose a season" }));
  for (const season of data.season_numbers || []) {
    seasonSelect.appendChild(el("option", { value: String(season), text: `Season ${season}` }));
  }

  const episodeSelect = el("select", { id: "episode-select", disabled: "disabled" });
  episodeSelect.appendChild(el("option", { value: "", text: "Choose a season first" }));

  const playButton = el("button", {
    type: "button",
    className: "primary-button",
    text: "Play episode",
    disabled: "disabled",
    onClick: () => {
      const detail = state.detail;
      if (!detail || detail.selectedSeason == null || detail.selectedEpisode == null) return;
      startPlayback({
        media_type: "episode",
        tmdb_id: data.tmdb_id,
        season: detail.selectedSeason,
        episode: detail.selectedEpisode,
      });
    },
  });

  seasonSelect.addEventListener("change", async () => {
    const seasonNumber = Number(seasonSelect.value);
    state.detail.selectedSeason = seasonSelect.value ? seasonNumber : null;
    state.detail.selectedEpisode = null;
    playButton.disabled = true;
    episodeSelect.disabled = true;
    episodeSelect.replaceChildren(el("option", { value: "", text: "Loading episodes…" }));
    if (!seasonSelect.value) {
      episodeSelect.replaceChildren(el("option", { value: "", text: "Choose a season first" }));
      return;
    }
    try {
      const season = await apiRequest(`/v1/catalog/series/${data.tmdb_id}/seasons/${seasonNumber}`);
      state.detail.seasonDetail = season;
      episodeSelect.disabled = false;
      episodeSelect.replaceChildren(
        el("option", { value: "", text: "Choose an episode" }),
        ...(season.episodes || []).map((episode) =>
          el("option", {
            value: String(episode.episode_number),
            text: `E${String(episode.episode_number).padStart(2, "0")} — ${episode.title}`,
          })
        )
      );
      if (!season.episodes || season.episodes.length === 0) {
        setDetailStatus("This season has no episodes listed.", "error");
      } else {
        setDetailStatus("");
      }
    } catch (err) {
      episodeSelect.replaceChildren(el("option", { value: "", text: "Failed to load episodes" }));
      setDetailStatus(err.message, "error");
    }
  });

  episodeSelect.addEventListener("change", () => {
    const value = episodeSelect.value;
    state.detail.selectedEpisode = value ? Number(value) : null;
    playButton.disabled = state.detail.selectedSeason == null || state.detail.selectedEpisode == null;
  });

  const seasonField = el("fieldset", { className: "picker" }, [
    el("legend", { text: "Season" }),
    el("label", { for: "season-select", className: "visually-hidden", text: "Season" }),
    seasonSelect,
  ]);
  const episodeField = el("fieldset", { className: "picker" }, [
    el("legend", { text: "Episode" }),
    el("label", { for: "episode-select", className: "visually-hidden", text: "Episode" }),
    episodeSelect,
  ]);

  detailContentEl.replaceChildren(
    el("h2", { id: "detail-heading", className: "visually-hidden", text: "Title details" }),
    poster,
    el("div", {}, [
      el("h2", { className: "detail-title", text: data.title }),
      subtitle ? el("p", { className: "detail-subtitle", text: subtitle }) : null,
      genreList,
      data.overview ? el("p", { className: "detail-overview", text: data.overview }) : null,
      !(data.season_numbers && data.season_numbers.length) ? el("p", { text: "No seasons are available for this series yet." }) : null,
      seasonField,
      episodeField,
      playButton,
    ])
  );
}

/* ------------------------------------------------------------------ *
 * Playback screen
 * ------------------------------------------------------------------ */

function describePlaybackError(err) {
  if (err.status === 404) return "No compatible source was found for this title.";
  if (err.status === 409) return "This title is already being prepared for another viewer. Try again shortly.";
  if (err.status === 422 || err.status === 400) return `The media API rejected this request: ${err.message}`;
  if (err.status >= 500) return "The media API is temporarily unavailable. Please try again.";
  return err.message || "Unable to start playback.";
}

async function startPlayback(request) {
  teardownPlayback({ deletePlayback: true });
  showScreen("playback");
  video.pause();
  video.removeAttribute("src");
  video.load();
  hideProgress();
  setPlaybackStatus("Requesting playback…");

  try {
    const client_capabilities = probeClientCapabilities();
    const response = await apiRequest("/v1/playbacks", {
      method: "POST",
      body: { ...request, client_capabilities },
    });
    state.playback = {
      id: response.playback_id,
      failureCount: 0,
      pollTimer: null,
      liveTimer: null,
      lastAttachedUrl: null,
      lastDelivery: null,
    };
    handlePlaybackResponse(response);
  } catch (err) {
    setPlaybackStatus(describePlaybackError(err), "error");
  }
}

function handlePlaybackResponse(response) {
  updateProgressUI(response.progress);

  switch (response.status) {
    case "created":
      setPlaybackStatus(response.message || "Preparing playback…");
      schedulePoll();
      break;
    case "buffering":
      setPlaybackStatus(response.message || "Buffering — locating and downloading a source…");
      schedulePoll();
      break;
    case "playing":
      setPlaybackStatus(response.message || "Playing.");
      attachStream(response);
      startLiveMonitoring();
      break;
    case "ended":
      setPlaybackStatus("Playback ended.");
      teardownTimers();
      break;
    case "expired":
      setPlaybackStatus("This playback session expired. Go back and start it again.", "error");
      teardownTimers();
      break;
    case "failed":
      setPlaybackStatus(
        response.message ||
          "Playback failed: no compatible source could be found (no candidates, no peers, or an unsupported codec).",
        "error"
      );
      teardownTimers();
      break;
    default:
      setPlaybackStatus(`Unrecognized playback status: ${response.status}`, "error");
  }
}

function schedulePoll(delay = POLL_BASE_MS) {
  if (!state.playback) return;
  clearTimeout(state.playback.pollTimer);
  state.playback.pollTimer = setTimeout(pollPlayback, delay);
}

async function pollPlayback() {
  if (!state.playback) return;
  try {
    const response = await apiRequest(`/v1/playbacks/${state.playback.id}`);
    if (!state.playback) return;
    state.playback.failureCount = 0;
    handlePlaybackResponse(response);
  } catch (err) {
    if (!state.playback) return;
    state.playback.failureCount += 1;
    if (state.playback.failureCount >= POLL_MAX_FAILURES) {
      setPlaybackStatus(`Lost contact with the media API: ${err.message}`, "error");
      return;
    }
    setPlaybackStatus("Having trouble reaching the media API, retrying…", "error");
    const backoff = Math.min(POLL_MAX_MS, POLL_BASE_MS * 2 ** state.playback.failureCount);
    schedulePoll(backoff);
  }
}

function attachStream(response) {
  if (!response.stream_url) {
    setPlaybackStatus("Playback is ready but the media API did not provide a stream URL.", "error");
    return;
  }
  if (response.stream_url === state.playback.lastAttachedUrl) {
    return; // Already attached to this exact delivery; nothing to do.
  }

  const resumeAt = video.currentTime || 0;
  state.playback.lastAttachedUrl = response.stream_url;
  state.playback.lastDelivery = response.delivery;

  const onLoadedMetadata = () => {
    if (resumeAt > 0) video.currentTime = resumeAt;
    video.removeEventListener("loadedmetadata", onLoadedMetadata);
  };
  video.addEventListener("loadedmetadata", onLoadedMetadata);

  // The browser issues its own Range requests against this URL; we never
  // implement range fetching ourselves.
  video.src = response.stream_url;
  video.play().catch(() => {
    // Autoplay may be blocked until the user interacts with the page;
    // the native <video controls> UI lets them press play manually.
  });
}

// Delivery can change mid-session (e.g. `active` superseded by `remux` once
// the asset finishes downloading). A stream error is our cue to re-read the
// playback and swap sources rather than assuming the URL still works.
video.addEventListener("error", async () => {
  if (!state.playback) return;
  setPlaybackStatus("Playback stream error — checking for an updated source…", "error");
  try {
    const response = await apiRequest(`/v1/playbacks/${state.playback.id}`);
    if (!state.playback) return;
    if (response.status === "failed" || response.status === "expired" || response.status === "ended") {
      handlePlaybackResponse(response);
      return;
    }
    if (response.stream_url && response.stream_url !== state.playback.lastAttachedUrl) {
      setPlaybackStatus("Delivery changed — switching to the updated source…");
      attachStream(response);
    } else {
      setPlaybackStatus(
        "The stream is currently unavailable. It may recover shortly if peers are scarce, or the source may be incompatible.",
        "error"
      );
    }
  } catch (err) {
    setPlaybackStatus(`Playback error and the media API is unreachable: ${err.message}`, "error");
  }
});

function startLiveMonitoring() {
  if (!state.playback) return;
  clearInterval(state.playback.liveTimer);
  state.playback.liveTimer = setInterval(async () => {
    if (!state.playback) return;
    const playbackId = state.playback.id;

    try {
      await apiRequest(`/v1/playbacks/${playbackId}/heartbeat`, {
        method: "POST",
        body: { current_offset: Math.floor(video.currentTime || 0), state: "playing" },
      });
    } catch {
      // Heartbeat failures are non-fatal; the next tick tries again.
    }

    try {
      const response = await apiRequest(`/v1/playbacks/${playbackId}`);
      if (!state.playback) return;
      if (response.status === "ended" || response.status === "expired" || response.status === "failed") {
        handlePlaybackResponse(response);
        return;
      }
      updateProgressUI(response.progress);
      if (response.stream_url && response.stream_url !== state.playback.lastAttachedUrl) {
        setPlaybackStatus("Delivery changed — switching to the updated source…");
        attachStream(response);
      }
    } catch {
      // Transient lookup failure; keep the current stream and try again
      // on the next tick.
    }
  }, LIVE_MONITOR_INTERVAL_MS);
}

function updateProgressUI(progress) {
  if (!progress) {
    hideProgress();
    return;
  }
  progressPanelEl.hidden = false;
  const percent = Math.max(0, Math.min(100, progress.percent || 0));
  progressBarEl.setAttribute("aria-valuenow", String(Math.round(percent)));
  progressBarFillEl.style.width = `${percent}%`;
  const peers = progress.peers ?? 0;
  progressLabelEl.textContent = `${percent.toFixed(0)}% downloaded · ${formatRate(progress.download_rate)} · ${peers} peer${peers === 1 ? "" : "s"}`;
}

function hideProgress() {
  progressPanelEl.hidden = true;
}

function teardownTimers() {
  if (!state.playback) return;
  clearTimeout(state.playback.pollTimer);
  clearInterval(state.playback.liveTimer);
}

function teardownPlayback({ deletePlayback = true } = {}) {
  const playback = state.playback;
  teardownTimers();
  if (deletePlayback && playback && playback.id) {
    // Fire-and-forget: `keepalive` lets this survive a page unload.
    apiRequest(`/v1/playbacks/${playback.id}`, { method: "DELETE", keepalive: true }).catch(() => {});
  }
  state.playback = null;
  video.pause();
  video.removeAttribute("src");
  video.load();
}

window.addEventListener("pagehide", () => {
  if (state.playback) teardownPlayback({ deletePlayback: true });
});

/* ------------------------------------------------------------------ *
 * Initial state
 * ------------------------------------------------------------------ */

setSearchStatus("Search for a public-domain or openly licensed title to begin.");
setAttribution("This product uses the TMDB API but is not endorsed or certified by TMDB.");
showScreen("search");
