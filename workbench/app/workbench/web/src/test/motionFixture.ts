/**
 * Test data for the Phase 17 display-binding tests (tests only; nothing in the app imports it).
 *
 * One straight extraction of three moving parts past a fixed boss. "plug" fails first (s = 1.78, down to 0.2 mm); "lid"
 * is the limiting pair (contact from s = 10 on). The checker measures a pair exactly up to 1.305 mm (floor 0.3, band
 * 0.005, search margin 1.0); above that a recorded distance is only an upper bound.
 */
import type { EvidenceDoc, Finding, ModelInfo, Motion, PoseMark, Statement } from "../contract";

export type Pt = [number, number];
export const FLOOR = 0.3;
export const LIMIT = 1.305;
export const PLUG = ["@1:plug", "@1:boss"];
export const LID = ["@1:lid", "@1:boss"];
export const TRAY = ["@1:tray", "@1:housing"];

export const PLUG_PROFILE: Pt[] = [[0, 0.8], [1, 0.6], [1.78, 0.295], [2.4, 0.2], [5, 0.2], [8, 0.2], [9, 1], [10, 2], [12.5, 4.5], [20, 12]];
export const LID_PROFILE: Pt[] = [[0, 10], [2, 8], [5, 5], [8, 2], [9, 1], [10, 0], [12.5, 0], [17, 0], [18, 1], [20, 3]];
export const TRAY_PROFILE: Pt[] = [[0, 0.9], [5, 0.9], [10, 0.9], [20, 0.9]];

/** The lower bound two neighbouring evaluated poses prove, for a clearance that changes by at most 1 mm per mm. */
export function bound(profile: Pt[], limit = LIMIT): Pt[] {
  const p = profile.map(([s, d]): Pt => [s, Math.min(d, limit)]);
  const out: Pt[] = [p[0]];
  for (let i = 1; i < p.length; i++) {
    const [[a, da], [b, db]] = [p[i - 1], p[i]];
    const low = (da + db - (b - a)) / 2;
    if (low >= 0) out.push([(a + b + da - db) / 2, low]);
    else out.push([a + da, 0], [b - db, 0]);
    out.push([b, db]);
  }
  return out;
}

const row = (i: number, pair: string[], roles: string[], extra: object = {}) => ({
  id: `pairs[${i}]`,
  pair,
  roles,
  evaluated: true,
  contact: false,
  status: roles.length ? "FAIL" : "PASS",
  requirement_mm: FLOOR,
  exact_up_to_mm: LIMIT,
  json_path: `r.pairs[${i}]`,
  ...extra,
});
const samples = (i: number, pair: string[], profile: Pt[]) =>
  profile.map(([value, d], k) => ({
    value,
    distance_mm: d,
    pair,
    pair_id: `pairs[${i}]`,
    source: "checker_evaluated",
    json_path: `r.pairs[${i}].profile[${k}]`,
    ...(d > LIMIT ? { upper_bound: true } : {}),
  }));

export interface Shape {
  first?: { pair: string[]; profile: Pt[]; at: number } | null;
  limiting?: { pair: string[]; profile: Pt[]; at: number; mm: number };
  others?: { pair: string[]; profile: Pt[] }[];
  /** Order of the checker's rows: first pair before (default) or after the limiting one. */
  limitingRowFirst?: boolean;
}

