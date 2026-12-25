/**
 * The gap plot. Three things with three names: *measured* (points: the gap at that position), *guaranteed at least* (the area under the certified lower
 * bound of the tightest pair) and *required* (the dashed line). Violations are striped stretches. Whose curve it is comes from the server
 * (Motion.curve); when it is missing the reason stands there and nothing takes its place (Phase 17, P1). No line joins places where nothing is known,
 * no bound is smoothed, no violation is left out. Above the plot: what is known at the position under the pointer, else at the pose on screen.
 * The whole plot is one slider: dragging and the arrow keys move the parts.
 */
import { useTrialText } from "../right/TrialNote";
import { whyNone } from "../../workflow/trial";
import { memo, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Radar } from "lucide-react";
import { create } from "zustand";
import { shortName } from "../../store/viewerSync";
import type { Interval, Motion } from "../../contract";
import { color } from "../../theme";
import { activeDoc, activeFinding, activeMotion, jumpFirstFailure, jumpWorst, motionToEnd, motionToStart, probeKey, runProbe, setMotionValue, shownStanding, solidKeys, stepMotion, stopPlayback, useStore, viewedEvent, type ProbeState } from "../../store";
import { hasHalves, pairText } from "../../store/logic";
import { certifiedRows, INTERVAL_EXPLAIN, intervalLabel, intervalPairs, intervalStage, isConditional, timelineMarks, trackSegments, type CertRow } from "../../store/tracks";
import { fmtLowerMm, fmtMm, fmtNum, fmtParam, fmtSpan, overlapOf } from "../../format";
import { answers, limitAt } from "../../workflow/statement";
import { firstWord, overlapFacts, smallWord, stretches, stretchText } from "../../workflow/story";
import { useResultNames } from "../lib/names";
import { linear, niceTicks, stepDecimals } from "../lib/ticks";
import { Button, Progress } from "../controls/controls";
import { BOUND_STROKE, boundPath, DOT, envelopeName, type Floor, guaranteedAt, limitingView, type LimitingView, motionBand, motionFloors, plotValues, plotYDomain, type YMode, probeSeries, pairKey, readAt, readShown, sampledSeries, type Series } from "./chartData";
import { ABOVE_TIP, aboveText, boundTip, caption, floorsText, readingText, seriesTip } from "./chartText";

/** ", as drawn" for a check with tolerances: the plot knows only the drawn parts, and nothing in it speaks for the check (test set C, 20). */
const useAsDrawn = (): string => useStore((s) => (hasHalves(activeDoc(s)?.findings, activeFinding(s)) ? ", as drawn" : ""));

/** How the plot is shown: set in the panel's title line and its menu. */
export const usePlot = create<{ mode: YMode; table: boolean }>(() => ({ mode: "near", table: false }));

const PAD_L = 46;
const PAD_R = 16;
const ROWS = { marks: 18, ruler: 18, cert: 11, stage: 11 };

const KIND_FILL: Record<string, string> = {
  proved_clear: color.provedClear,
  violation: color.violation,
  unproved: color.unproved,
  contact_window: color.contactWindow,
  interference: color.interference,
};

function intervalTip(iv: Interval, unit: string, labelOf: (k: string) => string, foreign = false): string {
  const range = iv.lo === iv.hi ? fmtParam(iv.lo, unit) : `[${fmtParam(iv.lo, unit)}, ${fmtParam(iv.hi, unit)}]`;
  const cond = isConditional(iv);
  const lines = [
    `${foreign ? "" : "certified "}(from the result JSON): ${intervalLabel(iv.kind, foreign)}${cond ? " (conditional)" : ""} ${range}`.trim(),
  ];
  const stage = intervalStage(iv);
  if (stage) lines.push(`stage-scoped: proved or stated only for stage ${stage}'s pairs`);
  const pairs = intervalPairs(iv);
  if (pairs.length)
    lines.push(`${pairs.length === 1 ? "pair" : "pairs"}: ${pairs.map((p) => p.map(labelOf).join(" / ")).join("; ")}`);
  if (iv.pairs_note) lines.push(iv.pairs_note);
  if (iv.scope === "operation") lines.push("synthesized over the whole stroke from the operation's PASS verdict");
  if (cond)
    lines.push(
      `conditional: ${(iv as Interval & { conditional_note?: string }).conditional_note ?? "this PASS depends on a prerequisite that is not met"} (still the checker's PASS)`,
    );
  if (iv.note) lines.push(iv.note);
  else if (!foreign) lines.push(INTERVAL_EXPLAIN[iv.kind]);
  if (iv.json_path) lines.push(`JSON: ${iv.json_path}`);
  return lines.join("\n");
}

