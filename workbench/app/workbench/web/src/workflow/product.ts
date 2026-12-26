import { useEffect, useState } from "react";
/** Phase 15 (W2) product logic: pure functions behind the UI fixes (unit-tested in product.test.ts). */
import type { Finding } from "../contract";
import { fmtLower, MINUS } from "../format";
import { marginIsBound } from "../store/logic";
import { plainComparison } from "./compared";

type Vec3 = readonly [number, number, number] | readonly number[];
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

// ------------------------------------------------------------------------------------------------ numbers

/** The fewest decimals in [min, max] at which every pair of different values still prints differently. A threshold
 * of 0.2 and a measured 0.199996 never print as the same "0.200": the decimals grow until they differ. Values that print alike even with
 * max decimals do not make them grow, because no digit would tell them apart (0.1 required and 0.0999999999 to spare: "0.100"); `tied` says so. */
export function distinctDecimals(values: unknown[], min = 3, max = 6, lower: boolean[] = []): { decimals: number; tied: boolean } {
  const all = values.map((v, i) => ({ v, low: !!lower[i] })).filter((x): x is { v: number; low: boolean } => isNum(x.v));
  const nums = all.map((x) => x.v);
  const print = (i: number, d: number) => rounded(nums[i], d, all[i].low);
  const apart: [number, number][] = [];
  let tied = false;
  for (let i = 0; i < nums.length; i++)
    for (let j = i + 1; j < nums.length; j++)
      if (nums[i] !== nums[j]) {
        if (print(i, max) === print(j, max)) tied = true;
        else apart.push([i, j]);
      }
  for (let d = min; d < max; d++) if (apart.every(([i, j]) => print(i, d) !== print(j, d))) return { decimals: d, tied };
  return { decimals: max, tied };
}

/** A number with fixed decimals, a real minus sign and no "−0.000". */
export function fixed(v: number, decimals: number): string {
  const s = Math.abs(v).toFixed(decimals);
  return (v < 0 && /[1-9]/.test(s) ? MINUS : "") + s;
}

/** The same; `low`: a lower bound, which is only rounded down (format.ts, fmtLower). */
const rounded = (v: number, decimals: number, low: boolean) => (low ? fmtLower(v, { decimals }) : fixed(v, decimals));

/** Values of one quantity formatted together: the same decimals for all, enough to keep different values apart. `lower[i]`: the i-th
 * is a lower bound. */
export function fmtTogether(values: unknown[], unit?: string | null, min = 3, max = 6, lower: boolean[] = []): string[] {
  const { decimals } = distinctDecimals(values, min, max, lower);
  return values.map((v, i) => (isNum(v) ? rounded(v, decimals, !!lower[i]) + (unit ? " " + unit : "") : "not reported"));
}

/** ECAD board coordinates (the board's own frame) with axis names, one decimal count and the unit:
 * "X 61.600 · Y −42.000 · Z 0.000 mm". */
export function fmtBoardXY(v: unknown): string | null {
  if (!Array.isArray(v) || v.length < 2 || !v.every(isNum)) return null;
  const parts = fmtTogether(v.slice(0, 3), null);
  return ["X", "Y", "Z"].slice(0, parts.length).map((a, i) => `${a} ${parts[i]}`).join(" · ") + " mm";
}

/** `bound`: the value is a proven lower bound, not a measured one. */
export type Measure = { name: string; value: unknown; unit?: string | null; bound?: "lower" };
/** The numbers of a finding's margin block as evidence: what was measured, and by name and rounding apart from it what is proven. */
export function marginMeasures(margin: object | null | undefined): Measure[] {
  const bound = marginIsBound((margin ?? undefined) as Finding["margin"]);
  const at = (margin as Finding["margin"])?.proved_where, where = typeof at === "string" ? at : "";
  return Object.entries(margin ?? {}).flatMap(([name, value]): Measure[] => {
    if (!name.endsWith("_mm") || typeof value !== "number") return [];
    if (name === "proved_mm") return [{ name: `certified margin${where ? ` (${where})` : ""} ≥`, value, unit: "mm", bound: "lower" }];
    if (name === "margin_mm" && bound) return [{ name: `margin${where ? ` (${where})` : ""} ≥`, value, unit: "mm", bound: "lower" }];
    return [{ name: name.slice(0, -3), value, unit: "mm" }];
  });
}

