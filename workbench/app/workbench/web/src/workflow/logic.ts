import type { FaceSel, Vec3, SolidMesh } from "../contract";
import type { Decision } from "./api";
import { fmtMm } from "../format";

/** A check that failed before and passes now. The word "fix" is not used: nobody has verified a repair in this preview. */
export const recordedFix = "Fail to pass, as recorded";
export const statuses = [
  "current",
  "stale",
  "revision",
  "imported",
  "altered",
  "malformed",
  "changed_on_disk",
  "foreign_project",
  "unbound",
  "unavailable",
] as const;
export type Status = (typeof statuses)[number];
export type Claim = {
  schema: string;
  path: string;
  sha256: string;
  generation: number;
  status: Status;
  current: boolean;
  credit: boolean;
  origin: string;
  project?: { requested: string | null };
  reasons: { code: string; message: string }[];
  run?: { job_id: string } | null;
  /** seconds since 1970, taken by the server before it read the first file; and how long from then on this answer counts */
  judged_at?: number;
  fresh_for_s?: number;
};
/** `judgedAt`: when the server began to look at the files (ms): a confirmation is as old as that, not as the arrival of the answer. */
export type Assessment = { status: Status | "pending"; reasons: string[]; jobId?: string; missing?: boolean; judgedAt?: number };
export function assess(
  c: Claim,
  path: string,
  sha: string,
  generation: number,
  project: string | null,
): Assessment {
  const reject = (status: Status, why: string): Assessment => ({ status, reasons: [why] });
  if (
    c?.schema !== "motioncheck.workbench-claim/1" ||
    c.generation !== generation ||
    c.path !== path ||
    !statuses.includes(c.status) ||
    !Array.isArray(c.reasons)
  )
    return reject("unavailable", "Claim does not match this request");
  if (c.sha256 && c.sha256 !== sha)
    return reject("changed_on_disk", "Different bytes on disk. Reopen the result.");
  if (
    c.status === "current" &&
    !(
      c.current === true &&
      c.origin === "run" &&
      project &&
      project === c.project?.requested &&
      sha &&
      c.sha256 === sha
    )
  )
    return reject("unavailable", "Ownership was not established");
  return {
    status: c.status,
    reasons: c.reasons.map((x) => x.message),
    jobId: c.run?.job_id,
    ...(typeof c.judged_at === "number" && Number.isFinite(c.judged_at) ? { judgedAt: c.judged_at * 1000 } : {}),
    // rc2 (display only): a result file that no longer exists reads MISSING rather than UNAVAILABLE
    ...(c.status !== "current" && c.reasons.some((x) => x.code === "missing") ? { missing: true } : {}),
  };
}
export const label = (s?: Assessment) => (s?.missing ? "missing" : (s?.status ?? "pending").replaceAll("_", " "));
export type ModuleName = "autoscan" | "ecad" | "printability";
export type Phase = "idle" | "busy" | "complete" | "partial" | "cancelled" | "error" | "unavailable";
export type Where = {
  solids?: string[];
  faces?: (FaceSel | number)[];
  point_mm?: Vec3;
  board_xy_mm?: number[];
  refdes?: string;
  /** The deciding pair is closest when these solids stand so far from where they are drawn (the play of the board); point_mm is at that place. Absent: as drawn. */
  shift_mm?: number[];
  shifted?: string[];
};
/** Said where a gap is not at the drawn position: the view shows the parts as drawn, so that gap is not in it (audit of rc3, finding 1). */
export function shiftText(w: Where | undefined, name: (k: string) => string): string | null {
  const s = w?.shift_mm;
  if (!Array.isArray(s) || s.length !== 3 || !s.every((x) => typeof x === "number" && Number.isFinite(x)) || !s.some((x) => Math.abs(x) >= 5e-7)) return null;
  const by = s.flatMap((x, i) => (Math.abs(x) >= 5e-7 ? [`${"XYZ"[i]} ${fmtMm(x, { signed: true })}`] : [])).join(", ");
  const plain = (k: string) => (k === "board" ? "the board" : k.startsWith("component:") ? k.slice(10) : name(k)); // "component:J1", as the module names it
  const who = w!.shifted?.length ? (w!.shifted.length > 3 ? `the board with ${w!.shifted.length - 1} parts` : w!.shifted.map(plain).join(" with ")) : "the board";
  return `This gap is there when ${who} stands ${by} from the drawn place. The view shows the parts as drawn and marks the two parts, not that gap.`;
}
export type Issue = {
  id: string;
  title: string;
  check: string;
  priority?: string | number;
  confidence?: string;
  evidence_class?: string;
  /** ECAD: the adapter sends {value, scope, reasons} (visual review F1); older files may carry a plain word */
  module_outcome?: ModuleOutcome;
  what_happened: string;
  where?: Where;
  measured?: { name: string; value: unknown; unit: string; bound?: "lower" }[];
  threshold?: { value: unknown; unit: string; profile: string; basis: string } | null;
  witness?: { kind: string; data: unknown; replay: string } | null;
  unknowns?: string[];
  action?: string;
  rerun?: string;
};
export type Group = { id: string; title: string; priority?: string | number; finding_ids: string[] };
export type ModuleOutcome = string | { value?: unknown; scope?: unknown; reasons?: unknown[] } | null;
/** The word of a module-specific outcome, never an object rendered as text (visual review F1). */
export function outcomeText(o: unknown): string {
  if (typeof o === "string") return o;
  if (o && typeof o === "object" && "value" in o) {
    const v = (o as { value?: unknown }).value;
    return v == null || v === "" ? "" : String(v);
  }
  return "";
}
export function outcomeReasons(o: unknown): string[] {
  if (!o || typeof o !== "object" || !Array.isArray((o as { reasons?: unknown }).reasons)) return [];
  return ((o as { reasons: unknown[] }).reasons ?? []).map((r) => {
    if (typeof r === "string") return r;
    const x = r as { code?: unknown; message?: unknown };
    // visual recheck N4: a reason record reads as its message, not as raw JSON
    if (x && typeof x === "object" && typeof x.message === "string")
      return typeof x.code === "string" && x.code ? `${x.message} (${x.code})` : x.message;
    return display(r);
  });
}
type ModelFiles = { files: { slot: number; sha256: string }[]; solids: { key: string; slot: number; path: string; node_path: string }[] };
/** ECAD names solids by their STEP tree path (`root/part`); the Workbench keys them `@slot:path`. Each name maps to a
 * solid of the loaded model only when the model holds the review's own enclosure file (same SHA-256) and exactly one
 * solid of that file matches (by node path, by path, or by path without the root label). Anything else is left as it
 * is, and the overlay stays withheld (visual recheck N1). */