export function MotionChart() {
  const m = useStore(activeMotion)!;
  const model = useStore((s) => s.model);
  const probe: ProbeState | undefined = useStore((s) => s.probes[probeKey(activeDoc(s), m.id)]);
  const plotRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 640, h: 80 });
  const table = usePlot((s) => s.table);
  useLayoutEffect(() => {
    const el = plotRef.current;
    if (!el) return;
    const fit = () => setSize({ w: Math.max(120, el.clientWidth), h: Math.max(40, el.clientHeight) });
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    fit();
    return () => ro.disconnect();
  }, [table]);

  const labelOf = useResultNames();
  const { min, max } = m.param;
  const x = useMemo(() => linear(min, max, PAD_L, size.w - PAD_R), [min, max, size.w]);
  const series = useMemo(() => sampledSeries(m), [m]);
  const certRows = useMemo(() => certifiedRows(m.tracks.certified), [m]);
  // a stage has a row of its own only when it says something that the row of the whole check does not
  const stageRows = certRows.slice(1).filter((r) => r.intervals.some((i) => i.kind === "proved_clear" || !certRows[0].intervals.includes(i)));
  const probes = useMemo(() => probeSeries(probe?.samples), [probe?.samples]);
  const floors = useMemo(() => motionFloors(m), [m]);
  const lim = useMemo(() => limitingView(m), [m]);
  const cap = caption(m, lim, labelOf);
  const trial = useTrialText(), standing = useStore(shownStanding);
  const hasData = series.length > 0 || probes.length > 0 || lim.envelope !== null;
  const foreign = !!m.certificate?.foreign;
  const yMode = usePlot((s) => s.mode);
  const [hover, setHover] = useState<number | null>(null);
  const above = series.find((s) => s.limiting && s.above.length) ?? series.find((s) => s.above.length);
  const bright = series.find((s) => s.limiting);
  const id = useId();

  const chartRef = useRef<HTMLDivElement>(null);
  const valueAt = (clientX: number) => {
    const px = clientX - chartRef.current!.getBoundingClientRect().left;
    return min + Math.max(0, Math.min(1, (px - PAD_L) / Math.max(1, size.w - PAD_L - PAD_R))) * (max - min);
  };
  const reach = (4 / Math.max(1, size.w - PAD_L - PAD_R)) * (max - min); // 4 px beside a point is that point
  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as Element).closest("button, [data-jump]")) return;
    stopPlayback();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    setMotionValue(valueAt(e.clientX));
    const move = (ev: PointerEvent) => setMotionValue(valueAt(ev.clientX));
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") stepMotion(e.key === "ArrowRight" ? 1 : -1, e.shiftKey ? 10 : 1);
    else if (e.key === "Home") motionToStart();
    else if (e.key === "End") motionToEnd();
    else return;
    e.preventDefault();
    e.stopPropagation();
  };

  const keys = model ? solidKeys(useStore.getState()).set : null;
  const envName = envelopeName(m);
  const probeReason = !model
    ? "Open the model first"
    : !m.moving.some((k) => keys?.has(k))
      ? envName
        ? `The moving body is a declared envelope (${envName}), not a part of the STEP file: it cannot be measured`
        : "The moving parts are not in the open model"
      : null;
  const bad = stretches(m);

  return (
    <div className="mc-gap">
      <div className="mc-gap__top">
        {hasData && <Key m={m} lim={lim} floors={floors} above={above} probe={probes.length ? probe : undefined} foreign={foreign} labelOf={labelOf} cap={cap} />}
        <Readout m={m} hover={hover} reach={reach} foreign={foreign} labelOf={labelOf} />
        {(trial || cap.note) && <span className={trial ? "mc-gap__note ellipsis" : "mc-gap__note mc-text-warn ellipsis"} data-tip={trial ?? cap.note ?? undefined} data-testid="limiting-note">{trial ? whyNone(standing) : cap.note}</span>}
      </div>
      {table && hasData ? (
        <GapTable m={m} bright={bright} lim={lim} foreign={foreign} labelOf={labelOf} />
      ) : (
        <div
          className="mc-gap__chart"
          ref={chartRef}
          onPointerDown={onPointerDown}
          onPointerMove={(e) => setHover(valueAt(e.clientX))}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          style={{ gridTemplateRows: [`${ROWS.marks}px`, "minmax(48px, 1fr)", `${ROWS.ruler}px`, `${ROWS.cert}px`, ...stageRows.map(() => `${ROWS.stage}px`)].join(" ") }}
        >
          <span className="mc-gap__axis is-gap">gap, mm</span>
          <span className="mc-gap__axis" style={{ bottom: 1 }}>way, {m.param.unit === "deg" ? "°" : m.param.unit}</span>
          <Marks m={m} w={size.w} x={x} labelOf={labelOf} />
          <div ref={plotRef} className="mc-gap__plot">
            {hasData ? (
              <Plot m={m} lim={lim} w={size.w} h={size.h} x={x} series={series} probes={probes} floors={floors} labelOf={labelOf} yMode={floors.length ? yMode : "full"} describedBy={id} />
            ) : (
              <NoSamples probe={probe} reason={probeReason} />
            )}
          </div>
          <Ruler w={size.w} x={x} min={min} max={max} />
          <CertTrack m={m} row={certRows[0]} h={ROWS.cert} w={size.w} x={x} labelOf={labelOf} />
          {stageRows.map((r) => (
            <CertTrack key={r.stage} m={m} row={r} h={ROWS.stage} w={size.w} x={x} labelOf={labelOf} />
          ))}
          {hover !== null && <div className="mc-gap__hover" style={{ transform: `translateX(${x(hover)}px)` }} aria-hidden />}
          <Playhead m={m} x={x} />
          {probe?.status === "running" && (
            <div className="mc-gap__probing">
              <Progress value={probe.total ? probe.done / probe.total : null} label="Measuring along the way" /> {probe.done} of {probe.total} positions
            </div>
          )}
        </div>
      )}
      <p className="sr-only" id={id}>
        {cap.limiting}. {floors.length ? `Required ${floorsText(m, floors)}. ` : ""}
        {bad.length ? bad.map((s) => stretchText(m, s, labelOf)).join(". ") : "No violation is stated along the way"}. The same numbers are in the table.
      </p>
    </div>
  );
}