export function motion(shape: Shape = {}): Motion {
  const first = shape.first === undefined ? { pair: PLUG, profile: PLUG_PROFILE, at: 1.78 } : shape.first;
  const lim = shape.limiting ?? { pair: LID, profile: LID_PROFILE, at: 10, mm: 0 };
  const same = first !== null && first.pair.join() === lim.pair.join();
  const named = [...(first && !same ? [{ ...first, role: "first_violation" }] : []), { ...lim, role: "limiting" }];
  if (shape.limitingRowFirst) named.reverse();
  const rows = [...(shape.others ?? [{ pair: TRAY, profile: TRAY_PROFILE }]).map((o) => ({ ...o, role: "" })), ...named];
  const li = rows.findIndex((r) => r.role === "limiting");
  const fi = same ? li : rows.findIndex((r) => r.role === "first_violation");
  const at = (i: number, value: number, pair: string[], x: number) => ({
    value,
    pair,
    pair_id: `pairs[${i}]`,
    json_path: `r.${i === li ? "closest_approach" : "first_violation"}`,
    near: { xyz_mm: [x, 0, 0], value, json_path: `r.${i}` },
  });
  return {
    id: "motion:service/extract",
    finding_id: "operation:service/extract",
    kind: "translation",
    moving: [...new Set(rows.map((r) => r.pair[0]))],
    translation: { direction: [1, 0, 0], from_mm: 0, to_mm: 20 },
    param: { name: "s", unit: "mm", min: 0, max: 20, convention: "" },
    pairs: rows.map((r, i) =>
      row(i, r.pair, r.role === "limiting" ? (same ? ["limiting", "first_violation"] : ["limiting"]) : r.role ? [r.role] : []),
    ),
    curve: {
      role: "limiting",
      available: true,
      pair: lim.pair,
      pair_id: `pairs[${li}]`,
      envelope: bound(lim.profile),
      floor_mm: FLOOR,
      exact_up_to_mm: LIMIT,
      coverage: { scope: "pair", pairs: rows.length, evaluated: rows.length, pruned: 0, contact_pairs: 0 },
      json_path: `r.pairs[${li}]`,
    },
    floor: { mm: FLOOR, pair: lim.pair, pair_id: `pairs[${li}]`, json_path: "r.requirement_mm" },
    tracks: {
      certified: [],
      sampled: rows.flatMap((r, i) => samples(i, r.pair, r.profile)),
      envelope: bound(lim.profile),
      envelope_pair: lim.pair,
    },
    witness_poses: [],
    ...(first ? { first_failure: at(fi, first.at, first.pair, first.at) } : {}),
    // the lid runs into the boss: the server says that beside the 0 (evidence.py, `overlap`)
    limiting: { ...at(li, lim.at, lim.pair, lim.at), distance_mm: lim.mm, ...(lim.mm === 0 ? { overlap: true } : {}) },
    worst: { ...at(li, lim.at, lim.pair, lim.at), distance_mm: lim.mm, ...(lim.mm === 0 ? { overlap: true } : {}) },
  } as unknown as Motion;
}

/** What the server says of the recorded places (motioncheck/statements.py): the smallest gap, which decides, and the first violation, each from its own mark. */
export function statements(m: Motion): Statement[] {
  const say = (role: Statement["role"], k: PoseMark | undefined): Statement[] =>
    k?.pair
      ? [{ row: k.json_path ?? "", role, status: m.first_failure ? "FAIL" : "PASS", quantity: "gap", says: "gap", between: k.pair, of: null, value: k.distance_mm ?? null, unit: "mm", at_most: !!k.upper_bound, overlap: k.overlap ?? null,
          overlap_mm: null, limit: FLOOR, sense: "min", difference: k.distance_mm === undefined ? null : Math.abs(k.distance_mm - FLOOR), side: k.distance_mm === undefined ? null : k.distance_mm < FLOOR ? "missing" : "spare",
          at: { param: "s", value: k.value, unit: "mm" }, point_mm: k.near?.xyz_mm ?? null, points_mm: null, scenario: null }]
      : [];
  return [...say("deciding", m.limiting), ...say("first", m.first_failure)];
}

/** A finding whose margin block and deciding statement are of one row, as the server writes them: change the block, and the statement says the same. */
export function oneRow<T extends object>(f: T, margin: object): T {
  const old = f as unknown as Finding, m = { ...old.margin, ...margin } as NonNullable<Finding["margin"]>;
  const s = old.statements?.find((x) => x.role === "deciding");
  const now: Statement = { row: "r", role: "deciding", quantity: "gap", says: "gap", of: null, unit: "mm", sense: "min", at: null, point_mm: null, scenario: null, ...s, status: old.verdict, between: m.pair ?? null, value: m.value_mm ?? null, at_most: !!m.upper_bound,
    overlap: m.overlap ?? null, overlap_mm: m.overlap_mm ?? null, limit: m.requirement_mm ?? null, difference: m.margin_mm == null ? null : Math.abs(m.margin_mm), side: m.margin_mm == null ? null : m.margin_mm < 0 ? "missing" : "spare" };
  return { ...f, margin: m, statements: [now, ...(old.statements ?? []).filter((x) => x.role !== "deciding")] };
}