/** Measured values and the limit, formatted so that values in the same unit share decimals and never print equal
 * unless they are equal. Units that are mm-like and given as null fall back to the name's `_mm` suffix. */
export function fmtEvidence(measured: Measure[], limit?: { value: unknown; unit?: string | null } | null) {
  const unitOf = (m: Measure) => m.unit ?? (/_mm$/.test(m.name) ? "mm" : null);
  const rows = measured.map((m) => ({ name: m.name.replace(/_mm$/, ""), value: m.value, unit: unitOf(m), low: m.bound === "lower" }));
  const all = [...rows, ...(limit ? [{ name: "limit", value: limit.value, unit: limit.unit ?? null, low: false }] : [])];
  const byUnit = new Map<string, number[]>();
  all.forEach((r, i) => {
    if (!isNum(r.value)) return;
    const k = r.unit ?? "";
    byUnit.set(k, [...(byUnit.get(k) ?? []), i]);
  });
  const text: string[] = all.map((r) => (isNum(r.value) ? "" : r.value == null ? "not reported" : String(r.value)));
  for (const [unit, idx] of byUnit) {
    const count = unit === "count";
    const f = count ? idx.map((i) => String(all[i].value)) : fmtTogether(idx.map((i) => all[i].value), null, 3, 6, idx.map((i) => all[i].low));
    idx.forEach((i, k) => (text[i] = f[k] + (unit && !count ? " " + unit : count ? "" : "")));
  }
  return {
    measured: rows.map((r, i) => ({ name: r.name, text: text[i] })),
    limit: limit ? text[all.length - 1] : null,
  };
}

// ------------------------------------------------------------------------------------------------ text

/** Lines of a finding detail, each printed once: the module's reasons, then what happened only when it says
 * something the title and the reasons do not (ECAD repeats one sentence as title, reason and explanation). */
export function detailLines(title: string, whatHappened: string | undefined, reasons: string[]): {
  reasons: string[];
  what: string | null;
} {
  const norm = (s: string) => s.replace(/\s*\([a-z_]+\)$/, "").replace(/[.\s]+$/, "").trim().toLowerCase();
  const seen = new Set<string>([norm(title)]);
  const out: string[] = [];
  for (const r of reasons) {
    const k = norm(r);
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push(r);
  }
  const w = whatHappened && !seen.has(norm(whatHappened)) ? whatHappened : null;
  return { reasons: out, what: w };
}

/** A path for display: the home folder prefix as "~" (no account name on screen). */
export function displayPath(p: string | null | undefined, home: string | null | undefined): string {
  if (!p) return "";
  if (home && home.length > 1) {
    const h = home.replace(/\/+$/, "");
    if (p === h) return "~";
    if (p.startsWith(h + "/")) return "~" + p.slice(h.length);
  }
  return p;
}

/** The home folder of the running server (set from /api/health by the store), for homePath(). */
let serverHome: string | null = null;
export function setServerHome(h: string | null | undefined): void {
  serverHome = h ?? null;
}
/** A path on screen with the server's home folder shown as "~". */
export function homePath(p: string | null | undefined): string {
  return displayPath(p, serverHome);
}

/** A path as typed: "~" stands for the server's home folder, as on screen. */
export function expandHome(p: string): string {
  return serverHome && (p === "~" || p.startsWith("~/")) ? serverHome.replace(/\/+$/, "") + p.slice(1) : p;
}

/** Checks a project holds: top-level requirements plus every operation of every procedure. */
export function checkCount(p: { requirements?: unknown[]; procedures?: { operations?: unknown[] }[] } | null) {
  if (!p) return 0;
  return (p.requirements?.length ?? 0) + (p.procedures ?? []).reduce((n, x) => n + (x.operations?.length ?? 0), 0);
}

// ------------------------------------------------------------------------------------------------ section axis