/** The names of the plot, each with its mark, and only what is drawn: folded, because the plot names its lines itself. */
function Key({ m, lim, floors, above, probe, foreign, labelOf, cap }: {
  m: Motion; lim: LimitingView; floors: Floor[]; above: Series | undefined; probe: ProbeState | undefined; foreign: boolean; labelOf: (k: string) => string; cap: ReturnType<typeof caption>;
}) {
  const ref = useRef<HTMLDetailsElement>(null), as = useAsDrawn();
  const standing = useStore(shownStanding), trial = standing !== null;
  const kinds = new Set(certifiedRows(m.tracks.certified)[0].intervals.map((i) => i.kind));
  const sw = (fill: string) => <svg width="18" height="10" aria-hidden><rect width="18" height="10" fill={fill} /></svg>;
  const shut = () => ref.current && (ref.current.open = false);
  return (
    <details
      className="mc-key"
      ref={ref}
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && shut()}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !ref.current?.open) return;
        e.stopPropagation();
        shut();
        ref.current.querySelector("summary")?.focus();
      }}
    >
      <summary>Key</summary>
      <div className="mc-key__body" tabIndex={-1} data-testid="chart-caption">
        <p data-testid="limiting-pair">{cap.limiting}</p>
        <ul aria-label="What the plot shows">
          <li>
            <svg width="18" height="10" aria-hidden><circle cx="9" cy="5" r="3" fill={color.sampled} /></svg>
            <span><b>{foreign ? "measured, as recorded" : "measured"}</b> by the checker at that position. Not a statement about what lies between two points. Between curved parts it is exact only where the second run has proven it; otherwise it is an upper bound.</span>
          </li>
          {lim.envelope && (
            <li data-tip={boundTip(m, lim, labelOf)}>
              <svg width="18" height="10" aria-hidden><rect width="18" height="10" fill={color.provedClear} opacity="0.35" /><line x1="0" x2="18" y1="1" y2="1" stroke={color.provedClear} strokeWidth="2" /></svg>
              <span><b>guaranteed at least{as}</b>, for {lim.pair ? pairText(lim.pair, labelOf) : "this pair"} only, and not drawn where another pair violates the requirement. Between two measured positions the gap can be smaller; the line shows what is proven there. Where it runs along the top the gap was not measured further and can be larger.</span>
            </li>
          )}
          {floors.length > 0 && (
            <li data-tip={lim.pair ? `Between ${pairText(lim.pair, labelOf)}` : undefined}>
              <svg width="18" height="10" aria-hidden><line x1="0" x2="18" y1="5" y2="5" stroke={color.text} strokeWidth="1.5" strokeDasharray="5 3" /></svg>
              <span><b>required</b> {floorsText(m, floors)}</span>
            </li>
          )}
          <li>
            <svg width="18" height="10" aria-hidden><circle cx="9" cy="5" r="1.6" fill={color.sampled} opacity="0.55" /></svg>
            <span><b>faint dots</b>: other pairs of this check, measured in the same way.</span>
          </li>
          {cap.first && (
            <li data-testid="first-pair">
              <svg width="18" height="10" aria-hidden><rect x="5.5" y="1.5" width="7" height="7" fill="none" stroke={color.fail} strokeWidth="1.5" /></svg>
              <span><b>{cap.first}</b>. Another pair; nothing is drawn as guaranteed for it.</span>
            </li>
          )}
          {above && (
            <li data-testid="legend-above">
              <svg width="18" height="10" aria-hidden><line x1="6" x2="12" y1="5" y2="5" stroke={color.sampled} strokeWidth="1.5" opacity="0.6" /></svg>
              <span>measured as <b>{aboveText(above.limit)}</b>. {ABOVE_TIP}</span>
            </li>
          )}
          {kinds.has("violation") && <li>{sw("url(#mc-hatch-bad)")}<span><b>too close</b></span></li>}
          {kinds.has("interference") && <li>{sw("url(#mc-hatch-overlap)")}<span><b>overlap</b></span></li>}
          {kinds.has("unproved") && <li>{sw("url(#mc-hatch)")}<span><b>not settled</b>: neither proven clear nor a violation. It is not a pass.</span></li>}
          {kinds.has("proved_clear") && <li>{sw(color.provedClear)}<span><b>proven clear{as}</b>, in the strip under the plot</span></li>}
          {probe && (
            <li>
              <svg width="18" height="10" aria-hidden><rect x="6" y="2" width="6" height="6" fill={color.probe} transform="rotate(45 9 5)" /></svg>
              <span><b>measured along the way</b> by the Workbench, against {probe.against.map(labelOf).join(", ")}. {probe.note ?? ""}. Never a proof, never a verdict.</span>
            </li>
          )}
        </ul>
        {kinds.size > 0 && <p className="muted" data-testid="stretch-source">{foreign ? `stretches: as recorded. ${trial ? whyNone(standing) : `Nothing is certified: ${m.certificate!.why.join("; ")}`}` : "stretches: certified by the checker"}</p>}
      </div>
    </details>
  );
}