export function ecadWhere(where: Where, inputs: { role: string; sha256: string }[], info?: ModelFiles | null): Where {
  const names = where.solids ?? [];
  if (!info || !names.length) return where;
  const shas = new Set(inputs.filter((i) => i.role !== "board" && i.sha256).map((i) => i.sha256));
  const slots = new Set(info.files.filter((f) => shas.has(f.sha256)).map((f) => f.slot));
  if (!slots.size) return where;
  const keys = names.map((name) => {
    const rest = name.includes("/") ? name.slice(name.indexOf("/") + 1) : name;
    const hits = info.solids.filter(
      (s) => slots.has(s.slot) && (s.node_path === name || s.path === name || s.path === rest),
    );
    return hits.length === 1 ? hits[0].key : null;
  });
  if (!keys.every((k): k is string => !!k)) return where;
  const key = new Map(names.map((n, i) => [n, keys[i]!]));
  return { ...where, solids: keys as string[], ...(where.shifted ? { shifted: where.shifted.map((n) => key.get(n) ?? n) } : {}) };
}
/** A running check's progress line without verdict words: nothing reads PASS or FAIL before the run's verdict
 * (visual review F17). */
export function progressText(p?: string | null): string {
  if (!p) return "";
  const pair = /^(.+?\bvs\b.+?):/.exec(p);
  if (pair) return `Checking ${pair[1].trim()}…`;
  return p.replace(/\b(PASS|FAIL|UNDECIDED|INCONCLUSIVE)\b/g, "…");
}
/** Module priorities are integers 1 (highest) to 4 in the adapter contract; older files may carry "P1" text. */
export function priorityLabel(p: unknown): string {
  if (typeof p === "number" && Number.isFinite(p)) return `P${p}`;
  if (typeof p === "string") return /^\d+$/.test(p) ? `P${p}` : p;
  return "";
}
/** The scan's own words, without those that read as a verdict or as a requirement: its limits are assumptions of a profile, and a requirement comes from the
 * design, not from the drawing. */
