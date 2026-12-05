from __future__ import annotations

import z3


def _z3_pole(st_is_sup: z3.BoolRef, st_is_crit: z3.BoolRef, se_is_pos: z3.BoolRef, se_is_neg: z3.BoolRef) -> z3.ArithRef:
    """Symbolic encoding of `src.core.invariants.classify_pole` -> {-1, 0, +1}."""
    return z3.If(
        st_is_sup,
        z3.IntVal(1),
        z3.If(
            st_is_crit,
            z3.IntVal(-1),
            z3.If(se_is_pos, z3.IntVal(1), z3.If(se_is_neg, z3.IntVal(-1), z3.IntVal(0))),
        ),
    )


def _z3_kleinberg_regime(
    hits_1h: z3.ArithRef,
    pulses_1h: z3.ArithRef,
    uniq_ch: z3.ArithRef,
    base_hits: z3.ArithRef,
    z_score: z3.ArithRef,
    fold_change: z3.ArithRef,
) -> tuple[z3.BoolRef, ...]:
    """Symbolic branch predicates of `classify_kleinberg_regime` in priority order."""
    c_breakout = z3.And(hits_1h >= 3, uniq_ch >= 3, z3.Or(z_score >= z3.RealVal("2.0"), fold_change >= z3.RealVal("2.5")))
    c_surging = z3.And(hits_1h >= 2, uniq_ch >= 2, z_score >= z3.RealVal("1.5"), fold_change >= z3.RealVal("1.75"))
    c_elevated = z3.And(hits_1h >= 2, z_score >= z3.RealVal("0.85"), fold_change >= z3.RealVal("1.3"))
    c_cooling = z3.And(base_hits >= 4, pulses_1h >= 15, fold_change <= z3.RealVal("0.45"), z_score <= z3.RealVal("-0.85"))
    c_steady = z3.Or(hits_1h >= 1, base_hits >= 1)

    is_breakout = c_breakout
    is_surging = z3.And(z3.Not(c_breakout), c_surging)
    is_elevated = z3.And(z3.Not(c_breakout), z3.Not(c_surging), c_elevated)
    is_cooling = z3.And(z3.Not(c_breakout), z3.Not(c_surging), z3.Not(c_elevated), c_cooling)
    is_steady = z3.And(z3.Not(c_breakout), z3.Not(c_surging), z3.Not(c_elevated), z3.Not(c_cooling), c_steady)
    is_quiet = z3.And(z3.Not(c_breakout), z3.Not(c_surging), z3.Not(c_elevated), z3.Not(c_cooling), z3.Not(c_steady))
    return (is_quiet, is_cooling, is_steady, is_elevated, is_surging, is_breakout)


def test_z3_prove_pole_precedence_and_totality() -> None:
    """Proves editorial stance strictly dominates emotional sentiment and output is always in {-1, 0, +1}."""
    st_sup, st_crit, se_pos, se_neg = z3.Bools("st_sup st_crit se_pos se_neg")
    domain = z3.And(z3.Not(z3.And(st_sup, st_crit)), z3.Not(z3.And(se_pos, se_neg)))
    val = _z3_pole(st_sup, st_crit, se_pos, se_neg)

    s = z3.Solver()
    s.add(domain)
    # Negate invariant: either out-of-range, or `alarmed/negative` overrides `supportive` stance, or `positive` overrides `critical` stance
    violation = z3.Or(
        z3.Not(z3.Or(val == -1, val == 0, val == 1)),
        z3.And(st_sup, val != 1),
        z3.And(st_crit, val != -1),
    )
    s.add(violation)
    assert s.check() == z3.unsat


def test_z3_prove_net_stance_bounds_antisymmetry_and_scale_invariance() -> None:
    """Proves continuous Net Stance index is in [-100, +100], antisymmetric, and scale-invariant over all Z^3."""
    sup, neu, crit, k = z3.Ints("sup neu crit k")
    s_pos = z3.If(sup > 0, sup, 0)
    n_pos = z3.If(neu > 0, neu, 0)
    c_pos = z3.If(crit > 0, crit, 0)
    tot = s_pos + n_pos + c_pos

    score = z3.If(tot <= 0, z3.RealVal(0), z3.RealVal(100) * z3.ToReal(s_pos - c_pos) / z3.ToReal(tot))
    score_flipped = z3.If(tot <= 0, z3.RealVal(0), z3.RealVal(100) * z3.ToReal(c_pos - s_pos) / z3.ToReal(tot))

    tot_scaled = k * s_pos + k * n_pos + k * c_pos
    score_scaled = z3.RealVal(100) * z3.ToReal(k * s_pos - k * c_pos) / z3.ToReal(tot_scaled)

    solver = z3.Solver()
    solver.add(
        z3.Or(
            score < -100,
            score > 100,
            score + score_flipped != 0,
            z3.And(tot > 0, k >= 1, score_scaled != score),
            z3.And(sup > 0, neu == 0, crit == 0, score != 100),
            z3.And(sup == 0, neu == 0, crit > 0, score != -100),
        )
    )
    assert solver.check() == z3.unsat


def test_z3_prove_airtime_share_bounds_and_denominator_invariance() -> None:
    """Proves 0 <= bounded_airtime_share <= 100 for all integers and exact pool-scaling invariance."""
    hits_k, seg_n, scale_m = z3.Ints("hits_k seg_n scale_m")
    clamped_k = z3.If(hits_k < seg_n, hits_k, seg_n)
    share = z3.If(z3.Or(seg_n <= 0, hits_k <= 0), z3.RealVal(0), z3.RealVal(100) * z3.ToReal(clamped_k) / z3.ToReal(seg_n))

    clamped_scaled = z3.If(scale_m * hits_k < scale_m * seg_n, scale_m * hits_k, scale_m * seg_n)
    share_scaled = z3.RealVal(100) * z3.ToReal(clamped_scaled) / z3.ToReal(scale_m * seg_n)

    s = z3.Solver()
    s.add(
        z3.Or(
            share < 0,
            share > 100,
            z3.And(seg_n > 0, hits_k >= 0, hits_k <= seg_n, scale_m >= 1, share != share_scaled),
        )
    )
    assert s.check() == z3.unsat


