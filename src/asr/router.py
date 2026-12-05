from __future__ import annotations

import logging
import math
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from ..config import Settings, get_settings
from ..core.invariants import asr_quality_score, wilson_lower_bound
from .providers import (
    ASRResult,
    _normalize_lang,
    deepgram_supports_hints,
    stream_soniox_realtime_chunk,
    transcribe_deepgram,
    transcribe_elevenlabs,
    transcribe_groq,
    transcribe_local_whisper,
    transcribe_openrouter_audio,
    transcribe_soniox_async,
)
from .translator import translate_to_english

logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 45.0
PROVEN_PROVIDER_STRIKE_THRESHOLD = 3
_SAMPLE_RING_CAP = 256


def _percentile(values: list[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(math.ceil(pct * len(ordered))) - 1))
    return round(ordered[idx], 1)


def _base_provider_name(provider_tag: str) -> str:
    raw = (provider_tag or "unknown").strip().lower()
    if ":" in raw:
        raw = raw.split(":", 1)[0]
    return "local_whisper" if raw == "local" else (raw or "unknown")


class ASRRouter:
    """
    Health-aware multi-provider speech-to-text router with automatic failover,
    rolling translation cascade, and per-language live quality telemetry.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._http = httpx.AsyncClient(timeout=35.0)
        self._started_at: datetime = datetime.now(timezone.utc)
        self._cooldown_until: dict[str, float] = {}
        self._stats: dict[str, dict[str, Any]] = {}
        self._lang_stats: dict[tuple[str, str], dict[str, Any]] = {}
        self._channel_context: dict[str, list[str]] = {}

    @property
    def started_at(self) -> datetime:
        return self._started_at

    async def close(self) -> None:
        await self._http.aclose()

    def _provider_bucket(self, provider: str) -> dict[str, Any]:
        return self._stats.setdefault(
            provider,
            {
                "ok": 0,
                "err": 0,
                "junk": 0,
                "consecutive_err": 0,
                "latencies": deque(maxlen=_SAMPLE_RING_CAP),
                "confs": deque(maxlen=_SAMPLE_RING_CAP),
            },
        )

    def _lang_bucket(self, provider: str, lang: str) -> dict[str, Any]:
        norm_lang = _normalize_lang(lang) if (lang and lang != "und") else "und"
        return self._lang_stats.setdefault(
            (provider, norm_lang),
            {
                "ok": 0,
                "err": 0,
                "junk": 0,
                "latencies": deque(maxlen=_SAMPLE_RING_CAP),
                "confs": deque(maxlen=_SAMPLE_RING_CAP),
            },
        )

    def _record_stat(
        self,
        provider: str,
        ok: bool,
        *,
        lang: Optional[str] = None,
        latency_ms: Optional[float] = None,
        confidence: Optional[float] = None,
    ) -> None:
        entry = self._provider_bucket(provider)
        lb = self._lang_bucket(provider, lang or "und") if lang is not None else None
        if ok:
            entry["ok"] += 1
            entry["consecutive_err"] = 0
            self._cooldown_until.pop(provider, None)
            if lb is not None:
                lb["ok"] += 1
            if latency_ms is not None and latency_ms >= 0.0:
                entry["latencies"].append(float(latency_ms))
                if lb is not None:
                    lb["latencies"].append(float(latency_ms))
            if confidence is not None and 0.0 <= confidence <= 1.0:
                entry["confs"].append(float(confidence))
                if lb is not None:
                    lb["confs"].append(float(confidence))
        else:
            entry["err"] += 1
            entry["consecutive_err"] = entry.get("consecutive_err", 0) + 1
            if lb is not None:
                lb["err"] += 1
            # Cold/unproven providers trip cooldown immediately on first error; proven providers
            # (ok >= 5) require 3 consecutive failures so isolated network blips don't stampede 25 streams.
            required_strikes = PROVEN_PROVIDER_STRIKE_THRESHOLD if entry["ok"] >= 5 else 1
            if entry["consecutive_err"] >= required_strikes:
                self._cooldown_until[provider] = time.monotonic() + COOLDOWN_SECONDS

    def record_junk_drop(self, provider_tag: str, lang: str = "en") -> None:
        prov = _base_provider_name(provider_tag)
        self._provider_bucket(prov)["junk"] += 1
        self._lang_bucket(prov, lang)["junk"] += 1

    def scoreboard_summary(
        self,
        db_rows: Optional[list[tuple[str, str, float, Optional[float]]]] = None,
    ) -> dict[str, Any]:
        """
        Compute operational ASR scoreboard ranked by 95% Wilson lower bound minus p95 latency penalty.
        Optionally merges historical `TranscriptPulse` rows `(asr_provider, lang_src, lang_conf, asr_latency_ms)`
        from prior sessions (`created_at < self.started_at`) without double-counting live calls.
        """
        now_mono = time.monotonic()
        merged_lang: dict[tuple[str, str], dict[str, Any]] = {}
        merged_prov: dict[str, dict[str, Any]] = {}

        def _acc(bucket: dict[str, Any], ok: int, err: int, junk: int, lats: list[float], confs: list[float]) -> None:
            bucket["ok"] += ok
            bucket["err"] += err
            bucket["junk"] += junk
            bucket["latencies"].extend(lats)
            bucket["confs"].extend(confs)

        def _blank() -> dict[str, Any]:
            return {"ok": 0, "err": 0, "junk": 0, "latencies": [], "confs": []}

        for prov_tag, lang_src, lang_conf, lat_ms in db_rows or ():
            prov = _base_provider_name(prov_tag)
            lg = _normalize_lang(lang_src) if lang_src else "en"
            lat_l = [float(lat_ms)] if (lat_ms is not None and lat_ms >= 0.0) else []
            conf_l = [float(lang_conf)] if (lang_conf is not None and 0.0 <= float(lang_conf) <= 1.0) else []
            _acc(merged_lang.setdefault((prov, lg), _blank()), 1, 0, 0, lat_l, conf_l)
            _acc(merged_prov.setdefault(prov, _blank()), 1, 0, 0, lat_l, conf_l)

        for (prov, lg), st in self._lang_stats.items():
            _acc(merged_lang.setdefault((prov, lg), _blank()), st["ok"], st["err"], st["junk"], list(st["latencies"]), list(st["confs"]))

        for prov, st in self._stats.items():
            _acc(merged_prov.setdefault(prov, _blank()), st["ok"], st["err"], st["junk"], list(st["latencies"]), list(st["confs"]))

        def _row(provider: str, data: dict[str, Any], language: Optional[str] = None) -> dict[str, Any]:
            ok_n, err_n, junk_n = int(data["ok"]), int(data["err"]), int(data["junk"])
            calls = ok_n + err_n
            effective_ok = max(0, ok_n - junk_n)
            p50 = _percentile(data["latencies"], 0.50)
            p95 = _percentile(data["latencies"], 0.95)
            avg_conf = round(sum(data["confs"]) / len(data["confs"]), 3) if data["confs"] else None
            wlb = wilson_lower_bound(effective_ok, calls)
            q_score = asr_quality_score(effective_ok, calls, p95 or 0.0)
            out: dict[str, Any] = {
                "provider": provider,
                "calls": calls,
                "ok": ok_n,
                "err": err_n,
                "junk_drops": junk_n,
                "success_rate_pct": round(100.0 * ok_n / calls, 2) if calls > 0 else 0.0,
                "wilson_lb_pct": round(100.0 * wlb, 2),
                "p50_ms": p50,
                "p95_ms": p95,
                "avg_conf": avg_conf,
                "quality_score": q_score,
                "healthy": self._cooldown_until.get(provider, 0.0) <= now_mono,
                "cooldown_remaining_sec": max(0.0, round(self._cooldown_until.get(provider, 0.0) - now_mono, 1)),
            }
            if language is not None:
                out["language"] = language
            return out

        providers_ranked = sorted(
            (_row(p, d) for p, d in merged_prov.items() if (d["ok"] + d["err"]) > 0),
            key=lambda r: (-r["quality_score"], r["p95_ms"] if r["p95_ms"] is not None else 1e9, -r["calls"], r["provider"]),
        )
        by_language = sorted(
            (_row(p, d, language=lg) for (p, lg), d in merged_lang.items() if (d["ok"] + d["err"]) > 0),
            key=lambda r: (r["language"], -r["quality_score"], -r["calls"], r["provider"]),
        )
        return {
            "scoring": "100 * Wilson95_lower_bound(effective_ok / calls) - latency_penalty(p95_ms)",
            "session_started_at": self._started_at.isoformat(),
            "providers": providers_ranked,
            "by_language": by_language,
        }

    def status_summary(self) -> dict[str, Any]:
        now = time.monotonic()
        configured = self.settings.configured_asr_providers()
        board = self.scoreboard_summary()
        return {
            "configured_order": configured,
            "has_any_provider": len(configured) > 0,
            "providers": {
                p: {
                    "healthy": self._cooldown_until.get(p, 0.0) <= now,
                    "cooldown_remaining_sec": max(0.0, round(self._cooldown_until.get(p, 0.0) - now, 1)),
                    "ok": self._stats.get(p, {}).get("ok", 0),
                    "err": self._stats.get(p, {}).get("err", 0),
                    "junk_drops": self._stats.get(p, {}).get("junk", 0),
                    "p95_ms": _percentile(list(self._stats.get(p, {}).get("latencies", ())), 0.95),
                }
                for p in configured
            },
            "scoreboard": board["providers"],
        }

    async def transcribe_chunk(
        self,
        wav_bytes: bytes,
        pcm_s16le: bytes,
        channel_id: str,
        channel_name: str,
        language_hints: Optional[list[str]] = None,
        pinned_realtime: bool = False,
    ) -> Optional[tuple[ASRResult, str]]:
        """
        Returns (ASRResult, english_text) or None if silence / unconfigured / all providers failed.
        """
        providers = self.settings.configured_asr_providers()
        if not providers:
            return None

        if self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=35.0)

        now = time.monotonic()
        healthy = [p for p in providers if self._cooldown_until.get(p, 0.0) <= now]
        ordered = healthy if healthy else providers  # Try anyway if all cooling down
        hint_lang = _normalize_lang(language_hints[0]) if (language_hints and language_hints[0]) else "und"

        result: Optional[ASRResult] = None

        # Pinned channels prefer Soniox RT WebSocket for sub-second finalization + inline translation
        if pinned_realtime and "soniox" in ordered and self.settings.soniox_api_key:
            t0 = time.perf_counter()
            try:
                want_translate = bool(
                    language_hints and not any(h.startswith("en") for h in language_hints)
                )
                result = await stream_soniox_realtime_chunk(
                    pcm_s16le,
                    self.settings,
                    language_hints=language_hints,
                    translate_to_en=want_translate,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if result is not None:
                    result.latency_ms = round(elapsed_ms, 1)
                self._record_stat(
                    "soniox",
                    True,
                    lang=(result.language if result else hint_lang),
                    latency_ms=elapsed_ms,
                    confidence=(result.language_probability if result else None),
                )
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                logger.warning("Soniox RT failed on %s, failing over: %s", channel_name, exc)
                self._record_stat("soniox", False, lang=hint_lang, latency_ms=elapsed_ms)

        if result is None:
            has_multilingual_alt = any(p != "deepgram" for p in ordered)
            for prov in ordered:
                if prov == "deepgram" and has_multilingual_alt and not deepgram_supports_hints(language_hints):
                    # Route Arabic/Persian/Chinese/Hebrew channels directly to multilingual-capable providers
                    continue
                t0 = time.perf_counter()
                try:
                    if prov == "soniox":
                        result = await transcribe_soniox_async(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "groq":
                        result = await transcribe_groq(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "deepgram":
                        result = await transcribe_deepgram(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "elevenlabs":
                        result = await transcribe_elevenlabs(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "openrouter":
                        result = await transcribe_openrouter_audio(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "local_whisper":
                        result = await transcribe_local_whisper(wav_bytes, self.settings)
                    else:
                        continue

                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if result is not None:
                        result.latency_ms = round(elapsed_ms, 1)
                    self._record_stat(
                        prov,
                        True,
                        lang=(result.language if result else hint_lang),
                        latency_ms=elapsed_ms,
                        confidence=(result.language_probability if result else None),
                    )
                    # Empty speech result is valid (e.g. non-speech music), do not failover
                    break
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    logger.warning("ASR provider '%s' failed on %s: %s", prov, channel_name, exc)
                    self._record_stat(prov, False, lang=hint_lang, latency_ms=elapsed_ms)

        if result is None or not result.text.strip():
            return None

        prior = self._channel_context.setdefault(channel_id, [])
        if result.translated_en:
            text_en = result.translated_en
        elif result.language.startswith("en"):
            text_en = result.text
        else:
            text_en = await translate_to_english(
                result.text,
                result.language,
                channel_name=channel_name,
                prior_context=prior,
                settings=self.settings,
                client=self._http,
            )

        prior.append(result.text)
        if len(prior) > 4:
            del prior[:-4]

        return result, text_en
