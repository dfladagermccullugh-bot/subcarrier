# Subcarrier — Development History

## Phase 1: Logo Detection (Abandoned)

**Goal:** Detect brand logos on live TV to measure share-of-voice.

**Built:**
- Pipeline ingesting 6,945 live TV streams from https://famelack.com/tv/bg
- Frame extraction via PyAV (HLS → JPEG frames)
- YOLO11s logo detection model (15 brand classes: Coca-Cola, Nike, Apple, etc.)
- SQLite storage for detections
- FastAPI analytics API (share-of-voice, timeline, brand breakdown)
- Streamlit dashboard

**Why abandoned:**
1. **False positives** — YOLO11s hallucinated brand logos on broadcast frames (e.g., "The North Face (0.85)" on Alfred Hitchcock frame with no logo)
2. **Timing problem** — Logos appear for 2-3 seconds in 30-minute programming blocks. Extremely low capture probability.
3. **No broadcast-trained logo model** — All logo models are trained on clean product images, not noisy broadcast frames.
4. **Data gap** — No public broadcast logo dataset exists. Would require 200-500 annotated frames per brand × 20-50 brands = months of labeling.

## Phase 2: Pivot to Narrative/OSINT (Legacy Prototype)

**New goal:** Transcribe live TV news broadcasts across multiple languages and track keyword mentions (geopolitical entities like "United States", "China", "Russia", "NATO").

**Key insight:** Transcription is always-on (you never miss a mention because audio is continuous), unlike logo detection where you wait hours for 2 seconds of screen time.

**Built:**
- Audio extraction via PyAV (HLS → WAV, 16kHz mono)
- faster-whisper transcription (small model, int8, CPU, 99+ languages)
- Multi-language keyword matching (14 languages × 8 entities)
- State media → news media channel filtering
- 292 validated news channels across 6 languages (from famelack GitHub category data)

## Phase 2.1: Stream Reliability

**Problem discovered:** HLS streams are unreliable. Common behaviors:
1. Slow initial connection (5-15s before playback starts)
2. Quality ramp-up (low bitrate first 10-15s, then bumps up)
3. Stream dropouts (random stops, requires refresh)
4. Some streams hang `av.open()` indefinitely despite FFmpeg timeout options

**Attempted solutions:**
1. Retry logic (2 attempts per capture)
2. Gap detection (break if no packet for 3s)
3. Process-level timeout (multiprocessing with 15s kill switch) — *(legacy prototype limitation; resolved in Phase 3 via isolated `ffmpeg` subprocess workers)*

## Phase 2.2: Channel Selection Evolution

1. **All 6,945 channels** — Too many, too random (music, dead air, entertainment)
2. **State media only** (name pattern matching) — Caught CCTV/RT but missed CNN/BBC
3. **News media** (name patterns + news keywords) — Still picked up music channels with "news" in name
4. **Famelack news category** (community-curated) — 879 channels pre-categorized as "news", 292 in MVP languages after filtering geo-blocked ones

**Data source:** `https://github.com/famelack/famelack-data/tree/main/tv/compressed/categories`

## Technology Stack

| Component | Library | Version |
|---|---|---|
| Stream ingestion | PyAV (`av`) | 18.0.0 |
| Transcription | faster-whisper | 1.2.1 (Whisper small model, int8) |
| API | FastAPI + Uvicorn | 0.139.2 / 0.51.0 |
| Dashboard | Streamlit | 1.60.0 |
| Storage | SQLAlchemy + SQLite | 2.0.51 |
| Object detection (legacy) | Ultralytics YOLO | 8.4.104 (YOLO11s) |
| FFmpeg | System install | 8.0.1 |

## Key Decisions

- **faster-whisper over alternatives** — Cohere Transcribe (5.42% WER) and NVIDIA Canary-Qwen (5.63% WER) are more accurate but only support 14-25 languages. Whisper supports 99+, which is essential for state media monitoring across Russian, Arabic, Chinese, Farsi, etc.
- **CPU over GPU** — Whisper small runs at ~2x realtime on CPU. For rotating through channels (not continuous), this is sufficient.
- **6 MVP languages** — English (138 channels), Spanish (89), Arabic (57), French (28), Russian (23), Chinese (5) = 292 total news channels.

