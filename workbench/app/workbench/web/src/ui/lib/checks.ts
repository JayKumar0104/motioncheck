/** Icons and plain questions for the kinds of checks. */
import { ArrowRightLeft, Bolt, Box, ListOrdered, MoveVertical, RotateCw, Wrench } from "lucide-react";
import type { CheckView, FormId, PartRef } from "../../authoring/types";

export const CHECK_ICON: Record<string, typeof Box> = {
  clearance: Box, interference: Box, op_clearance: Box, pcb_mounting: Bolt, move: MoveVertical, insertion: MoveVertical, insertion_requirement: MoveVertical,
  swing: RotateCw, tool_approach: Wrench, lift_off: MoveVertical, slide: ArrowRightLeft, procedure: ListOrdered,
};
export const CHECK_QUESTION: Partial<Record<FormId, string>> = {
  clearance: "Is there enough room between two parts as drawn?",
  interference: "Do two parts overlap as drawn?",
  pcb_mounting: "Do the board's holes meet the standoffs and screws?",
  move: "Can a part go in or come out in a straight line?",
  swing: "Does a door or lid turn without hitting anything?",
  tool_approach: "Does a screwdriver reach the screw?",
  lift_off: "Does a part lift off the faces it rests on?",
  slide: "Does a part slide along its guides?",
};

const ref = (r: PartRef): string => ("alias" in r ? r.alias : "group" in r ? r.group : "solid" in r ? r.solid.replace(/^@\d+:/, "") : r.node);
const who = (x: PartRef[] | "*" | undefined): string => (x === "*" || !x?.length ? "every other part" : x.map(ref).join(", "));
/** "+X" for an axis, else the vector with two decimals. */
export function directionText(v: unknown): string {
  if (!Array.isArray(v) || v.length !== 3 || !v.every((n) => typeof n === "number")) return "";
  const i = v.findIndex((n) => Math.abs(Math.abs(n) - 1) < 1e-9 && Math.abs(Math.hypot(...v) - 1) < 1e-9);
  return i >= 0 ? (v[i] > 0 ? "+" : "\u2212") + "XYZ"[i] : `(${v.map((n) => n.toFixed(2).replace("-", "\u2212")).join(", ")})`;
}
/** A check in a few words: how much room it needs, then who goes where. The number comes first, because it is what makes the check, and a narrow list cuts
 * the end. Forms without words here keep the server's summary. */
export const aboutCheck = (c: Pick<CheckView, "form" | "summary" | "spec">): string => about(c) + leaves(c.spec);
/** What the check does not look at, by its own words: "only against lip", "not against beam". A check that leaves a part out says so wherever it is named (package review of rc4, W1). */
function leaves(s: CheckView["spec"]): string {
  const p = (s?.parts ?? {}) as Record<string, PartRef[] | "*" | undefined>, only = Array.isArray(p.obstacles) && p.obstacles.length ? p.obstacles : null, out = Array.isArray(p.exclude) && p.exclude.length ? p.exclude : null;
  return `${only ? `, only against ${who(only)}` : ""}${out ? `, not against ${who(out)}` : ""}`;
}
function about(c: Pick<CheckView, "form" | "summary" | "spec">): string {
  const s = c.spec, v = (s?.values ?? {}) as Record<string, unknown>;
  const mm = (x: unknown) => (typeof x === "number" ? `${Number(x.toFixed(3))} mm` : typeof x === "string" ? x : null);
  const need = typeof v.min_clearance_mm === "number" ? `${v.min_clearance_mm.toFixed(3)} mm: ` : typeof v.min_clearance_mm === "string" && v.min_clearance_mm ? `${v.min_clearance_mm}: ` : "";
  if (!s) return c.summary;
  if (c.form === "clearance" || c.form === "op_clearance") return `${need}${who(s.parts.parts)} to ${who(s.parts.against)}`;
  if (c.form === "move" && typeof v.from_mm === "number" && typeof v.to_mm === "number") {
    const way = v.to_mm === 0 && v.from_mm < 0 ? `in along ${directionText(v.direction)}, ${mm(-v.from_mm)}` : v.from_mm === 0 ? `out along ${directionText(v.direction)}, ${mm(v.to_mm)}` : `along ${directionText(v.direction)}, ${v.from_mm} to ${mm(v.to_mm)}`;
    return `${need}${who(s.parts.moving)} ${way}`;
  }
  if (c.form === "swing") return `${need}${who(s.parts.moving)} turns ${v.from_deg ?? "?"} to ${v.to_deg ?? "?"}\u00b0`;
  return c.summary;
}
