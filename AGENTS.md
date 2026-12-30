# Repository Guide for AI Coding Agents

This file provides guidance for AI coding assistants (Claude Code, GitHub Copilot, Codex, etc.) working in this repository. It is the single source of truth and is mirrored as `.github/copilot-instructions.md`.

## Native-only service (2026-09-07)

Production dependencies exclude Pillow, Matplotlib and Pilmoji; they are in the development-only
`legacy-renderer` group. Service routes and heavy workers require a native payload and never invoke
legacy composers. Missing/stale native wheels or unresolved text fonts fail startup; setting
`HARUKI_DRAWING__USE_SKIA_PLOT=false` also fails startup. Roll back the image to restore an older backend.
Legacy compose functions remain for pixel-reference tools, not service recovery. References to fail-open
below describe the earlier migration and must not be reintroduced into production routes.

Release: CI (`.github/workflows/ci.yml`, job `renderer`) builds the renderer wheel once per commit on
GitHub-hosted runners; `main` builds the image from that same wheel after ABI, capability and native codec
smoke checks, and a tag re-tags that image (`release.yml`). Full Linux cold/pure-service
and strict warm parity remain manual acceptance via `scripts/skia_release_gate.py` or the optional
`renderer-release.yml` workflow; only that manual workflow requires a configured fixture runner/paths. Private MySekai and uncaptured symbol/stamps are
user-excluded diagnostic cases, not release blockers. The private real file was explicitly authorized
for migration in this task and remains untracked; preserve it and its implementation.

## Project Overview

Haruki Drawing API is a FastAPI-based image generation service for Project Sekai (プロセカ). It accepts JSON payloads and returns rendered PNG/JPG images (player profiles, cards, events, music, gacha, scores, charts, MySekai, etc.). It requires **CPython 3.14 free-threaded** (`-X gil=0`, a.k.a. 3.14t) and uses Granian as the ASGI server.

## Commands

```bash
# Run locally (requires Python 3.14t)
python -X gil=0 -m granian --interface asgi --host 0.0.0.0 --port 8000 src.core.main:app

# Run with uv
uv run granian --interface asgi --host 0.0.0.0 --port 8000 src.core.main:app

# Lint & format (ruff is the only linter; line-length 120)
# CI checks src, tests AND scripts — lint only src/ and you will still go red.
uv run ruff check src tests scripts
uv run ruff format src tests scripts

# Tests (needs the 3.14t interpreter; native Skia tests skip if the extension is not built)
uv run pytest -q

# Docker
docker compose up --build

# Load test (example)
python scripts/concurrent_fetch_images.py --base-url http://127.0.0.1:8000 \
  --endpoint /api/pjsk/sk/query --payload-file out/ci-sk-trend/sk_query_payload.json \
  --requests 20 --concurrency 4 --output-dir out/ci-sk-load-query --save-errors
```

## Architecture

**Entrypoint**: `src.core.main:app` — FastAPI app with a lifespan handler that enforces the free-threaded runtime, sets up logging, and schedules periodic tmp cleanup.

**Three-layer structure**:
- `src/core/` — FastAPI routers and endpoint definitions. `src/core/pjsk/` contains one router module per feature (card, music, profile, event, sk, chart, mysekai, etc.), all mounted under `/api/pjsk/`.
- `src/sekai/` — Domain logic and image drawing. Each subdirectory (card, music, profile, sk, mysekai, ...) contains models and drawer/rendering code. `src/sekai/base/` provides shared Pillow utilities (`painter.py`, `draw.py`, `img_utils.py`, `plot.py`) and the thread pool executor + image cache infrastructure (`utils.py`). `src/sekai/skia_renderer/` is the Python half of the Skia backend — see the Skia chapter below.
- `src/settings.py` — Pydantic-settings singleton loaded from `configs.yaml`. Access via `from src.settings import settings` or convenience module-level exports (e.g. `ASSETS_BASE_DIR`, `DEFAULT_FONT`, `EXPORT_IMAGE_FORMAT`, `JPG_QUALITY`).

**Key design decisions**:
- Requires free-threaded Python (no-GIL). The lifespan handler calls `_ensure_nogil_runtime()` and refuses to start when the GIL is enabled.
- CPU-intensive Pillow rendering is offloaded via `run_in_pool()` to the thread pool in `src/sekai/base/utils.py`. There is **no painter process pool** — it was a GIL-era design and was removed: on 3.14t there is no GIL to dodge, but pickling every decoded image across the boundary still cost ~48% of throughput at concurrency 8 while relocating, not saving, memory.
- A separate **isolated subprocess pool** (`src/core/heavy_render_pool.py`) runs only the two crash-prone heavy tasks (`HeavyTaskKind = "deck_recommend" | "chara_birthday"`), with its own queue limit and hard timeout. Everything else stays in-process. The backend-neutral `EncodedImagePayload` in `src/core/image_payload.py` is the common return type of the Skia `try_render_*_payload` functions; `heavy_render_pool.py` only keeps a compatibility re-export.
- All multi-step image loading should use `asyncio.gather` to overlap I/O + decoding across threads. See `docs/optimizations.md` §3.
- **Every image response leaves through the async exit `encoded_image_payload_to_response` (`src/core/utils.py`, always `await`ed — `tests/test_route_exit_awaited.py`) as ONE Response body — bytes or the artifact JSON.** Do not turn them back into a `StreamingResponse` over a `BytesIO`: the bytes are already whole in memory (nothing to stream), and Starlette drives a *sync* iterable through `iterate_in_threadpool` — while `BytesIO` iterates by **line**, so a binary PNG splits on every `0x0A` byte. That shipped for a long time: ~384-byte chunks, ~2,300 thread-pool round-trips per 870 KB image (~19,000 for a 7.3 MB card/box), no `Content-Length`, and **32x less throughput** (0.78 → 24.8 req/s on deck/recommend at concurrency 8). It hid because it is functionally *correct* — every byte arrives — and because `request.end elapsed=` is stamped when the endpoint returns the Response object, before the body is ever sent, so the server logged 0.12s while the client waited 10s. `tests/test_image_response.py` (bytes) and `tests/test_artifact_exit.py` (artifact JSON) assert the ASGI body-message count is 1; that count is the only thing that betrays it.
- Static assets (fonts, images, triangles) live in `data/` and are configured via `configs.yaml`. In Docker, the host data directory is mounted at `/pjskdata/Data`.

## Image Cache Infrastructure (`src/sekai/base/utils.py`)

Three independent in-memory caches. They do **not** share a key shape — only the two file-backed pools use the
6-tuple:

| Cache | Key | Routing | Typical Use |
|---|---|---|---|
| `_image_cache` | `(full_path, mtime_ns, file_size, target_w, target_h, resample)` | general (default) | site backgrounds, card arts, large assets |
| `_thumb_cache` | same 6-tuple | paths containing `"thumbnail"` | small icons, high reuse, high count |
| `_composed_image_cache` | sha256 hex **string** from `build_rendered_image_cache_key()` | explicitly via the composed-cache APIs (`get_composed_image_cached(cache_key: str)`) | decoded `PIL.Image` of an already-composed page, TTL-based |

In the 6-tuple, the `resample` element matters: the same file at the same target size resized with a different filter
is a **different** entry (`(0, 0)` target means "no resize", and then `resample` is `0` too). Don't drop it from a key.

`_composed_image_cache` is a `_TTLImageCache` and stores **decoded images**, not encoded PNG/JPG bytes — the encoded
composed-image disk cache below is simply the L2 tier of that same cache — same sha256 key, PIL image in,
PNG on disk, PIL image out — and it holds sub-page FRAGMENTS (event/vlive list entries, profile modules),
not end-result responses. The only encoded response bytes cached anywhere are **honor's**, in
`skia_payload_cache` — card/box and card/list had theirs removed (they bake the wall clock into the page; see the
Skia chapter), and every other endpoint re-renders.

**A rendered-image cache key carries two things the request does not.**

1. **A fingerprint of the drawing code**, folded in for you by `build_rendered_image_cache_key()`:
   `renderer_code_fingerprint()` is a sha256 of every `.py` under `src/` — **content, not mtime**, or every image
   rebuild would throw the whole disk cache away. It exists because the composed-image L2 lives under `data/`, which
   is a **mounted volume** in Docker and outlives a deploy: without it, a new build cheerfully served the *old* pixels
   off the volume for up to the 7-day TTL. Reproduced across two processes with the volume kept between them.
