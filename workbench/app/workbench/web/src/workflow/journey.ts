/** Phase 18 (first run): the small decisions that lead a user from an opened file to the finding: which finding to open after
 * a run, the words for a running check, what to do about an error, and what of a page survives a reload. Pure functions
 * (tested in journey.test.ts); nothing here decides or changes a verdict. */
import type { Finding, SolidMesh } from "../contract";
import { isOptional } from "../store/logic";
import type { Axis } from "./product";

/** The finding to open when a check has finished: the first one that did not pass, the most severe verdict first, a single
 * check or operation before the procedure that only sums it up. A step that is not required decides nothing and is not opened by itself. null: every other finding passed (or there is none). */
export function firstToOpen(findings: readonly Finding[]): Finding | null {
  const rank = (v: string) => ["ERROR", "FAIL", "INCONCLUSIVE"].indexOf(v);
  const sums = (f: Finding) => (f.kind === "procedure" || f.aspect === "procedure" ? 1 : 0);
  return (
    findings
      .filter((f) => rank(f.verdict) >= 0 && !isOptional(f))
      .map((f, i) => ({ f, i }))
      .sort((a, b) => rank(a.f.verdict) - rank(b.f.verdict) || sums(a.f) - sums(b.f) || a.i - b.i)[0]?.f ?? null
  );
}

/** What a running check does now, in words, from the last line of its log. The log itself stays as it is in the Jobs tab. */
export function stageText(line?: string | null): string {
  const p = (line ?? "").trim();
  if (!p || p.startsWith("$")) return "Starting the checker";
  if (/^# the checker writes its result/.test(p)) return "Starting the checker";
  if (/^loading \d+ input/.test(p)) return "Loading the STEP files";
  if (/^# the checker is done/.test(p)) return "Second run: proving the distances of curved parts";
  if (/^# second run/.test(p)) return "Writing the result";
  const check = /^\[([^\]]+)\]/.exec(p);
  if (check) return `Checking ${check[1]}`;
  return "";
}

/** An error of the server for a person: what happened, once and without its code, and what to do about it. The server's own
 * text goes to the Log. An error that is not known here is shown as the server says it, without advice. */
export function explain(message: string, code?: string): { what: string; todo: string | null } {
  // "cannot load A: A holds no shape" names the file twice
  const twice = /^cannot load (.+?): \1 (.+)$/s.exec(message);
  const what = (twice ? `the file ${twice[2]}` : message.replace(/^cannot load .+?: (?=it )/s, "")).trim();
  if (/\bexport (the|every|these|that)\b/i.test(what)) return { what, todo: null }; // the message already says what to do
  const known: [RegExp, string][] = [
    [/no shape at all|no solid|not (a|readable as) STEP|cannot read STEP|STEP import failed/i, "Export the assembly from your CAD tool again as STEP (AP214 or AP242) with solid bodies, and open that file."],
    [/(file|it) is empty|has 0 bytes/i, "Export the assembly from your CAD tool again as STEP, wait until it has finished writing, and open that file. If the file came by mail or download, get it once more."],
    [/not complete|cut off|END-ISO-10303-21/i, "Copy or download the file again, or export it again from your CAD tool and wait until it has finished writing. Then open that file."],
    [/changed while it was loaded/i, "Wait until your CAD tool has finished writing the file, then open it again."],
    [/no such file/i, "The file was moved, renamed or deleted. Choose it again with Open."],
    [/hidden folders? (is|are) not served/i, "Move the file to a folder whose path has no name that starts with a dot, and open it there."],
    [/not writable|cannot write|permission denied/i, "Choose a folder that you can write to."],
    [/exists already|already exists/i, "Choose another name or folder."],
  ];
  const hit = known.find(([re]) => re.test(message));
  if (hit) return { what, todo: hit[1] };
  if (code === "network") return { what, todo: "If you stopped the Workbench, start it again; this page reconnects by itself." };
  if (code === "too_large") return { what, todo: "Open the file from its folder with Open instead of dropping it." };
  return { what, todo: null };
}

/** An optional module that cannot run: how to get it back (null: the reason is not a known one and is shown as it is), and what works
 * without it. `reason` is the server's. */
export function moduleRemedy(name: "autoscan" | "ecad" | "printability", reason: string): { todo: string | null; rest: string } {
  const title = { autoscan: "AutoScan", ecad: "ECAD", printability: "Printability" }[name];
  const again = "Unzip the whole Workbench again and start that copy.";
  return {
    // the reasons of workbench/server/modules/base.py
    todo: /MC_MODULES_ROOT is not set|no module pin file|module source .* does not exist|the pin file (cannot|lists no)/.test(reason)
      ? `The files of ${title} are not in this Workbench folder (modules/baseline and MODULES_PIN.sha256 belong next to app). ${again}`
      : /module source differs from the pin|symlinks in the module tree/.test(reason)
        ? `The files of ${title} are not those of this release. ${again}`
        : null,
    rest: "Opening, measuring, requirements and checks work without it.",
  };
}

/** The open requirement form as it is kept for this tab (sessionStorage), so that a reload does not lose it. */
export interface KeptDraft {
  project: string;
  /** SHA-256 of the project file the form was opened on */
  sha256: string;
  /** the check in that file (authoring/belongs.ts); not in a draft that an earlier version kept */
  was?: string | null;
  replace: string | null;
  spec: unknown;
  id: string;
}
/** May a kept form be opened again? Only for its own project, and only if the check it replaces is still there. "changed" means
 * that the project file was written to since: the values are the user's, but have to be looked at again. */
export function draftState(d: KeptDraft | null, doc: { path: string; sha256: string; checks: { ref: string }[] } | null) {
  if (!d || !doc || d.project !== doc.path || !d.spec || typeof d.spec !== "object") return "none" as const;
  if (d.replace !== null && !doc.checks.some((c) => c.ref === d.replace)) return "gone" as const;
  return d.sha256 === doc.sha256 ? ("same" as const) : ("changed" as const);
}

/** The values of a proposed requirement as lines to read before confirming it ("minimum clearance 0.3 mm, from profile:screening").
 * Every one of them is the module's proposal, not a requirement yet. */
export function proposalValues(p: { id: string; fields?: unknown }): { name: string; value: string; source: string }[] {
  if (!p.fields || typeof p.fields !== "object") return [];
  return Object.entries(p.fields as Record<string, { value?: unknown; unit?: unknown; source?: unknown } | null>).flatMap(([key, f]) => {
    if (!f || typeof f !== "object" || f.value === undefined || f.value === null) return [];
    const num = (x: unknown) => (typeof x === "number" ? String(x === 0 ? 0 : x) : String(x)); // -0 is 0
    const value = Array.isArray(f.value) ? `[${f.value.map(num).join(", ")}]` : typeof f.value === "object" ? JSON.stringify(f.value) : num(f.value);
    const unit = typeof f.unit === "string" && f.unit !== "unit vector" ? ` ${f.unit}` : "";
    const name = key.replace(/_(mm|deg)$/, "").replace(/^min_/, "minimum ").replace(/^max_/, "maximum ").replaceAll("_", " ");
    return [{ name, value: value + unit, source: typeof f.source === "string" ? f.source : "" }];
  });
}

/** The sample a first-time user is sent to: the one that is made for it, else the first with a project to check. */
export function startSample<T extends { id: string; kind?: string; files: { project?: string | null } }>(samples: readonly T[] | null): T | null {
  const s = samples ?? [];
  return s.find((x) => x.id === "cartridge" && x.files.project) ?? s.find((x) => x.files.project && x.kind !== "stacks") ?? null;
}

/** Phase 18: of the located parts all but the one with the largest box: they are drawn solid, that one see-through. */
export function innerParts(solids: string[], info: { solids: { key: string; bbox_mm?: number[] }[] } | null | undefined): string[] {
  const size = (k: string) => {
    const b = info?.solids.find((s) => s.key === k)?.bbox_mm;
    return b ? (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2]) : 0;
  };
  if (solids.length < 2) return solids;
  const largest = solids.reduce((a, b) => (size(b) > size(a) ? b : a));
  return solids.filter((k) => k !== largest);
}

/** The extent [min xyz, max xyz] of some faces of a display mesh; null when there are none. */
export function facesExtent(mesh: Pick<SolidMesh, "positions" | "indices" | "faces"> | undefined, faceIndexes: number[]): number[] | null {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const f of mesh?.faces ?? []) {
    if (!faceIndexes.includes(f.face_index)) continue;
    for (let i = f.start; i < f.start + f.count; i++)
      for (let k = 0; k < 3; k++) {
        const v = mesh!.positions[3 * mesh!.indices[i] + k];
        if (v < lo[k]) lo[k] = v;
        if (v > hi[k]) hi[k] = v;
      }
  }
  return hi[0] >= lo[0] ? [...lo, ...hi] : null;
}

