# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Analysts, researchers, journalists, and OSINT operators monitoring live international television broadcasts on desktop browsers (`http://localhost:8000`) to track breaking narratives, cross-network framing splits, and quantitative airtime attention across languages.

## Product Purpose

Subcarrier ingests live global TV streams, transcribes and translates spoken broadcast audio into English in near real time, and evaluates persistent standing-query **Watches** to surface:
- Denominator-controlled broadcast attention (`% Airtime`, peak-normalized `0–100 Index`, 24h EWMA baseline regimes),
- Editorial stance balance (`Net Stance` from `-100` to `+100` across supportive/neutral/critical poles),
- Deduplicated story clusters with first-mover attribution and pickup lag, and
- Audio-verified verbatim quotes linked to unmodified `.wav` broadcast proof clips.

Success means an operator can move from a calm overview to a verified on-air quote and audio proof—or a downloadable research panel (`Parquet` / `CSV` / `NDJSON`)—in seconds without visual clutter or prose walls.

## Positioning

Unlike social-media monitoring tools or batch transcript dumps, Subcarrier combines always-on multilingual television ingestion (`6,300+` catalog channels organized into reusable Channel Buckets), a sub-millisecond 3-gate standing-query engine with deterministic quote grounding, and formally verified econometric panel exports (`Z3` + `Hypothesis`) alongside native `MCP v2`, `A2A v1.0`, and resumable `SSE` protocols.

## Operating Context

Single-operator local workstation tool (dual-stack FastAPI + React 19 SPA on `localhost:8000`) running continuously in the background while analysts open it intermittently to check spikes, inspect quotes, adjust Watch harnesses, compare topics side by side, or export datasets into Polars, DuckDB, or R.

## Capabilities and Constraints

- **Three primary workspaces:** `Home` (entry search, active Bucket selector, active signal cards, Chief Analyst answer), `Watches` (per-Watch live ON/OFF switches, Bucket binding, 24h trajectories, slide-over dossier with verbatim audio proof), and `Explore` (1–4 series side-by-side comparison, `0–100 Index` vs. `% Airtime` vs. `Net Stance`, network intensity, rising story angles with first-mover pickup lag).
- **Power overlays:** Technical Inspector (`⌘I`: `Signal` baseline + live STT telemetry, live-editable `Harness`, `Thread`, `MCP`), Command Palette (`⌘K`), Channel Buckets Drawer, Export Menu, and Settings Modal.
- **Evidentiary constraint:** Broadcast audio proof clips (`data/clips/hits/*.wav`) are immutable primary-source evidence and must stay directly playable beside verbatim quotes.
- **Frontend stack:** React 19, TypeScript, Vite 6, Tailwind v4, `@base-ui/react`, `@tanstack/react-query`, `cmdk`, `streamdown`, `sonner`, `lucide-react`.

## Brand Commitments

- **Name:** Subcarrier.
- **Visual spiritual anchor (user-confirmed):** Crisp gallery-white light canvas, deep architectural charcoal-graphite structure and horizontal baselines, and a single luminous turquoise/signal-teal accent inspired by a smooth signal waveform threading through clean geometry.
- **Strict craft standards (user-confirmed):** Pure light mode, 8-point spacing grid, 5-size `1.25` Major Third type scale, single action accent color, WCAG AA contrast `≥ 4.5:1` (targeting `≥ 5:1` for body and metadata text), optical alignment, purposeful empty states, content-shaped skeleton screens, `150ms ease-out` tactile button feedback, and deliberate restraint (zero nested cards or decorative effects).

## Evidence on Hand

- Local SQLite database (`data/tv_garden.db`) with real broadcast Watches, verified quotes, story clusters, hourly rollups, and playable `.wav` proof clips.
- All metrics shown in the UI (`airtime_share_pct`, `index_0_100`, `net_stance_score`, `pickup_lag_min`, `segments_denominator_n`, live ASR scoreboard) come strictly from backend SQLite/API responses; never fabricate metrics or sample quotes.

## Product Principles

1. **Evidence before prose:** Lead with numbers, clean trajectories, and playable verbatim on-air quotes; collapse long analytical briefs behind progressive disclosure.
2. **One question, one glance:** Every screen answers one primary operational question with one headline and one unmistakable primary action.
3. **Interactive observability:** Charts, networks, and story angles are interactive filters into real broadcast clips—not passive pictures.
4. **Honest denominators and states:** Always surface sample sizes (`N` speech segments), `Live` vs. `Last Active` windows, and clear recovery actions when streams are paused or windows are quiet.

## Accessibility & Inclusion

- Body, secondary, metadata, placeholder, and axis text must pass **WCAG AA (`≥ 4.5:1`)** with a target floor of **`≥ 5:1`** against all light surfaces.
- Full keyboard navigation (`⌘K`, `⌘I`, visible focus rings, proper `role="switch"` and ARIA labels on icon controls).
- Non-text data encodings (multi-series chart lines, 3-pole stance bars) must meet `≥ 3:1` graphical contrast and avoid red-green ambiguity.