export const scanWords = (t: string): string =>
  t.replace(/\(screening ([\d.]+ mm)\)/g, "(we assumed $1)")
    .replace(/below the profile's screening clearance of ([\d.]+ mm) \(screening\)\. The screening value is an assumption, not a requirement: confirm the real requirement for this pair\./g, "below the $1 that the scan assumes. That is an assumption, not a requirement: state the gap that you need, from its source.")
    .replace(/, or confirm a smaller requirement for this pair \(proposal\)/g, "; or state the gap that you need, from its source");
/** What a priority of AutoScan means, in the words of its own table (PRIORITY_TEXT in modules/baseline/autoscan: findings.py). It orders suggestions; it
 * is no verdict. A priority that is not in the table gets no words. */
export const priorityWord = (label: string): string =>
  ({ P1: "Looks unintended", P2: "Have a look: measured", P3: "Have a look: our assumption or an inference", P4: "For information, probably intended" })[label] ?? "";
export type Pose = {
  name: string;
  frame?: Vec3[];
  low?: Vec3;
  size?: Vec3;
  findings?: Issue[];
  finding_ids?: string[];
};
export type Review = {
  schema: string;
  module: { name: ModuleName };
  authority: string;
  status: Phase;
  exit_code: number;
  job_id: string;
  inputs: { path: string; role: string; sha256: string; units: unknown }[];
  profile?: { name: string; thresholds: unknown[] };
  coverage: { checked: unknown; unresolved: unknown; skipped: unknown; notes: string[] };
  groups: Group[];
  findings: Issue[];
  proposals?: { id: string; title?: string; reason?: string; [key: string]: unknown }[];
  stale?: { stale: boolean | null; reasons: string[] };
  provenance?: { origin: string; result_sha256: string };
  raw?: { path: string; sha256: string };
  poses?: Pose[];
  model_id?: string;
  solid?: string;
  module_outcome?: ModuleOutcome;
  /** ECAD review block (visual review F7): what the adapter reports, nested under `ecad` */
  ecad?: {
    registration?: unknown;
    units?: unknown;
    board?: unknown;
    holes?: unknown;
    connectors?: unknown[];
    checks?: { check?: string; title?: string; module_outcome?: ModuleOutcome; counts?: unknown }[];
    scope?: unknown;
  };
  slicer_differences?: unknown;
  uncertainty?: unknown;
  reason?: string;
};
export function phase(name: ModuleName, status?: string, exit?: number): Phase {
  if (name === "autoscan" && exit === 5) return "partial";
  switch (status) {
    case "queued":
    case "running":
    case "busy":
      return "busy";
    case "partial":
    case "complete":
    case "cancelled":
    case "unavailable":
      return status;
    default:
      return "error";
  }
}
/** The words under the Guide's steps. `blocked` (Phase 17, W7): checks cannot run here (viewer-only server), so without a
 * result to speak of the Check step is "unavailable", never "ready". */
export function steps(
  hasModel: boolean,
  scan: Phase,
  n: number,
  confirmed: number,
  check?: string,
  revision = false,
  blocked = false,
) {
  return [
    hasModel ? "loaded" : "open",
    scan,
    scan === "partial" ? "partial" : scan === "complete" ? String(n) : "waiting",
    confirmed ? String(confirmed) + " saved" : "review",
    check ?? (blocked ? "unavailable" : "ready"),
    blocked ? "unavailable" : revision ? "override" : "optional",
  ];
}
export function canValidate(ids: string[], allowed: string[], reason: string) {
  return (
    !!reason.trim() &&
    ids.length > 0 &&
    new Set(ids).size === ids.length &&
    ids.every((id) => !!id.trim() && allowed.filter((x) => x === id).length === 1)
  );
}
export function display(value: unknown): string {
  return value == null || value === ""
    ? "Not reported"
    : typeof value === "object"
      ? JSON.stringify(value, null, 2)
      : String(value);
}
export function validatedDiff(d: Decision, commit = false) {
  if (
    d.error ||
    (d.committed === false && commit) ||
    (d.saved === false && commit) ||
    d.ok === false ||
    d.valid === false ||
    d.refusals?.length ||
    ["refused", "error", "invalid"].includes(d.status ?? "")
  )
    throw Error(
      [d.reason, d.error, d.refusals].filter(Boolean).map(display).join("\n") || "Adapter refused confirmation",
    );
  if (commit) {
    if (d.committed !== true && d.saved !== true)
      throw Error(d.reason || "Write unconfirmed. Reload the project before trying again.");
    return "";
  }
  if (!d.diff || !Object.keys(d.diff).length || !display(d.diff).trim())
    throw Error(d.reason || "No validated diff returned. Save disabled.");
  return diffText(d.diff);
}
/** A draft's per-file unified diffs as readable text (one section per file role). */
export function diffText(diff: unknown): string {
  if (diff && typeof diff === "object" && !Array.isArray(diff))
    return Object.entries(diff as Record<string, unknown>)
      .map(([role, text]) => `# ${role}\n${typeof text === "string" ? text : display(text)}`)
      .join("\n");
  return display(diff);
}
export function groupsFor(items: Issue[], groups: Group[], filter: string) {
  const assigned = new Map<string, Group>();
  for (const group of groups) for (const id of group.finding_ids) if (!assigned.has(id)) assigned.set(id, group);
  const out = new Map<string, { title: string; priority: string; items: Issue[] }>();
  const needle = filter.trim().toLowerCase();
  for (const f of items) {
    const g = assigned.get(f.id);
    const title = g?.title || f.check || "Other",
      priority = priorityLabel(g?.priority ?? f.priority);
    if (
      needle &&
      ![title, priority, f.id, f.title, f.check, f.what_happened, f.where?.refdes, ...(f.where?.solids ?? [])]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
      continue;
    const key = JSON.stringify([priority, g?.id ?? null, title]);
    if (!out.has(key)) out.set(key, { title, priority, items: [] });
    out.get(key)!.items.push(f);
  }
  return [...out.values()].sort((a, b) => a.priority.localeCompare(b.priority, undefined, { numeric: true }));
}
export function keyboard(key: string, detail: boolean, filter: string) {
  if (key !== "Escape") return;
  return detail ? "back" : filter ? "clear" : "close";
}
export const point = (p: unknown): p is Vec3 => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite);
export function faceSelection(where: Where, meshes: SolidMesh[]) {
  const solids = where.solids ?? [];
  const faces: FaceSel[] = [];
  for (const item of where.faces ?? []) {
    const face =
      typeof item === "number" ? { solid: solids.length === 1 ? solids[0] : "", face_index: item } : item;
    if (
      !face ||
      (solids.length > 0 && !solids.includes(face.solid)) ||
      !Number.isInteger(face.face_index) ||
      face.face_index < 1 ||
      meshes.filter((m) => m.key === face.solid).length !== 1
    )
      return null;
    const mesh = meshes.find((m) => m.key === face.solid);
    const ranges = mesh?.faces.filter((f) => f.face_index === face.face_index);
    if (
      !mesh ||
      ranges?.length !== 1 ||
      ranges[0].start < 0 ||
      ranges[0].start % 3 !== 0 ||
      ranges[0].count % 3 !== 0 ||
      ranges[0].count <= 0 ||
      ranges[0].start + ranges[0].count > mesh.indices.length
    )
      return null;
    faces.push(face);
  }
  if (solids.some((k) => !meshes.some((m) => m.key === k))) return null;
  return { solids: [...new Set([...solids, ...faces.map((x) => x.solid)])], faces };
}

/** Why the places of a review cannot be shown. With no STEP file in the view nothing differs, and a new run would not help: the reader is told which file to open (test set C, 23). */
export function otherCad(inputs: { path: string }[], nothingOpen: boolean, loading: string | null = null): string {
  if (!nothingOpen) return "Inputs differ from the displayed CAD. Reload matching inputs and rerun.";
  if (loading) return `${loading} is still being read. The places can be shown after that.`;
  const files = [...new Set(inputs.map((i) => i.path.split("/").pop() ?? "").filter((n) => /[.](step|stp)$/i.test(n)))];
  return files.length ? `No STEP file is open. These results are of ${files.join(" and ")}; open ${files.length > 1 ? "them" : "it"} to see the places.` : "No STEP file is open, so the places cannot be shown.";
}