/** What is known at the pointer, else at the pose on screen: of one pair, by name. On screen it is the pair of the event in view, the same as beside
 * the finding and on the model; under the pointer the pair whose stretch it is, else the tightest one. */
function Readout({ m, hover, reach, foreign, labelOf }: { m: Motion; hover: number | null; reach: number; foreign: boolean; labelOf: (k: string) => string }) {
  const value = useStore((s) => s.motionValue);
  const f = useStore(activeFinding), as = useAsDrawn(), open = !!f && !answers(f);
  const event = useStore((s) => {
    const v = viewedEvent(s);
    return v?.exact ? v.pair.join("\n") : null;
  });
  const pm = useStore((s) => s.poseMeasure);
  const live = useStore((s) => s.connection === "ok");
  const r = readShown(m, hover ?? value, hover === null && event ? event.split("\n") : null, hover === null ? 2e-6 : reach);
  const d = hover === null && pm?.status === "done" && pm.motionId === m.id && r.pair?.every((k) => pm.pair.includes(k)) ? pm.measurement : null;
  const pair = r.pair;
  const volume = f && pair ? overlapFacts(f, null, pair).volume : null;
  // the curve is of the tightest pair; when another one is read out, that is said here, too
  const lim = limitingView(m);
  const green = lim.envelope && lim.pair && pair && pairKey(lim.pair) !== pairKey(pair) ? pairText(lim.pair, labelOf) : null;
  const now = d ? { mm: d.distance_mm, overlap: overlapOf(d), live } : null;
  return (
    <dl className="mc-gap__read" data-testid="chart-hover" aria-live="off">
      <div className="mc-gap__pair"><dt className="sr-only">Gap between</dt><dd className="ellipsis" data-tip={r.pair ? pairText(r.pair, labelOf) : undefined}>{r.pair ? pairText(r.pair, labelOf) + as : "No pair is named"}</dd></div>
      {readingText(m, r, foreign, now, volume).filter((x) => (hover !== null || x.label !== "Position") && (!open || x.label !== "Missing")).map((x) => (
        <div key={x.label} className={x.label === "Missing" ? "is-short" : undefined}>
          <dt>{x.label}</dt>
          <dd>{x.value}{x.value === "proven clear" ? as : ""}</dd>
        </div>
      ))}
      {open && <div data-testid="chart-no-answer"><dt>Measured only</dt><dd>no answer</dd></div>}
      {green && <div data-testid="green-of"><dt>Green line</dt><dd>{green}</dd></div>}
    </dl>
  );
}