---

## Phase 3: v2 Agentic Live Broadcast Intelligence Platform

Replaced rotating CPU Whisper + Streamlit with an always-on, multi-scale agentic broadcast intelligence engine:

- **Ingestion & VAD (`src/ingestion/`):** Subprocess-isolated FFmpeg HLS readers + Silero ONNX Voice Activity Detection (`8–16s` speech chunks with `1.5s` seam overlap) + multi-provider cloud STT router (`src/asr/`: ElevenLabs Scribe v3, Soniox v6, Groq Whisper Turbo, Deepgram Nova-3, OpenRouter audio fallback) + neural translation into English.
- **3-Gate Standing-Query Watch Engine (`src/agents/`):**
  - **Gate 1 (`<10ms`):** SQLite FTS5 proximity BM25 + `qwen3-embedding-8b` cosine similarity union prefilter.
  - **Gate 1.5:** Optional `typesafe/jev-1.13` fast candidate gate.
  - **Gate 2:** Batched strict-JSON LLM triage (`anthropic/claude-haiku-5.5`) with verbatim substring quote grounding (`guardrails.py`).
  - **Gate 3:** Story-arc deduplication/clustering (*who broke it first* + velocity) + 24h exponentially weighted baseline movement (`baseline.py`: normalized airtime share %, `z-score`, fold change, Jensen-Shannon tone divergence) + tiered SQLite hourly rollups (`retention.py`).
- **Channel Catalog & Buckets (`src/storage/catalog.py`):** 6,300+ non-geoblocked streams enriched with `data/iptv_org_taxonomy.json` facets and reusable multi-country/language/theme `StreamBasket` ("Channel Bucket") presets.

---

## Phase 3.1: Google Trends Clarity UX, Research Exports & Modern 2026 Protocols (Current)

Redesigned the frontend and analytical/interoperability stack around **visual clarity (~65% whitespace on entry, zero prose walls on Surface 1)** paired with **research-grade statistical exports and modern agent protocols**:

### 1. Frontend Architecture (`web/src/` — React 19, Vite 6, Tailwind v4, `@base-ui/react`, `@tanstack/react-query`, `cmdk`, `streamdown`, `sonner`)
- **`Home` (`HomeView.tsx`):** *"Explore what [Bucket ▾] is airing right now"* + single pill search bar (`Explore` or `+ Watch`) + 3 compact horizontal signal cards with inline audio proof.
- **`Watches` (`WatchesView.tsx`):**
  - **Independent Per-Watch `[ ON / OFF ]` Switches (`POST /api/missions/{id}/toggle`):** Individual Watches can run live (`active`) while others stay paused (`paused`), backed by **demand-driven stream reconciliation** (`AppRuntime.sync_streams_to_watches` unions Channel Buckets of `ON` Watches and idles streams when all Watches are `OFF` unless ambient listening is manually pinned).
  - **Per-Watch Channel Bucket Binding:** Assign any built-in or custom Bucket per Watch (`channel_scope.basket_id`).
  - **Slide-Over Breakdown Sheet:** 1-sentence executive takeaway (`compute_watch_surface_summary`), 24h smooth area curve, Survey Net Stance bar (`-100..+100`), optional full dossier toggle, and paginated (`1–3`) verbatim quotes.
- **`Explore` (`ExploreView.tsx`):** Side-by-side multi-series comparison (`1–4` Watch IDs or freeform search terms) with **Google Trends `0–100 Index`** vs **econometric `% Airtime`** toggle, left-side Average bars, Survey Net Stance comparison, and paginated (`1–5`) **Intensity by Network** & **Rising Story Angles** (with **first-mover pickup lag** in minutes).
- **Power Overlays:** **`⌘I` Technical Inspector** (`TechnicalInspector.tsx`: `Signal` math, live-editable `Harness` anchors/exemplars with AI recompile, `Thread`, `MCP`), **`⌘K` Command Palette** (`CommandPalette.tsx`), **`Buckets` Drawer** (`StreamsDrawer.tsx`), and **`Settings` Modal** (`SettingsModal.tsx`).

