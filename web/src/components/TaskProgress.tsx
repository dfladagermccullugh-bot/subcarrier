/**
 * Task progress, from Impeccable UI (https://impeccable-ui.com/docs/task-progress, MIT).
 *
 * Animated multi-step progress list: pending (dotted circle), active (spinning arc),
 * done (check + draw-in strike with hover/tap peek). Blended into Subcarrier's
 * WCAG AA gallery palette (zero extra packages, respects prefers-reduced-motion).
 */

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

export type TaskStatus = "pending" | "active" | "done";

export type Task = {
  id?: string | number;
  label: ReactNode;
  status: TaskStatus;
};

export type TaskProgressProps = {
  tasks: Task[];
  limit?: number;
  moreLabel?: (hidden: number) => ReactNode;
  lessLabel?: ReactNode;
  defaultExpanded?: boolean;
  activeColor?: string;
  emptyLabel?: ReactNode;
  "aria-label"?: string;
  className?: string;
  style?: CSSProperties;
};

const EASE = "cubic-bezier(.23,1,.32,1)";
const POP = "cubic-bezier(.34,1.56,.64,1)";
const SPIN_MS = 900;
const ARC = 0.62;
const STRIKE_MS = 520;
const STRIKE_DELAY = 300;
const PEEK_MS = 260;
const OPEN_MS = 420;
const STAGGER = 45;
const FOLLOW_MS = 560;
const FOLLOW_WAIT = STRIKE_DELAY + STRIKE_MS;
const FADE = 6;

const R = 7;
const C = 2 * Math.PI * R;

const CSS = `
.itp { --itp-soft: #59636a; --itp-line: #e3e8ec; --itp-dot: #8d98a0; --itp-disc: #0b7c76; box-sizing: border-box; border: 1px solid var(--itp-line); border-radius: 12px; padding: 12px 16px; font-size: 13px; line-height: 20px; background: #ffffff; color: #1b2024; }
.itp ul { list-style: none; margin: 0; padding: 0; }
.itp-row { display: flex; align-items: flex-start; gap: 12px; padding: 4px 0; -webkit-tap-highlight-color: transparent; }
.itp-icon { position: relative; flex: none; width: 18px; height: 20px; display: grid; place-items: center; }
.itp-icon > * { grid-area: 1 / 1; }
.itp-spin { width: 18px; height: 18px; animation: itp-spin ${SPIN_MS}ms linear infinite; animation-play-state: paused; }
.itp-row[data-status="active"] .itp-spin { animation-play-state: running; }
@keyframes itp-spin { to { transform: rotate(360deg); } }
.itp-dots { stroke: var(--itp-dot); transition: opacity .3s ${EASE}; }
.itp-arc { stroke: var(--itp-arc, #0b7c76); stroke-dasharray: ${C.toFixed(3)} ${C.toFixed(3)}; stroke-dashoffset: ${C.toFixed(3)}; transition: stroke-dashoffset .5s ${EASE}, opacity .2s; }
.itp-row[data-status="active"] .itp-arc { stroke-dashoffset: ${(C * (1 - ARC)).toFixed(3)}; }
.itp-row[data-status="done"] .itp-arc { stroke-dashoffset: 0; opacity: 0; transition: stroke-dashoffset .22s ${EASE}, opacity .2s .26s; }
.itp-row[data-status="done"] .itp-dots { opacity: 0; transition-delay: .2s; }
.itp-done { width: 18px; height: 18px; overflow: visible; }
.itp-disc { fill: var(--itp-disc); transform-origin: 9px 9px; transform: scale(.4); opacity: 0; transition: transform .2s ${EASE}, opacity .15s; }
.itp-row[data-status="done"] .itp-disc { transform: scale(1); opacity: 1; transition: transform .38s ${POP} .16s, opacity .16s .16s; }
.itp-check { stroke-dasharray: 10; stroke-dashoffset: 10; transition: stroke-dashoffset .12s; }
.itp-row[data-status="done"] .itp-check { stroke-dashoffset: 0; transition: stroke-dashoffset .28s ${EASE} .3s; }
.itp-text { min-width: 0; flex: 1; overflow-wrap: anywhere; }
.itp-label { color: #1b2024; background: linear-gradient(#59636a, #59636a) 0 56% / 0% 1px no-repeat; transition: color .3s ${EASE}, background-size ${PEEK_MS}ms ${EASE}; }
.itp-row[data-status="done"] .itp-label { color: var(--itp-soft); background-size: 100% 1px; }
.itp-row[data-status="done"][data-fresh] .itp-label { transition: color .4s ${EASE} ${STRIKE_DELAY}ms, background-size ${STRIKE_MS}ms cubic-bezier(.65,0,.35,1) ${STRIKE_DELAY}ms; }
@media (hover: hover) {
  .itp-row[data-status="done"]:hover .itp-label { color: #1b2024; background-size: 0% 1px; transition: color .2s ${EASE}, background-size ${PEEK_MS}ms ${EASE}; }
}
.itp-row[data-status="done"][data-peek] .itp-label { color: #1b2024; background-size: 0% 1px; transition: color .2s ${EASE}, background-size ${PEEK_MS}ms ${EASE}; }
.itp-view { position: relative; margin: -${FADE}px 0; padding: ${FADE}px 0; overflow: hidden; -webkit-mask-image: linear-gradient(to bottom, transparent, #000 ${FADE}px, #000 calc(100% - ${FADE}px), transparent); mask-image: linear-gradient(to bottom, transparent, #000 ${FADE}px, #000 calc(100% - ${FADE}px), transparent); }
.itp-view > ul { position: relative; }
.itp-view[data-anim] { transition: height ${OPEN_MS}ms ${EASE}; }
.itp-view[data-anim] > ul { transition: transform ${OPEN_MS}ms ${EASE}; }
.itp-view[data-anim][data-follow] { transition-duration: ${FOLLOW_MS}ms; }
.itp-view[data-anim][data-follow] > ul { transition-duration: ${FOLLOW_MS}ms; }
.itp-view:not([data-measured]) .itp-row[data-out] { display: none; }
.itp-row[data-out] { opacity: 0; filter: blur(2px); }
.itp-view[data-anim] .itp-row { transition: opacity .35s ${EASE}, filter .35s ${EASE}; }
.itp-view[data-anim] .itp-row[data-out] { transition: opacity .25s, filter .25s; }
.itp-toggle { all: unset; box-sizing: border-box; display: inline-flex; margin: 4px 0 0 28px; padding: 4px 8px; border-radius: 8px; cursor: pointer; color: #0b7c76; font-weight: 500; transition: color .15s, background-color .15s; -webkit-tap-highlight-color: transparent; }
.itp-toggle:focus-visible { outline: 2px solid #0b7c76; outline-offset: 2px; }
@media (hover: hover) { .itp-toggle:hover { background-color: #e8f8f7; color: #086560; } }
.itp-empty { color: var(--itp-soft); padding: 4px 0; }
.itp-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
@media (prefers-reduced-motion: reduce) {
  .itp-spin { animation: none; }
  .itp-arc, .itp-dots, .itp-disc, .itp-check, .itp-row, .itp-row .itp-label, .itp-view, .itp-view > ul { transition-duration: .15s !important; transition-delay: 0s !important; }
  .itp-disc { transform: none !important; }
  .itp-row[data-out] { filter: none; }
  .itp-label { transition-property: color, opacity !important; }
}`;

