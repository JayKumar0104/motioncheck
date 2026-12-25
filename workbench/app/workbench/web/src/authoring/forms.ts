/**
 * Requirement forms (phase12/SPEC.md 3). Each form maps one-to-one to a checker construct; the server compiles it
 * (workbench/server/authoring.py). Nothing here invents engineering values: a new form starts with every floor,
 * stroke and limit empty, and the user enters them. The only pre-filled values are the checker's own defaults, shown
 * as such (band 0.005 mm, obstacles "every other part").
 */
import type { FormId, Spec } from "./types";

export type FieldKind = "length" | "angle" | "number" | "count" | "vector" | "range";

export interface PartRoleDef {
  key: string;
  label: string;
  help: string;
  one?: boolean;
  star?: boolean;
  groups?: boolean;
  optional?: boolean;
}

export interface ValueFieldDef {
  key: string;
  label: string;
  kind: FieldKind;
  help: string;
  optional?: boolean;
  advanced?: boolean;
  placeholder?: string;
  /** a value the user may not change in this form (e.g. interference floor 0) */
  fixed?: unknown;
}

export interface FormDef {
  id: FormId;
  title: string;
  short: string;
  container: "requirement" | "operation";
  summary: string;
  claims: string;
  roles: PartRoleDef[];
  values: ValueFieldDef[];
  faces?: "pairs" | "interfaces" | "tool";
  motion?: "translation" | "rotation";
}

const OBST: PartRoleDef = {
  key: "obstacles",
  label: "Must keep clear of",
  help: "Parts the mover must keep clear of. Default: every other part present in the state (the checker's \"*\").",
  star: true,
  groups: true,
  optional: true,
};
const EXCL: PartRoleDef = {
  key: "exclude",
  label: "Leave out",
  help: "Parts left out of this check entirely. An exclusion is a stated assumption; it appears in the TOML and report.",
  groups: true,
  optional: true,
};
const FLOOR: ValueFieldDef = {
  key: "min_clearance_mm",
  label: "Required gap",
  kind: "length",
  help: "How much room there has to be, at least. A gap within the tolerance band of this value is not settled, and no pass.",
};
const BAND: ValueFieldDef = {
  key: "band_mm",
  label: "Tolerance band",
  kind: "length",
  help: "Numerical uncertainty band around the floor. Empty = the checker's default, 0.005 mm.",
  optional: true,
  advanced: true,
  placeholder: "0.005 (default)",
};

