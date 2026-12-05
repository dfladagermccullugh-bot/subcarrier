<div align="center">
  <img src="docs/assets/logo.svg" alt="Subcarrier logo" width="72" height="72" />
  <h1>Subcarrier</h1>
  <p><strong>Real-time multilingual broadcast intelligence, standing-query signal detection, and econometric panel exports across 6,300+ live global TV streams.</strong></p>
  <p>
    <a href="https://github.com/dfladagermccullugh-bot/subcarrier/actions/workflows/ci.yml"><img src="https://github.com/dfladagermccullugh-bot/subcarrier/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <img src="https://img.shields.io/badge/Python-3.11%2B-18181b?style=flat-square&logo=python&logoColor=34d399" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/FastAPI-Async-18181b?style=flat-square&logo=fastapi&logoColor=34d399" alt="FastAPI" />
    <img src="https://img.shields.io/badge/React_19-TypeScript-18181b?style=flat-square&logo=react&logoColor=34d399" alt="React 19 + TypeScript" />
    <img src="https://img.shields.io/badge/Exports-Parquet_%7C_CSV_%7C_NDJSON-18181b?style=flat-square&logo=apacheparquet&logoColor=34d399" alt="Parquet, CSV, NDJSON" />
    <img src="https://img.shields.io/badge/Protocols-MCP_v2_%7C_A2A_v1.0-18181b?style=flat-square" alt="MCP v2 and A2A v1.0" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-18181b?style=flat-square" alt="MIT License" /></a>
  </p>
</div>

<p align="center">
  <img src="docs/assets/explore.png" alt="Subcarrier Explore — Multi-series broadcast attention and Net Stance comparison" width="100%" />
</p>

| **Home — Live Broadcast Entry & Audio-Verified Signals** | **Watches — Standing-Query Monitors & 24h Sparklines** |
| :---: | :---: |
| <img src="docs/assets/home.png" alt="Subcarrier Home interface" width="100%" /> | <img src="docs/assets/watches.png" alt="Subcarrier Watches interface" width="100%" /> |

---

## Overview

**Subcarrier** ingests live international television streams, transcribes and translates spoken broadcast audio into English in real time, and evaluates standing-query **Watches** to surface narrative shifts, cross-network framing splits, and audio-verified on-air quotes.

Rather than running an LLM over every raw transcript chunk, Subcarrier uses a multi-stage retrieval and verification pipeline that screens incoming broadcast segments in **~0.08 ms/pulse**, grounds extracted quotes deterministically against the focus audio clip, and normalizes attention metrics against active stream denominators for statistical analysis.

---

## Architecture

```text
Live HLS Streams (6,300+ global channels · reusable Channel Buckets)
  │
  ├─ 1. Ingestion & Incremental VAD (src/ingestion/)
  │     Isolated FFmpeg subprocesses -> 16 kHz s16le PCM -> Incremental Silero ONNX VAD
  │     (8–16s speech windows, 1.5s seam overlap, stall/silence auto-benching)
  │
  ├─ 2. Multi-Provider ASR & Translation (src/asr/)
  │     Failover chain: ElevenLabs Scribe v3 -> Soniox v6 -> Groq Whisper Turbo
  │     -> Deepgram Nova-3 -> OpenRouter Audio (+ optional local faster-whisper)
  │     -> Neural translation into English while preserving source-language text
  │
  ├─ 3. Three-Gate Standing-Query Engine (src/agents/, src/storage/)
  │     ├─ Gate 1 (~0.08 ms): Coherent CatalogIndex + PulseHotCache proximity match
  │     │                     + contiguous float32 BLAS exemplar cosine recall
  │     ├─ Gate 1.5:          Optional fast candidate classifier (typesafe/jev-1.14)
  │     ├─ Gate 2:            Batched strict-JSON LLM triage + focus-clip quote grounding
  │     └─ Gate 3:            Story-arc clustering (first-mover lag) + 24h EWMA baseline
  │                           regime detection (z-score, fold change, JS tone divergence)
  │
  └─ 4. Interfaces, Exports & Agent Protocols (web/, src/analytics/, src/api/)
        ├─ Web UI:            Home · Watches · Google-Trends-style Explore · Inspector
        ├─ Research Data:     Snappy Parquet, Tidy CSV, NDJSON + DDI-lite codebook
        └─ Agent/Events:      MCP v2 (/mcp/ + stdio), A2A v1.0, resumable SSE, CloudEvents
```

---

## Engineering Highlights