const STATUS_TEXT: Record<TaskStatus, string> = { pending: "Not started: ", active: "In progress: ", done: "Done: " };

function Row({ task, out, style }: { task: Task; out: boolean; style?: CSSProperties }) {
  const { status, label } = task;
  const [seen, setSeen] = useState(status);
  const [fresh, setFresh] = useState(false);
  const [peek, setPeek] = useState(false);
  const touch = useRef(false);
  if (seen !== status) {
    setSeen(status);
    setFresh(status === "done");
    setPeek(false);
  }

  useEffect(() => {
    if (!fresh) return;
    const t = window.setTimeout(() => setFresh(false), STRIKE_DELAY + STRIKE_MS + 60);
    return () => clearTimeout(t);
  }, [fresh]);

  return (
    <li
      className="itp-row"
      data-status={status}
      data-fresh={fresh ? "" : undefined}
      data-peek={peek && status === "done" ? "" : undefined}
      data-out={out ? "" : undefined}
      inert={out}
      aria-current={status === "active" ? "step" : undefined}
      style={style}
      onPointerDown={(e) => (touch.current = e.pointerType !== "mouse")}
      onClick={() => {
        if (touch.current && status === "done") setPeek((p) => !p);
      }}
    >
      <span className="itp-icon" aria-hidden="true">
        <svg className="itp-spin" viewBox="0 0 18 18" fill="none">
          <circle className="itp-dots" cx="9" cy="9" r={R} strokeWidth="1.7" strokeLinecap="round" strokeDasharray={`0 ${(C / 8).toFixed(4)}`} />
          <circle className="itp-arc" cx="9" cy="9" r={R} strokeWidth="1.7" strokeLinecap="round" transform="rotate(-90 9 9)" />
        </svg>
        <svg className="itp-done" viewBox="0 0 18 18" fill="none">
          <circle className="itp-disc" cx="9" cy="9" r="8" />
          <path className="itp-check" d="M5.6 9.3L7.9 11.5L12.4 6.7" stroke="#ffffff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      <span className="itp-text">
        <span className="itp-sr">{STATUS_TEXT[status]}</span>
        <span className="itp-label">{label}</span>
      </span>
    </li>
  );
}

