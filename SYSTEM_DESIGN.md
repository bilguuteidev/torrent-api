# AWS Media Platform System Design

## 1. Executive Summary

This project is an educational, production-shaped media platform for authorized
content. A user selects a movie or television episode using TMDB metadata. The
platform finds a compatible torrent source, begins downloading it, and makes it
available to the player as soon as enough pieces exist. If the asset was
downloaded previously, the platform streams the existing copy instead of
downloading it again.

The central storage idea is simple:

- **EBS is the workbench.** Torrent pieces arrive in random order and are read
  while they are still being written.
- **S3 is the library.** Completed authorized assets are stored durably under a
  content-addressed key.
- **CloudFront is the delivery path.** Completed assets are streamed from S3
  using signed URLs and HTTP Range requests.
- **PostgreSQL is the catalog ledger.** It records which media item maps to
  which asset, whether it is active or complete, and where it lives.

This design deliberately starts with ECS and avoids EKS, Redis, EFS, and Kafka.
They can be introduced later if measurements show a real need.

## 2. Status and Audience

This document describes the target architecture. The repository currently
implements only the torrent search API.

The intended reader is an engineer who is new to the project and needs to
understand:

- how a playback request moves through the system;
- why the storage system does not download the same asset repeatedly;
- which AWS services are used and why;
- how failures, security, scaling, and cost are handled; and
- how to build the platform incrementally.

## 3. Goals

The platform must:

- search and display movie, series, season, and episode metadata from TMDB;
- identify media by TMDB ID instead of ambiguous title text;
- find and rank compatible torrent releases;
- begin playback before a torrent is completely downloaded;
- reuse active and completed assets;
- survive application and worker restarts;
- enforce a configurable storage budget;
- expose one understandable public API;
- be deployable and observable on AWS; and
- remain cost-efficient at small and medium scale.

## 4. Non-Goals

The initial platform will not:

- bypass DRM or access controls;
- support unauthorized media;
- guarantee that peer-sourced content is available;
- provide multi-region active-active torrent storage;
- transcode every asset into every possible rendition;
- operate Kubernetes; or
- preserve every downloaded asset forever.

Completed assets are retained according to an explicit storage policy. The
system treats torrent data as reconstructible cache unless an asset is pinned.

## 5. Key Terms

| Term | Meaning |
| --- | --- |
| Media item | A canonical movie or episode identified by TMDB fields. |
| Media key | A stable key such as `movie:157336` or `tv:1396:s01:e05`. |
| Quality profile | Requested playback characteristics such as `1080p-direct`. |
| Asset | One playable file selected for a media item and quality profile. |
| Info hash | The stable identifier of a BitTorrent swarm. |
| Torrent job | A persistent download/seeding operation for one info hash. |
| Playback | A short-lived user session attached to an asset. |
| Lease | A record preventing two workers from owning the same active job. |
| Hot asset | An active or recently used file on EBS. |
| Durable asset | A completed object promoted to private S3. |

## 6. High-Level AWS Architecture

```mermaid
flowchart LR
    User[Browser Player] --> CF[CloudFront + AWS WAF]
    CF --> UI[S3 Static Player]
    CF --> ALB[Application Load Balancer]

    ALB --> Media[Media API<br/>ECS Fargate]
    ALB --> Active[Active Stream Origin<br/>Torrent Worker]

    Media --> TMDB[TMDB API]
    Media --> Search[Search API<br/>ECS Fargate]
    Media --> RDS[(RDS PostgreSQL<br/>Multi-AZ)]
    Media --> SQS[SQS Jobs + DLQ]
    Media --> Secrets[Secrets Manager]

    Search --> Sources[Torrent Index Sources]
    SQS --> Worker[Torrent Worker<br/>ECS on EC2]
    Worker --> Peers[BitTorrent Peers]
    Worker --> EBS[(gp3 EBS<br/>Active Payloads)]
    Worker --> S3[(Private S3<br/>Completed Assets)]
    Worker --> RDS

    S3 --> CF
    Worker --> CW[CloudWatch + OpenTelemetry]
    Media --> CW
    Search --> CW
```

### Why these AWS services?