export const FORMS: Record<FormId, FormDef> = {
  clearance: {
    id: "clearance",
    title: "Minimum clearance",
    short: "Clearance",
    container: "requirement",
    summary: "Static gap between parts at their CAD pose.",
    claims: "PASS: the distance between the STEP bodies, proven also where they are curved, is at least the required gap plus the band. FAIL: a measured gap or an overlap below it.",
    roles: [
      { key: "parts", label: "Parts", help: "The parts whose clearance is required." },
      { key: "against", label: "Must keep clear of", help: "Counterparts. Default: every other part.", star: true },
    ],
    values: [FLOOR, BAND],
  },
  interference: {
    id: "interference",
    title: "Static interference",
    short: "Interference",
    container: "requirement",
    summary: "No overlap between parts at their CAD pose (floor 0).",
    claims:
      "FAIL on any overlap (common volume above tolerance). Touching parts are INCONCLUSIVE in the band: a resting contact must be declared as a seat, not assumed.",
    roles: [
      { key: "parts", label: "Parts", help: "The parts that must not interfere." },
      { key: "against", label: "Must keep clear of", help: "Counterparts. Default: every other part.", star: true },
    ],
    values: [{ ...FLOOR, label: "Floor", fixed: 0, help: "Fixed at 0 mm for an interference check." }, BAND],
  },
  pcb_mounting: {
    id: "pcb_mounting",
    title: "PCB mounting-hole alignment",
    short: "PCB mounting",
    container: "requirement",
    summary: "Board holes against standoffs and screws: offset, angle, radial clearance, seating gap.",
    claims: "PASS: every matched hole within every declared limit. INCONCLUSIVE: an unmatched hole or mount.",
    roles: [
      { key: "board", label: "Board", help: "The PCB (or plate) with the holes." },
      { key: "mounts", label: "Mounts", help: "Standoffs, bosses and screws the board mounts on." },
    ],
    values: [
      { key: "hole_diameter_range_mm", label: "Hole diameter range", kind: "range", help: "Board holes considered: [min, max]." },
      { key: "screw_diameter_mm", label: "Screw diameter", kind: "length", help: "Nominal screw major diameter." },
      { key: "min_radial_clearance_mm", label: "Min radial clearance", kind: "length", help: "Hole radius minus screw radius, minus offset." },
      { key: "max_offset_mm", label: "Max centre offset", kind: "length", help: "Hole axis to mount axis." },
      { key: "max_angle_deg", label: "Max angle", kind: "angle", help: "Between hole and mount axes." },
      { key: "max_seating_gap_mm", label: "Max seating gap", kind: "length", help: "Board underside to mount top." },
      { key: "expected_holes", label: "Expected holes", kind: "count", help: "Optional: the number of holes that must match.", optional: true },
      BAND,
    ],
  },
  move: {
    id: "move",
    title: "Straight insertion / removal",
    short: "Insertion",
    container: "operation",
    summary: "A rigid part or group translated along a straight path; every position of the stroke checked.",
    claims:
      "PASS: every position of the stroke proved clear (continuous bound, never sampling). FAIL: a verified violation with its stroke position and witness.",
    roles: [
      { key: "moving", label: "Moving part", help: "One part or rigid group.", one: true, groups: true },
      OBST,
      EXCL,
      { key: "stop", label: "Seats against at the end", help: "Optional: the part the mover seats against at the end.", one: true, optional: true },
    ],
    values: [
      { key: "direction", label: "Direction", kind: "vector", help: "Travel direction (normalized by the checker)." },
      { key: "from_mm", label: "From", kind: "length", help: "Start position along the direction (0 = the CAD pose)." },
      { key: "to_mm", label: "To", kind: "length", help: "End position along the direction (must exceed From)." },
      FLOOR,
      BAND,
    ],
    motion: "translation",
  },
  insertion_requirement: {
    id: "insertion_requirement",
    title: "Straight insertion (requirement)",
    short: "Insertion (req.)",
    container: "requirement",
    summary: "The phase-3 insertion requirement: start offset and travel along a direction.",
    claims: "As for straight insertion.",
    roles: [{ key: "moving", label: "Moving part", help: "One part.", one: true }, OBST, EXCL],
    values: [
      { key: "direction", label: "Direction", kind: "vector", help: "Travel direction." },
      { key: "start_mm", label: "Start", kind: "length", help: "Offset of the start pose along the direction." },
      { key: "travel_mm", label: "Travel", kind: "length", help: "Stroke length." },
      FLOOR,
      BAND,
    ],
    motion: "translation",
  },
  swing: {
    id: "swing",
    title: "Fixed-axis rotation",
    short: "Rotation",
    container: "operation",
    summary: "A rigid part or group turned about one fixed hinge axis through a prescribed angle.",
    claims:
      "PASS: clearance proved for every angle (travel bound), contact only on declared interface faces. FAIL: the first failing angle with faces and a replayable pose.",
    roles: [
      { key: "moving", label: "Moving part", help: "The part or group that turns.", one: true, groups: true },
      { key: "base", label: "Base", help: "The part or group it turns on (holds the pin or bore).", one: true, groups: true },
      OBST,
      EXCL,
    ],
    values: [
      { key: "from_deg", label: "From", kind: "angle", help: "Start angle (0 = the CAD pose)." },
      { key: "to_deg", label: "To", kind: "angle", help: "End angle. Positive angles turn right-handed about the axis direction." },
      FLOOR,
      BAND,
    ],
    faces: "interfaces",
    motion: "rotation",
  },
  tool_approach: {
    id: "tool_approach",
    title: "Screw / tool access",
    short: "Tool access",
    container: "operation",
    summary: "A declared tool envelope (cylinder) advanced along a screw axis to its head.",
    claims:
      "PASS: the tool envelope keeps the floor from every present solid along the whole approach. Not claimed: tip engagement, handle and hand access, torque.",
    roles: [
      { key: "screw", label: "Screw", help: "The screw (its axis and head face are measured on it).", one: true },
      OBST,
      EXCL,
    ],
    values: [
      { key: "tool_diameter_mm", label: "Tool diameter", kind: "length", help: "Driver shank envelope diameter." },
      { key: "tool_length_mm", label: "Tool length", kind: "length", help: "Envelope length behind the tip." },
      { key: "from_mm", label: "Approach from", kind: "length", help: "Tip start, along the axis from the head face (negative = outside)." },
      { key: "to_mm", label: "Approach to", kind: "length", help: "Tip end (e.g. −0.5 = parked 0.5 mm short of the head)." },
      FLOOR,
      BAND,
    ],
    faces: "tool",
    motion: "translation",
  },
  lift_off: {
    id: "lift_off",
    title: "Seated contact: lift-off",
    short: "Lift-off",
    container: "operation",
    summary: "A part resting on declared planar seat faces, lifted straight off along the seat normal.",
    claims:
      "PASS: contact at the start only through the declared seat pairs, plane separation, near-seat floor and the floor over the whole lift. Undeclared contact FAILs.",
    roles: [
      { key: "moving", label: "Moving part", help: "The part that rests and lifts.", one: true, groups: true },
      { key: "base", label: "Base", help: "The part it rests on.", one: true, groups: true },
      OBST,
      EXCL,
    ],
    values: [
      { key: "normal", label: "Lift direction", kind: "vector", help: "Seat normal: the base faces' outward normal (from the picked base face)." },
      { key: "to_mm", label: "Lift", kind: "length", help: "Lift distance." },
      { key: "near_seat_mm", label: "Near-seat interval", kind: "length", help: "Initial lift interval with the local floor." },
      { key: "near_seat_floor_mm", label: "Near-seat floor", kind: "length", help: "Local floor inside the near-seat interval." },
      FLOOR,
      BAND,
    ],
    faces: "pairs",
    motion: "translation",
  },
  slide: {
    id: "slide",
    title: "Sliding contact",
    short: "Slide",
    container: "operation",
    summary: "A part translated parallel to declared planar guide faces, with contact allowed only on them.",
    claims:
      "PASS: no interpenetration across the guide planes, contact only on the declared guide faces, the floor everywhere else over the whole stroke.",
    roles: [
      { key: "moving", label: "Moving part", help: "The sliding part or group.", one: true, groups: true },
      { key: "base", label: "Base", help: "The part carrying the guides.", one: true, groups: true },
      OBST,
      EXCL,
    ],
    values: [
      { key: "direction", label: "Direction", kind: "vector", help: "Slide direction (parallel to every guide plane)." },
      { key: "to_mm", label: "Travel", kind: "length", help: "Stroke length from the CAD pose." },
      FLOOR,
      BAND,
    ],
    faces: "pairs",
    motion: "translation",
  },
  op_clearance: {
    id: "op_clearance",
    title: "Clearance in a state",
    short: "Clearance (state)",
    container: "operation",
    summary: "Static clearance evaluated in a procedure state (parts removed or posed).",
    claims: "As for minimum clearance, in the state's scene.",
    roles: [
      { key: "parts", label: "Parts", help: "The parts whose clearance is required." },
      { key: "against", label: "Must keep clear of", help: "Counterparts. Default: every other present part.", star: true },
    ],
    values: [FLOOR, BAND],
  },
};