/** The cut through a located point that shows the located parts. The closest point of two parts often lies at the end of one of
 * them: a plane exactly there touches the part and does not cut it. So the plane goes `INTO` mm into the stretch that the parts
 * share along the normal, when the point is within that distance of it, and the preferred normal gives way to one along which they
 * share a stretch at the point. `parts`: the extents of the located faces (or solids). Display only. */
const INTO = 0.02;
export function cutThrough(at: readonly number[], prefer: Axis, parts: readonly (readonly number[])[], fixed: Axis | null = null): { axis: Axis; offset: number } {
  const into = (a: Axis, which: readonly (readonly number[])[]) => {
    const lo = Math.max(...which.map((p) => p[a])), hi = Math.min(...which.map((p) => p[a + 3]));
    if (!which.length || !(hi - lo > 2 * INTO)) return null;
    const offset = Math.min(hi - INTO, Math.max(lo + INTO, at[a]));
    return Math.abs(offset - at[a]) <= INTO + 1e-3 ? offset : null;
  };
  const axes = fixed !== null ? [fixed] : [prefer, ...([0, 1, 2] as Axis[]).filter((a) => a !== prefer)];
  for (const axis of axes) {
    const offset = into(axis, parts);
    if (offset !== null) return { axis, offset };
  }
  const axis = axes[0];
  for (const p of parts) {
    const offset = into(axis, [p]); // not both: then at least one of them
    if (offset !== null) return { axis, offset };
  }
  return { axis, offset: at[axis] };
}