| Need | AWS choice | Reason |
| --- | --- | --- |
| Global TLS and delivery | CloudFront | Serves the player and completed byte ranges close to viewers. |
| Edge protection | AWS WAF | Blocks abusive clients and applies request-rate rules. |
| HTTP routing | ALB | Routes API and active-stream traffic to ECS targets. |
| Stateless containers | ECS Fargate | Avoids managing servers for the media and search APIs. |
| Stateful torrent runtime | ECS on EC2 | Provides stable networking and block-storage ownership. |
| Active random I/O | gp3 EBS | Supports partially written files and random piece access. |
| Completed object storage | S3 | Durable content-addressed storage for authorized assets. |
| Coordination | RDS PostgreSQL | Transactions and uniqueness constraints prevent duplicates. |
| Durable jobs | SQS and DLQ | Decouples requests from long-running downloads and retries. |
| Credentials | Secrets Manager | Keeps TMDB tokens and application secrets out of images. |
| Monitoring | CloudWatch and OpenTelemetry | Central metrics, logs, traces, dashboards, and alarms. |

Amazon ECS supports EBS-backed task workloads, but service-managed task volumes
have lifecycle constraints. This design keeps torrent payload ownership on
EC2-backed workers where volume and worker replacement behavior are explicit.
See [AWS ECS storage options](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/using_data_volumes.html).

## 7. Service Responsibilities

### 7.1 Media API

The Media API is the platform's control plane and the only public application
API.

It owns:

- TMDB search and metadata caching;
- canonical media keys;
- playback creation and authorization;
- compatible-asset lookup;
- torrent-search orchestration;
- job creation through the database and SQS;
- signed stream responses; and
- playback status and progress.

It does not download files or read the media volume.

### 7.2 Search API

The existing service becomes an internal, stateless service.

It should eventually return a ranked shortlist containing:

- release name;
- source;
- size and parsed byte size;
- seeders and leechers;
- detected quality, codec, and release type;
- rejection warnings;
- ranking score and explanation; and
- an internal magnet URL.

It must reject low-quality release markers such as `CAM`, `TS`, `HDCAM`,
`Screener`, and `Pre` unless the caller explicitly allows them.

### 7.3 Torrent Worker

The torrent worker is the platform's stateful data plane.

It owns:

- one long-lived libtorrent session per worker;
- torrent metadata and file selection;
- file and piece priorities;
- EBS payload paths;
- libtorrent resume data;
- active HTTP Range responses;
- upload of completed assets to S3;
- continued seeding according to policy; and
- EBS cleanup.

No other service writes to its EBS volume.

### 7.4 Player

The player is a static application hosted in S3 and delivered through
CloudFront.

It:

- searches the catalog;
- displays TMDB metadata and attribution;
- reports its container and codec capabilities;
- creates a playback;
- waits for `ready` or `buffering` state;
- plays a signed direct or active stream URL; and
- reports position and heartbeat information.

## 8. Public API

```text
GET    /v1/catalog/search?query=Interstellar
GET    /v1/catalog/movies/{tmdb_id}
GET    /v1/catalog/series/{tmdb_id}
GET    /v1/catalog/series/{tmdb_id}/seasons/{season}

POST   /v1/playbacks
GET    /v1/playbacks/{playback_id}
GET    /v1/playbacks/{playback_id}/events
DELETE /v1/playbacks/{playback_id}

GET    /v1/streams/{playback_id}
```

Example request:

```json
{
  "media_type": "series",
  "tmdb_id": 1396,
  "season": 1,
  "episode": 5,
  "quality_profile": "1080p-direct",
  "client_capabilities": {
    "containers": ["mp4", "webm"],
    "video_codecs": ["h264"],
    "audio_codecs": ["aac"]
  }
}
```

Example response:

```json
{
  "playback_id": "pb_01J...",
  "status": "buffering",
  "delivery": "active",
  "stream_url": "https://media.example.com/v1/streams/pb_01J...?token=...",
  "events_url": "/v1/playbacks/pb_01J.../events",
  "expires_at": "2026-08-19T12:00:00Z"
}
```

The browser never receives a magnet URL, filesystem path, S3 key, worker ID, or
AWS credential.

## 9. End-to-End Playback Flow

