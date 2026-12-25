/**
 * The words of the clearance plot (pure; tested in chartText.test.ts). Every line names the pair it belongs to (P1, P2,
 * P4), and a distance the checker only bounded is never written as a measured one (P5).
 */
import type { Motion } from "../../contract";
import { fmtGap, fmtLowerMm, fmtMm, fmtParam, noGap, zeroText } from "../../format";
import { pairText } from "../../store/logic";
import type { Floor, LimitingView, Reading, Series } from "./chartData";
import { fmtTogether } from "../../workflow/product";
import { spanText } from "../../workflow/story";

type Name = (key: string) => string;
const stageText = (s: string | null | undefined) => (s ? s.replace(/_/g, " ") : "");

export interface Caption {
  /** "tightest pair: shield_can / latch_boss": the one with the least room compared with what it needs (the result calls it limiting) */
  limiting: string;
  /** Why its curve is missing, why the pair is not established, or why nothing is certified; null when all of it stands. */
  note: string | null;
  /** The first failure's pair, only when it is another one. */
  first: string | null;
}

export function caption(m: Motion, lim: LimitingView, name: Name): Caption {
  const ff = m.first_failure;
  const other = ff?.pair?.length
    ? ff.pair_id && lim.id
      ? ff.pair_id !== lim.id
      : (ff.pair ?? []).join("|") !== (lim.pair ?? []).join("|")
    : false;
  const of = [stageText(lim.stage), lim.scope].filter(Boolean).join(", ");
  const stage = of ? ` (${of})` : "";
  return {
    limiting: lim.unestablished
      ? `lowest recorded distance: ${pairText(lim.pair, name)}`
      : `tightest pair: ${lim.pair ? pairText(lim.pair, name) + stage : "none"}`,
    note:
      lim.unestablished ??
      (!lim.envelope
        ? `guaranteed gap unavailable: ${lim.reason}`
        : m.certificate && !m.certificate.complete
          ? `nothing is guaranteed: ${m.certificate.why.join("; ")}`
          : null),
    first: other ? `first violation: ${pairText(ff!.pair, name)}${ff!.scenario ? ` (${ff!.scenario.text})` : ""}` : null,
  };
}

/** "0.300 mm", or piece by piece: "0.040 mm from 0.00 to 0.50 mm, 0.300 mm from 0.50 to 40.00 mm". */
export const floorsText = (m: Motion, floors: Floor[]): string =>
  floors.length === 1 && floors[0].lo <= m.param.min && floors[0].hi >= m.param.max ? fmtMm(floors[0].mm) : floors.map((f) => `${fmtMm(f.mm)} ${spanText(m, f.lo, f.hi)}`).join(", ");

/** Whose bound the green line is, and whose it is not. */
export function boundTip(m: Motion, lim: LimitingView, name: Name): string {
  const c = m.curve?.coverage;
  const rest = c ? c.pairs - 1 : 0;
  const lines = [
    `Certified lower bound of ${pairText(lim.pair, name)} only, from the result JSON. Between measured positions the gap is at least this; it dips because nothing was measured there, not because the part comes closer: the clearance cannot change by more than 1 mm per mm of travel.`,
  ];
  if (m.curve?.lowered_mm)
    lines.push(`It is drawn ${m.curve.lowered_mm.toFixed(9).replace(/0+$/, "")} mm below the recorded values: what the 6 decimals of the result and the geometry kernel can hide.`);
  if (rest > 0) lines.push(`It says nothing about the other ${rest} ${rest === 1 ? "pair" : "pairs"} of this check.`);
  if (c?.contact_pairs) lines.push(`${c.contact_pairs} declared contact(s) are judged by their own certificates.`);
  if (m.curve?.partial && m.curve.covers)
    lines.push(
      `It covers ${m.param.name} from ${fmtParam(m.curve.covers[0], m.param.unit)} to ${fmtParam(m.curve.covers[1], m.param.unit)} only: ${m.curve.partial_note ?? "the search ended early"}.`,
    );
  if (m.curve?.bound_withheld) lines.push(`The least value the result states for this pair is not shown: it ${m.curve.bound_withheld}.`);
  if (m.curve?.json_path) lines.push(`JSON: ${m.curve.json_path}`);
  return lines.join("\n");
}

