# Repository Instructions

## Purpose

This repository is an educational media-platform project. Its long-term goal is
to combine:

- TMDB movie and series metadata;
- ranked torrent discovery;
- persistent, deduplicated downloads;
- playback while an authorized media file is downloading; and
- reuse of previously downloaded assets without downloading them again.

Use the system only with public-domain, openly licensed, or otherwise authorized
content. Do not add DRM bypassing, access-control circumvention, or features
whose purpose is copyright infringement.

Read [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) before making architectural or
infrastructure changes.

## Current State

The repository now contains the MVP skeleton of the platform: shared contracts
under `packages/contracts/`, the PostgreSQL schema under `migrations/`, the four
target services under `services/` and `apps/`, and a local `compose.yaml` stack.
The original `torrent_api/` service has been restructured into
`services/search-api/`, where it is an internal ranked-shortlist service rather
than a public magnet endpoint.

The AWS media platform described in `SYSTEM_DESIGN.md` is still the target
architecture, and the MVP does not implement all of it. S3 promotion, CloudFront
delivery, remux and transcode, authentication, and the Terraform infrastructure
do not yet exist. The local stack substitutes a `job_queue` table for SQS and
local disk for EBS.

## Target Components

Keep the number of deployable services small:

1. `media-api`: public catalog and playback orchestration API, including the
   TMDB client.
2. `search-api`: the existing torrent-search functionality, available only on
   the private service network.
3. `torrent-worker`: the stateful libtorrent session and active HTTP Range
   streaming origin.
4. `player`: a static browser application delivered through CloudFront.

AWS-managed infrastructure provides PostgreSQL, the job queue, object storage,
edge delivery, secrets, metrics, and logs. Do not introduce Redis, Kubernetes,
Kafka, or another database without a measured requirement that the current
design cannot satisfy.

## Architectural Invariants

These rules must remain true:

- TMDB IDs are the canonical identity for movies, series, seasons, and episodes.
- A magnet URL is an internal implementation detail and is never exposed to the
  browser player.
- PostgreSQL decides whether an asset or active job already exists.
- Torrent workers are the only processes allowed to write active torrent data.
- An info hash uniquely identifies a torrent job.
- A canonical media key identifies the requested movie or episode and quality
  profile.
- Concurrent requests for the same asset attach to one job instead of starting
  duplicate downloads.
- Active payloads use local or EBS block storage. Do not write incomplete,
  randomly arriving torrent pieces directly to S3.
- Completed authorized assets may be promoted to private S3 and delivered with
  signed CloudFront URLs.
- Active playback uses torrent-aware piece deadlines, not naive sequential
  download alone.
- Only byte-exact deliveries may stream from an incomplete asset. Remuxing and
  transcoding rewrite container offsets and therefore require a complete,
  hash-verified source file.
- Container compatibility is a ranking input, not a post-selection check. A
  release that cannot direct-play cannot be watched until it has fully
  downloaded.
- A torrent worker runs exactly one application process per container, because
  the torrent session is in-process state and an info hash has one owner.
- One torrent job may back many assets. A season pack is the ordinary case, not
  an edge case.
- Active, pinned, hash-checking, or leased assets cannot be evicted.
- SQS consumers are idempotent because messages may be delivered more than once.
- Full magnet URLs, credentials, signed URLs, and authorization headers are
  never written to logs.

## Intended Repository Layout

Move toward this structure incrementally; do not create empty packages solely
to match the tree.

```text
services/
  media-api/
  search-api/
  torrent-worker/
apps/
  player/
packages/
  contracts/
infra/
  terraform/
tests/
  integration/
  fixtures/
```

This restructuring is complete. `torrent_api/` no longer exists; its parsing,
ranking and provider code lives in `services/search-api/search_api/`.

## Development Standards

- Use Python 3.12 or newer for Python services.
- Prefer small modules with explicit ownership over generic service/repository
  layers.
- Keep network and storage adapters behind protocols so unit tests do not call
  external providers.
- Use asynchronous I/O for HTTP, database, queue, and torrent event handling.
- Validate external payloads with Pydantic models.
- Use UTC timestamps and store timezone-aware values.
- Use stable IDs in API responses; never expose filesystem paths.
- Make state transitions explicit and reject invalid transitions.
- Keep APIs versioned under `/v1`.
- Generate OpenAPI from the application and treat request/response schemas as
  contracts.
- Prefer direct play and remuxing over transcoding. Transcode only when the
  client cannot play the selected container or codec.

## State and Concurrency

- Use PostgreSQL transactions and unique constraints for asset deduplication.
- Use a worker lease with an expiry time for every active torrent job.
- Use an outbox or transactionally safe enqueue pattern when a database write
  must produce an SQS job.
- Treat every worker command as retryable and idempotent.
- Persist libtorrent resume data regularly and during graceful shutdown.
- Reconcile PostgreSQL, EBS files, S3 objects, and resume records during worker
  startup.

## Testing

Run the existing checks before handing off a change:

```bash
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q
docker compose config --quiet
```

New functionality must include:

- unit tests for deterministic parsing, ranking, and state transitions;
- API tests with external services mocked;
- contract tests between the media API, search API, and torrent worker;
- idempotency tests that deliver the same SQS message more than once;
- restart tests proving that existing payloads resume without redownloading;
- HTTP Range tests for complete and incomplete files;
- storage-pressure tests proving that active and pinned assets are not evicted;
- integration tests using synthetic or openly licensed torrent fixtures.

Automated tests must not search live torrent providers or download copyrighted
media.

## AWS Infrastructure

- Define AWS resources with Terraform; do not make undocumented console-only
  changes.
- Run stateless APIs as multi-AZ ECS services behind an Application Load
  Balancer.
- Run stateful torrent workers on ECS capacity backed by EC2 and gp3 EBS.
- Use SQS with a dead-letter queue for download and transcode jobs.
- Use private RDS PostgreSQL with Multi-AZ enabled in production.
- Keep completed objects in a private, encrypted S3 bucket and deliver them
  through CloudFront using signed access.
- Add an S3 gateway VPC endpoint so S3 traffic does not require a NAT gateway.
- Store credentials in Secrets Manager and use task IAM roles with least
  privilege.
- Encrypt EBS, S3, RDS, and SQS with AWS-managed or customer-managed KMS keys.
- Use CloudWatch metrics, structured logs, alarms, and OpenTelemetry traces.
- Use AWS WAF and rate limiting at the public edge.

Prefer an efficient ECS design over EKS. Add new managed services only after
documenting the operational benefit and expected cost.

## Documentation

Update `SYSTEM_DESIGN.md` when changing service boundaries, data ownership,
storage tiers, public APIs, security controls, or scaling strategy. Record
important irreversible decisions as short architecture decision records under
`docs/decisions/` when that directory is introduced.

## Definition of Done

A change is complete when:

- behavior and failure modes are implemented;
- tests cover success, retries, invalid input, and relevant recovery paths;
- logs and metrics make the behavior observable;
- no secret or magnet data is logged;
- storage and concurrency invariants remain true;
- documentation and infrastructure code agree with the implementation; and
- linting, formatting, tests, and configuration validation pass.