```mermaid
sequenceDiagram
    participant P as Player
    participant A as Media API
    participant D as PostgreSQL
    participant Q as SQS
    participant W as Torrent Worker
    participant S as S3/CloudFront

    P->>A: POST /v1/playbacks
    A->>D: Find compatible asset by media key

    alt Completed S3 asset exists
        D-->>A: s3_ready asset
        A-->>P: Signed CloudFront URL
        P->>S: Range GET
        S-->>P: 206 Partial Content
    else Active torrent exists
        D-->>A: active asset and owner worker
        A->>D: Create playback lease
        A-->>P: Signed active-stream URL
        P->>W: Range GET
        W->>W: Prioritize required pieces
        W-->>P: 206 when range is available
    else Asset does not exist
        A->>D: Atomically reserve media profile
        A->>Q: Enqueue idempotent download command
        Q->>W: Deliver command
        W->>D: Claim worker lease
        W->>W: Start torrent and select file
        A-->>P: Buffering playback
        P->>W: Range GET
        W-->>P: Stream available pieces
        W->>S: Upload completed authorized asset
        W->>D: Mark s3_ready
    end
```

### Decision order

For every playback request, the Media API follows this exact order:

1. Resolve the canonical media item from TMDB.
2. Find a completed compatible S3 asset.
3. Otherwise find a compatible active EBS asset.
4. Otherwise reserve one new asset record.
5. Search for candidate releases.
6. Enqueue one download command.
7. Attach all concurrent viewers to that same asset.

This order is what prevents repeated downloads.

## 10. Metadata and Search

TMDB provides canonical IDs, titles, original titles, release dates, runtime,
seasons, episodes, artwork paths, and localized metadata. The server keeps the
TMDB bearer token in Secrets Manager and caches normalized responses.

Suggested cache policy:

- search results: 15 minutes;
- movie and series details: 24 hours;
- season and episode details: 24 hours;
- image configuration: 7 days; and
- stale-if-error: up to 7 days for previously fetched metadata.

Torrent searches are generated from canonical metadata:

```text
Movie:  {title} {release_year} {quality}
Series: {series_title} S{season:02}E{episode:02} {quality}
```

Use the original title as a fallback query. Never infer an episode solely from
the largest file in a season pack; validate the filename against the requested
season and episode.

## 11. Database Model

### `media_items`

```text
id                    UUID primary key
media_type            movie | episode
tmdb_id               integer
series_tmdb_id        nullable integer
season_number         nullable integer
episode_number        nullable integer
title                 text
original_title        text
release_year          integer
metadata              jsonb
metadata_expires_at   timestamptz
created_at            timestamptz
updated_at            timestamptz
```

Unique identity:

```text
movie:   (media_type, tmdb_id)
episode: (media_type, series_tmdb_id, season_number, episode_number)
```

### `assets`

```text
id                    UUID primary key
media_item_id         UUID foreign key
quality_profile       text
info_hash             text
selected_file_index   integer
selected_file_name    text
size_bytes            bigint
container             text
video_codec           text
audio_codec           text
state                 reserved | metadata | downloading | ready_ebs |
                      promoting | ready_s3 | failed | evicting | evicted
worker_id             nullable text
s3_bucket             nullable text
s3_key                nullable text
last_accessed_at      timestamptz
pinned                boolean
created_at            timestamptz
updated_at            timestamptz
```

### `torrent_jobs`

A torrent job describes one swarm, not one playable file. A season pack holds
many episodes, so one job can back many assets. The job therefore carries no
foreign key to a single asset; `assets.info_hash` is the edge, and it is
many-to-one.

```text
info_hash             text primary key
state                 queued | active | paused | seeding | complete | failed
progress_bytes        bigint
download_rate         bigint
upload_rate           bigint
worker_id             nullable text
lease_expires_at      nullable timestamptz
attempt_count         integer
next_attempt_at       nullable timestamptz
failure_code          nullable text
resume_s3_key         nullable text
updated_at            timestamptz
```

### `playback_sessions`

```text
id                    UUID primary key
asset_id              UUID foreign key
user_id               UUID
state                 created | buffering | playing | ended | expired | failed
current_offset        bigint
last_heartbeat_at     timestamptz
expires_at            timestamptz
created_at            timestamptz
```

### Required constraints

- `torrent_jobs.info_hash` is unique.
- `assets.info_hash` references `torrent_jobs.info_hash` and is many-to-one. One
  job may back several assets; `(info_hash, selected_file_index)` is unique, so
  two assets never claim the same file inside one torrent.
- Only one nonterminal asset reservation exists for a media item and quality
  profile.
- A job is only eligible for deletion or eviction when no asset still references
  its info hash.
- Worker lease acquisition is conditional on an absent or expired lease.
- State changes use compare-and-set updates so stale workers cannot overwrite a
  newer owner.

### Season packs