2. **Asset signatures, which are yours to pass.** Either `collect_asset_signatures(ASSETS_BASE_DIR, material)`, which
   stats every path-shaped string in the key material (what `event/drawer.py` does), or a dict of
   `get_image_asset_signature()` calls built from a manifest the loader also uses (what `honor/drawer.py` does — it
   iterates `HONOR_ASSET_MANIFEST` in `honor/assets.py`, so a new image field added there is keyed automatically; a
   path list written out by hand would drift silently, so **prefer the collector or a shared manifest**). Without them, an asset **replaced** at a
   path the request already names — or one that finally **arrives** after a `?` placeholder was cached in its place —
   does not move the key, and the stale picture is served until the entry expires. `vlive/drawer.py` keys on the JSON request, collected asset signatures, the drawn type tag and the exact displayed
   start/end/status strings. Its native preparation lookup reuses a fragment before asset loading/layout;
   the footer remains outside the fragment, and countdown changes within a minute invalidate the entry.

`tests/test_asset_signature_cache_key.py` pins both. A new page/fragment cache must satisfy it.

In mirror mode a signature's `resolved_path` is `mirror:<object_key>`, without the revision directory. Cloud publishes a
new asset revision every few hours and the mirror hard-links each untouched object into it (same mtime, stamped from
the remote last-modified, same size), so signing the revision directory changed every mirrored key on each publish.
A re-uploaded object gets a new last-modified and still moves the key, even when its bytes are unchanged.

Resize results are **also** cached in the same general/thumb pool — see `get_img_resized()` and `get_img_resized_long_edge()`. Always prefer these over per-request `dict` caches; the global pool persists across requests.

Sizes are configured in `configs.yaml` under `drawing.*` and exported as `IMAGE_CACHE_SIZE`, `THUMB_CACHE_SIZE`, `COMPOSED_IMAGE_CACHE_SIZE`, with their `*_MAX_BYTES` companions. Setting a size to `0` disables that pool.

**The Skia payload cache has no knob of its own.** `payload_cache.py` builds it from `COMPOSED_IMAGE_CACHE_SIZE` /
`COMPOSED_IMAGE_CACHE_MAX_BYTES` / `COMPOSED_IMAGE_CACHE_TTL_SECONDS` — the same three keys that size
`_composed_image_cache`. So those three `composed_image_cache_*` keys size **two** independent pools, and zeroing any
one of them (it needs size, bytes *and* TTL all `> 0`) silently disables honor's encoded-response cache too.

Beyond these three there are two disk tiers, both swept periodically by the lifespan handler (`_cleanup_disk_caches`
in `src/core/main.py`): the composed-image disk cache (`data/utils/composed_image_disk_cache`, TTL-based) and
`Painter`'s own disk cache (`PAINTER_CACHE_DIR`, swept via `Painter.cleanup_old_disk_cache()`).

Sweeping is where the symmetry ends — **the two tiers are not both observable.** `GET /cache/stats` returns
`{"status": "healthy", "caches": get_runtime_cache_stats()}`, and that dict has ten keys: `image_cache`, `thumbnail_cache`,
`composed_image_cache`, `composed_image_disk_cache`, `native_fragment_cache` (bounded native sub-page rasters; see below), and
`skia_payload_cache` (another in-memory pool, owned by
the Skia chapter below — the three caches in the table above are not the whole dump), `native_renderer_cache`
(the Rust Moka raster/dimension caches, or `available=false` when the extension is absent), and
`custom_profile_caches` (the custom-profile renderer's process pools in
`src/sekai/profile/custom_profile/cache.py`: parsed TMP metadata tables, glyph SDF/contours, sprite/atlas decodes —
keyed with file signatures like everything else, sized by `custom_profile_glyph_cache_*` /
`custom_profile_sprite_cache_*`, and unlike the other cache knobs **on by default**: the renderer's 1.5s+ cold path
*was* these caches dying with each request), plus two that are not caches: `asset_mirror` (the asset mirror's
counters, `enabled=false` unless `assets.source` is `mirror`; its `version_changes` counts only the polled
process version, so read `request_revision` / `request_revision_changes` for Cloud's per-request
`X-Haruki-Asset-Revision`, and a `mirror.revision_index_mismatch` log line for a revision the bucket's
pointers do not add up to) and `missing_assets` (`{"total", "by_reason"}` from
`src/core/missing_asset_telemetry.py`). The `Painter` disk cache has no
`stats()` and appears nowhere in `src/core/health.py`; to size it you have to look at the directory.

### Native fragment cache

`src/sekai/skia_renderer/fragment_cache.py` stores native-rendered **fragments**, never complete
clock-bearing pages. Explicit `CanvasImageBox.cache_key` callers retain the same request/layout/time-key
contract as Pillow's composed cache. Fast hits also check natural size, renderer/font configuration, drawing
code and every recorded asset/font signature; TriangleBg fragments additionally check the actual background
hour. A direct subtree (honor badge) uses its complete IR as key material. Asset-backed subtrees and
native-generated placeholder bytes
are eligible; arbitrary encoded inputs and Pillow rasters remain ineligible. Placeholder-bearing callers
must include missing-asset signatures so arrival invalidates the key. Nothing is stored while the request has
a missing asset, with one exception: a prepared child canvas (`prepare_cached_canvas`) whose own factory,
lowering and drawing recorded none is judged in its own nested missing-asset scope
(`begin_nested_missing_asset_scope`, which still forwards every miss to the request). Before that, one
unreleased banner made all ~230 event/list entries miss on every request. Shared dependency stats are reused
only within one IRPainter scene. Pillow-bicubic fragments cache their final resized raster (keyed by
destination size and filter); other filters keep the natural raster to preserve blend rounding.
On insertion, the optional native `decode_fragment_rgba` decoder materializes immutable premultiplied
RGBA bytes once; the same bounded pool owns and charges those bytes. Old extensions and fragments over
64 MiB keep PNG transport. Never unpremultiply these cached pixels: that can change alpha edges.
Integer 1:1 cached placements draw directly; already-resized Pillow-bicubic fragments use nearest
placement, matching RasterSubscene. Asset-backed PreResizedImageBox caches the two-stage result,
including the intermediate size, final size, filter and live asset signature in the key.
`require_asset_backed=True` placement still emits assets directly. Cache misses preserve native
RasterSubscene sampling semantics; do not render an isolated fragment as a plain root and introduce another
asset resampling pass. The honor watermark remains outside the cached badge and is redrawn per request.

`base/canvas_cache.py::prepare_cached_canvas` can query this same pool before a child factory
loads assets or builds its widget tree. Native callers pass an async page factory to
`render_canvas_payload`; the request-scoped preparation context supplies renderer options and
validates dependencies. A hit returns dimensions plus a strong immutable fragment reference,
so concurrent eviction/clear/expiry cannot turn the in-flight child into an empty render. A miss
builds the original shared tree. Reference builders have no native preparation context and always
build that tree. Prepared children must be embedded through CanvasImageBox in the same native
request; misuse fails explicitly. Keys include all request/layout/time inputs and missing-asset
signatures, plus renderer context and code. Natural-size fragments support downstream resizing;
page time/background/watermark stay outside the entry cache. No separate size/index pool exists.
Sign a prepared child's key with `await fetch_and_collect_asset_signatures(...)` (event/list, vlive): keys are built
on the event loop, where an asset still only in the bucket signs as missing; the factory then fetches it, so the next
request's key differed and every entry with a fresh asset missed twice (event/list in production needed a third
request per node and revision). The fetching collector pulls those keys first on the asset fetch pool and signs
what is on disk, so the factory loads exactly the signed files. Do not re-sign after the factory instead: a
candidate list can select its fallback and then see the preferred file arrive, which would publish the fallback
under a key that says the preferred one is present.

This is a separate process pool using `composed_image_cache_size`, `composed_image_cache_max_mb` and TTL;
those knobs now size three independent pools (Pillow composed, honor response, native fragment). Weight is at
least width × height × 4 plus dependency metadata. `/cache/stats` exposes `native_fragment_cache`, and
`clear_runtime_memory_caches` clears it. Strict cold parity bypasses fragment lookups; warm parity must run
on every change here. Benchmark **full responses**: `Case.route_watermark` must also be applied to Pillow,
or honor's footer is charged only to Skia and makes the comparison invalid.