export const NEW_FORMS: FormId[] = [
  "clearance",
  "interference",
  "pcb_mounting",
  "move",
  "swing",
  "tool_approach",
  "lift_off",
  "slide",
];

/** The checker's field names in a message, as the form calls them. */
const FIELD: [RegExp, string][] = [
  [/\bfrom_mm\b(?: and |\/|, )to_mm\b/g, "Travel"], [/\b(?:from_mm|to_mm|travel_mm)\b/g, "Travel"], [/\b(?:from_deg|to_deg)\b/g, "the angle"], [/\bmin_clearance_mm\b/g, "Required gap"], [/\bband_mm\b/g, "Tolerance band"],
  [/\bmoving\b(?= is required| must)/g, "Moving part"], [/\bdirection\b(?= is required| must)/g, "Direction"], [/\bbasis\b(?= is required| must)/g, "Why this value?"],
];
export const fieldWords = (t: string): string => FIELD.reduce((x, [k, v]) => x.replace(k, v), t);

export function blankSpec(form: FormId, takenIds: string[]): Spec {
  const base = { clearance: "clearance", interference: "no_interference", pcb_mounting: "pcb_mounts", move: "removal",
    insertion_requirement: "insertion", swing: "rotation", tool_approach: "tool_access", lift_off: "lift_off",
    slide: "slide", op_clearance: "clearance" }[form];
  let id = base;
  let i = 2;
  while (takenIds.includes(id)) id = `${base}_${i++}`;
  const def = FORMS[form];
  const parts: Spec["parts"] = {};
  for (const r of def.roles) if (r.star) parts[r.key] = "*";
  const values: Record<string, unknown> = {};
  if (form === "interference") values.min_clearance_mm = 0;
  return {
    form,
    id,
    basis: null,
    band_mm: null,
    procedure: def.container === "operation" ? null : undefined,
    state: def.container === "operation" ? null : undefined,
    required: true,
    container: def.container,
    parts,
    values,
    faces: def.faces === "pairs" ? { pairs: [] } : def.faces === "interfaces" ? { interfaces: [] } : {},
    support: {},
  };
}