A pack makes the job/asset distinction load-bearing rather than theoretical.
Requesting `tv:1396:s01:e05` may resolve to a torrent that also contains
episodes 1 through 10. The worker starts one job for the pack, selects only the
matching file, and deprioritizes the rest. A later request for
`tv:1396:s01:e06` finds the same info hash already active, creates a second
asset against the same job, and raises the priority of that second file. No
second download starts, and the two assets progress and are evicted
independently.

## 12. Deduplication

There are two different duplicate problems.

### Same torrent

Two magnets with the same info hash represent the same torrent. The unique
`torrent_jobs.info_hash` constraint guarantees one job.

### Same movie, different torrents

Several torrents can contain equivalent copies of the same movie. Before
searching, the Media API checks for a compatible completed or active asset using
the media key and quality profile. This avoids downloading another torrent just
because its info hash differs.

After a file is complete, the worker may calculate a content checksum. A future
version can use that checksum to recognize byte-identical files across different
torrents, but it is not required for the initial design.

## 13. Storage Design

### 13.1 Hot tier: gp3 EBS

Active torrent payloads require block storage because pieces arrive out of order
and playback performs random reads.

Suggested layout:

```text
/data/
  payloads/{info_hash}/
  resume/{info_hash}.fastresume
  transcode/{asset_id}/{profile}/
  temporary/
```

Each worker owns one volume and one group of info hashes. Assets do not move
between active workers unless a recovery operation explicitly transfers or
reconstructs them.

### 13.2 Durable tier: private S3

After an authorized asset is complete and verified, upload it with multipart
upload to a content-addressed key:

```text
media/{info_hash}/{selected_file_name}
resume/{info_hash}.fastresume
probe/{info_hash}.json
```

Use:

- Block Public Access;
- bucket-owner enforced object ownership;
- SSE-KMS encryption;
- versioning only where recovery requirements justify its cost;
- signed CloudFront URLs or cookies; and
- an S3 gateway VPC endpoint.

An S3 gateway endpoint lets VPC workloads access S3 without sending that traffic
through a NAT gateway. [AWS S3 gateway endpoints](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html)

For assets with unpredictable access, use S3 Intelligent-Tiering without the
optional asynchronous archive tiers. The automatic low-latency tiers preserve
immediate playback. [AWS S3 Intelligent-Tiering](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intelligent-tiering-overview.html)

### 13.3 Delivery tier: CloudFront

Completed files are delivered from S3 through CloudFront. CloudFront and S3
support HTTP Range requests, allowing the player to request only the required
byte ranges. [AWS CloudFront Range GETs](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/RangeGETs.html)

Do not cache active, incomplete worker streams at CloudFront. Their available
byte ranges change while downloading. Route active streams through the ALB with
cache-control disabled.

### 13.4 Transcode cache

Transcoded segments are disposable derivatives:

```text
transcodes/{asset_id}/{capability_hash}/segment-00001.m4s
```

Delete them before deleting original payloads. Do not retain every rendition.
Generate only the rendition required by an active client.

## 14. Storage Lifecycle

Use two independent budgets:

```text
EBS_HIGH_WATERMARK_PERCENT=85
EBS_LOW_WATERMARK_PERCENT=70
EBS_MIN_FREE_GIB=20
PARTIAL_JOB_TTL_HOURS=24
TRANSCODE_TTL_HOURS=6
S3_RETENTION_DAYS=<policy decision>
```

When EBS reaches its high watermark:

1. Stop prefetch work.
2. Delete expired transcode segments.
3. Delete failed or abandoned partial jobs.
4. Remove the least-recently-used completed EBS payloads that already exist in
   S3.
5. Continue until the low watermark is reached.

Never evict an asset that is:

- actively downloading;
- actively streaming;
- pinned;
- being verified or promoted;
- missing its verified S3 copy; or
- protected by a nonexpired lease.

Media payloads are not included in ordinary backups because S3 is the durable
copy. Back up PostgreSQL, Terraform state, configuration, and required resume
metadata.

## 15. Torrent-Aware Streaming

A regular web server cannot safely stream an incomplete torrent file because the
requested bytes might not exist yet.

For every Range request, the torrent worker:

1. Validates the playback token and asset lease.
2. Converts the requested file byte range into torrent piece indexes.
3. Raises the priority of the immediate range and a bounded read-ahead window.
4. Applies deadlines to the most urgent pieces.
5. Waits until each piece is hash-verified.
6. Streams only verified bytes.
7. Updates the playback position and read-ahead priorities.
8. Cancels obsolete priorities after a seek.

