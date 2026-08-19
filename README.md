# Media Platform

An educational, production-shaped media platform: search TMDB metadata for a
movie or series, find a compatible torrent source, and start watching while
it downloads. Previously downloaded assets are reused instead of downloaded
again.

**Use this project only with public-domain, openly licensed, or otherwise
authorized content.** It does not implement DRM bypassing or access-control
circumvention, and it must not be pointed at unauthorized media. See
[`AGENTS.md`](AGENTS.md) for the full statement of scope and invariants.

## Architecture

```mermaid
flowchart LR
    User[Browser Player] -->|"/v1/catalog, /v1/playbacks"| Media[media-api :8000]
    User -->|"Range GET on stream_url"| Worker[torrent-worker :8002]

    Media --> TMDB[TMDB API]
    Media --> Search[search-api :8001<br/>internal only]
    Media --> DB[(postgres :5432)]
    Media --> Worker

    Search --> Sources[Torrent index sources]
    Worker --> Peers[BitTorrent peers]
    Worker --> DB
    Worker -->|"gp3 EBS in prod, named volume locally"| Data[(/data)]
```

- **`media-api`** is the only service the browser talks to. It resolves TMDB
  metadata, orchestrates playback (finding or starting a compatible asset),
  and mints stream URLs. It never exposes a magnet URL, info hash, filesystem
  path, or worker ID to the browser.
- **`search-api`** is internal-only: it ranks torrent releases for `media-api`
  and is never called by the player.
- **`torrent-worker`** owns the BitTorrent session and serves `GET
  /v1/streams/{playback_id}` with HTTP Range support, streaming
  hash-verified bytes as pieces arrive.
- **`player`** (`apps/player/`) is a static, framework-free browser app:
  search, pick a movie or an episode, and play it back with live download
  progress.
- **`postgres`** is the catalog ledger: it decides whether an asset or active
  job already exists, so concurrent requests for the same title attach to one
  download instead of starting duplicates.

Read [`SYSTEM_DESIGN.md`](SYSTEM_DESIGN.md) for the full target architecture
(including the AWS deployment shape), and [`AGENTS.md`](AGENTS.md) for the
repository's development standards and architectural invariants.

## Quick start

```bash
cp .env.example .env
# Edit .env and set TMDB_BEARER_TOKEN to a TMDB API bearer token.

docker compose up --build
```

Then open the player at <http://localhost:8080> and the media API's docs at
<http://localhost:8000/docs>.

By default `TORRENT_BACKEND=fake` (see `.env.example`). This runs the torrent
worker against a deterministic in-process simulation rather than a real
BitTorrent session — no real libtorrent install and no real peers are
required to bring the whole stack up and exercise it end to end. Set
`TORRENT_BACKEND=libtorrent` only on a machine with a working `libtorrent`
wheel for the `worker` extra; see
[`docs/decisions/0001-fake-torrent-backend.md`](docs/decisions/0001-fake-torrent-backend.md)
for why the fake backend exists and is the default.

## Services and ports

| Service         | Port | Purpose                                            |
| --------------- | ---- | --------------------------------------------------- |
| `player`        | 8080 | Static browser app (nginx), served read-only        |
| `media-api`     | 8000 | Public catalog + playback orchestration API         |
| `search-api`    | 8001 | Internal torrent-search ranking API                 |
| `torrent-worker`| 8002 | BitTorrent session + Range streaming origin         |
| `postgres`      | 5432 | Catalog ledger (database `media`, user `media`)     |

## Running tests and checks

```bash
scripts/dev.sh test    # pytest -q
scripts/dev.sh lint    # ruff check . && ruff format --check .
docker compose config --quiet
```

`scripts/dev.sh` also wraps the stack itself:

```bash
scripts/dev.sh up      # docker compose up --build
scripts/dev.sh down    # docker compose down
scripts/dev.sh logs    # docker compose logs -f
```

## Further reading

- [`SYSTEM_DESIGN.md`](SYSTEM_DESIGN.md) — full target architecture, database
  model, playback flow, storage lifecycle, and AWS deployment design.
- [`AGENTS.md`](AGENTS.md) — repository purpose, architectural invariants,
  development standards, and definition of done.
- [`docs/decisions/`](docs/decisions/) — architecture decision records for
  irreversible or otherwise notable choices.
