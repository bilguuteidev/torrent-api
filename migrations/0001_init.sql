-- Initial schema for the media platform.
--
-- Identity comes from TMDB. Deduplication is enforced here, in the database,
-- rather than in application logic: the unique constraints below are what make
-- two concurrent requests for the same episode share one download.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE media_items (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    media_type          text NOT NULL CHECK (media_type IN ('movie', 'episode')),
    tmdb_id             integer NOT NULL,
    series_tmdb_id      integer,
    season_number       integer,
    episode_number      integer,
    media_key           text NOT NULL UNIQUE,
    title               text NOT NULL,
    original_title      text,
    release_year        integer,
    metadata            jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata_expires_at timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT episode_fields_present CHECK (
        (media_type = 'movie'
            AND series_tmdb_id IS NULL
            AND season_number IS NULL
            AND episode_number IS NULL)
        OR
        (media_type = 'episode'
            AND series_tmdb_id IS NOT NULL
            AND season_number IS NOT NULL
            AND episode_number IS NOT NULL)
    )
);

CREATE UNIQUE INDEX media_items_movie_identity
    ON media_items (tmdb_id) WHERE media_type = 'movie';
CREATE UNIQUE INDEX media_items_episode_identity
    ON media_items (series_tmdb_id, season_number, episode_number)
    WHERE media_type = 'episode';

-- A torrent job describes one swarm, not one playable file. A season pack backs
-- many assets, so the job carries no foreign key to a single asset; the edge is
-- assets.info_hash and it is many-to-one.
CREATE TABLE torrent_jobs (
    info_hash           text PRIMARY KEY,
    state               text NOT NULL DEFAULT 'queued'
                            CHECK (state IN ('queued','active','paused','seeding','complete','failed')),
    magnet_url          text,
    display_name        text,
    total_bytes         bigint,
    progress_bytes      bigint NOT NULL DEFAULT 0,
    download_rate       bigint NOT NULL DEFAULT 0,
    upload_rate         bigint NOT NULL DEFAULT 0,
    peers               integer NOT NULL DEFAULT 0,
    worker_id           text,
    lease_expires_at    timestamptz,
    attempt_count       integer NOT NULL DEFAULT 0,
    next_attempt_at     timestamptz,
    failure_code        text,
    resume_s3_key       text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX torrent_jobs_claimable
    ON torrent_jobs (state, lease_expires_at)
    WHERE state IN ('queued', 'active');

CREATE TABLE assets (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    media_item_id       uuid NOT NULL REFERENCES media_items (id) ON DELETE CASCADE,
    quality_profile     text NOT NULL,
    info_hash           text REFERENCES torrent_jobs (info_hash) ON DELETE RESTRICT,
    selected_file_index integer,
    selected_file_name  text,
    size_bytes          bigint,
    container           text NOT NULL DEFAULT 'unknown',
    video_codec         text NOT NULL DEFAULT 'unknown',
    audio_codec         text NOT NULL DEFAULT 'unknown',
    state               text NOT NULL DEFAULT 'reserved'
                            CHECK (state IN ('reserved','metadata','downloading','ready_ebs',
                                             'promoting','ready_s3','failed','evicting','evicted')),
    worker_id           text,
    payload_path        text,
    s3_bucket           text,
    s3_key              text,
    failure_code        text,
    last_accessed_at    timestamptz NOT NULL DEFAULT now(),
    pinned              boolean NOT NULL DEFAULT false,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

-- One live reservation per media item and quality profile. This is the
-- constraint that makes concurrent playback requests attach instead of
-- starting duplicate downloads.
CREATE UNIQUE INDEX assets_one_live_reservation
    ON assets (media_item_id, quality_profile)
    WHERE state NOT IN ('failed', 'evicted');

-- Two assets never claim the same file inside one torrent.
CREATE UNIQUE INDEX assets_unique_file_in_torrent
    ON assets (info_hash, selected_file_index)
    WHERE info_hash IS NOT NULL AND selected_file_index IS NOT NULL;

CREATE INDEX assets_by_info_hash ON assets (info_hash);
CREATE INDEX assets_eviction_order ON assets (last_accessed_at)
    WHERE pinned = false AND state IN ('ready_ebs', 'ready_s3');

CREATE TABLE playback_sessions (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    asset_id            uuid NOT NULL REFERENCES assets (id) ON DELETE CASCADE,
    user_id             uuid NOT NULL,
    state               text NOT NULL DEFAULT 'created'
                            CHECK (state IN ('created','buffering','playing','ended','expired','failed')),
    delivery            text CHECK (delivery IN ('active','direct','remux','transcode')),
    current_offset      bigint NOT NULL DEFAULT 0,
    last_heartbeat_at   timestamptz NOT NULL DEFAULT now(),
    expires_at          timestamptz NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX playback_sessions_by_asset ON playback_sessions (asset_id)
    WHERE state IN ('created', 'buffering', 'playing');

-- Transactional outbox. A row is written in the same transaction as the asset
-- reservation, then forwarded to the queue by a separate publisher, so a
-- committed reservation can never lose its job.
CREATE TABLE outbox (
    id                  bigserial PRIMARY KEY,
    idempotency_key     text NOT NULL UNIQUE,
    command_type        text NOT NULL,
    payload             jsonb NOT NULL,
    published_at        timestamptz,
    attempts            integer NOT NULL DEFAULT 0,
    last_error          text,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL;

-- Local stand-in for SQS. Same at-least-once semantics: a claimed message
-- becomes visible again when its visibility timeout expires.
CREATE TABLE job_queue (
    id                  bigserial PRIMARY KEY,
    idempotency_key     text NOT NULL,
    payload             jsonb NOT NULL,
    visible_at          timestamptz NOT NULL DEFAULT now(),
    receipt             uuid,
    receive_count       integer NOT NULL DEFAULT 0,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX job_queue_visible ON job_queue (visible_at, id);

CREATE TABLE job_queue_dlq (
    id                  bigserial PRIMARY KEY,
    idempotency_key     text NOT NULL,
    payload             jsonb NOT NULL,
    failure_reason      text,
    created_at          timestamptz NOT NULL DEFAULT now()
);