The initial buffer should also prioritize container metadata. Some formats keep
important indexes near the end of the file, so probing and container-aware
startup behavior are necessary.

### Worker-addressed stream routing

Only the worker that owns an info hash can serve that asset's active stream. Its
EBS volume holds the payload and its libtorrent session holds the piece state, so
a Range request that lands on any other worker cannot be answered. This is a
correctness constraint from the first deployment that runs more than one worker,
not a scaling optimization.

The signed stream token therefore carries the owning `worker_id`, and the ALB
routes on it:

- each torrent worker registers in its own target group;
- an ALB listener rule forwards `/v1/streams/*` by a worker-identifying path
  prefix or header derived from the token;
- the Media API mints the stream URL only after reading the current owner from
  `assets.worker_id`; and
- if the lease has moved to another worker, the old URL fails closed and the
  player re-reads its playback state to obtain a new one.

A deployment may run exactly one torrent worker and skip the routing rules, but
it must then enforce that limit explicitly. Silently scaling to two workers
without addressed routing breaks roughly half of all active streams.

### Byte-range integrity and the remux boundary

The mapping above is only valid while the bytes the client requests are the same
bytes that exist in the torrent file. Remuxing and transcoding rewrite the
container, so a client byte offset no longer corresponds to any offset in the
downloaded file, and the piece calculation in step 2 stops holding.

Active streaming and transformed streaming are therefore two different origins,
not two modes of one endpoint:

| Delivery | Origin | Transformation | Range mapping |
| --- | --- | --- | --- |
| `active` | Torrent worker, EBS payload | None. Byte-exact passthrough. | Client offset equals file offset. |
| `direct` | S3 via CloudFront | None. | Client offset equals object offset. |
| `remux` | Transform worker, EBS derivative | Container rewritten, codecs untouched. | Client offset maps to the derivative, not the torrent. |
| `transcode` | Transform worker, EBS derivative | Codecs re-encoded. | Client offset maps to the derivative, not the torrent. |

The rules that follow from this:

- **Only byte-exact deliveries may stream from an incomplete asset.** An active
  torrent payload is served as `active` delivery and nothing else.
- **Remux and transcode require a complete, hash-verified source file.** They
  read a finished payload and write a derivative to the transcode cache. They
  never read a partially downloaded file, because a container rewrite needs the
  whole input index.
- **A derivative is an independent Range origin.** Once written, it is served
  like any other complete file. Its byte ranges have no relationship to piece
  indexes.
- **Delivery is chosen per playback and can change.** A playback that starts as
  `active` may be superseded by a `remux` delivery after the asset completes.
  The player follows the delivery named in its playback state rather than
  assuming the first URL remains valid.

This is why release selection matters more than it first appears: a release that
cannot direct-play cannot be watched until it has fully downloaded.

### Direct play policy

Selection uses the client's capabilities:

1. Prefer a release that can be played directly.
2. Otherwise choose a release that can be remuxed without re-encoding.
3. Transcode only when neither option works.

This is an infrastructure decision as much as a media decision. A smaller HEVC
file can cost more overall if every browser session requires live transcoding.

#### Direct play is the exception, not the default

Browsers play a narrow set of containers: fragmented MP4 with H.264/AAC, and
WebM with VP9/VP8. They do not play Matroska. Most 1080p peer-sourced releases
are x264 or x265 in an `.mkv` container, so a naive ranker that optimizes for
seeders and size will select an unplayable file almost every time, and every
playback will then wait for a complete download before it can be remuxed.

Container compatibility is therefore a **ranking input, not a post-selection
check**. The Search API scores container and codec compatibility against the
caller's declared capabilities before size and seeder health, so a slightly
larger compatible MP4 outranks a smaller incompatible MKV. Selection prefers, in
order:

1. MP4 or WebM with a compatible codec — plays directly, streams while
   downloading;
2. MKV with H.264/AAC — remuxable without re-encoding, but only after download
   completes;
3. anything requiring re-encoding — last resort, bounded by transcode capacity.

The cost consequence is the reverse of the usual assumption: the ranker spends
bytes to save CPU. Section 21's preference for direct play is achieved here, at
selection time, not later by adding FFmpeg capacity.

## 16. Job Processing and Idempotency

The Media API writes an asset reservation and an outbox record in one PostgreSQL
transaction. A publisher forwards the outbox command to SQS.