### 2. Econometric, Survey & NLP Exports (`src/analytics/` + `ExportMenu.tsx`)
- **`GET /api/explore` (`compare.py`):** Synchronized multi-series bucket aggregation controlling for active-stream segment denominator (`segments_denominator_n`).
- **`GET /api/exports/panel` & `GET /api/exports/utterances` (`exports.py`):** Native **Apache Parquet (`.parquet` via `pyarrow`)**, **Tidy Long-Form CSV (`.csv`)**, and **Streaming NDJSON (`.ndjson`)** carrying `segments_denominator_n`, `airtime_share_pct`, `index_0_100`, `net_stance_score`, `net_valence`, and `first_mover_lag_sec`.
- **`GET /api/exports/codebook`:** DDI-lite JSON variable schema + 1-line **Python (`polars` / `pandas` / `duckdb`)** and **R (`arrow` / `tidyverse`)** loaders.

### 3. Modern 2026 Agent & Event Protocols (`src/api/mcp_server.py`, `src/api/protocols.py`)
- **MCP v2 Streamable HTTP + MCP Apps:** Mounted at `/mcp/` (`FastMCP 4.2.6`, `stateless_http=True`) + stdio (`python mcp_stdio.py`), exposing 12 tools, `subcarrier://` resources, and the interactive `ui://subcarrier/trends-chart` MCP App view.
- **A2A v1.0 GA:** Discovery card at `/.well-known/agent.json` and JSON-RPC task endpoint at `POST /a2a`.
- **Resumable SSE & CloudEvents v1.0:** `GET /api/events/stream` with `Last-Event-ID` cursor replay + outbound `application/cloudevents+json` webhooks signed with `HMAC-SHA256` (`X-Subcarrier-Signature-256`).
- **Agent Harness Hardening (`chief.py`):** Automatic session context compaction and finite `30s` per-tool execution budgets.

### Quick Commands for Next Session
- **Run Server & UI (`http://localhost:8000`):** `python run.py`
- **Backend & Formal Suite (`45` tests, offline-safe):** `python -m pytest -q`
- **Hot-Path Benchmark:** `python scripts/bench_hotpaths.py`
- **Rebuild Frontend SPA (`web/dist`):** `cd web && npm run build`
- **Standalone Stdio MCP Server:** `python mcp_stdio.py` (or HTTP MCP at `http://localhost:8000/mcp/`)

---

## Phase 3.2: Sub-Millisecond Hot-Path Engine, 50% Compression & Formal Verification (Current)

- **13,000x Gate-1 & Hot-Path Speedups:** Added SQLAlchemy-coherent `CatalogIndex`, `PulseHotCache` (`4,096`-pulse vector + token ring), contiguous `float32` BLAS exemplar scoring (`~0.08 ms/pulse`), batched Watch hydration (`hydrate_watches_batch`), incremental tail Silero VAD, and dual-stack IPv4/IPv6 binding in `run.py`.
- **50% Codebase Reduction (`19,733` -> `9,838` LOC):** Consolidated duplicate scope matchers, framing classifiers, Watch hydration, static catalog rules (`data/catalog_rules.json`), tabular export schemas, and React micro-widgets without removing any routes, protocols, or UI capabilities.
- **Formal Proofs & Property Testing (`45` tests):** Fixed 7 subtle grounding, denominator, stance-precedence, UTC ordering, overlap-dedupe, rollup-conservation, and supervisor-liveness invariants; added `z3-solver` symbolic proofs (`tests/test_invariants_z3.py`), 15 `hypothesis` property tests (`tests/test_properties.py`), and a stateful `RuleBasedStateMachine` (`tests/test_stateful_invariants.py`).