function focusIndex(list: Task[], shown: number) {
  const n = list.length;
  if (n <= shown) return 0;
  let i = list.findIndex((t) => t.status === "active");
  if (i < 0) i = list.findIndex((t) => t.status !== "done");
  if (i < 0) i = n;
  return Math.min(i, n - shown);
}

export function TaskProgress({
  tasks,
  limit = 5,
  moreLabel = (n) => `Show ${n} more`,
  lessLabel = "Show less",
  defaultExpanded = false,
  activeColor = "#0b7c76",
  emptyLabel = "No tasks yet.",
  "aria-label": ariaLabel = "Tasks",
  className,
  style,
}: TaskProgressProps) {
  const listRef = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(defaultExpanded);
  const viewId = useId();

  const list = Array.isArray(tasks) ? tasks : [];
  const n = list.length;
  const shown = Number.isFinite(limit) && limit >= 1 ? Math.floor(limit) : 5;
  const folds = n > shown;
  const collapsed = folds && !open;
  const key = (t: Task, i: number) => t.id ?? i;

  const target = focusIndex(list, shown);
  const [start, setStart] = useState(target);
  const from = Math.min(start, Math.max(0, n - shown));
  useEffect(() => {
    if (target === start) return;
    if (target < start) return setStart(target);
    const t = window.setTimeout(() => setStart(target), FOLLOW_WAIT);
    return () => clearTimeout(t);
  }, [target, start]);

  const [measured, setMeasured] = useState(false);
  const [box, setBox] = useState<{ h: number; y: number } | null>(null);
  const [anim, setAnim] = useState(false);
  const [seen, setSeen] = useState({ from, open, follow: false });
  if (seen.from !== from || seen.open !== open) setSeen({ from, open, follow: seen.open === open });
  const follow = seen.follow;

  useLayoutEffect(() => setMeasured(true), []);
  useLayoutEffect(() => {
    const ul = listRef.current;
    if (!measured || !ul) return;
    const measure = () => {
      const rows = ul.children as HTMLCollectionOf<HTMLElement>;
      const a = rows[from];
      const b = rows[Math.min(n, from + shown) - 1];
      const next = !collapsed ? { h: ul.offsetHeight, y: 0 } : a && b ? { h: b.offsetTop + b.offsetHeight - a.offsetTop, y: a.offsetTop } : null;
      if (next) setBox((p) => (p && p.h === next.h && p.y === next.y ? p : next));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(ul);
    return () => ro.disconnect();
  }, [measured, collapsed, from, shown, n, tasks]);

  useEffect(() => {
    if (!box || anim) return;
    const r = requestAnimationFrame(() => setAnim(true));
    return () => cancelAnimationFrame(r);
  }, [box, anim]);

  return (
    <div
      className={`itp${className ? ` ${className}` : ""}`}
      style={{ ...(activeColor ? ({ "--itp-arc": activeColor } as CSSProperties) : null), ...style }}
    >
      <style>{CSS}</style>
      {n === 0 ? (
        <p className="itp-empty" style={{ margin: 0 }}>
          {emptyLabel}
        </p>
      ) : (
        <div
          className="itp-view"
          id={viewId}
          data-measured={measured ? "" : undefined}
          data-anim={anim ? "" : undefined}
          data-follow={follow ? "" : undefined}
          style={folds && box ? { height: box.h + FADE * 2 } : undefined}
        >
          <ul ref={listRef} aria-label={ariaLabel} style={folds && box ? { transform: `translateY(${-box.y}px)` } : undefined}>
            {list.map((t, i) => {
              const out = collapsed && (i < from || i >= from + shown);
              const dist = i < from ? from - 1 - i : i - (from + shown);
              return (
                <Row
                  key={key(t, i)}
                  task={t}
                  out={out}
                  style={open && folds && dist >= 0 ? { transitionDelay: `${60 + dist * STAGGER}ms` } : undefined}
                />
              );
            })}
          </ul>
        </div>
      )}
      {folds && (
        <button type="button" className="itp-toggle" aria-expanded={open} aria-controls={viewId} onClick={() => setOpen((o) => !o)}>
          <span>{open ? lessLabel : moreLabel(n - shown)}</span>
        </button>
      )}
    </div>
  );
}

export default TaskProgress;