### Native triangle background tiles

Only a scene's top-level, full-size, untransformed `TriangleBg` may reuse immutable raster tiles.
The tiles live in their **own** Rust pool, `HARUKI_SKIA_BACKGROUND_CACHE_MB` (**default 0, i.e. off**; a
positive value opts in), never in the asset raster pool. It is off because it never paid: in its own 64 MiB
pool the three production nodes made about 1,100 lookups in 17 hours (2026-12-17/18) and got **0 hits**,
while the pool sat full (over 1,000 evictions per node). A page must repeat its exact size within the few
minutes its fractional-hour palette holds. A disabled pool counts no bypasses. The tiles used to share the asset pool: the key carries the canvas height and page
heights follow their content, so production hit about 1 background in 400 while every miss admitted up to a
quarter of the asset pool and evicted resized assets that did repeat. Quantising the height would change
the scatter and every page's pixels, so do not "fix" the hit rate that way. Each tile is at most 512 rows
and obeys `HARUKI_SKIA_RASTER_CACHE_MAX_ENTRY_MB`; admitting one background requires its pixels plus
conservatively repeated key metadata to fit within half of the background pool.
Cached tile references also count against the current scene's remaining memory budget. Oversized,
scaled, nested or clipped backgrounds use the original drawing path.

The key contains canvas dimensions, the resolved palette bytes and every caller-provided triangle field.
It does not round the clock or assume the scatter is constant: fractional-hour color changes and hourly
scatter changes invalidate whenever they change drawing inputs. Cache misses draw the original complete
background, then capture tile snapshots from it; rendering translated tile gradients would change rounding.
All tiles must be available before replay starts, and strong image references survive concurrent eviction.
Foreground widgets, glass, countdowns and watermarks are drawn afterward on every request.
`/cache/stats` → `native_renderer_cache` exposes `background_cache_hits/misses/bypasses/entries/bytes/
max_bytes/evictions` and `background_cache_hit_rate`; the existing runtime clear removes the tiles.
The asset raster pool reports process-wide `raster_cache_hits/misses/coalesced/oversize/evictions` (size-policy
removals, not clears: moka's `RemovalCause::Size` counts both capacity evictions and new entries TinyLFU declines
to admit, and the same holds for `background_cache_evictions`) and `raster_cache_hit_rate` next to its `entries/bytes`; the per-scene
`native_metrics` counts are separate. A pool at `raster_cache_max_bytes` with a steady eviction count and a
low hit rate is undersized.

### Native text and fallback SDF caches

Ordinary page text uses main's native Skia glyph rendering with shared BASIC layout metrics.
Embedded NativeSubtree canvases retain native FreeType BASIC, matching the Pillow-composed
fragments they replace; explicit mask-lerp text also retains BASIC. The event_list page keeps
BASIC because its existing pixel budget is tighter than main's Skia glyph drift.
This compatibility choice lives in the renderer, not duplicated drawer layout. Cache hits and
misses must use the same text policy; do not globally change all fragments to Skia glyphs.

FreeType BASIC text masks and their metrics are reused in a bounded Rust Moka pool. Color,
position, baseline placement and mask-lerp blending remain outside the cache. Keys carry the
resolved font path and live signature, exact font size and text; a hit still checks the current
request's pixel budget. `HARUKI_SKIA_TEXT_MASK_CACHE_MB` defaults to 64 MiB; `0` disables it.
This is an independent per-process budget, read once when the pool is initialized. Mutable
FreeType faces remain thread-local. `/cache/stats` → `native_renderer_cache` exposes
`text_mask_cache_max_bytes/entries/bytes/hits/misses/bypasses`; the normal runtime cache clear
also clears masks. A pinned in-flight mask survives eviction. This is not a whole-page cache.

Custom-profile source-font lookups can cache a **confirmed cmap absence** as immutable
`SourceGlyphAbsent` metadata in the existing `GLYPH_CONTOUR_CACHE`, under a separate key namespace.
The key carries the absolute resolved source path, live `(mtime_ns, size)` and codepoint; cmap membership
is independent of font size. FreeType still runs first, so recovered native metrics take precedence.
Only a successfully parsed FontTools cmap can publish the marker, after a second matching file signature;
import/read/parse failures are never persisted. FontTools handles remain request-local and are reloaded
when their signature changes. Marker weight includes the path/key metadata; glyph-cache limits, stats
and clear/disable behavior are unchanged. This avoids rebuilding a large cmap on every request merely
to rediscover that a font lacks a character such as `〜`; it never substitutes or removes the character.

Source-font readers now come from `custom_profile/source_font.py`: lazy FontTools tables,
index-based lookup labels for TrueType/CID CFF, and selected TrueType glyf/hmtx/vmtx entries.
They preserve FontTools' composite handling, `lsb - xMin` correction, fractional CFF commands,
and the original cmap choice. Named CFF fonts keep StandardEncoding names for seac; CFF2/VARC
and variable TrueType retain the generic reader. These are drawing-only readers, not font editors.
One reader is reused within the request's existing TMPFontLibrary; its context manager locks
all table/cursor access because reference rendering can parallelize layers of a single card.
It reads bytes into memory so lazy CFF reference cycles cannot retain OS file descriptors.

`TMPGlyphTable` is a read-only Mapping inside the existing bounded TMP metadata entry. It captures
raw rows when the asset signatures are recorded and materializes frozen TMPGlyphMetrics only
when accessed. Keys never change; first-value publication is synchronized and failed conversions
are not retained as successful metrics. Metadata invalidation/clear and the eight-entry limit
are unchanged; do not add a second pool or defer asset file reads beyond signature capture.

The optional native `source_outline_sdf` helper evaluates the original NumPy float32 distance/winding
loop on already flattened FontTools contours. It does not substitute Skia/FreeType glyph geometry.
It uses separate float32 operations, wrapping int16 winding and ties-to-even gray8 quantization.
Inputs are bounded to 16,777,216 pixels, 262,144 points, 500,000,000 point-pixel operations and
finite coordinates within 1e9; oversized/unsupported Python calls retain the original NumPy path.
This helper added no cache or IR node and did not change the IR capability (now 33; see below). Rebuild the wheel to get this helper;
older extensions keep the NumPy calculation. Cold/warm parity AND before/after PNG checks are
required: current Pillow and Skia share this arithmetic helper, so their agreement alone is insufficient.

Custom-profile fallback glyphs now share `GLYPH_SDF_CACHE` with dynamic glyphs. Their values
retain exact float32 samples in immutable `FloatField` bytes; charge four bytes per sample plus
key metadata, never the dynamic gray8 estimate. Keys include mask dimensions/content digest,
spread, threshold and algorithm version. They use the existing `custom_profile_glyph_cache_*`
settings, stats and clear lifecycle; no additional glyph pool or dependency is introduced.
Scene/layer memory checks still happen before lookup. New glyphs still execute the original
EDT algorithm on a miss.

The cold parity CLI and fresh no-Pillow checks explicitly disable these text/glyph caches before
imports so a hit cannot hide broken computation. Warm parity keeps them enabled and clears them
through the public runtime entry point for its cold reference. Run both after changes to either
cache. Warm throughput must be measured separately from correctness gates.

## Configuration

`configs.yaml` at the project root (or `configs.docker.yaml` in Docker). Environment variables with the `HARUKI_` prefix and `__` nesting also work (e.g. `HARUKI_DRAWING__THREAD_POOL_SIZE=16`) and **take precedence over the YAML file** — `Settings.settings_customise_sources` deliberately orders `env_settings` ahead of the yaml-derived init kwargs, so an operator can override a key at runtime even when it is written in `configs.yaml`.

