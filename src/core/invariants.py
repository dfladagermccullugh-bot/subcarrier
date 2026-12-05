from __future__ import annotations

import math
from typing import Iterable, Literal, TypeVar

Pole = Literal["supportive", "neutral", "critical"]
RegimeState = Literal["breakout", "surging", "elevated", "steady", "cooling", "quiet"]
_T = TypeVar("_T")


def classify_pole(sentiment: str | None, stance: str | None) -> Pole:
    """
    Canonical, total, deterministic 3-pole framing classifier shared across
    Baseline, Watch Surface, Explore, Rollups, and Parquet/CSV/NDJSON Exports.

    Precedence invariant:
      1. Explicit editorial `stance` ('supportive' vs 'critical'/'skeptical') takes priority.
      2. When `stance` is neutral/unspecified ('neutral_reporting', 'neutral', ''), `sentiment`
         resolves valence ('positive' -> 'supportive'; 'negative'/'alarmed' -> 'critical').
    """
    st = (stance or "").strip().lower()
    se = (sentiment or "").strip().lower()
    if st == "supportive":
        return "supportive"
    if st in {"critical", "skeptical"}:
        return "critical"
    if se == "positive":
        return "supportive"
    if se in {"negative", "alarmed"}:
        return "critical"
    return "neutral"


def pole_to_valence(pole: Pole) -> int:
    if pole == "supportive":
        return 1
    if pole == "critical":
        return -1
    return 0


def valence_from_hit(sentiment: str | None, stance: str | None) -> int:
    return pole_to_valence(classify_pole(sentiment, stance))


def compute_net_stance(supportive_n: int, neutral_n: int, critical_n: int) -> int:
    """Bounded [-100, +100] survey balance index with antisymmetry f(s,n,c) == -f(c,n,s)."""
    sup = max(0, int(supportive_n))
    neu = max(0, int(neutral_n))
    crit = max(0, int(critical_n))
    tot = sup + neu + crit
    if tot <= 0:
        return 0
    raw = int(round(100.0 * (sup - crit) / tot))
    return max(-100, min(100, raw))


def bounded_airtime_share_pct(hits_k: int, segments_n: int, ndigits: int = 3) -> float:
    """
    Econometric share-of-voice invariant:
      - segments_n <= 0 or hits_k <= 0  => 0.0
      - 0 <= airtime_share_pct <= 100.0 for all (hits_k, segments_n)
    """
    if segments_n <= 0 or hits_k <= 0:
        return 0.0
    clamped_k = min(int(hits_k), int(segments_n))
    return round(100.0 * clamped_k / int(segments_n), ndigits)


def jensen_shannon_divergence_3pole(
    counts_p: dict[str, int],
    counts_q: dict[str, int],
    alpha: float = 0.25,
) -> float:
    """
    Normalized Jensen-Shannon Divergence in [0.0, 1.0] (base-2) with Laplace smoothing.
    Satisfies: 0 <= JSD(P, Q) <= 1, JSD(P, Q) == JSD(Q, P), and JSD(P, P) == 0.
    """
    keys = ("critical", "neutral", "supportive")
    vp = [max(0, int(counts_p.get(k, 0))) + alpha for k in keys]
    vq = [max(0, int(counts_q.get(k, 0))) + alpha for k in keys]
    sp = sum(vp)
    sq = sum(vq)
    p = [x / sp for x in vp]
    q = [x / sq for x in vq]
    m = [0.5 * (pi + qi) for pi, qi in zip(p, q)]
    kl_pm = sum(pi * math.log(pi / mi) for pi, mi in zip(p, m) if pi > 0 and mi > 0)
    kl_qm = sum(qi * math.log(qi / mi) for qi, mi in zip(q, m) if qi > 0 and mi > 0)
    js_bits = 0.5 * (kl_pm + kl_qm) / math.log(2.0)
    return min(1.0, max(0.0, js_bits))


def classify_kleinberg_regime(
    *,
    hits_1h: int,
    pulses_1h: int,
    unique_channels_1h: int,
    baseline_hits_total: int,
    z_score: float,
    fold_change: float,
) -> RegimeState:
    """Discrete 6-state regime classifier over normalized airtime movement."""
    if hits_1h >= 3 and unique_channels_1h >= 3 and (z_score >= 2.0 or fold_change >= 2.5):
        return "breakout"
    if hits_1h >= 2 and unique_channels_1h >= 2 and z_score >= 1.5 and fold_change >= 1.75:
        return "surging"
    if hits_1h >= 2 and z_score >= 0.85 and fold_change >= 1.3:
        return "elevated"
    if baseline_hits_total >= 4 and pulses_1h >= 15 and fold_change <= 0.45 and z_score <= -0.85:
        return "cooling"
    if hits_1h >= 1 or baseline_hits_total >= 1:
        return "steady"
    return "quiet"


def wilson_lower_bound(successes: int, total: int, z: float = 1.96) -> float:
    """
    95% Wilson score interval lower bound in [0.0, 1.0].
    Penalizes small sample sizes honestly (e.g., 20/20 -> ~0.839, 2000/2000 -> ~0.998).
    """
    n = int(total)
    if n <= 0:
        return 0.0
    k = max(0, min(int(successes), n))
    if k == 0:
        return 0.0
    z_pos = max(0.0, float(z))
    p = k / n
    z2 = z_pos * z_pos
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z_pos * math.sqrt((p * (1.0 - p)) / n + z2 / (4.0 * n * n))
    return min(1.0, max(0.0, (center - margin) / denom))


def asr_latency_penalty(p95_latency_ms: float) -> float:
    """
    Continuous, monotonically non-decreasing latency penalty in [0.0, 10.0]:
      - <= 250 ms     -> 0.0 pts
      - 250..3500 ms  -> linear 0.0..5.0 pts
      - 3500..15000ms -> linear 5.0..10.0 pts
      - >= 15000 ms   -> 10.0 pts
    """
    ms = max(0.0, float(p95_latency_ms or 0.0))
    if ms <= 250.0:
        return 0.0
    if ms <= 3500.0:
        return 5.0 * (ms - 250.0) / 3250.0
    if ms <= 15000.0:
        return 5.0 + 5.0 * (ms - 3500.0) / 11500.0
    return 10.0


def asr_quality_score(successes: int, total: int, p95_latency_ms: float, z: float = 1.96) -> float:
    """Bounded [0.0, 100.0] live provider score: 100 * Wilson lower bound minus p95 latency penalty."""
    if int(total) <= 0:
        return 0.0
    raw = 100.0 * wilson_lower_bound(successes, total, z=z) - asr_latency_penalty(p95_latency_ms)
    return round(min(100.0, max(0.0, raw)), 2)


def interleave_round_robin(groups: Iterable[list[_T]], limit: int, key_fn=None) -> list[_T]:
    """Generic duplicate-free round-robin interleaver across N ranked candidate lists."""
    buckets = [g for g in groups if g]
    if not buckets or limit <= 0:
        return []
    chosen: list[_T] = []
    seen: set[object] = set()
    positions = [0] * len(buckets)
    while len(chosen) < limit:
        progressed = False
        for i, arr in enumerate(buckets):
            pos = positions[i]
            while pos < len(arr):
                item = arr[pos]
                pos += 1
                positions[i] = pos
                k = key_fn(item) if key_fn is not None else item
                if k not in seen:
                    seen.add(k)
                    chosen.append(item)
                    progressed = True
                    break
            if len(chosen) >= limit:
                break
        if not progressed:
            break
    return chosen