// ---------------------------------------------------------------------------------------------- units (display)

const LENGTH: Record<string, number> = { mm: 1, cm: 10, m: 1000, um: 0.001, "µm": 0.001, in: 25.4, inch: 25.4, '"': 25.4, thou: 0.0254, mil: 0.0254 };
const ANGLE: Record<string, number> = { deg: 1, "°": 1, rad: 180 / Math.PI };

/** Parse "0.5", "0.5 mm", "20 thou", "90 deg" for display feedback; the server converts authoritatively. */
export function parseQuantity(text: string, kind: FieldKind): { value: number; unit: string } | { error: string } {
  if (text.includes(",")) return { error: "a decimal point, and no commas (0.25, 1250.5)" };
  const t = text.trim().replace("−", "-");
  const m = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$/.exec(t);
  if (!m) return { error: "a number, optionally with a unit" };
  const v = Number(m[1]);
  const u = (m[2] || "").toLowerCase();
  if (kind === "length") {
    const f = LENGTH[u || "mm"];
    if (f === undefined) return { error: `unknown length unit "${u}" (mm, cm, m, um, in, thou)` };
    return { value: Math.round(v * f * 1e9) / 1e9, unit: u || "mm" };
  }
  if (kind === "angle") {
    const f = ANGLE[u || "deg"];
    if (f === undefined) return { error: `unknown angle unit "${u}" (deg, rad)` };
    return { value: Math.round(v * f * 1e9) / 1e9, unit: u || "deg" };
  }
  if (u) return { error: "a plain number" };
  if (kind === "count" && !Number.isInteger(v)) return { error: "a whole number" };
  return { value: v, unit: "" };
}

export function fmtVec(v: unknown): string {
  if (!Array.isArray(v)) return "—";
  return "[" + v.map((x) => (typeof x === "number" ? +x.toFixed(6) : String(x))).join(", ") + "]";
}
