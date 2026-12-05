# Subcarrier — Always-On Architecture & Durability Map

Subcarrier runs as an always-on, demand-driven broadcast intelligence service. This document maps its runtime plumbing onto the five core primitives of an always-on agent architecture (**Event Inbox**, **Timers**, **Memory**, **Permissions**, and **Outbox**), clarifying what is durable across crashes/restarts vs. intentionally ephemeral.

---

## 1. The Five Always-On Primitives

| Primitive | Subcarrier Component | Storage / Mechanism | Durability & Failure Behavior |
| :--- | :--- | :--- | :--- |
| **Event Inbox (Ingestion & Gate 1 → Gate 2)** | `StreamSupervisor` (`src/ingestion/supervisor.py`), `MissionEngine` (`src/agents/mission_worker.py`) | SQLite WAL tables `transcript_pulses` and `pending_triage` (`UNIQUE(pulse_id, mission_id)`) + `asyncio.Event` wakeup | Every transcribed speech segment is committed to `transcript_pulses` (and `hourly_channel_rollups`) *before* `EventBus.publish("pulse")`. Gate 1 matches are persisted to `pending_triage` before Gate 2 runs. On restart, stuck `processing` rows reset to `pending` and drain automatically; transient Gate 2 errors retry up to 3 times before marking `failed`. `RetentionWorker` never prunes pulses referenced by `signal_hits` or active `pending_triage` rows. |
| **Timers (Scheduled Loops)** | `StreamSupervisor._reconcile_loop` (6s), `RetentionWorker` (15m), `MissionEngine._outbox_retry_loop` (60s) | Asyncio background loops reconciled from SQLite state | All timers are stateless and re-derive desired state from SQLite on startup (`channels.is_active`, `missions.status`, `signal_alerts.webhook_sent = false`). |
| **Memory (State & Session Continuity)** | `Mission`, `SignalCluster`, `SignalHit`, `HourlyChannelRollup`, `HourlyMissionRollup`, `ChatMessage` (`src/storage/models.py`) | SQLite WAL + FTS5 (`pulses_fts`) + coherent in-memory `CatalogIndex` & `PulseHotCache` (4,096-segment ring) | All persistent intelligence state lives in SQLite WAL. In-memory caches (`CatalogIndex`, `PulseHotCache`, compiled Watch matrices) rebuild transparently from SQLite on startup and invalidate automatically via SQLAlchemy listeners. `ChiefAgent` compacts long chat sessions in-memory (`_compact_history_if_needed`) while preserving full history in `chat_messages`. |
| **Permissions & Trust Boundary** | `src/api/routes.py`, `src/agents/guardrails.py`, `src/agents/chief.py` | Localhost bind (`127.0.0.1` / `::1`), prompt-injection sanitization, verbatim quote grounding, 30s per-tool budgets | Broadcast speech is treated strictly as untrusted input (`sanitize_for_prompt` + deterministic `verify_anchor_quote` anchored inside `pulse.text_en`). REST/MCP/A2A endpoints assume a trusted local operator (`127.0.0.1`); place behind an authenticating reverse proxy before exposing on any untrusted network. |
| **Outbox (Live Push & Webhooks)** | `EventBus` (`src/core/bus.py`), Resumable SSE (`src/api/protocols.py`), `SignalAlert` webhook outbox (`src/agents/baseline.py`) | SQLite `signal_alerts` (`webhook_sent`, `webhook_attempts`, `webhook_last_error`) + `Last-Event-ID` SSE cursor replay + bounded WebSocket queues | **Webhooks:** Alerts commit to `signal_alerts` first; immediate delivery updates `webhook_sent = true` on 2xx or increments `webhook_attempts` (up to 5 retries across restarts via `_outbox_retry_loop`). **SSE:** Clients reconnect with `Last-Event-ID: hit-<id>` for gapless DB replay. **WebSocket (`EventBus`):** Bounded in-memory queues (`maxsize=512`) intentionally drop oldest frames for slow UI clients so browsers never stall ingestion. |

---

## 2. Hot-Path Invariants

- **Non-matching pulses stay read-only:** Gate 1 (`_evaluate_pulse_gate1_sync`) evaluates incoming pulses purely in memory against compiled Watch matrices and token sets (`~0.08 ms/pulse`). SQLite writes to `pending_triage` occur *only* for the small fraction of pulses that pass Gate 1.
- **Evidentiary audio integrity:** Ephemeral firehose clips rotate in an O(1) ring buffer (`data/clips/*.wav`). Any clip linked to a verified `SignalHit` is promoted unmodified into `data/clips/hits/` and removed only if its owning Watch is deleted and no other `SignalHit` references it.
- **Lossless denominators:** `RetentionWorker` aggregates `hourly_channel_rollups` and `hourly_mission_rollups` before pruning expired unreferenced `transcript_pulses`, ensuring econometric `% Airtime` denominators remain intact across 24/7 operation.