Notable `drawing.*` keys:
- `thread_pool_size` — default thread pool size (CPU-bound rendering).
- `isolated_worker_pool_size` / `isolated_worker_queue_limit` / `isolated_worker_queue_timeout_seconds` / `request_hard_timeout_seconds` — the heavy-task subprocess pool (`src/core/heavy_render_pool.py`). **Size it to the CPU allocation, not higher.** The workers are spawned at boot and never recycled except on crash, and each builds its *own* asset/font/raster caches: measured in the image, one grows from 47 MB idle to ~500 MB after serving, and the pool plateaus at ~270 MB × N. `deck_recommend` is a CPU-bound search (~12 s), so oversubscribing the CPUs buys nothing: 8 workers vs 2 was 6% p50 latency for 1.5 GB of RSS.
- `overload_max_inflight_requests` / `overload_retry_after_seconds` — optional overload guard; reject new requests with `503` once in-flight requests exceed the threshold.
- `readiness_unhealthy_inflight_requests` / `readiness_unhealthy_cgroup_percent` / `readiness_unhealthy_asyncio_tasks` / `readiness_unhealthy_rss_mb` — readiness thresholds used by `/ready`; once exceeded, the service reports `503` so orchestration can stop routing more traffic. **The memory gate is `readiness_unhealthy_cgroup_percent`** (default 90): `read_cgroup_memory()` reads `memory.current` against `memory.max` (cgroup v2, falling back to v1's `usage_in_bytes`/`limit_in_bytes`), so it sees the whole container — including the heavy-render workers, which are separate processes and hold most of the memory (~500 MB each warm, versus a parent that idles at 267 MB while the cgroup is at 585 MB). It is a *percentage* precisely so it cannot be set above the hard limit and become unfirable. Outside a memory-limited cgroup (bare metal, macOS, unconstrained container) it reads `None` and the gate simply does not apply. **`readiness_unhealthy_rss_mb` is `0` (off) by design**: it reads `/proc/self/status` VmRSS — the *parent only* — which grows with concurrency (483/757/838/958 MB at 1/4/8/12 concurrent card/box), so it behaves like a miscalibrated concurrency gate that fires before the explicit `readiness_unhealthy_inflight_requests` one, while still being blind to the memory that actually fills the cgroup.
- `image_cache_size` / `image_cache_max_mb` — general image LRU.
- `thumbnail_cache_size` / `thumbnail_cache_max_mb` — dedicated thumbnail LRU (recommend 4096 / 256MB).
- `composed_image_cache_size` / `composed_image_cache_max_mb` / `composed_image_cache_ttl_seconds` — the
  decoded-**fragment** cache (event/vlive list entries, profile modules, honor's composed badge), *not* a
  final-output cache. These same three keys also size the **Skia payload cache** (honor's encoded responses),
  so zeroing any one of them disables **both** pools — see the cache chapter.
- `export_image_format` — `"png"` or `"jpg"`.
- `jpg_quality` — JPEG quality (1–100), only applied when format is `"jpg"`.
- `custom_profile_glyph_cache_size/_max_mb`, `custom_profile_sprite_cache_size/_max_mb` — the custom-profile
  process pools (see the cache chapter). **On by default**; zero a pair to disable that pool (the rollback knob).
- `debug_dump_request_dir` / `debug_dump_request_paths` — raw request-body capture for parity fixtures/debugging.
  Off by default; enable via `HARUKI_DRAWING__DEBUG_DUMP_REQUEST_DIR` + `_PATHS` (comma-separated path-prefix
  whitelist) for a short window, then unset. Dumps carry raw player payloads, so the dedicated dir/files are
  created owner-only (0700/0600) and every write prunes dumps older than 24h from that dir — forgetting to
  unset the env must not leave bodies on disk indefinitely. (The tmp sweeper never scans directories, so this
  self-pruning is the only retention the dumps get.)
  The middleware dumps the *raw* bytes precisely because they are the parity fixture format (a route-level dump
  would re-serialize the parsed model).
- `debug_log_request_content` — off by default: the `request.start` line has only the size, digest and content type
  of the body. On (`HARUKI_DRAWING__DEBUG_LOG_REQUEST_CONTENT=true`), it adds a 512-character preview, the JSON shape
  and the profile ID. That is player data: enable it for a short window, then unset it.
- `use_skia_plot` — the Skia gate (default `true`). By convention it is **not** written into `configs.yaml`; flip it with `HARUKI_DRAWING__USE_SKIA_PLOT`. See the Skia chapter below.

Object storage (all off by default, documented in `docs/artifact-storage.md`): `storage.*` is the artifact output
(write side), `assets.source=mirror` + `assets.mirror.*` the on-demand asset mirror, and `assets.user_upload.*`
(`HARUKI_ASSETS__USER_UPLOAD__ENABLED`) the read side for Cloud-written profile backgrounds — `bg_settings.img_path`
is `user_upload/profile_bg/<server>/<file>`, which is both today's path under `assets.base_dir` and the object key
in the `user-upload` bucket (`src/assets/user_upload.py`; a miss falls back to the local file, then the default
background). Provider blocks share one vocabulary (`StorageProviderSettings`) and `root` stays empty on every slot.

`get_asset_image_refs` resolves warm keys in 16-key render-pool batches but defers every key whose first
candidate is a bucket key not yet on disk to a separate lazy **asset fetch pool** sized by
`assets.mirror.fetch_concurrency`, one key per task. Resolving cold keys inside the batch made each batch fetch
serially and capped a cold list's fetch concurrency at `drawing.thread_pool_size`, however high
`fetch_concurrency` was. `get_image_asset_signature` never calls the mirror on the event loop (cache keys are
built there; the mirror would refuse anyway), so `asset_mirror.skipped_on_loop` counts only real misuse.

Run exactly **one** Granian worker per container (`--workers 1`, the Docker default). The free-threaded Granian
build runs workers as *threads of one process*, so `--workers N` starts N lifespans against the same module
state: N event loops share one render thread pool and one mirror root. `lifespan.shared_process` is logged when that
happens. Logging setup is serialised because concurrent `coloredlogs.install` calls used to leave duplicate root
handlers and double every log line.

## Proprietary Files: `src/sekai/mysekai/drawer.py` and `src/sekai/mysekai/content_drawer.py`

Both files are **public placeholder stubs** in the open-source repository. They export the same async function signatures consumed by `src/core/pjsk/mysekai.py` (and by the parity scripts) but raise `NotImplementedError` at runtime. `content_drawer.py` covers the JP 7.0.0 shop / bulk harvest / blueprint term views; its `try_render_*` stubs raise too (rather than returning `None`), so an unmounted deployment answers 500 naming the placeholder. `housing_drawer.py` and every request model in `model.py` stay public.

For deployment:
- The real implementations live locally as `src/sekai/mysekai/drawer.real.py` and `src/sekai/mysekai/content_drawer.real.py` (both gitignored, excluded from the Docker context, and guarded untracked by `scripts/ci/repo-guards.sh`).
- For bare-metal: rename `drawer.real.py` → `drawer.py` and `content_drawer.real.py` → `content_drawer.py` before launching.
- For Docker: bind-mount each real file over its stub (see the commented-out volumes in `docker-compose.yaml`).
- Tests that exercise the real implementations are not in this repository either; public tests cover the models, the route contract and the stubs. The parity scripts treat both as private, non-release-blocking cases (`mysekai-real`, `mysekai-content-real`) that skip when the `.real.py` file is absent.

**Do not delete or rewrite `drawer.real.py` / `content_drawer.real.py` if they exist locally** — they are the production implementations. Only modify the stubs when the public API surface needs to change.

## Skia Backend (`rust/haruki_skia_renderer` + `src/sekai/skia_renderer/`)

Drawing endpoints render through a Rust + Skia extension (PyO3, built with maturin). Python builds a widget
tree, `IRPainter` lowers it to a JSON IR, and Rust rasterizes and encodes it. Pillow is retained only as a development pixel reference.

**IR-first rule.** The widget tree (`src/sekai/base/plot.py`) is the *only* layout carrier for a drawing
endpoint. Both backends draw the same tree. If a primitive is missing, add it to `Painter` **and** to
`IRPainter` so both backends stay in step — do not special-case a backend inside a drawer with
`isinstance(p, IRPainter)`. A hand-written scene builder (`IRBuilder` used directly, bypassing the tree *and*
`IRPainter`) needs a specific justification; **three endpoints still do it** and they are the exceptions, not the
rule:

- `src/sekai/chart/drawer.py` — the chart pixels come from `pjsekai_scores_rs`; the IR only adds the watermark
  footer around them.
- `src/sekai/honor/skia.py` — the badge's **watermark footer** only (a `SelfImage` strip of the badge's own
  bottom rows plus two shadowed text lines — the widget tree cannot express that). The badge itself is a shared
  widget subtree: `honor/widget.py::HonorBadgeBox`, built by `build_honor_badge_canvas()`, which **both** backends
  consume — Pillow renders it with `get_img_sync()`, Skia splices its IR under the footer with
  `IRBuilder.splice_root_children`. **The layout exists once.** (An earlier version of this file claimed honor
  duplicated its layout in Pillow and IR; that stopped being true when honor moved onto the shared tree, and the
  stale warning cost real time.)
- `src/sekai/profile/custom_profile/skia.py` — no plot.py tree exists to lower: the layout carrier is the Unity
  card JSON. `PNGRenderer.build_native_contents()` supplies the shared z-order and its asset/layout helpers feed
  backend-neutral Card/General/Collection display lists plus Honor subtrees. Static images and shapes stay as
  paths; Card/General/omikuji widgets replay shared display lists, and Honor/HonorDeck splice shared subtrees.
  Native text may transport immutable A8/float32 scalar glyph fields through `mem:`; these are TMP data, not
  Pillow RGBA rasters. A successful native render must not call a Pillow pixel composer. An unresolved visible
  element rejects the request. The canvas base is OPAQUE WHITE.
  TMP parsing and logical geometry remain shared. Native FreeType metrics preserve the legacy BASIC layout.
  `SdfQuad` shades neutral glyph fields with native bicubic resize/warp; optional `SdfAtlasQuad` and `SdfFontQuad`
  descriptors defer field generation from assets/fonts. Keep the audited scalar path's shading and per-character
  rotation order: replacing it with a different native primitive can still change pixels. The scalar derivation
  exists once in `tmp_sdf_shading_scalars`; regenerate Rust golden fixtures with `scripts/gen_sdf_quad_golden.py`
  when its math changes. Native cached fragments use raw premultiplied RGBA transport (capability 29), avoiding
  lossy unpremultiply/premultiply round trips through PNG at translucent edges.

Card List is **not** one of them any more — it and Card Box have no dedicated scene builder and draw the shared
`plot.py` widget tree like everything else.

**Pillow retirement is a separate gate.** `IRPainter` and `Painter` now share the pure
`base/paint_context.py` interface; colors, image refs, font metrics and text layout no longer
import the Pillow renderer on the native path. `scripts/skia_no_pillow.py` exercises each real
payload in a fresh process with all `PIL` imports rejected and requires a successful native
render. `skia_parity_sweep.py --strict` requires this evidence as well as pixel parity.
See `docs/pillow-retirement-status.md` for current blockers; a `skia` backend label alone does
not authorize deleting the fallback. Event/vlive list entries now use nested Canvas trees;
these entries no longer use the old composed-image disk tier (Pillow still has the bounded
in-memory fragment cache, and native rendering uses native asset caches).

**Native required.** Missing/stale extensions fail startup. `try_render_*_payload` may return `None`
for a declined render; service routes and heavy workers reject it through `require_native_payload`.
Never reintroduce a service call to a legacy composer. Reference tools may still use the Pillow implementations.

**One switch, env-only** (`HARUKI_` prefix, `__` nesting): `HARUKI_DRAWING__USE_SKIA_PLOT` (default on). It is the
only Skia gate — the older per-endpoint gates (`use_skia_card_list`, `use_skia_card_box`) are gone.
The service requires it to remain true; false refuses startup. Roll back to an earlier image to restore
an older backend. Renderer tunables: `HARUKI_SKIA_PNG_ENCODER`,
`HARUKI_SKIA_RASTER_CACHE_MB`, `HARUKI_SKIA_RASTER_CACHE_MAX_ENTRY_MB`, `HARUKI_SKIA_RASTER_CACHE_OVERSAMPLE`,
`HARUKI_SKIA_BACKGROUND_CACHE_MB`,
`HARUKI_SKIA_SDF_FONT_CACHE_MB`, `HARUKI_SKIA_SDF_FONT_CACHE_MAX_ENTRY_MB`, `HARUKI_SKIA_TEXT_HINTING`,
`HARUKI_SKIA_TEXT_GAMMA`, `HARUKI_SKIA_PROFILE`.

**Capability handshake.** The extension exports `IR_CAPABILITY` (currently **33**) and `RAW_BUFFER_CAPABILITY`;
`src/sekai/skia_renderer/canvas.py` checks the former against `REQUIRED_NATIVE_IR_CAPABILITY` (also 33). A too-old
extension raises `ImportError` and prevents service startup. **When you add an IR node, bump BOTH sides.** The CI smoke checks
(`scripts/ci/check-native-wheels.sh`, `scripts/skia_codec_smoke.py`) read `REQUIRED_NATIVE_IR_CAPABILITY`. The Docker build's
self-check needs **no** edit: it calls `load_native_renderer()`, which compares the installed
wheel against `REQUIRED_NATIVE_IR_CAPABILITY` (it used to hardcode its own number, which drifted below the required one, so a stale wheel passed
the image self-check and then silently fell back to Pillow at runtime). Two hardcoded copies of the
number exist (Rust, canvas.py) — do not add a third.

**Observability.** `GET /render-stats` reports, per endpoint, how many requests were served
`skia` / `cache_hit` / `fallback` / `disabled` / `error` (`src/sekai/skia_renderer/render_stats.py`), plus the
Skia payload cache (`payload_cache.py`, **used by honor only**) and aggregate HTTP status families. HTTP 5xx are
classified only by FastAPI route template, never by actual path, body, or user data. The `image.response` log line
carries a `backend=` field.

**No page-level cache on a page that renders the clock.** card/box and card/list used to have one and it was
removed: `add_request_watermark` stamps a `DT: <timestamp>` footer, and card/list's 未上线 badge is decided by
`request_now()` against each card's `release_at` — neither was in the key. Two requests differing only in `dt`
therefore shared a key and the second was handed the first one's footer; a card that had gone live an hour
earlier still rendered 未上线 out of the cache, for up to the 7-day TTL. A key honest about the clock cannot hit
(`dt` is millisecond wall-clock), so there was nothing to fix in the key — the cache itself was the bug. honor
keeps its payload cache because its key *does* carry the watermark text and every asset signature, and its page
has no other clock term. The rest of the endpoints deliberately have no page-level cache because the caller
already dedupes by payload.

```bash
# Rebuild the extension after ANY Rust change (otherwise you are testing the old .so)
uv run maturin develop --release --manifest-path rust/haruki_skia_renderer/Cargo.toml

# cargo test needs an explicit libpython link (pyo3 extension-module breaks a bare `cargo test`)
PYLIB=$(uv run python -c "import sysconfig; print(sysconfig.get_config_var('LIBDIR'))")
RUSTFLAGS="-L $PYLIB -C link-arg=-lpython3.14t" cargo test --release \
  --manifest-path rust/haruki_skia_renderer/Cargo.toml

# Parity sweep over the 90 cases in CASES — the regression gate for ANY rendering change
# (12 are custom_profile_card_*: fixtures generated by scripts/parity_payloads/ from
#  response.json + local masterdata; symbol/stamps have try_render=None and no captured
#  card yet, so they report no-payload and are not release-required)
# Pass condition: exit 0 ("failures (development mode): 0" on stdout). ok/no-payload/skipped counts depend on which
# payloads exist under out/parity-payloads/ and whether the private MySekai drawers are present.
uv run python -X gil=0 scripts/skia_parity_sweep.py

# Pillow-vs-Pillow against a baseline ref — catches the drift BOTH backends share (see traps)
uv run python -X gil=0 scripts/skia_legacy_baseline.py --ref main [--only profile,card_list]

# Warm-cache parity — the ONLY gate that renders with the caches ON. Run it on any cache change.
uv run python -X gil=0 scripts/skia_warm_parity.py --backend both  # pass: "CACHE-DRIFT + errors: 0" (nondeterministic/no-payload rows are not failures)

# Pillow vs Skia timings. NOT the parity sweep — see below.
uv run python -X gil=0 scripts/skia_bench.py [--cold]         # warm: 3.65x overall; honor is the one loser
```

**Never time anything with the parity sweep.** It used to print `elapsed_pillow` / `elapsed_skia` and
every number in the migration doc came from them; they were wrong twice, in opposite directions. It renders
Pillow *first* and does not bypass the decode caches, so Pillow paid for the cold decodes and Skia inherited
a warm cache (`mysekai_music_record` read as 10.39x; it is 1.12x). And `compose_*_image()` returns a
`PIL.Image` while `try_render_*_payload()` returns *encoded bytes*, so only Skia was charged for the PNG
encode — which invented six "Skia is slower" endpoints that do not exist (Pillow spends **110 ms** encoding
the 1536×880 mysekai map that Skia encodes in 14 ms; Pillow's PNG encoder is 19% of the whole Pillow path).
The timings are gone from the sweep — it is a correctness gate — and `scripts/skia_bench.py` does the job
properly: both sides produce response bytes, both start warm, min-of-N, and a `--cold` mode for first-request
latency.

**The parity sweep renders with the caches OFF.** `skia_parity_sweep.py` calls `bypass_caches()` on
purpose — correctness isolation: a warm cache must never mask a broken re-render path (the sweep measures
nothing; timings live in `skia_bench.py`) — so an all-green sweep only ever proves that *re-rendering from
scratch* is correct — it
says nothing about the path production actually takes, which is a **cache hit**. A key that omits
something the output depends on serves a different-but-perfectly-valid image and nothing errors.
`skia_warm_parity.py` is the gate for that: cold reference per case, then two warm passes over every renderable case
(forward, then **backward** — the backward pass makes each page render against a cache filled by all the
*other* pages, which is what surfaces a key collision, a mutation-on-hit, or bleed through the single
shared Rust raster pool). It excludes the ~10 endpoints that draw a live countdown, and it cannot see a
collision between two *different* payloads (there is one payload per endpoint) — for those you have to
read the key material.

Wheels are built by `.github/workflows/ci.yml` (job `renderer`: linux-x86_64 artifact `renderer-wheel`, which the
image installs; job `renderer-macos` on `main` pushes: `haruki-skia-renderer-macos-arm64`; never published to an index).
Docker requires exactly one matching wheel. Tag releases promote the image `main` built from the smoke-tested wheel. Wheels are Python-version-specific: **upgrading Python means
rebuilding wheels first**; an absent/incompatible wheel is a build failure.

**Traps that have already cost real debugging time:**

- **The parity sweep only compares Pillow ↔ Skia on the *current* tree.** Drift that both backends share — e.g.
  porting a Pillow composer to `Painter` primitives slightly wrong — leaves every current case green while every image is
  subtly wrong. That is exactly what `scripts/skia_legacy_baseline.py` exists for: it re-renders the same
  payloads with Pillow on a baseline ref (default `main`) in a throwaway worktree and diffs. Run it whenever you
  port an existing Pillow composition into the tree.
- **`ImageBg` fade/blur belong to `Painter.image_bg`, not the widget constructor.** Pass an `AssetImageRef` even
  with the default `fade=0.1` or with blur enabled; Pillow resolves it while replaying the Painter operation, and
  `IRPainter` keeps the path lazy by emitting ordinary `Image` nodes with `catmull_rom` sampling, a multiply tint
  (`floor((1 - fade) * 255)`), and source-to-destination-scaled `blur_sigma`. Do not reintroduce eager
  `get_img_from_path` calls merely because an image is used as an `ImageBg`.
- **Lazy image pixel operations belong on `ImageBox` / `Painter.paste*`.** Use `source_rect=(x0,y0,x1,y1)`,
  explicit `sampling` (`nearest|linear|catmull_rom`), and `ImageTint(..., "multiply"|"recolor")` to keep an
  `AssetImageRef` lazy through crop/resize/tint. Match the legacy pipeline, not just its last filter: misc alias
  jackets and birthday calendar icons use `PreResizedImageBox` to preserve their two-stage
  BILINEAR→BICUBIC resizes (92→84 and 40→32) lazily; one linear draw is not pixel-equivalent.
- **`Painter.text` anchors the baseline** at `y + ink-height("哇")`; `ImageDraw.text` anchors the ascender top.
  A y-constant lifted from old ImageDraw code lands the text `ascent - ink_height` too high.
- **There are THREE paste primitives, not two.** Pillow's `paste(im, pos, im)` lerps the destination alpha toward
  the layer's, so anti-aliased overlay edges leave the result translucent — use `paste_with_alpha_blend` (true
  `alpha_composite`) for overlays; Skia draws both of those src-over. The third is `Painter.paste_src` (Porter-Duff
  **Src**, IR `blend="src"`, `BlendMode::Src` in Rust, no AA), for the **base layer** of an absolute-coordinate
  composite — the asset that *is* the canvas. There, `paste` squares the alpha of an anti-aliased edge and
  `paste_with_alpha_blend` zeroes the rgb under fully transparent pixels; an honor badge's frame over the transparent
  corners of its base art shifts by up to 228/255 without it.
- **The triangle background is generated in Python, not in either renderer.**
  `src/sekai/base/triangle_bg.py` scatters the triangles from a seed quantized to the whole hour;
  `Painter` draws that list and `IRPainter` ships it on `TriangleBg.tris`. Do **not** re-add a PRNG to
  either backend: they used to roll their own (Pillow from the *unseeded global* `random`, Rust from a
  millisecond-precision seed), so the backgrounds could never match, neither backend reproduced itself,
  and the parity sweep needed a loose threshold that hid real drift. The palette still follows the
  *fractional* hour by design, so a harness that wants byte-stable output must pin
  `HARUKI_BG_TEST_HOUR` (both `skia_parity_sweep.py` and `skia_legacy_baseline.py` do).
- **Resizes are cached globally keyed on the resample filter too.** Pastes use BICUBIC (`PASTE_RESAMPLE`, matching
  Pillow's `Image.resize()` default); `get_img_resized` defaults to BILINEAR. Don't "unify" them casually.

## CI

The workflows are thin callers of the shared templates in
[`seiunx-dev/ci-templates`](https://github.com/seiunx-dev/ci-templates) at `@v1`. Reuse the templates
first; add custom jobs or steps only when a template genuinely cannot meet the project's needs, keep them in
the caller files with a comment saying why, and fix template bugs upstream (new `v1.x.y` tag) instead of
working around them here. The aggregate job **`CI OK`** is the one status to gate on. `main` has no branch
protection or ruleset, so GitHub does not enforce it: check that it is green before merging.

`ci.yml` (`CI`: pushes to `main`, PRs to `main`, manual dispatch) compiles the Skia renderer **once** per
commit and reuses that wheel everywhere:
- `renderer` (custom: no template builds a maturin wheel whose Rust tests link libpython):
  `scripts/ci/build-renderer.sh` runs `cargo test --release` (libpython `RUSTFLAGS`, so it builds into
  `rust/haruki_skia_renderer/target-test` and does not invalidate `target/`) and then one cp314t wheel with the
  interpreter pinned in `.python-version` and the maturin version locked in `uv.lock`; artifact `renderer-wheel`.
  Its rust-cache covers both target dirs and is saved only from `main`.
- `Python` (`python-uv-ci`): ruff check + format check (the locked ruff), `compileall` and
  `scripts/ci/repo-guards.sh` (both YAML configs validate, `drawer.real.py` and `content_drawer.real.py` stay untracked,
  `docker compose config`), then the test job installs `renderer-wheel`, import-checks both native extensions
  (`scripts/ci/check-native-wheels.sh`, which also checks `IR_CAPABILITY` against
  `REQUIRED_NATIVE_IR_CAPABILITY`), downloads the OFL/CC fonts (`scripts/ci/fetch-fonts.sh`), runs the native
  codec smoke and one pytest run under `coverage` (90% floor from `[tool.coverage.report]`), uploaded for
  `Sonar`.
- `Free-threaded smoke` (custom): `scripts/ci/free-threaded-smoke.sh` — no-GIL imports, storage imports under
  `-W error`, three bytes-mode granian load runs (the gate), the optional artifact-mode degradation run, and the
  GIL vs no-GIL benchmark.
- `Docker` (`docker.yml`) builds the image from `renderer-wheel` (`docker/skia-wheels/`), in parallel with the
  tests. PRs build only; on `main` it pushes `ghcr.io/team-haruki/haruki-drawing-api:sha-<sha>` right away and
  `Docker tags` moves `:main` to it after `CI OK`. Registry `:buildcache` keeps the layer cache.
- `Skia renderer wheel (macOS)` (custom, not on PRs): the macos-arm64 developer wheel, artifact
  `haruki-skia-renderer-macos-arm64`.
- `Workflow lint` runs actionlint.

`release.yml` (`Release`): bump `version` in `pyproject.toml` in a PR → merge and wait for `CI OK` on `main` →
push the tag `v<version>`. `release-gate` refuses a tag that differs from `pyproject.toml` and waits for
`CI OK` on the tagged commit; the image `main` built for that commit is then re-tagged (not rebuilt) to
`:v<version>` (the tag deployments pull), `:<version>`, `:<major>.<minor>` and, for the highest stable tag,
`:latest`. A pre-release never moves `:latest`. The image label keeps the main build's version
(`main-<sha7>`). Manual dispatch is a dry run.

`renderer-release.yml` stays a manual full-asset validation on a configured fixture runner (see README).

## Docker image

The runtime image is layered so that a release which only bumps the version re-ships only the small top
layers. Bottom to top: `debian:trixie-slim` → apt runtime packages → the free-threaded CPython from uv (stage
`python`, keyed only by `PYTHON_BUILD` and the pinned uv image) → third-party wheels installed from
`uv export --no-emit-project` (the project's own version is not in that export, so a bump does not touch the
layer) → the Skia renderer wheel (installed with `--target` into its own layer) → app code. Keep that order:

- Nothing that changes per release (`pyproject.toml`, `uv.lock`, source, build args) may feed a layer below the
  app code. The `lock` stage reads both files, but only its export output reaches the image.
- Self-check `RUN`s set `PYTHONDONTWRITEBYTECODE=1`, so they add empty layers. Third-party bytecode is compiled
  once in the deps layer (`--compile-bytecode`), which keeps cold start as fast as before.
- System packages are only what an ELF file or a `ctypes` lookup needs. Check with `ldd` over every ELF file in the
  built image before adding or removing one. Today: libstdc++/libgcc/zlib/expat for the wheels (the renderer wheel
  bundles its own FreeType, fontconfig, libpng, brotli and bz2), `libfreetype6` for custom profile's
  `ctypes.util.find_library("freetype")`, fontconfig plus `ttf-wqy-zenhei` as the face Skia falls back to when a
  configured font is missing. Nothing links libGL, glib or X11. Emoji come from `font.dir`, not a system font.
- The uv interpreter is trimmed of Tcl/Tk, IDLE, the turtle demo and the C headers. `ruff` is a dev dependency.
- `tests/test_prod_dependency_tree.py` pins the layer order, the bytecode rule and the removed packages.

## Release notes

Every tag gets a GitHub release, written in English to the org standard
[`RELEASE_NOTES.md`](https://github.com/seiunx-dev/ci-templates/blob/main/RELEASE_NOTES.md):
- The release title is the tag only (`v3.7.0`), with no product name or subtitle.
- Tags with an `-alpha`, `-beta` or `-rc` suffix are pre-releases; every other tag is a regular release.
- Omit empty sections, and end every item with its PR number `(#123)` (short commit SHA when there is no PR).
- `release.yml` only promotes the image and does not create the GitHub release: once it has published, create
  the release for the tag with notes written to the standard (rewrite any auto-generated notes to it).

## Code Style

Ruff with `line-length = 120`. See `pyproject.toml [tool.ruff]` for the full ruleset. Notable: isort via ruff, pyupgrade rules enabled, `RUF001-003` (ambiguous unicode) ignored since the codebase contains CJK text.

## Caller labels and raw keys

Callers (Haruki-Cloud) send display text already localized. **Drawing never decides anything from that text.**
Every behaviour (icons, backgrounds, colours, assets, which line or section to draw) is keyed on a raw machine
key sent next to the label; the label is only drawn. When the key is absent, fall back to the old behaviour so
either side can deploy first.

| Display text | Raw key that decides |
|---|---|
| `CardBasic.supply_type` | `supply_type_key` (`normal`, `term_limited`, `colorful_festival_limited`, `bloom_festival_limited`, `unit_event_limited`, `collaboration_limited`, `birthday`; birthday is not limited) |
| `AliasListRequest.entity_label` | `entity_type` (`music`, `character`) |
| `ProfileDataSource.name` | `kind` (`suite`, `mysekai`, `public`) |
| `DeckRequest.live_name` | `live_type` (drawn for every live type; the renderer's own label only when `live_name` is empty) |
| `VLiveDetailLive.name` | `short_name` (the caller picks the distinguishing part; no comparison with the group title) |
| `region_label` (`TimeZoneRequest`, `BasicProfile`), `BasicProfile.account_label` | the raw `region` code (chip/ring colours, assets) |
| 谱面精算 / 按谱面估算 / 未用谱面 on a deck, the name of a micro point's note | `DeckRequest.chart_scoring.exact`, the deck's own `DeckData.chart_score`, `micro_points[].note_type` (an unknown type is drawn as it is) |
| `labels["mysekai.fixture_list.first_craft_badge"]` | `MysekaiFixture.first_craft` (whether the tile gets the ribbon; the label is only its text) |
| (none: a page layout) | `layout` on `SKRequest` / `CFRequest` / `CSBRequest` / `PlayerTraceRequest` (`rich` draws each player as a ranking row; absent or any other value draws the classic layout) |

`region_display` / `id_with_region` / `region_tag` in `src/sekai/base/timezone.py` draw the label and fall back
to the upper-cased code. Do not add new comparisons against caller text; add a key.

**The player-centred SK pages have two layouts** (`src/sekai/sk/rich.py`). `layout="rich"` draws a player the
way the game's ranking list does: rank, leader thumbnail, name, up to three honor plates (as many as fit the
row) and the score on one row, with the player's frame laid over the row as the horizontal player cell
(`wrap_with_player_frame`). Query and check room replace their text with these rows; check water meter puts
the traced player's row and the trace totals (rounds, parking count, parking time) above the heat grid;
player trace puts one row per charted player above the chart, marked with that player's line colour and
picked as the chart picks its points (top 100, latest by time). The display data is `RankInfo.profile`
(query, check room) or the request's `profile` / `profile2` (check water meter, player trace), in the
profile page's shapes (`leader_image_path`, `honors`, `frame_paths`), and is optional per player: a row
without it keeps rank, name and score, a broken honor asset drops that plate only. Without `layout` nothing
changes: the classic layout is pixel-identical to before the field existed, and it ignores the profiles.

**Deck chart scoring is drawn only on request** (`src/sekai/deck/chart_score.py`). `DeckRequest.chart_scoring`
(`exact`, `room_owner`, `micro`, `micro_points`, `notice`) and `DeckData.chart_score` (`score`, `score_min`,
`score_max`, `micro_score`, `micro_score_max`) are optional; without `chart_scoring` the deck page is
pixel-identical to before the fields existed. A deck is labelled 谱面精算 only when `exact` is true **and** that
deck has a `chart_score`; `exact=false` reads 按谱面估算, and a deck without `chart_score` was scored the old way
(in a mixed picture it is tagged 未用谱面). The chip sits on the 推荐卡组 header when every deck was scored from
the chart, else on each deck. `chart_score` holds live scores: the best deck shows them in a strip (worst to best
skill order, then 微操期望 / 微操全部成功), titled Live 分数 on PT pages so they are not read as PT. A deck's
`score` / `live_score` already includes the expected micro gain, so nothing is ever added up here.
`micro` (the assumption) becomes chips of the 计算设置 row. `micro_points` is a list (an empty one draws one
sentence, a longer one the `MICRO_POINT_CAP` points with the highest `skill_score`, in song order, with the rest
counted) or `null` (not part of this picture: no list and no sentence). `skill_score` is a coefficient that only
ranks the points; it is never drawn. `notice` is drawn as an alert like `auto_score_notice`.

**Labels Drawing used to localize itself come from the caller too.** Every request (`TimeZoneRequest`) takes an
optional `labels` map from a stable label key to display text; `caller_label(request, key, fallback, **slots)`
(`base/timezone.py`) draws the caller's text, else Drawing's own fallback, and fills `{slot}` tokens in either.
The key names the raw value it labels (`gacha.type.ceil`, `deck.algorithm.dfs_ga`), so behaviour stays on the raw
key and the label is only drawn. A request without `labels` renders as before. The keys:

| Image | Keys |
|---|---|
| profile card (every `profile` / `user_info` and the info panel) | `profile.rank_level` (`{level}`), `profile.mysekai_level` (`{level}`) |
| SK pages | `sk.time_to_end` (`{duration}`), `sk.event_ended`, `sk.prediction_notice`, `sk.single_chapter` |
| player / rank trace | `sk.trace.player_score`, `sk.trace.player_rank` (`{name}`), `sk.trace.compare_line`, `sk.trace.compare_current`, `sk.trace.rank_title` (`{rank}`), `sk.trace.reference_line`, `sk.trace.reference_current`, `sk.trace.player_title` (`{names}`), `sk.trace.score_line`, `sk.trace.speed`, `sk.trace.predicted_final` (`{score}`) |
| deck / event planner | `deck.title.<title key>` (`{event_id}`, `{noun}`), `deck.noun.deck`, `deck.noun.planner`, `deck.algorithm.<alg>`, `deck.skill_order.<strategy>`, `deck.skill_reference.<strategy>`, `deck.planner.title`, `deck.planner.source` (`{source}`), `deck.planner.target` / `current` / `remaining` (`{point}`) |
| gacha detail | `gacha.type.<type>`, `gacha.behavior.<type>`, `gacha.spin.single`, `gacha.spin.ten`, `gacha.colorful_pass` (`{behavior}`), `gacha.execute_limit` (`{count}`), `gacha.rarity.<rarity>` |
| leader count summary | `education.leader.total` (`{count}`), `education.leader.entry` (`{name}`, `{count}`, `{percent}`), `education.leader.other` (`{count}`, `{percent}`); `LeaderCountInfo.chara_name` is caller-supplied display text, while segment colours use `chara_id` |
| inventory | `inventory.resource_type.<type>` |
| costume list | `costume.part.<body\|head\|hair>` |
| card list / card box | `card.unreleased`, `card.attr.<attr>` |
| score control | `score.target_pt` |
| vlive list / detail | `vlive.type.<virtualLiveType>` (the list entry fragment key includes the drawn tag) |
| MySekai fixture list | `mysekai.fixture_list.legend` (the caption under the progress header; the caller writes what grey means in its view, one line per `\n`), `mysekai.fixture_list.first_craft_badge` (the ribbon text on tiles whose `first_craft` is true, drawn in the corner opposite the birthday icon) |
| MySekai converter recipes | `mysekai.convert.inputs`, `mysekai.convert.outputs`, `mysekai.convert.duration` (`{duration}`), `mysekai.convert.level` (`{level}`), `mysekai.convert.limits` (`{limits}`), `mysekai.convert.total` (`{total}`), `mysekai.convert.filter` (`{filter}`), `mysekai.convert.group_count` (`{count}`), `mysekai.convert.other`, `mysekai.convert.empty`, `mysekai.convert.note`; grouping and accent colours use raw `category_key`, while `category` is only the display title |

The event planner merges its root `labels` into the deck request it renders (the deck request's own keys win).
`DetailedProfileCardRequest` also takes `data_source_kind` (`suite`, `mysekai`, `public`) and `data_source_label`;
its profile card draws the label, else Drawing's name for the kind (抓包数据 / 烤森数据 / 公开信息).

**Drawn text follows the caller's copy spec** (Haruki-Cloud AGENTS.md §12): a full-width colon after Chinese,
full-width parentheses in Chinese (except a region label such as `日服(JP)` and `欢乐嘉年华(5v5)`), a space between
Chinese and Latin letters or digits, PT as a noun and pt as a unit, 演出能量 rather than 体力
or 火 (number units such as `12.3456w` / `3kw` / `2k5` stay as they are), and times as `2026-10-09 14:05 (UTC+8)` through `format_user_time` / `format_user_time_range`
(`base/timezone.py`, Cloud's `FormatUserTime`; `seconds=True` for the watermark `DT:` and the detail times that always showed seconds). Compact cells that cannot fit the offset (list entries, chart
ticks, short ranges) keep `MM-DD HH:MM`. `tests/test_copy_style.py` lints every Chinese literal under
`src/sekai` with Cloud's catalog rules; its allowlist holds only text that is never drawn.

Failed renders answer `{"detail": "<text>", "code": "<code>"}` (`src/core/render_errors.py`): `detail` is the
unchanged text, `code` is one of `RENDER_ERROR_CODES` in `src/sekai/base/render_errors.py` (`asset_missing`,
`asset_broken`, `data_insufficient`, `content_too_large`) and is present only when the reason is known. Routes
raise `render_http_exception(exc)`; the heavy pool carries the worker's code across the process boundary.
Callers classify by `code`, so codes are API: add new ones, never rename.
`render_http_exception` also logs `render.failed` at WARN (with the traceback when the code is unknown) and
counts the failure in `/render-stats` under `renders.request_failures` (by code and by request path): most
failures are raised while the request is turned into a widget tree, before `render_canvas_payload` records an
outcome. A request whose data cannot fill the page (e.g. a player trace with no point inside the top-100 rank
axis) raises `RenderDataInsufficientError`. A custom profile `render_scene` failure is logged at ERROR with the
native message, and one that hit a native size limit answers `content_too_large` (the limits are unchanged).

A successful render that drew any missing-asset placeholder ("?") answers `X-Haruki-Render-Missing-Assets: <n>`
on every image exit (store-ref refs also carry `missing_assets`), next to the existing `X-Haruki-Cache-Store: 0`;
Cloud logs it per route and keeps such renders uncached (an opt-in short TTL exists). Every substitution must go through
`record_missing_asset` (directly or via `_log_missing_image_once` / `on_missing="raise"`), and no cache may
store output drawn while `current_missing_asset_count() > 0` — a later hit would not count the placeholder.
An asset the game does not ship for every entity (honor `rank_img` / `word_img` / `medal_img` overlays, an
event's story background) is probed with `get_optional_asset_image_ref`: an absent file returns `None` and is
not counted, so a complete picture is not flagged; a mirror outage or an unreadable file is still counted. Never
use it for an asset that should exist.
See docs/artifact-storage.md §2.

## When Making Changes

- **Run `uv run ruff check src tests scripts` and `uv run ruff format src tests scripts`** before committing — CI checks all three trees, not just `src/`. Only fix new violations you introduce, not pre-existing ones unrelated to your task.
- **Don't introduce per-request resize/load caches** — use the global pool in `src/sekai/base/utils.py`.
- **Use `asyncio.gather`** when loading multiple images; never serialize independent I/O in async contexts.
- **Performance-sensitive paths** should use the existing `*.perf` loggers (e.g. `card.endpoint.perf`, `honor.draw.perf`, `plot.draw.perf`) — see `docs/optimizations.md` §4.
- **Refer to `docs/optimizations.md`** for the full history of memory, concurrency, and caching work — it documents the rationale behind current patterns.

## Git Commit Format

All commits **must** follow:

```
[Type] Short description starting with capital letter
```

| Type      | Usage                                                 |
|-----------|-------------------------------------------------------|
| `[Feat]`  | New feature or capability                             |
| `[Fix]`   | Bug fix                                               |
| `[Chore]` | Maintenance, refactoring, dependency or build changes |
| `[Docs]`  | Documentation-only changes                            |

Rules:

- Description starts with a **capital letter**.
- Use imperative mood: `Add ...`, not `Added ...`.
- No trailing period.
- Keep the subject at or below roughly 70 characters.
- Agent attribution uses the standard Git `Co-authored-by:` trailer in the commit body, not a free-form
  `Agent:` line. This makes GitHub render the co-author avatar on the commit page. The trailer must be on its
  own line, separated from the subject by a blank line, in the form `Co-authored-by: <Display Name> <email>`.

Suggested co-author trailers:

| Agent | Trailer |
|-------|---------|
| Claude (any 4.x) | `Co-authored-by: Claude Opus 4.7 <noreply@anthropic.com>` (substitute the actual model, e.g. `Claude Sonnet 4.6`) |
| Codex | `Co-authored-by: Codex <noreply@openai.com>` |
| Copilot | `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>` |

Examples from this project:

```
[Feat] Add dedicated thumbnail cache separated from general image cache
[Fix] Route map harvest-point resize through global cache
[Chore] Replace mysekai drawer with public placeholder stub
[Docs] Add resize cache section to optimizations.md
```

Example with agent attribution:

```
[Docs] Update commit attribution rules

Co-authored-by: Codex <noreply@openai.com>
```