export const aboveText = (limit: number | null) =>
  limit === null ? "more than the checker measures" : `more than ${fmtLowerMm(limit)}`;

export const ABOVE_TIP =
  "The checker measures a pair exactly only up to this distance. Where the parts are farther apart, it records only that: how much farther was not measured.";

/** Hover text of one recorded pose of one pair. */
export function poseText(
  m: Motion,
  s: Series,
  pose: { value: number; mm: number; above: boolean; overlap?: boolean | null },
  name: Name,
  kind: "sampled" | "probe" = "sampled",
): string {
  const at = `${kind} at ${m.param.name} = ${fmtParam(pose.value, m.param.unit)}`;
  const what = pose.above ? `${aboveText(s.limit)} (${fmtMm(pose.mm)} is an upper bound)` : fmtGap(pose.mm, pose.overlap);
  const who = s.pair.length ? ` (${pairText(s.pair, name)}${s.stage ? `, ${stageText(s.stage)}` : ""})` : "";
  return `${at}: ${what}${who} — not a proof`;
}

/** Tooltip of a drawn series. */
export function seriesTip(s: Series, name: Name): string {
  const role = s.limiting ? "tightest pair" : s.first ? "pair of the first violation" : "another pair of this check";
  return [
    `${pairText(s.pair, name)}: ${role}${s.stage ? `, ${stageText(s.stage)}` : ""}${s.scenario ? `, ${s.scenario}` : ""}`,
    "Measured by the checker at these positions, from the result JSON. Not a proof of what lies between them.",
  ].join("\n");
}

const STATE: Record<string, string> = { proved_clear: "proven clear", violation: "too close", interference: "overlap", unproved: "not settled", contact_window: "declared contact" };

/** What is known at one position, in the three names of the plot. What is not known has no row. `now`: a gap that the Workbench has measured at this very
 * position. `foreign`: nothing in this file is proven here. */
export function readingText(m: Motion, r: Reading, foreign = false, now: { mm: number; overlap: boolean | null; live?: boolean } | null = null, volume: string | null = null): { label: string; value: string }[] {
  // Phase 19: parts that are inside each other have no gap: no 0.000 mm, nothing guaranteed, not merely "too close"
  if (now?.overlap || r.measured?.overlap || r.states.includes("interference"))
    return [
      { label: "Position", value: fmtParam(r.at, m.param.unit) },
      { label: now?.overlap ? (now.live === false ? "Found earlier" : "Found now") : foreign ? "As recorded" : "Checker", value: "overlap" },
      ...(volume ? [{ label: "In this stretch", value: volume }] : []),
      ...(r.required !== null ? [{ label: "Required", value: fmtTogether([r.required], "mm")[0] }] : []),
    ];
  const live = !r.measured && now && !now.overlap ? now : null;
  const short = live && !noGap(live.mm) && r.required !== null && r.required - live.mm >= 1e-6 ? r.required - live.mm : null;
  const nums = [live ? live.mm : r.measured && !r.measured.above ? r.measured.mm : null, r.required, r.missing ?? short];
  const [said, req, miss] = fmtTogether(nums, "mm"), mm = noGap(nums[0]) ? zeroText(live ? live.overlap : r.measured?.overlap) : said;
  return [
    { label: "Position", value: fmtParam(r.at, m.param.unit) },
    r.measured
      ? { label: "Measured", value: r.measured.above ? aboveText(r.measured.limit) : mm }
      : now
        ? { label: now.live === false ? "Measured earlier" : "Measured now", value: now.overlap ? "overlap" : mm }
        : { label: "Measured", value: "not at this position" },
    ...(r.guaranteed === null || (r.guaranteed <= 1e-9 && r.measured?.mm === 0) ? [] : [{ label: "Guaranteed at least", value: fmtLowerMm(r.guaranteed) }]),
    ...(r.required !== null ? [{ label: "Required", value: req }] : []),
    ...(r.missing !== null || short !== null ? [{ label: "Missing", value: miss }] : []),
    ...(r.states.length ? [{ label: foreign ? "As recorded" : "Checker", value: STATE[r.states[0]] ?? r.states[0] }] : []),
  ];
}