export type Axis = 0 | 1 | 2;
export const AXIS_NAMES = ["X", "Y", "Z"] as const;
type Box = readonly number[]; // [minx, miny, minz, maxx, maxy, maxz]

/** The section plane's normal for a located finding, from the located geometry (never a fixed Y):
 * - two recorded points (a witness pair): the plane must contain the gap, so its normal is the axis along which the
 *   pair differs least, excluding the axis along which it differs most;
 * - two or more located solids: the axis that separates their boxes most is kept in the plane; of the other two,
 *   the normal is the one across which the located parts are thinnest (the cut shows their broad profile);
 * - one solid: across its thinnest extent;
 * - nothing located: Z (a plan section). */
export function sectionAxis(points: Vec3[] = [], boxes: Box[] = []): Axis {
  const ext = (b: Box[]) => {
    const lo = [0, 1, 2].map((i) => Math.min(...b.map((x) => x[i])));
    const hi = [0, 1, 2].map((i) => Math.max(...b.map((x) => x[i + 3])));
    return [0, 1, 2].map((i) => hi[i] - lo[i]);
  };
  const good = boxes.filter((b) => Array.isArray(b) && b.length === 6 && b.every(isNum));
  const pick = (exclude: number | null, score: (i: number) => number): Axis => {
    let best: Axis = 2;
    let val = Infinity;
    for (const i of [2, 1, 0] as Axis[]) {
      if (i === exclude) continue;
      const s = score(i);
      if (s < val - 1e-9) {
        val = s;
        best = i;
      }
    }
    return best;
  };
  const pts = points.filter((p) => Array.isArray(p) && p.length === 3 && p.every(isNum));
  if (pts.length >= 2) {
    const d = [0, 1, 2].map((i) => Math.abs(pts[1][i] - pts[0][i]));
    if (Math.max(...d) > 1e-9) {
      const along = d.indexOf(Math.max(...d));
      const e = good.length ? ext(good) : [1, 1, 1];
      return pick(along, (i) => d[i] * 1e6 + e[i]);
    }
  }
  if (good.length >= 2) {
    const [a, b] = good;
    const gap = [0, 1, 2].map((i) => Math.max(b[i] - a[i + 3], a[i] - b[i + 3]));
    const along = gap.indexOf(Math.max(...gap));
    const e = ext(good);
    return pick(along, (i) => e[i]);
  }
  if (good.length === 1) {
    const e = ext(good);
    return pick(null, (i) => e[i]);
  }
  return 2;
}

// ------------------------------------------------------------------------------------------------ connection

export type Connection = "ok" | "lost" | "restarted";
export type HealthProbe = { ok: true; startedAt: number } | { ok: false; code: string };
/** The connection after a health probe. A different start time, or a rejected session token, means the server was
 * restarted: the page must reload (a new launch has a new token) and every verdict must be re-established. */
export function nextConnection(prevStartedAt: number | null, probe: HealthProbe): Connection {
  if (probe.ok) return prevStartedAt != null && probe.startedAt !== prevStartedAt ? "restarted" : "ok";
  return probe.code === "bad_token" || probe.code === "http_403" ? "restarted" : "lost";
}

// ------------------------------------------------------------------------------------------------ preflight

export type Destination = {
  ok: boolean;
  out: string;
  folder: string;
  folder_exists: boolean;
  will_create: string[];
  writable: boolean;
  reasons: { code: string; message: string }[];
};
/** One line for the destination of a run, as the server judged it. */
export function destinationText(d: Destination | null | undefined, error?: string | null): {
  ok: boolean | null;
  text: string;
} {
  if (error) return { ok: false, text: "Destination not checked: " + error };
  if (!d) return { ok: null, text: "Checking the results folder…" };
  if (!d.ok) return { ok: false, text: d.reasons.map((r) => r.message).join(" ") || "Destination refused" };
  if (!d.folder_exists) return { ok: true, text: "Results folder will be created · writable" };
  return { ok: true, text: "Results folder exists · writable" };
}

// ------------------------------------------------------------------------------------------------ geometry binding (rc2)