The worker processes commands using this order:

1. Read the command's stable idempotency key.
2. Check the current asset and job state.
3. Acquire or renew the worker lease.
4. Perform only the missing transition.
5. Persist progress and resume data.
6. Delete the SQS message after durable success.

SQS Standard queues use at-least-once delivery, so duplicate messages are an
expected condition rather than an exceptional one. [AWS SQS delivery semantics](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues-at-least-once-delivery.html)

Use a dead-letter queue after a bounded number of attempts. Operators can inspect
and replay DLQ items after correcting the failure.

## 17. Networking

Use one VPC across at least two Availability Zones.

```text
Public subnets:
- internet-facing ALB
- NAT gateways

Private application subnets:
- Media API Fargate tasks
- Search API Fargate tasks

Private data subnets:
- RDS PostgreSQL

Controlled P2P worker subnets:
- ECS EC2 torrent workers
- explicitly allowed peer ports
```

Security groups should allow:

- CloudFront to ALB according to the chosen origin-protection method;
- ALB to Media API and active stream targets;
- Media API and torrent workers to PostgreSQL;
- Media API to Search API;
- workers to required peer traffic; and
- no inbound public access to RDS, SQS, S3, or Secrets Manager.

Use an S3 gateway endpoint. Add paid interface endpoints only when their security
or NAT savings justify the hourly cost. External TMDB, tracker, and index-source
traffic still requires controlled internet egress.

## 18. Availability and Recovery

### Stateless services

Run at least two Media API tasks and two Search API tasks across different
Availability Zones. Use ECS target-tracking scaling based on CPU, memory, and ALB
requests per target. [AWS ECS service autoscaling](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/target-tracking-create-policy.html)

### PostgreSQL

Use RDS PostgreSQL Multi-AZ for production. Multi-AZ provides an automatically
managed standby and failover behavior. [AWS RDS Multi-AZ](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZ.html)

### Torrent workers

Each job has one owner worker and a renewable lease. If heartbeats stop:

1. The lease expires.
2. The job becomes claimable.
3. Another worker checks for durable S3 completion.
4. If incomplete payload storage is recoverable, it restores resume state.
5. Otherwise it restarts the partial download without creating a duplicate job.

Completed assets remain available through S3 and CloudFront even if every
torrent worker is unavailable.

### Degraded operation

| Failure | Expected behavior |
| --- | --- |
| TMDB unavailable | Serve unexpired or stale cached metadata. |
| One index source unavailable | Search remaining providers and record partial success. |
| No peers | Try the next ranked candidate after a cooldown. |
| SQS duplicate | Worker recognizes the existing job and performs no duplicate work. |
| Worker restart | Restore leases, resume data, and EBS payload state. |
| EBS full | Reject new cold playbacks and preserve active sessions. |
| S3 unavailable | Continue active EBS playback and delay promotion. |
| RDS unavailable | Existing byte streams may continue; new playbacks fail closed. |
| Unsupported codec | Remux or start a resource-limited transcode job. |

## 19. Security

- Authenticate users with Cognito or an existing identity provider.
- Authorize every playback against the requesting user.
- Use short-lived signed stream tokens bound to playback and asset IDs.
- Protect public routes with WAF managed rules and rate-based rules.
- Use private S3 buckets and CloudFront origin access control.
- Give every ECS task a separate least-privilege IAM role.
- Store secrets in Secrets Manager and rotate them where supported.
- Encrypt RDS, EBS, S3, SQS, and backups with KMS.
- Validate torrent file paths, file indexes, extensions, and declared sizes.
- Run libtorrent and FFmpeg as non-root containers with resource limits.
- Do not log magnet URLs, signed URLs, tokens, or full info hashes.
- Retain audit events for playback creation, worker ownership, promotion, and
  deletion.
- Apply explicit content-retention and takedown policies for the deployment.

## 20. Observability

Every request and job carries:

```text
request_id
playback_id
asset_id
job_id
worker_id
```

Log a redacted identifier instead of a complete info hash.

### Required metrics

- catalog request latency and TMDB cache-hit ratio;
- provider search latency and success rate;
- playbacks created by delivery type;
- completed-asset and active-asset reuse ratio;
- duplicate jobs prevented;
- torrent metadata acquisition time;
- time to first playable byte;
- buffer underruns and seek wait time;
- download/upload rates and connected peers;
- active streams per worker;
- EBS capacity, queue depth, and eviction count;
- S3 promotion duration and failure rate;
- FFmpeg job count, CPU, memory, and failure rate;
- SQS age of oldest message and DLQ depth; and
- RDS connections, storage, replication, and failover events.