- **Sub-Millisecond Firehose Screening:** Coherent in-memory `CatalogIndex`, `PulseHotCache` (`4,096` recent segments), and stacked `float32` BLAS exemplar matrices evaluate incoming pulses across all active Watches in `~0.08 ms/pulse` with zero redundant ORM hydrations.
- **Subprocess Fault Isolation & Demand-Driven Stream Tuning:** Unreliable live HLS feeds run inside isolated FFmpeg worker subprocesses with stall and dead-air watchdogs. Stream workers reconcile dynamically against the union of Channel Buckets bound to `ON` Watches (across Web UI, MCP, and Chief Analyst commands) and idle automatically when all Watches are paused.
- **Strict Verbatim & Audio-Aligned Grounding:** Every Gate 2 hit must pass deterministic substring or high-recall content-token alignment (`src/agents/guardrails.py`) anchored inside the focus clip (`pulse.text_en`), rejecting hallucinated or out-of-clip quotes and linking directly to a promoted `.wav` proof clip.
- **Formally Verified Econometric Invariants:** Core scoring, regime classification, and denominator-controlled panel formulas (`src/core/invariants.py`) are proved via **Z3 SMT theorems** and **Hypothesis property + stateful machines**—guaranteeing `0 <= airtime_share_pct <= 100`, peak-normalized `0–100` indices, antisymmetric Net Stance (`[-100, +100]`), and lossless hourly rollups across retroactive rescans and tiered retention.
- **Native Interoperability:** Exposes a stateless Streamable HTTP and stdio **MCP v2** server (12 tools, `subcarrier://` resources, and an interactive `ui://subcarrier/trends-chart` MCP App), an **A2A v1.0** discovery card and JSON-RPC task endpoint, `Last-Event-ID` resumable **SSE**, and `HMAC-SHA256` signed **CloudEvents v1.0** webhooks.

---

## Quickstart

### Prerequisites

- **Python 3.11+** and **FFmpeg** available on `PATH`
- **Node.js 20+** (only required when modifying or rebuilding the React frontend)
- `OPENROUTER_API_KEY` and at least one cloud STT key (`ELEVENLABS_API_KEY`, `SONIOX_API_KEY`, `GROQ_API_KEY`, or `DEEPGRAM_API_KEY`), or `ENABLE_LOCAL_ASR_FALLBACK=true` for local CPU `faster-whisper`

### Setup & Run

```bash
git clone https://github.com/dfladagermccullugh-bot/subcarrier.git
cd subcarrier

# 1. Install Python dependencies and configure environment
pip install -r requirements.txt
cp .env.example .env

# 2. Build the frontend SPA (served directly by FastAPI)
cd web && npm install && npm run build && cd ..

# 3. Start the dual-stack API, background workers, and web interface
python run.py
```

Open `http://localhost:8000` (API keys and model presets can also be configured at runtime from the **Settings** modal).

---

## Key Endpoints & Protocols

| Surface | Path / Command | Description |
| :--- | :--- | :--- |
| **Web UI** | `GET /` | Home signal feed, per-Watch toggles & slide-over dossiers, multi-series Explore view, and `Cmd/Ctrl+K` command palette |
| **OpenAPI Docs** | `GET /docs` | Interactive REST schema and endpoint explorer |
| **Trend Comparison** | `GET /api/explore` | Synchronized multi-series `0–100` index, `% airtime`, Net Stance, network intensity, and rising story angles |
| **Research Exports** | `GET /api/exports/panel`<br>`GET /api/exports/utterances`<br>`GET /api/exports/codebook` | Tidy panel and utterance datasets in `.parquet`, `.csv`, or `.ndjson`, plus DDI-lite schema and 1-line `polars` / `duckdb` / `R` loaders |
| **MCP v2 Server** | `POST /mcp/`<br>`python mcp_stdio.py` | Streamable HTTP and stdio Model Context Protocol endpoints |
| **A2A v1.0** | `GET /.well-known/agent.json`<br>`POST /a2a` | Agent discovery card and JSON-RPC task execution |
| **Live Event Stream** | `GET /api/events/stream` | Resumable Server-Sent Events stream (`Last-Event-ID` cursor replay) |

---

## Repository Structure

```text
subcarrier/
├── run.py                  # Dual-stack IPv4/IPv6 Uvicorn entrypoint serving API + built SPA
├── mcp_stdio.py            # Standalone stdio MCP server entrypoint
├── data/
│   ├── catalog_rules.json  # Declarative channel taxonomy, ISO-639 maps & built-in Bucket specs
│   ├── iptv_org_taxonomy.json
│   └── news_category.json
├── src/
│   ├── core/               # Async event bus & formally proved domain invariants
│   ├── ingestion/          # Isolated FFmpeg HLS readers & incremental Silero ONNX VAD chunker
│   ├── asr/                # Multi-provider cloud STT failover router & neural translator
│   ├── agents/             # Chief orchestrator, 3-gate Watch engine, guardrails, EWMA baseline
│   ├── analytics/          # Multi-series comparative trends & Parquet/CSV/NDJSON exporters
│   ├── storage/            # SQLite WAL + FTS5 schema, coherent CatalogIndex & PulseHotCache
│   └── api/                # FastAPI routes, WebSockets, MCP v2, A2A v1.0, resumable SSE
├── web/                    # React 19, TypeScript, Tailwind v4, TanStack Query frontend
├── scripts/                # HLS stream pool validator & hot-path latency benchmark
└── tests/                  # 45 offline tests: Z3 proofs, Hypothesis property/stateful & integration
```

---

## Testing & Benchmarks

All 45 tests—including **Z3 SMT proofs** (`tests/test_invariants_z3.py`), **Hypothesis property-based tests** (`tests/test_properties.py`), **stateful transition invariants** (`tests/test_stateful_invariants.py`), and **end-to-end platform integration tests** (`tests/test_platform.py`)—run offline against isolated temporary SQLite databases without spending external LLM or STT credits:

```bash
# Run the full 45-test verification suite
python -m pytest -q

# Run hot-path latency benchmarks (Gate 1, search, Watch hydration, Explore, VAD)
python scripts/bench_hotpaths.py
```

---

## License

Released under the [MIT License](LICENSE).