type BindFile = { slot: number; path: string; sha256?: string | null };
type BindInput = { slot: number; file?: string | null; sha256?: string | null };
/** Statuses of results produced elsewhere (shipped examples, other machines): they record another machine's paths, so
 * their geometry is bound by digest per slot only, and that is said. Every other result is bound by slot, path AND
 * digest. */
export const FOREIGN_PATH_STATUSES = ["imported", "altered", "foreign_project", "unbound", "malformed"];
export type Binding = { ok: boolean; reason: string | null; byDigestOnly?: boolean };
/** Is the loaded model exactly the geometry the selected result (or project) was computed on? Every slot of the
 * result must be loaded, with the same file digest, and (strict) from the same path; no extra slot may be loaded.
 * A same-path file whose bytes changed (an in-place replacement) fails on the digest. */
export function geometryBinding(
  model: { model_id?: string; files: BindFile[] } | null | undefined,
  inputs: BindInput[] | null | undefined,
  strictPaths = true,
): Binding {
  if (!model) return { ok: false, reason: "No model is loaded." };
  const ins = [...(inputs ?? [])].sort((a, b) => a.slot - b.slot);
  if (!ins.length) return { ok: false, reason: "The result names no input file, so its geometry is unknown." };
  let pathsDiffer = false;
  for (const i of ins) {
    const f = model.files.find((x) => x.slot === i.slot);
    if (!f) return { ok: false, reason: `Input slot ${i.slot} of the result is not loaded.` };
    if (!i.sha256 || !f.sha256)
      return { ok: false, reason: `Slot ${i.slot}: no file digest to compare, so the geometry cannot be confirmed.` };
    if (i.sha256 !== f.sha256)
      return {
        ok: false,
        reason:
          `Slot ${i.slot}: the loaded geometry (${f.sha256.slice(0, 8)}…) is not this result's input ` +
          `(${i.sha256.slice(0, 8)}…). Reload the model from disk, or open the matching file.`,
      };
    if ((i.file ?? "") !== f.path) {
      if (strictPaths) return { ok: false, reason: `Slot ${i.slot}: the loaded file is not the result's input path.` };
      pathsDiffer = true;
    }
  }
  if (model.files.some((f) => !ins.some((i) => i.slot === f.slot)))
    return { ok: false, reason: "The loaded model has a slot the result does not name." };
  return pathsDiffer ? { ok: true, reason: null, byDigestOnly: true } : { ok: true, reason: null };
}

/** May a reply be applied? Only when the model, result, motion and pose it was asked for are still the ones shown. */
export type Ask = { modelId: string | null | undefined; doc: string | null | undefined; motion?: string | null; value?: number | null };
export function sameAsk(asked: Ask, now: Ask): boolean {
  return (
    !!asked.modelId &&
    asked.modelId === now.modelId &&
    asked.doc === now.doc &&
    (asked.motion ?? null) === (now.motion ?? null) &&
    (asked.value ?? null) === (now.value ?? null)
  );
}

/** rc2: re-render every `ms` so an ageing confirmation is re-judged on screen. The answer is always the present time, also when something else drew the page again: the time of the last tick
 * can lie before a confirmation that has just come, and one that is not yet there does not count (freshness). */
export function useNow(ms = 2000): number {
  const [, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), ms);
    return () => clearInterval(id);
  }, [ms]);
  return Date.now();
}

/** A claim confirmed longer ago than this is not shown as an unqualified live CURRENT. */
export const FRESH_MS = 15000;
let freshMs = FRESH_MS;
/** How long the server lets a confirmation count (`fresh_for_s` of a claim): it can shorten the time, never lengthen it. */
export function setFreshFor(seconds: number | undefined): void {
  freshMs = typeof seconds === "number" && seconds >= 0 ? Math.min(FRESH_MS, seconds * 1000) : FRESH_MS;
}
/** `checkedSteady`, `steady`: the same moments on the page's own clock (performance.now), which nobody can set. The confirmation counts by both: a clock on the wall that is set
 * back does not make it younger, and one that stands still while the computer sleeps does not, either. Before its own beginning no confirmation counts (audit of rc3). */