export function finding(m: Motion): Finding {
  const pairs = [m.first_failure?.pair, m.limiting?.pair].filter((p): p is string[] => !!p);
  return {
    id: "operation:service/extract",
    requirement_id: "service/extract",
    procedure: "service",
    operation: "extract",
    kind: "move",
    aspect: "operation",
    verdict: m.first_failure ? "FAIL" : "PASS",
    headline: "service/extract",
    reasons: [],
    parts: [...new Set([...m.moving, ...pairs.map((p) => p[1])])],
    faces: pairs.flatMap((p, i) => [
      { solid: p[0], face_index: i + 1, role: "moving" },
      { solid: p[1], face_index: i + 1, role: i === 0 && m.first_failure ? "fail" : "limiting" },
    ]),
    // where the checker measured its suggested change: the limiting pair, at another stroke than any event
    where: { xyz_mm: [99, 0, 0], json_path: "r.items[2].where", pair: m.limiting?.pair, value: 12.5, source: "dimension" },
    margin: { value_mm: 0, requirement_mm: FLOOR, margin_mm: -FLOOR, kind: "evaluated", pair: m.limiting?.pair, label: "lid / boss", json_path: "r.margin" },
    statements: statements(m),
    motion_id: m.id,
    at: { param: "s", value: m.first_failure?.value ?? m.limiting?.value ?? 0, unit: "mm" },
    json_path: "procedures[0].operations[0]",
  } as unknown as Finding;
}

export function doc(m: Motion = motion(), path = "/work/a.json", sha = "a".repeat(64)): EvidenceDoc {
  const f = finding(m);
  return {
    source: { path, sha256: sha, kind: "project_check" },
    tool: { name: "motioncheck", version: "test" },
    inputs: [{ role: "a", slot: 1, file: "/work/a.step", sha256: "1".repeat(64) }],
    verdict: { overall: f.verdict, nominal: "PASS", procedures: f.verdict },
    findings: [f],
    motions: [m],
  } as unknown as EvidenceDoc;
}

/** The same result as the Phase 16 (rc3) adapter wrote it: the one envelope was the FIRST violation's pair's. */
export function asRc3(d: EvidenceDoc): EvidenceDoc {
  const o = structuredClone(d);
  for (const m of o.motions) {
    const own = m.first_failure ?? m.limiting!;
    const r = m.pairs!.find((x) => x.id === own.pair_id)!;
    const pts = m.tracks.sampled.filter((s) => s.pair_id === r.id).map((s): Pt => [s.value, s.distance_mm]);
    m.tracks.envelope = bound(pts);
    m.tracks.envelope_pair = r.pair;
    for (const k of ["pairs", "curve", "floor"] as const) delete m[k];
    for (const s of m.tracks.sampled) {
      delete s.pair_id;
      delete s.upper_bound;
    }
    for (const k of ["first_failure", "worst", "limiting"] as const)
      if (m[k]) {
        delete m[k].pair_id;
        delete m[k].near;
      }
  }
  return o;
}

export function model(keys: string[], labels: Record<string, string> = {}, id = "model-1"): ModelInfo {
  const slots = [...new Set(keys.map((k) => Number(k.slice(1, k.indexOf(":")))))];
  return {
    model_id: id,
    files: slots.map((slot) => ({ slot, path: "/work/a.step", sha256: String(slot).repeat(64), units: [], solids: 1 })),
    root: { id: "root", key: "root", label: "root", path: "", slot: 1, kind: "file", selector: null, children: [], solids: keys },
    solids: keys.map((key) => ({ key, label: labels[key] ?? key.replace(/^@\d+:/, ""), path: key.replace(/^@\d+:/, ""), slot: 1 })),
    non_solid: [],
    load_check: {},
    bbox_mm: { min: [0, 0, 0], max: [1, 1, 1] },
    warnings: [],
    seconds: 0,
  } as unknown as ModelInfo;
}