### Proposed service objectives

| Operation | Initial objective |
| --- | --- |
| Cached catalog request | p95 below 500 ms |
| Create playback for completed asset | p95 below 1 second |
| First byte from completed S3 asset | p95 below 2 seconds |
| Control-plane availability | 99.9% monthly |
| Duplicate download prevention | 100% for committed asset reservations |

Do not define a fixed cold-torrent startup SLO. Peer availability is outside the
platform's control. Measure and report it separately.

## 21. Infrastructure Efficiency

The main AWS cost drivers will be media delivery, retained storage, NAT traffic,
and transcoding compute—not the API containers.

Use these rules:

1. **Prefer direct play.** Avoid FFmpeg CPU whenever possible.
2. **Deliver completed assets through S3 and CloudFront.** Do not proxy them
   through the Media API.
3. **Keep active data on EBS only while needed.** Promote once and evict the hot
   copy according to seeding policy.
4. **Use S3 Intelligent-Tiering for unpredictable access.** Do not enable tiers
   that require asynchronous restore when immediate playback is required.
5. **Use an S3 gateway endpoint.** Avoid NAT processing for S3 traffic.
6. **Scale stateless tasks to demand.** Keep safe minimum capacity in production.
7. **Scale workers by active streams, queue age, network, and disk—not CPU
   alone.**
8. **Do not introduce ElastiCache initially.** PostgreSQL and bounded in-process
   caches are enough at the expected starting scale.
9. **Do not introduce EKS initially.** ECS supplies the required scheduling with
   lower operational overhead.
10. **Back up metadata, not rebuildable cache.** S3 is the durable asset tier;
    do not create duplicate EBS backups of completed payloads.

### Capacity model

Estimate capacity using measured variables:

```text
peak_stream_bandwidth = concurrent_streams × average_bitrate × 1.25
hot_ebs_capacity       = active_download_bytes + hot_seed_bytes + transcode_cache
worker_count           = max(network_requirement, disk_requirement,
                             active_stream_requirement)
s3_capacity            = retained_completed_assets × average_asset_size
```

Load-test the worker's network and disk path before setting production limits.

### Where concurrency actually binds

Under load, most delivered bytes never touch an application server. Popular
titles are downloaded once, promoted to S3, and served from CloudFront
afterwards; the torrent worker only covers the cold-start window before
promotion completes. This is the property that makes the platform scale, and it
follows directly from the deduplication ordering in section 9.

A useful shape for planning, using 1080p H.264 at roughly 8 Mbit/s per stream:

| Path | Share of streams at scale | Binding resource | Notes |
| --- | --- | --- | --- |
| Completed asset via CloudFront | Majority | Edge capacity | No application server in the byte path. |
| Active torrent via worker | Cold starts only | EBS throughput, then NIC | The only tier that needs worker capacity. |
| Control plane | All sessions, tiny payloads | PostgreSQL round trips | Heartbeats dominate request count, not bytes. |

Measured ceilings that matter more than application language choice:

- **gp3 EBS delivers up to 1,000 MiB/s and 16,000 IOPS per volume.** At 8 Mbit/s
  per stream that is about 1,000 concurrent active streams, and materially fewer
  in practice because out-of-order piece writes contend with the random reads
  produced by seeking viewers. Plan against a measured figure, not the headline
  one. [AWS gp3 volume performance](https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html)
- **Instance network bandwidth** is the next limit; 1,000 concurrent streams is
  roughly 8 Gbit/s, so worker instance types must be selected for network
  performance rather than CPU.
- **Control-plane request volume is small.** Heartbeats at one per thirty seconds
  are the largest contributor, and playback creation is a single indexed upsert.
  The control plane is bound by database round trips, not compute.

### Worker process model

A torrent worker must run **exactly one application process per container**. The
torrent session is in-process state and an info hash is owned by one session, so
starting several worker processes behind one port silently breaks ownership:
requests routed to a process without the handle cannot be served, and the
failure looks like intermittent streaming rather than a configuration error.
Scale workers by adding containers, never by adding processes inside one.

For the same reason, the active Range path should hand verified byte ranges to
the kernel rather than copying them through the application, so that per-stream
throughput is governed by disk and network rather than by the request loop.