export function freshness(status: string | undefined, checkedAt: number | undefined, now: number, checkedSteady?: number, steady = performance.now()): "live" | "unconfirmed" | "not-current" {
  if (status !== "current") return "not-current";
  const age = checkedAt == null || now < checkedAt ? Infinity : Math.max(now - checkedAt, checkedSteady == null ? 0 : steady - checkedSteady);
  return age <= freshMs ? "live" : "unconfirmed";
}

/** Phase 16 (review rc3 W2): the reports' UTC format, "YYYY-MM-DD HH:MM:SSZ". */
export function utcStamp(ms: number): string {
  return new Date(ms).toISOString().replace("T", " ").replace(/\.\d+Z$/, "Z");
}

/** Phase 16 (review rc3 W2): the live view's dated wording. "verified current at <time> by this Workbench" only while
 * the server confirmed the claim within FRESH_MS on a working connection; a lost connection, an unconfirmed claim or a
 * failed refresh reads "not re-verified since <time of the last confirmation>"; null when the result is simply not
 * current (its own label and reasons say why). */
export function liveWording(
  status: string | undefined,
  checkedAt: number | undefined,
  verifiedAt: number | undefined,
  connection: string,
  now: number,
  checkedSteady?: number,
): string | null {
  const since = () =>
    verifiedAt != null ? `not re-verified since ${utcStamp(verifiedAt)}` : "not verified current by this Workbench yet";
  if (connection !== "ok") return since();
  if (status === "unavailable") return since();
  if (status !== "current") return null;
  return freshness(status, checkedAt, now, checkedSteady) === "live" && checkedAt != null
    ? `verified current at ${utcStamp(checkedAt)} by this Workbench`
    : since();
}

// ------------------------------------------------------------------------------------------------ display filters (rc2)

/** Text on screen with every occurrence of the server's home folder shown as "~" (QA F8). Display only: requests and
 * stored paths keep the real path. */
