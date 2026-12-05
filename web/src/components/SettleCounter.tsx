/**
 * Settle counter, from Impeccable UI (https://impeccable-ui.com/docs/settle-counter, MIT).
 *
 * A number where every digit that changes settles into place. The old digit
 * shrinks and fades away while the new one arrives bigger and faint (1.6x,
 * 30% see-through) and settles down to the size of the digits around it.
 * Digits that stay the same do not move. Zero external packages; respects
 * prefers-reduced-motion.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";

export type SettleCounterProps = {
  value: number | string;
  separator?: string;
  "aria-label"?: string;
  className?: string;
  style?: CSSProperties;
};

const IN_MS = 620;
const IN_EASE = "cubic-bezier(.22,1,.36,1)";
const GROW = 1.6;
const FAINT = 0.3;
const OUT_MS = 380;
const OUT_EASE = "cubic-bezier(.33,1,.68,1)";
const SHRINK = 0.5;
const WIDEN_MS = 420;
const WIDEN_EASE = "cubic-bezier(.65,0,.35,1)";
const LAND_AT = 300;
const CLOSE_AT = 160;
const STAGGER_MS = 45;
const FADE_MS = 180;
const STEP_GAP = 70;
const RUN_MAX = 560;
const RUN_CURVE = 1.35;
const STEP_IN_MS = 240;
const STEP_GROW = 1.3;
const STEP_OUT_MS = 180;

const CSS = `
.stlc{display:inline-flex;align-items:baseline;line-height:1;font-variant-numeric:tabular-nums;white-space:nowrap}
.stlc-slot{position:relative;display:inline-block;height:1em}
.stlc-size{display:inline-block;visibility:hidden}
.stlc-glyph{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;white-space:pre}
.stlc-sr{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
`;

function show(value: number | string, separator: string) {
  if (typeof value !== "number") return String(value);
  if (!Number.isFinite(value)) return String(value);
  const [int, dec] = Math.abs(value).toString().split(".");
  const grouped = separator ? int.replace(/\B(?=(\d{3})+(?!\d))/g, separator) : int;
  return (value < 0 ? "-" : "") + grouped + (dec ? "." + dec : "");
}

const px = (el: Element) => parseFloat(getComputedStyle(el).width) || 0;

function places(text: string) {
  let digits = 0;
  let marks = 0;
  return [...text].map((char) => {
    if (char >= "0" && char <= "9") {
      marks = 0;
      return { key: `d${digits}`, rank: digits++ * 100 + 99, char };
    }
    return { key: `s${digits}.${marks}`, rank: digits * 100 + marks++, char };
  });
}

function between(from: string, to: string) {
  const a = Number(from);
  const b = Number(to);
  if (!/^[0-9]$/.test(from) || !/^[0-9]$/.test(to)) return [];
  const dir = b > a ? 1 : -1;
  const out: string[] = [];
  for (let d = a + dir; d !== b; d += dir) out.push(String(d));
  return out;
}

type GlyphData = {
  id: number;
  char: string;
  enter: boolean;
  out: boolean;
  delay: number;
  quick?: boolean;
};

function Glyph({ g, reduced, onGone }: { g: GlyphData; reduced: boolean; onGone: (id: number) => void }) {
  const ref = useRef<HTMLSpanElement>(null);
  const anim = useRef<Animation | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !g.enter) return;
    if (typeof el.animate !== "function") {
      el.style.opacity = "1";
      return;
    }
    anim.current = el.animate(
      reduced
        ? [{ opacity: 0 }, { opacity: 1 }]
        : [
            { opacity: FAINT, transform: `scale(${g.quick ? STEP_GROW : GROW})` },
            { opacity: 1, transform: "scale(1)" },
          ],
      { duration: reduced ? FADE_MS : g.quick ? STEP_IN_MS : IN_MS, easing: reduced ? "linear" : IN_EASE, delay: g.delay, fill: "forwards" }
    );
    const a = anim.current;
    a.onfinish = () => {
      el.style.opacity = "1";
      a.cancel();
    };
  }, []);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !g.out) return;
    if (typeof el.animate !== "function") return onGone(g.id);
    const now = getComputedStyle(el);
    const from = { opacity: now.opacity, transform: now.transform === "none" ? "scale(1)" : now.transform };
    anim.current?.cancel();
    const a = el.animate(
      reduced ? [{ opacity: from.opacity }, { opacity: 0 }] : [from, { opacity: 0, transform: `scale(${SHRINK})` }],
      { duration: reduced ? FADE_MS : g.quick ? STEP_OUT_MS : OUT_MS, easing: reduced ? "linear" : OUT_EASE, delay: g.delay, fill: "both" }
    );
    anim.current = a;
    a.onfinish = () => onGone(g.id);
  }, [g.out]);

  useEffect(() => () => anim.current?.cancel(), []);

  return (
    <span ref={ref} className="stlc-glyph" style={g.enter ? { opacity: 0 } : undefined}>
      {g.char}
    </span>
  );
}

type SlotData = {
  key: string;
  rank: number;
  char: string;
  steps: string[];
  leaving: boolean;
  fresh: boolean;
  delay: number;
  gen: number;
};

function Slot({ s, reduced, onGone }: { s: SlotData; reduced: boolean; onGone: (key: string, gen: number) => void }) {
  const box = useRef<HTMLSpanElement>(null);
  const size = useRef<HTMLSpanElement>(null);
  const width = useRef<Animation | null>(null);
  const ids = useRef(1);
  const [glyphs, setGlyphs] = useState<GlyphData[]>(() => [{ id: 0, char: s.char, enter: s.gen > 0, out: false, delay: s.delay }]);
  const handled = useRef(-1);
  const was = useRef(0);
  const timers = useRef<number[]>([]);
  const stop = () => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
  };

  const showChar = (char: string, delay: number, quick: boolean) =>
    setGlyphs((gs) => {
      const kept = gs.map((g) => (g.out ? g : { ...g, out: true, delay }));
      const leaving = kept.filter((g) => g.out);
      const drop = new Set(leaving.slice(0, Math.max(0, leaving.length - 3)).map((g) => g.id));
      return [...kept.filter((g) => !drop.has(g.id)), { id: ids.current++, char, enter: true, out: false, delay, quick }];
    });

  const frame = (from: number, to: number, delay: number, closing: boolean) => {
    const b = box.current;
    width.current?.cancel();
    width.current = null;
    if (!b || typeof b.animate !== "function" || Math.abs(from - to) < 0.5) {
      if (closing) onGone(s.key, s.gen);
      return;
    }
    const a = b.animate([{ width: `${from}px` }, { width: `${to}px` }], {
      duration: reduced ? 0 : WIDEN_MS,
      easing: WIDEN_EASE,
      delay: reduced ? 0 : delay,
      fill: closing ? "both" : "backwards",
    });
    width.current = a;
    a.onfinish = () => {
      if (closing) onGone(s.key, s.gen);
      else if (width.current === a) width.current = null;
    };
  };

  useLayoutEffect(() => {
    const b = box.current;
    const sz = size.current;
    if (!b || !sz) return;
    if (handled.current === s.gen) return;
    const firstRun = handled.current === -1;
    handled.current = s.gen;
    const to = px(sz);
    if (firstRun) {
      was.current = to;
      if (s.gen > 0 && s.fresh) frame(0, to, 0, false);
      return;
    }
    stop();
    const now = width.current ? px(b) : null;
    if (s.leaving) {
      setGlyphs((gs) => gs.map((g) => (g.out ? g : { ...g, out: true, delay: s.delay })));
      frame(now ?? was.current, 0, s.delay + (reduced ? 0 : CLOSE_AT), true);
      was.current = 0;
      return;
    }
    frame(now ?? (s.fresh ? 0 : was.current), to, 0, false);
    was.current = to;
    const run = reduced || s.fresh ? [] : s.steps;
    if (!run.length) {
      showChar(s.char, s.delay, false);
      return;
    }
    const m = run.length;
    const span = Math.min(RUN_MAX, m * STEP_GAP);
    [...run, s.char].forEach((char, k) => {
      const at = s.delay + span * (k / m) ** RUN_CURVE;
      const go = () => showChar(char, 0, k < m);
      if (at < 1) go();
      else timers.current.push(window.setTimeout(go, at));
    });
  }, [s.gen]);

  useEffect(() => stop, []);

  const gone = useCallback((id: number) => setGlyphs((gs) => gs.filter((g) => g.id !== id)), []);

  return (
    <span ref={box} className="stlc-slot">
      <span ref={size} className="stlc-size">
        {s.char}
      </span>
      {glyphs.map((g) => (
        <Glyph key={g.id} g={g} reduced={reduced} onGone={gone} />
      ))}
    </span>
  );
}

export function SettleCounter({ value, separator = ",", "aria-label": ariaLabel, className, style }: SettleCounterProps) {
  const text = show(value, separator);
  const [slots, setSlots] = useState<SlotData[]>(() =>
    places(text).map((p) => ({ ...p, steps: [], leaving: false, fresh: false, delay: 0, gen: 0 }))
  );
  const [reduced, setReduced] = useState(false);
  const last = useRef(text);
  const gen = useRef(0);

  useEffect(() => {
    const q = window.matchMedia("(prefers-reduced-motion: reduce)");
    const on = () => setReduced(q.matches);
    on();
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);

  useLayoutEffect(() => {
    if (text === last.current) return;
    last.current = text;
    const next = places(text);
    setSlots((prev) => {
      const was = new Map(prev.map((p) => [p.key, p]));
      const now = new Set(next.map((n) => n.key));
      const grows = next.some((n) => !was.get(n.key) || was.get(n.key)!.leaving);
      const base = !reduced && grows ? LAND_AT : 0;
      const step = reduced ? 0 : STAGGER_MS;
      const all = [
        ...next.map((n) => ({ n, p: was.get(n.key), rank: n.rank })),
        ...prev.filter((p) => !now.has(p.key)).map((p) => ({ n: null, p, rank: p.rank })),
      ].sort((x, y) => x.rank - y.rank);
      let order = 0;
      const out: SlotData[] = [];
      for (const { n, p } of all) {
        if (n && (!p || p.leaving)) out.push({ ...n, steps: [], leaving: false, fresh: true, delay: base + order++ * step, gen: ++gen.current });
        else if (n && p && p.char !== n.char)
          out.push({ ...p, char: n.char, steps: between(p.char, n.char), fresh: false, delay: base + order++ * step, gen: ++gen.current });
        else if (n && p) out.push(p);
        else if (p) out.push(p.leaving ? p : { ...p, leaving: true, fresh: false, delay: order++ * step, gen: ++gen.current });
      }
      return out;
    });
  }, [text, reduced]);

  const gone = useCallback(
    (key: string, g: number) => setSlots((ss) => ss.filter((x) => !(x.key === key && x.leaving && x.gen === g))),
    []
  );

  return (
    <span className={["stlc", className].filter(Boolean).join(" ")} style={style}>
      <style>{CSS}</style>
      <span className="stlc-sr">{ariaLabel ? `${ariaLabel} ${text}` : text}</span>
      <span aria-hidden="true" style={{ display: "contents" }}>
        {slots.map((s) => (
          <Slot key={s.key} s={s} reduced={reduced} onGone={gone} />
        ))}
      </span>
    </span>
  );
}

export default SettleCounter;