def test_z3_prove_kleinberg_regime_partition_anti_loop_and_monotonicity() -> None:
    """
    Formally proves over all Z^4 x R^2:
      1. The 6 regime states form an exact partition (sum of indicators == 1).
      2. Anti-looping: a single channel (`uniq_ch <= 1`) can NEVER reach `surging` or `breakout`.
      3. Surge monotonicity: increasing (hits_1h, uniq_ch, z_score, fold_change) never drops a surge tier.
    """
    h1, p1, uch1, bh = z3.Ints("h1 p1 uch1 bh")
    z1, f1 = z3.Reals("z1 f1")
    states1 = _z3_kleinberg_regime(h1, p1, uch1, bh, z1, f1)
    active_count = z3.Sum([z3.If(st, 1, 0) for st in states1])

    # 1 & 2: Exact partition + single-outlet anti-looping
    s_part = z3.Solver()
    s_part.add(
        z3.Or(
            active_count != 1,
            z3.And(uch1 <= 1, z3.Or(states1[4], states1[5])),  # surging or breakout with <=1 channel
            z3.And(h1 == 0, bh == 0, z3.Not(states1[0])),      # 0 hits everywhere must be quiet
        )
    )
    assert s_part.check() == z3.unsat

    # 3: Monotonicity across surge tiers (elevated=1, surging=2, breakout=3)
    h2, uch2 = z3.Ints("h2 uch2")
    z2, f2 = z3.Reals("z2 f2")
    states2 = _z3_kleinberg_regime(h2, p1, uch2, bh, z2, f2)

    def _surge_rank(sts: tuple[z3.BoolRef, ...]) -> z3.ArithRef:
        return z3.If(sts[5], 3, z3.If(sts[4], 2, z3.If(sts[3], 1, 0)))

    s_mono = z3.Solver()
    s_mono.add(
        h1 >= 0, p1 >= 0, uch1 >= 0, bh >= 0,
        h2 >= h1, uch2 >= uch1, z2 >= z1, f2 >= f1,
        _surge_rank(states2) < _surge_rank(states1),
    )
    assert s_mono.check() == z3.unsat


def test_z3_prove_pcm_carry_alignment_and_timestamp_monotonicity() -> None:
    """Proves odd-byte stream reads always emit 2-byte aligned PCM frames and strictly increasing t_start."""
    carry_prev, incoming_len = z3.Ints("carry_prev incoming_len")
    total_len = carry_prev + incoming_len
    carry_next = total_len % 2
    appended_len = total_len - carry_next

    last_emitted_ts, cand_ts = z3.Reals("last_emitted_ts cand_ts")
    next_emitted_ts = z3.If(cand_ts <= last_emitted_ts, last_emitted_ts + z3.RealVal("0.001"), cand_ts)

    s = z3.Solver()
    s.add(
        z3.Or( carry_prev == 0, carry_prev == 1 ),
        incoming_len >= 1,
        z3.Or(
            appended_len % 2 != 0,
            z3.Not(z3.Or(carry_next == 0, carry_next == 1)),
            next_emitted_ts <= last_emitted_ts,
        ),
    )
    assert s.check() == z3.unsat


def _z3_asr_latency_penalty(ms: z3.ArithRef) -> z3.ArithRef:
    m = z3.If(ms < 0, z3.RealVal(0), ms)
    return z3.If(
        m <= z3.RealVal(250),
        z3.RealVal(0),
        z3.If(
            m <= z3.RealVal(3500),
            z3.RealVal(5) * (m - z3.RealVal(250)) / z3.RealVal(3250),
            z3.If(
                m <= z3.RealVal(15000),
                z3.RealVal(5) + z3.RealVal(5) * (m - z3.RealVal(3500)) / z3.RealVal(11500),
                z3.RealVal(10),
            ),
        ),
    )


def test_z3_prove_asr_latency_penalty_and_quality_score_invariants() -> None:
    """
    Formally proves over all R^4:
      1. 0 <= asr_latency_penalty(ms) <= 10 for all ms.
      2. Latency penalty is monotonically non-decreasing in ms.
      3. Clamped ASR quality score stays in [0, 100] and is monotonic in higher Wilson LB & lower latency.
    """
    ms1, ms2, lb1, lb2 = z3.Reals("ms1 ms2 lb1 lb2")
    pen1, pen2 = _z3_asr_latency_penalty(ms1), _z3_asr_latency_penalty(ms2)

    def _clamp100(x: z3.ArithRef) -> z3.ArithRef:
        return z3.If(x < 0, z3.RealVal(0), z3.If(x > 100, z3.RealVal(100), x))

    q1 = _clamp100(z3.RealVal(100) * lb1 - pen1)
    q2 = _clamp100(z3.RealVal(100) * lb2 - pen2)

    s = z3.Solver()
    s.add(
        lb1 >= 0, lb1 <= 1, lb2 >= 0, lb2 <= 1,
        z3.Or(
            pen1 < 0,
            pen1 > 10,
            z3.And(ms2 >= ms1, pen2 < pen1),
            q1 < 0,
            q1 > 100,
            z3.And(lb2 >= lb1, ms2 <= ms1, q2 < q1),
        ),
    )
    assert s.check() == z3.unsat