If measurement later shows the active origin is the constraint, it is the one
component worth reimplementing in a lower-level language: it is small, it has a
narrow interface, and it is the only place where per-byte cost is on the request
path. The control plane is not a candidate.

## 22. Scaling Stages

### Stage 1: production-shaped educational environment

- One AWS Region
- Two-AZ VPC
- Two Media API Fargate tasks
- Two Search API Fargate tasks
- One or two EC2 torrent workers, with worker-addressed stream routing
- RDS PostgreSQL Multi-AZ
- One SQS queue and DLQ
- Private S3 plus CloudFront

### Stage 2: growing concurrency

- Autoscale APIs from ALB and CPU metrics
- Add torrent workers and assign jobs by available disk/network capacity
- Add a dedicated transcode worker pool
- Add RDS Proxy only if connection pressure appears
- Replace per-worker target groups with capacity-aware stream scheduling

### Stage 3: large deployment

- Shard workers by asset or info hash
- Separate control-plane and streaming ALBs
- Use per-worker storage telemetry for scheduling
- Add cross-region metadata services only if users require them
- Keep media placement regional to avoid unnecessary replication and transfer

## 23. Infrastructure as Code and Delivery

Use Terraform modules for:

```text
network
security
ecs-cluster
media-api-service
search-api-service
torrent-worker-capacity
rds-postgresql
sqs-jobs
s3-media
cloudfront
observability
ci-roles
```

The delivery pipeline should:

1. Run linting, unit tests, contract tests, and integration tests.
2. Build immutable container images.
3. Scan images and dependencies.
4. Push images to ECR.
5. Produce and review a Terraform plan.
6. Apply database migrations as a controlled deployment step.
7. Deploy ECS services with health checks and rollback enabled.
8. Run smoke tests against catalog, playback, and Range endpoints.

Use separate AWS accounts or, at minimum, isolated environments for development,
staging, and production. Production secrets and media buckets must not be shared
with development.

## 24. Testing Strategy

Automated tests must use synthetic or openly licensed torrent fixtures.

Required scenarios:

- two playback requests create only one torrent job;
- a repeated SQS message does not create duplicate work;
- a completed S3 asset starts without contacting torrent sources;
- an active EBS asset attaches a second viewer;
- a worker restart restores resume data;
- a seek reprioritizes pieces and serves only verified bytes;
- the requested episode is selected from a multi-file torrent;
- a low-quality release is rejected;
- unsupported codecs select remux or transcode fallback;
- EBS pressure evicts eligible assets but never active or pinned ones;
- expired worker leases can be recovered safely;
- S3 promotion is retryable;
- CloudFront and active origins implement correct Range responses; and
- logs contain no magnets, tokens, or signed URLs.

## 25. Implementation Roadmap

### Phase 1: repository and contracts

- Introduce the target service directories as real implementations are added.
- Define shared API schemas and state enums.
- Preserve existing search behavior behind the internal Search API contract.

### Phase 2: catalog and control plane

- Add TMDB integration and attribution.
- Add PostgreSQL migrations and media identity.
- Add playback creation and asset reservation.

### Phase 3: AWS job path

- Add the transactional outbox.
- Add SQS and DLQ Terraform.
- Implement idempotent worker leases and commands.

### Phase 4: torrent worker and hot storage

- Add libtorrent session management.
- Add EBS layout and resume persistence.
- Add exact movie/episode file selection.
- Prove restart and duplicate-prevention behavior.

### Phase 5: active streaming

- Implement signed HTTP Range access.
- Add piece deadlines, read-ahead, seeking, and buffer state.
- Connect a basic browser player.

### Phase 6: durable delivery

- Promote complete assets to private S3.
- Add signed CloudFront delivery.
- Add lifecycle policies and EBS eviction.

### Phase 7: compatibility and hardening

- Add client capability negotiation.
- Add remux and bounded transcode workers.
- Add WAF, alarms, dashboards, load tests, and recovery exercises.

## 26. Final Design Rules

When evaluating a future change, preserve these principles:

- Identify media by TMDB ID, not title alone.
- Deduplicate before searching or downloading.
- Keep active random I/O on block storage.
- Keep completed authorized assets in private object storage.
- Stream complete assets through CloudFront, not application servers.
- Let exactly one worker own an active torrent job.
- Make every queued operation idempotent.
- Prefer direct play over transcoding.
- Protect active playback before reclaiming storage.
- Scale only the component whose measured resource is constrained.