export function homeText(text: string | null | undefined): string {
  if (!text) return text ?? "";
  if (!serverHome || serverHome.length < 2) return text;
  const h = serverHome.replace(/\/+$/, "");
  return text.split(h + "/").join("~/").replace(new RegExp(h.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?=$|[\\s\"'])", "g"), "~");
}

/** A path as it can be typed into a shell: quoted only where it has to be, and "~/" always outside of the quotes, where the shell knows it. */
export function shellPath(path: string): string {
  const p = homeText(path), head = p.startsWith("~/") ? "~/" : "", rest = p.slice(head.length);
  return /^[\w@%+=:,./-]+$/.test(rest) ? p : `${head}'${rest.replace(/'/g, "'\\''")}'`;
}

/** The preview never claims a verified fix (contract B; QA F10): checker wording such as "1 verified fix(es)" or
 * "VERIFIED FIX gap" is displayed as "fix as recorded (preview: not verified)". Negations ("no verified fix", "not a
 * verified fix") are kept: they claim nothing. */
/** The name of a project for people. The scan writes the checks that were taken over into a file "NAME.confirmed.toml"; "confirmed" beside a PASS would read as
 * an approval. */
export const projectName = (p: { name?: string | null; path: string }): string => {
  const n = p.name || (p.path.split("/").pop() ?? "").replace(/\.toml$/i, "");
  return /\.confirmed\.toml$/i.test(p.path) ? `${n.replace(/\.confirmed$/i, "")} (checks from the scan)` : n;
};
/** What such a project leaves out: the checks of the project beside it. */
export const leftOutNote = (path: string | undefined): string | null =>
  path && /\.confirmed\.toml$/i.test(path) ? `This project holds only the checks that you took over from the scan. Those of ${(path.split("/").pop() ?? "").replace(/\.confirmed\.toml$/i, ".toml")} are not in it.` : null;

export const RECORDED_FIX = "fail to pass, as recorded (preview: not verified)";
const VERIFIED_FIX = /(\b(?:no|not a|never a|never credits a)\s+)?(?:verified|recorded|credited|confirmed|proven|proved)[ _-]?fix(?:\(es\)|es)?/gi;
const FIX_RECORDED = /\bfix(?:\(es\)|es)? as recorded(?: \((?:preview: )?not verified\))?/gi;
/** Sentences that affirm a binding, a proof or a credit for a comparison (audit of rc2, W1): the program confirms none of it. */
const CLAIM = /(?<!\b(?:no|not a|without a) )confirmed binding|binding(?: is| was)? confirmed|required proof|\b(?:nominal|tolerance)_proved\b|every applicable tolerance applied|after_proof|(?<!\b(?:not|never|nothing is) )\bcredited\b|\b(?:repair|fix)(?:ed|\(es\)|es)?(?: is| was)? (?:confirmed|proven|proved)\b/i;
export const LEFT_OUT = "(left out: a statement about a repair; this program confirms none)";
const FIX_VERIFIED = /\bfix(?:\(es\)|es)?(?: *: *| )verified\b/gi;
export function asRecordedText(text: string): string {
  const said = !CLAIM.test(text) ? text : text.split("\n").map((l) => (CLAIM.test(l) ? l.split(/(?<=[.;]) +/).map((x) => (CLAIM.test(x) ? LEFT_OUT : x)).filter((x, i, a) => x !== a[i - 1]).join(" ") : l)).join("\n");
  return said.replace(FIX_VERIFIED, RECORDED_FIX).replace(FIX_RECORDED, RECORDED_FIX).replace(VERIFIED_FIX, (m, neg) => (neg ? m : RECORDED_FIX));
}
/** Keys whose values are identifiers or machine words, never displayed prose: left exactly as recorded. */
const KEEP_KEYS = new Set(["path", "file", "sha256", "code", "id", "kind", "resolution", "resolution_kind", "json_path",
  "verdict", "overall", "nominal", "tolerance", "procedures", "motion_id", "finding_id", "schema", "status", "key", "requirement", "operation", "slot", "role", "aspect"]);
/** A loaded document as the page may show it: its comparison reduced to the fields that the page speaks about (compared.ts), its other prose filtered by
 * asRecordedText (identifiers untouched). Every document comes in here (claims.ts, loadSnapshot). */
export function asRecordedDoc<T>(doc: T): T {
  const walk = (v: unknown, key: string | null): unknown => {
    if (typeof v === "string") return key && KEEP_KEYS.has(key) ? v : asRecordedText(v);
    if (Array.isArray(v)) return key && KEEP_KEYS.has(key) ? v : v.map((x) => walk(x, null));
    if (v && typeof v === "object") {
      const out: Record<string, unknown> = {};
      for (const [k, x] of Object.entries(v as Record<string, unknown>)) out[k] = k === "comparison" && x && typeof x === "object" ? plainComparison(x) : walk(x, k);
      return out;
    }
    return v;
  };
  return walk(doc, null) as T;
}

// ------------------------------------------------------------------------------------------------ badge bindings (rc3)

const base = (p: string) => p.replace(/\/+$/, "").split("/").pop() ?? p;
export type BadgeBinding = { forText: string; viewing: string; tag: string; tip: string };
/** rc3 (review rc2 P2): the verdict badge belongs to the selected result; the viewer may show other geometry (another
 * STEP, an ECAD enclosure, a revision). When it does, both bindings are shown next to the badge: "for <result>" and
 * "viewing <model>: not this result's geometry", with a tag that stays visible when the names are truncated. Null
 * when the viewer shows the result's own geometry, or no model is loaded. */
export function badgeBinding(
  model: { files: string[] } | null | undefined,
  bound: boolean,
  result: { path: string; project?: string | null } | null | undefined,
): BadgeBinding | null {
  if (!model || !model.files.length || !result || bound) return null;
  const res = base(result.path);
  const forText = result.project ? `for ${result.project} · ${res}` : `for ${res}`;
  const viewing = `viewing ${model.files.map(base).join(" + ")}`;
  return {
    forText,
    viewing,
    tag: "other geometry",
    tip: `The verdict is ${forText.slice(4)}.\nThe viewer shows ${model.files.map(base).join(" + ")}: not this result's geometry.\nSelect the result's finding (or reopen it) to show its own geometry.`,
  };
}
