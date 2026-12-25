/** The preview of a check before it is run: the gap at a number of positions of the movement, measured now (pure; tested in sample.test.ts). It is
 * no check: nothing is said about the places between the positions, and no verdict comes of it. */
import type { Measurement, Motion, ProbeResult, ProbeSample } from "../contract";
import { noGap, zeroText } from "../format";
import { fmtTogether } from "../workflow/product";
import type { AuthoringDoc, FormId, Spec } from "./types";

export const POSITIONS = 25;

export interface GapPreview {
  /** what it was asked for; an answer for something else is dropped */
  key: string;
  status: "running" | "done" | "off";
  points: ProbeSample[];
  /** every distance is proven to be the closest one (between curved parts the server may only have searched) */
  proven: boolean;
  /** why there is none */
  why?: string;
}
export const NO_GAP: GapPreview = { key: "", status: "off", points: [], proven: false };

/** Contact with these is part of the check itself (a hinge's pin, a seat, a guide, an end stop): the preview leaves them out, and says so. */
const TOUCHES: Partial<Record<FormId, string[]>> = { swing: ["base"], lift_off: ["base"], slide: ["base"], move: ["stop"] };
export const leftOut = (form: FormId, roles: Record<string, string[]>): string[] => (TOUCHES[form] ?? []).flatMap((r) => roles[r] ?? []);

/** Why a check cannot be previewed, or null. */
export function noPreview(spec: Spec, doc: AuthoringDoc, roles: Record<string, string[]>, moves: boolean): string | null {
  if (spec.form === "tool_approach") return "A tool is not a part of the STEP file, so its way is shown but not measured before the run.";
  if (spec.form === "pcb_mounting") return "Holes are matched by the checker; there is nothing to measure before the run.";
  for (let s = doc.states.find((x) => x.id === spec.state), n = 0; s && n < 50; s = doc.states.find((x) => x.id === s!.from), n++)
    if (s.pose) return `In the step ${s.id} some parts stand elsewhere than drawn. That is measured in the run, not here.`;
  if (!(roles.moving ?? roles.parts)?.length) return moves ? "Choose the part that moves, its direction and its travel." : "Choose the parts.";
  return null;
}

/** The positions to measure at: evenly along the way, its two ends included. */
export const positions = (from: number, to: number, n = POSITIONS): number[] => (from === to ? [from] : Array.from({ length: n }, (_, i) => (i === n - 1 ? to : from + ((to - from) * i) / (n - 1))));

/** Is every distance of an answer proven? Per sample when the server says so, else by its note. */
export function provenAll(r: Pick<ProbeResult, "samples" | "note">): boolean {
  const said = r.samples.filter((s) => typeof (s as { exact?: unknown }).exact === "boolean");
  return said.length === r.samples.length && said.length > 0 ? said.every((s) => (s as { exact?: boolean }).exact) : !/not proven/i.test(r.note ?? "");
}

export const closest = (points: readonly ProbeSample[]): ProbeSample | null => points.reduce<ProbeSample | null>((a, b) => (!a || b.distance_mm < a.distance_mm ? b : a), null);

export const asMeasurement = (p: ProbeSample, proven: boolean, posed: boolean): Measurement => ({
  distance_mm: p.distance_mm, point_a_mm: p.point_a_mm, point_b_mm: p.point_b_mm, a: { solid: p.pair[0] }, b: { solid: p.pair[1] }, posed, exact: proven, method: "", note: "",
  overlap: p.overlap ?? null, ...(proven ? {} : { at_least_mm: 0 }),
});

/** What the preview says. `asked`: how many positions were wanted (fewer can come back). */
export function previewText(g: GapPreview, asked: number, need: number | null, unit: string, name: (k: string) => string): { title: string; closest: string | null; under: boolean } {
  const n = g.points.length;
  const at = asked === 1 ? "as drawn" : `at ${n} position${n === 1 ? "" : "s"}${n < asked ? ` of ${asked}` : ""}`;
  const title = `Preview: ${g.proven ? "exact" : "closest place found, not proven,"} ${at}${asked === 1 ? "" : ", nothing said between them"}. No verdict.`;
  const c = closest(g.points);
  if (!c) return { title, closest: null, under: false };
  const under = need !== null && need - c.distance_mm >= 1e-6;
  const [d, r] = fmtTogether([c.distance_mm, need], "mm");
  const where = asked === 1 ? "" : ` at ${c.value.toFixed(2).replace("-", "−")}${unit}`;
  return { title, closest: `${name(c.pair[0])} to ${name(c.pair[1])}: ${noGap(c.distance_mm) ? zeroText(c.overlap) : d}${where}${need === null ? "" : `, you ask for ${r}`}`, under };
}

export const atRest: Motion = {
  id: "__rest__", finding_id: "", kind: "translation", moving: [], translation: { direction: [0, 0, 1], from_mm: 0, to_mm: 0 },
  param: { name: "s", unit: "mm", min: 0, max: 0, convention: "" }, tracks: { certified: [], sampled: [] }, witness_poses: [],
};