/** The text alternative: every measured position of the tightest pair, and in words what happens on the way. */
function GapTable({ m, bright, lim, foreign, labelOf }: { m: Motion; bright: Series | undefined; lim: LimitingView; foreign: boolean; labelOf: (k: string) => string }) {
  const at = [...(bright?.points ?? []), ...(bright?.above ?? [])].map((p) => p[0]).sort((a, b) => a - b);
  const shown = [...new Set(at)].slice(0, 400);
  const bad = stretches(m), as = useAsDrawn(), open = useStore((s) => { const f = activeFinding(s); return !!f && !answers(f); });
  return (
    <div className="mc-gap__table" tabIndex={0} role="region" aria-label="Gap along the way, as a table">
      {bad.length > 0 && <p>{bad.map((s) => stretchText(m, s, labelOf)).join(". ")}.</p>}
      <table className="mc-table">
        <thead>
          <tr><th>Position</th><th>Measured</th><th>Guaranteed at least{as}</th><th>Required</th><th>Missing</th></tr>
        </thead>
        <tbody>
          {shown.map((v) => {
            const by = Object.fromEntries(readingText(m, readAt(m, bright, lim.envelope, (at) => limitAt(m, bright?.pair, at), v), foreign).map((x) => [x.label, x.value]));
            return (
              <tr key={v} className="is-clickable" onClick={() => setMotionValue(v)}>
                {["Position", "Measured", "Guaranteed at least", "Required", "Missing"].map((k) => <td key={k} className="num">{k === "Missing" && open ? "no answer" : (by[k] ?? "")}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted">Between two rows nothing was measured.{at.length > shown.length ? ` The first ${shown.length} positions are listed.` : ""}</p>
    </div>
  );
}

/** ▲ at most every 4 px. */
function Peaks({ xs, y, fill, open }: { xs: number[]; y: number; fill: string; open?: boolean }) {
  let last = -10;
  return (
    <>
      {xs.map((cx, i) => {
        if (cx - last < 4) return null;
        last = cx;
        return (
          <path
            key={i}
            d={`M${cx - 2.5},${y + 4} L${cx + 2.5},${y + 4} L${cx},${y} Z`}
            fill={open ? "none" : fill}
            stroke={open ? fill : undefined}
          />
        );
      })}
    </>
  );
}

const Plot = memo(function Plot({ m, lim, w, h, x, series, probes, floors, labelOf, yMode, describedBy }: {
  m: Motion; lim: LimitingView; w: number; h: number; x: (v: number) => number; series: Series[]; probes: Series[]; floors: Floor[]; labelOf: (k: string) => string; yMode: YMode; describedBy: string;
}) {
  const as = useAsDrawn();
  const PT = 6;
  const PB = 4;
  // near the requirement: the scale follows the tightest pair and keeps the required line clear of 0; "everything" holds every plotted value.
  // A gap is never negative: the bottom is 0 unless a value is below 0.
  const bright = series.find((s) => s.limiting);
  const floor = floors.length ? Math.max(...floors.map((f) => f.mm)) : null; // the scale holds the highest of them
  const [ylo, yhi] = plotYDomain(plotValues(bright && yMode === "near" ? [bright] : series, probes, lim.envelope), floor, yMode);
  const y = linear(ylo, yhi, h - PB, PT);
  const yt = niceTicks(ylo, yhi, Math.max(2, Math.floor(h / 26)));
  const dec = stepDecimals(yt.step);
  const band = motionBand(m);
  // shade only what holds for the whole check: stage-scoped proved intervals are not proved for the whole scene (P11-E2)
  const segs = trackSegments(certifiedRows(m.tracks.certified)[0].intervals, m.param.min, m.param.max).filter((s) => s.kind !== "proved_clear" && s.kind !== "contact_window");
  const x0 = x(m.param.min);
  const x1 = x(m.param.max);
  const inside = (p: [number, number]) => p[0] >= m.param.min && p[0] <= m.param.max;
  const env = lim.envelope;
  // The bound is of one pair. Where another pair violates the requirement it says nothing about that, so it is not drawn there: a green line through a red
  // stretch reads as a guarantee. The violation itself stays: hatching, points, strip.
  const others = segs.filter((s) => (s.kind === "violation" || s.kind === "interference") && s.interval.pair?.length && pairKey(s.interval.pair) !== pairKey(lim.pair));
  const own = freeOf(others.map((s) => [s.x0, s.x1]));
  const zero = y(Math.max(0, ylo));
  return (
    <svg className="mc-plot" width={w} height={h} role="img" aria-label={`Gap along the way. ${caption(m, lim, labelOf).limiting}`} aria-describedby={describedBy}>
      <Hatches />
      <defs>
        <clipPath id="mc-plot-clip">
          <rect x={x0} y={PT - 1} width={Math.max(0, x1 - x0)} height={Math.max(0, h - PT - PB + 2)} />
        </clipPath>
        <clipPath id="mc-bound-clip">
          {own.map(([a, b], i) => <rect key={i} x={x0 + a * (x1 - x0)} y={0} width={Math.max(0, (b - a) * (x1 - x0))} height={h} />)}
        </clipPath>
      </defs>
      {yt.ticks.map((t) => (
        <g key={t}>
          <line x1={x0} x2={x1} y1={Math.round(y(t)) + 0.5} y2={Math.round(y(t)) + 0.5} stroke={t === 0 ? color.borderStrong : color.border} strokeWidth="1" />
          <text x={PAD_L - 6} y={y(t) + 3.5} textAnchor="end" className="mc-plot__tick">{fmtNum(t, { decimals: dec })}</text>
        </g>
      ))}
      <g clipPath="url(#mc-plot-clip)">
        {/* guaranteed at least: the area under the certified lower bound of the tightest pair, or nothing */}
        {env && <path data-testid="guaranteed-area" clipPath="url(#mc-bound-clip)" d={`${boundPath(env, x, y)}L${x(env[env.length - 1][0])},${zero}L${x(env[0][0])},${zero}Z`} fill={color.provedClear} fillOpacity={0.28} stroke="none" />}
        {segs.map((s, i) => (
          <rect
            key={i}
            data-testid="stretch"
            data-kind={s.kind}
            data-tip={intervalTip(s.interval, m.param.unit, labelOf, !!m.certificate?.foreign)}
            x={x(m.param.min + s.x0 * (m.param.max - m.param.min))}
            width={Math.max(2, (s.x1 - s.x0) * (x1 - x0))}
            y={PT}
            height={h - PT - PB}
            fill={s.kind === "unproved" ? "url(#mc-hatch)" : s.kind === "interference" ? "url(#mc-hatch-overlap)" : "url(#mc-hatch-bad)"}
            opacity={0.62}
          />
        ))}
        {band !== null && floors.map((f, i) => <rect key={i} x={x(f.lo)} width={x(f.hi) - x(f.lo)} y={y(f.mm + band)} height={Math.max(1, y(f.mm) - y(f.mm + band))} fill={color.text} opacity={0.12} />)}
        {env && <path data-testid="limiting-bound" clipPath="url(#mc-bound-clip)" data-pair={lim.pair?.join(" | ")} d={boundPath(env, x, y)} fill="none" stroke={color.provedClear} strokeWidth={BOUND_STROKE} strokeLinejoin="round" />}
        {floors.map((f, i) => (
          <line key={i} data-testid="floor-line" data-mm={f.mm} x1={x(f.lo)} x2={x(f.hi)} y1={Math.round(y(f.mm)) + 0.5} y2={Math.round(y(f.mm)) + 0.5} stroke={color.text} strokeWidth="1.5" strokeDasharray="6 4">
            <title>{`required ${fmtMm(f.mm)} (from the result JSON)`}</title>
          </line>
        ))}
        {/* measured: points, never joined. Other pairs faint, the pair of the first violation as open squares, the tightest pair last and bright */}
        {[...series].reverse().map((s) => {
          const first = s.first && !s.limiting;
          return (
            <g key={s.key} opacity={s.limiting ? 1 : first ? 0.95 : 0.5} data-testid="series" data-pair={s.pair.join(" | ")} data-role={s.limiting ? "limiting" : s.first ? "first" : "other"} data-tip={seriesTip(s, labelOf)}>
              {s.points.length <= 600 &&
                s.points.map((p, i) =>
                  first ? (
                    <rect key={i} x={x(p[0]) - 2.5} y={y(p[1]) - 2.5} width={5} height={5} fill="none" stroke={color.fail} strokeWidth="1.3" />
                  ) : (
                    <circle key={i} cx={x(p[0])} cy={y(p[1])} r={s.limiting ? DOT : 1.4} fill={color.sampled} />
                  ),
                )}
              {s.above.length > 0 && s.limit !== null && s.limit <= yhi && (s.limiting || first) && (
                <g opacity={0.4}>
                  {s.above.filter(inside).map((p, i) => (
                    <line key={i} x1={x(p[0]) - 2} x2={x(p[0]) + 2} y1={y(s.limit!)} y2={y(s.limit!)} stroke={first ? color.fail : color.sampled} strokeWidth="1.2" />
                  ))}
                </g>
              )}
            </g>
          );
        })}
        {probes.map((s) => (
          <g key={"p" + s.key}>
            {s.points.map((p, i) => (
              <rect key={i} x={x(p[0]) - 1.8} y={y(p[1]) - 1.8} width={3.6} height={3.6} fill={color.probe} transform={`rotate(45 ${x(p[0])} ${y(p[1])})`} />
            ))}
          </g>
        ))}
      </g>
      {segs.filter((s) => s.kind === "unproved" && (s.x1 - s.x0) * (x1 - x0) > 74).map((s, i) => (
        <text key={i} aria-hidden data-testid="open-name" x={x0 + ((s.x0 + s.x1) / 2) * (x1 - x0)} y={PT + 14} textAnchor="middle" className="mc-plot__name">not settled</text>
      ))}
      <Names as={as} env={env} pair={lim.pair ? pairText(lim.pair, (k) => shortName(labelOf(k))) : null} floors={floors} segs={segs} x={x} y={y} x0={x0} x1={x1} h={h} span={m.param.max - m.param.min} min={m.param.min} />
      {/* above the plotted range: ▲ at the upper edge (clipped, not hidden) */}
      {[...series, ...probes].map((s, si) => {
        const isProbe = si >= series.length;
        const over = [...s.points.filter((p) => p[1] > yhi && inside(p)), ...(s.limit !== null && s.limit > yhi ? s.above.filter(inside) : [])].sort((a, b) => a[0] - b[0]);
        if (!over.length) return null;
        return (
          <g key={"clip" + si} opacity={isProbe || s.limiting ? 0.6 : 0.25} data-tip={`${pairText(s.pair, labelOf)}: ${over.length} position(s) above ${fmtMm(yhi)}, clipped`}>
            <Peaks xs={over.map((p) => x(p[0]))} y={PT} fill={isProbe ? color.probe : color.sampled} />
          </g>
        );
      })}
    </svg>
  );
});

/** The parts of the way (0 to 1) that these stretches leave free. */
export function freeOf(cuts: [number, number][]): [number, number][] {
  const out: [number, number][] = [];
  let at = 0;
  for (const [a, b] of [...cuts].sort((p, q) => p[0] - q[0])) {
    if (a > at) out.push([at, a]);
    at = Math.max(at, b);
  }
  if (at < 1) out.push([at, 1]);
  return out;
}

/** "required 0.300 mm" on its line and "guaranteed at least" in its area, in the widest stretch where nothing else stands. */
function Names({ as, env, pair, floors, segs, x, y, x0, x1, h, span, min }: { as: string; env: [number, number][] | null; pair: string | null; floors: Floor[]; segs: { x0: number; x1: number }[]; x: (v: number) => number; y: (v: number) => number; x0: number; x1: number; h: number; span: number; min: number }) {
  const cuts = [x0, ...segs.flatMap((s) => [x(min + s.x0 * span), x(min + s.x1 * span)]).sort((a, b) => a - b), x1];
  let free: [number, number] = [x0, x0];
  for (let i = 0; i < cuts.length; i += 2) if (cuts[i + 1] - cuts[i] > free[1] - free[0]) free = [cuts[i], cuts[i + 1]];
  if (h < 56 || free[1] - free[0] < 190) return null;
  // the name of the line that runs through the whole free stretch; where the required gap changes inside it, the key names the pieces
  const line = floors.find((f) => x(f.lo) <= free[0] + 1 && x(f.hi) >= free[1] - 1) ?? null;
  const need = line === null ? null : y(line.mm);
  const base = y(0);
  // the area's name stands under the required line when there is room; else beside the line's own name, never on it
  const under = need === null || base - need > 17;
  const whose = `${pair ? `${pair}: ` : ""}guaranteed at least${as}`;
  const room = free[1] - free[0] - 20 - (under ? 0 : 130);
  const label = (t: string, ty: number, key: string, left = false) => <text key={key} x={left ? free[0] + 10 : free[1] - 10} y={ty} textAnchor={left ? "start" : "end"} className="mc-plot__name">{t}</text>;
  return (
    <g aria-hidden>
      {need !== null && label(`required ${fmtMm(line!.mm)}`, need - 5, "r")}
      {env && whose.length * 6.4 < room && label(whose, under ? base - 5 : need! - 5, "g", !under)}
    </g>
  );
}

function NoSamples({ probe, reason }: { probe?: ProbeState; reason: string | null }) {
  return (
    <div className="mc-nosamples">
      <p>The checker keeps no measured positions for this kind of movement, so there is no curve. The stretches below are what it states.</p>
      <div className="row">
        <Button size="sm" icon={Radar} onClick={() => void runProbe()} disabledReason={reason} busy={probe?.status === "running"}>Measure along the way</Button>
        <span className="muted">121 positions, measured by the Workbench. No proof and no verdict.</span>
      </div>
      {probe?.status === "error" && <p className="mc-text-fail">Not measured: {probe.error}</p>}
    </div>
  );
}

const Ruler = memo(function Ruler({
  w,
  x,
  min,
  max,
}: {
  w: number;
  x: (v: number) => number;
  min: number;
  max: number;
}) {
  const t = niceTicks(min, max, Math.max(2, Math.floor((w - PAD_L - PAD_R) / 70)));
  const dec = stepDecimals(t.step);
  return (
    <svg width={w} height={ROWS.ruler} className="mc-ruler" aria-hidden>
      <line x1={x(min)} x2={x(max)} y1={0.5} y2={0.5} stroke={color.borderStrong} />
      {t.ticks.map((v) => (
        <g key={v}>
          <line x1={Math.round(x(v)) + 0.5} x2={Math.round(x(v)) + 0.5} y1={0} y2={4} stroke={color.textFaint} />
          <text x={x(v)} y={15} textAnchor="middle" className="mc-plot__tick">
            {fmtNum(v, { decimals: dec })}
          </text>
        </g>
      ))}
    </svg>
  );
});

/** Stripes tell the stretches apart without colour: too close leans right, an overlap is crossed, what is not settled leans left. */
function Hatches() {
  const stripes = (id: string, c: string, turn: number, width: number, cross = false) => (
    <pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform={`rotate(${turn})`}>
      <rect width="6" height="6" fill={c} opacity="0.3" />
      <line x1="0" y1="0" x2="0" y2="6" stroke={c} strokeWidth={width} />
      {cross && <line x1="0" y1="0" x2="6" y2="0" stroke={c} strokeWidth={width} />}
    </pattern>
  );
  return (
    <defs>
      {stripes("mc-hatch-bad", color.violation, 45, 2)}
      {stripes("mc-hatch-overlap", color.violation, 45, 2.6, true)}
      {stripes("mc-hatch", color.unproved, -45, 2)}
      {stripes("mc-hatch-cond", color.provedClear, -45, 1.5)}
    </defs>
  );
}

/** What the checker states for each stretch, as one strip (a stage of the check has its own when it says something else). */
const CertTrack = memo(function CertTrack({ m, row, h, w, x, labelOf }: { m: Motion; row: CertRow; h: number; w: number; x: (v: number) => number; labelOf: (k: string) => string }) {
  const segs = trackSegments(row.intervals, m.param.min, m.param.max);
  const span = m.param.max - m.param.min;
  const foreign = m.certificate?.foreign, as = useAsDrawn();
  const tip = row.stage
    ? `Stage ${row.stage.replace(/_/g, " ")}: only for ${row.pairs.map((p) => p.map(labelOf).join(" / ")).join("; ") || "its pairs"}`
    : `Only what the result JSON states as ${foreign ? "" : "proved, "}violated, unproved, contact or interference.${foreign ? ` Nothing is certified: ${m.certificate!.why.join("; ")}` : ""}`;
  return (
    <svg width={w} height={h} className="mc-track" role="img" aria-label={(foreign ? "Stretches, as recorded (result JSON)" : "Stretches, certified (from result JSON)") + as} data-tip={tip}>
      <rect x={x(m.param.min)} y={2} width={x(m.param.max) - x(m.param.min)} height={h - 4} fill={color.surface3} />
      {segs.length === 0 && row.stage === null && (
        <text x={x(m.param.min) + 26} y={h - 3} className="mc-plot__tick">
          {m.tracks.certified.length ? "stated only for single stages, below" : m.certificate && !m.certificate.complete ? "withheld (the reason is above the plot)" : "none stated in the result JSON"}
        </text>
      )}
      {segs.map((s, i) => {
        const xa = x(m.param.min + s.x0 * span);
        const cond = isConditional(s.interval);
        const fill = s.kind === "unproved" ? "url(#mc-hatch)" : s.kind === "violation" ? "url(#mc-hatch-bad)" : s.kind === "interference" ? "url(#mc-hatch-overlap)" : cond && s.kind === "proved_clear" ? "url(#mc-hatch-cond)" : KIND_FILL[s.kind];
        return (
          <rect
            key={i}
            x={s.point ? xa - 1 : xa}
            y={2}
            width={s.point ? 2 : Math.max(1.5, (s.x1 - s.x0) * (x(m.param.max) - x(m.param.min)))}
            height={h - 4}
            fill={fill}
            stroke={cond ? color.provedClear : undefined}
            strokeDasharray={cond ? "3 2" : undefined}
            data-tip={intervalTip(s.interval, m.param.unit, labelOf, foreign) + (as && "\nThis is of the parts as drawn, without the tolerances.")}
          />
        );
      })}
    </svg>
  );
});

/** The two places worth going to, by name, at their position above the plot; the other recorded ones as small rings. */
function Marks({ m, w, x, labelOf }: { m: Motion; w: number; x: (v: number) => number; labelOf: (k: string) => string }) {
  const marks = timelineMarks(m), f = useStore(activeFinding);
  const first = marks.find((k) => k.kind === "first_failure");
  const small = marks.find((k) => k.kind === "worst") ?? marks.find((k) => k.kind === "limiting");
  const tip = (k: (typeof marks)[number]) =>
    [`${k.pair?.length ? pairText(k.pair, labelOf) + ", " : ""}at ${m.param.name} = ${fmtParam(k.value, m.param.unit)}${k.bracket ? `, between ${fmtSpan(k.bracket, m.param.unit, 3, [m.param.min, m.param.max]).join(" and ")}` : ""}`, k.note ?? "", k.json_path ? `JSON: ${k.json_path}` : ""].filter(Boolean).join("\n");
  // a label leans away from the edge and from its neighbour
  const xf = first ? x(first.value) : 0, xs = small ? x(small.value) : 0;
  const wide = 112;
  const leftF = !!first && (xf + wide > w - PAD_R || (!!small && xs > xf && xs - xf < wide && xf > wide));
  // two places close together at the left edge: the first one keeps its mark and one word
  const tight = !!first && !!small && xs >= xf && xs - xf < wide && !leftF;
  // the same place: one name for both marks, the smaller gap's; the first violation keeps its mark and its words for a screen reader
  const same = !!first && !!small && Math.abs(xs - xf) < 8;
  const leftS = !!small && (xs + wide > w - PAD_R || (!!first && xf > xs && xf - xs < wide && xs > wide));
  return (
    <div className="mc-gap__marks">
      {marks.filter((k) => k.kind === "witness" && [first, small].every((o) => !o || (o !== k && Math.abs(x(o.value) - x(k.value)) > 12))).map((k, i) => (
        <span key={i} className="mc-gap__ring" style={{ left: x(k.value) }} data-tip={`${k.label}\n${tip(k)}`} aria-hidden />
      ))}
      {first && (
        <button type="button" className={leftF ? "is-first is-left" : "is-first"} style={{ left: xf }} onClick={() => void jumpFirstFailure()} data-tip={tip(first)}>
          <span aria-hidden>◆</span> {tight || same ? (same || xs - xf < 46 ? <span className="sr-only">{firstWord(m).toLowerCase()}</span> : "first") : firstWord(m).toLowerCase()}
        </button>
      )}
      {small && (
        <button type="button" className={leftS ? "is-small is-left" : "is-small"} style={{ left: xs }} onClick={() => void jumpWorst()} data-tip={tip(small)}>
          <span aria-hidden>▼</span> {smallWord(m, f).toLowerCase()}{f && !answers(f) ? ", no answer" : ""}
        </button>
      )}
    </div>
  );
}

/** The pose on screen. The plot is a slider; this is its thumb (it renders alone while the parts move). */
function Playhead({ m, x }: { m: Motion; x: (v: number) => number }) {
  const value = useStore((s) => s.motionValue), as = useAsDrawn();
  const lim = limitingView(m);
  const g = guaranteedAt(lim.envelope, value);
  return (
    <div
      className="mc-playhead"
      style={{ transform: `translateX(${x(Math.min(m.param.max, Math.max(m.param.min, value)))}px)` }}
      role="slider"
      tabIndex={0}
      aria-label="Position on the way"
      aria-valuemin={m.param.min}
      aria-valuemax={m.param.max}
      aria-valuenow={value}
      aria-valuetext={`${fmtParam(value, m.param.unit)}${g === null ? "" : `, guaranteed at least ${fmtLowerMm(g)}${as}`}`}
    >
      <span className="mc-playhead__knob" />
    </div>
  );
}
