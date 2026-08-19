# 0001. A fake torrent backend behind a Protocol

## Status

Accepted

## Context

The torrent worker needs a BitTorrent session: adding torrents by magnet URL,
selecting and prioritizing files, tracking piece and byte progress, and
serving hash-verified bytes for Range requests as pieces arrive.

Two constraints make a real libtorrent session unsuitable as the *only*
implementation:

- **No Python 3.14 wheel.** This repository targets Python 3.12+ and CI/dev
  environments have moved to newer interpreters faster than `libtorrent`'s
  binary wheels have kept up. Pinning the whole platform to an older Python
  just to satisfy one dependency would hold back every other service.
- **Tests must never touch a real swarm.** `AGENTS.md` and `SYSTEM_DESIGN.md`
  both require that automated tests do not search live torrent providers or
  download copyrighted media, and that they run deterministically without
  external network dependence. A real libtorrent session talks to real peers
  over the internet; it cannot be sandboxed into a unit or CI test without
  either mocking most of its surface anyway or violating that rule.

## Decision

The torrent worker defines its torrent session behind a `Protocol` (session
lifecycle, file/piece selection, progress reporting, Range-capable byte
access). Two implementations exist behind that Protocol:

- a **fake backend**, which simulates a session deterministically in-process
  (synthetic progress, no network I/O, no real peers) and is the default via
  `TORRENT_BACKEND=fake`;
- a **libtorrent backend**, installed only through the optional `worker`
  dependency group (see `pyproject.toml`), selected with
  `TORRENT_BACKEND=libtorrent` on a platform where a compatible wheel exists.

The media API, search API, and player code never depend on which backend is
active; they only see the torrent worker's HTTP interface. `docker compose`
defaults `TORRENT_BACKEND` to `fake` so the full stack is runnable out of the
box without a working libtorrent install.

## Consequences

- The full stack (`docker compose up --build`) runs and is testable on any
  machine with Python 3.12+, including ones without a `libtorrent` wheel,
  because the default backend never imports it.
- Unit and integration tests exercise the fake backend exclusively, so they
  stay fast, deterministic, and incapable of reaching a real swarm — satisfying
  the "no live torrent providers, no copyrighted downloads" testing rule.
- Demonstrating real peer-to-peer behavior (actual piece arrival timing, real
  seeders/leechers) requires a machine where the `libtorrent` wheel installs
  and `TORRENT_BACKEND=libtorrent` is set explicitly; this is intentionally
  not the default.
- The Protocol boundary is now load-bearing: any future backend (e.g. a
  different torrent library, or a mock used only in tests) must implement the
  same interface, and behavioral drift between the fake and real backends is
  a risk that contract/integration tests should keep in check.
