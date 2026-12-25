/** Phase 19 (second cold user, 3 to 5): how the result on screen stands to the file that the project holds. A trial with another file is a full, fresh calculation of
 * that file. It has no guaranteed values until the file belongs to the project; that rule is the server's and nothing here changes it. These are the words, the
 * way to take the file over, and the result it is compared with. Pure (tested in trial.test.ts). */
import type { Delivery, EvidenceDoc, ProjectSummary } from "../contract";
import { basename } from "../format";
import { projectName } from "./product";

type Doc = Pick<EvidenceDoc, "inputs" | "source" | "project">;
type Project = Pick<ProjectSummary, "path" | "inputs" | "input_sha256">;
export interface Relation {
  /** own: it checked the project's file. trial: it checked another one. taken: it checked, from another folder, the very file that the project holds now */
  kind: "own" | "trial" | "taken";
  role: string;
  /** the file that was checked, as a path */
  file: string;
  checked: string;
  holds: string;
}
const norm = (p: string) => p.replace(/^\/private(?=\/(tmp|var)\/)/, "");

/** Null: no project, or a result of another project, or one that names no file. */
export function relation(doc: Doc | null, project: Project | null): Relation | null {
  if (!doc || !project?.inputs.length || !doc.inputs?.length) return null;
  if (doc.project?.file && norm(doc.project.file) !== norm(project.path)) return null;
  let kind: Relation["kind"] = "own", at = 0;
  project.inputs.forEach((p, i) => {
    const d = doc.inputs.find((x) => x.role === p.role) ?? doc.inputs[i];
    if (!d || !d.file || !p.file || norm(d.file) === norm(p.file)) return;
    // the bytes say whether it is the same file; a name does not (a supplier may send every delivery under one name)
    const now = project.input_sha256?.[p.role], same = !!d.sha256 && !!now && d.sha256 === now;
    if (!same && kind !== "trial") [kind, at] = ["trial", i];
    else if (same && kind === "own") [kind, at] = ["taken", i];
  });
  const p = project.inputs[at], d = doc.inputs.find((x) => x.role === p.role) ?? doc.inputs[at];
  return { kind, role: p.role, file: d?.file ?? "", checked: basename(d?.file ?? ""), holds: basename(p.file ?? "") };
}

/** Whose requirements a result was checked against: those of the project that it names, never of the one that happens to be open (audit of rc2, W3; a project folder that
 * was moved or copied opens beside results of its former place). One project is one project file: the same path, or the same bytes in another place (`moved`), as the
 * server's reports have it. `other`: it is not the open one. */
export function requirementsOf(doc: Pick<EvidenceDoc, "project">, open: { path: string; sha256?: string | null } | null): { name: string | null; other: boolean; moved: boolean } {
  const file = doc.project?.file, name = doc.project?.name || (file ? basename(file).replace(/\.toml$/i, "") : "");
  const here = !!open && !!file && norm(file) === norm(open.path), moved = !!open && !here && !!doc.project?.sha256 && doc.project.sha256 === open.sha256;
  return { name: name ? projectName({ name, path: file ?? "" }) : null, other: !!open && !here && !moved, moved };
}

/** When a run was made, from the name that every run gives its result ("20261224T145440105Z-..."): "today 06:54", "Dec 23, 18:02"; null when the name does not say it. */
export function ranAt(doc: Pick<EvidenceDoc, "source">, now = new Date()): string | null {
  const m = /^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)/.exec(basename(doc.source.path));
  if (!m) return null;
  const t = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]));
  if (Number.isNaN(t.getTime())) return null;
  const two = (n: number) => String(n).padStart(2, "0"), time = `${two(t.getHours())}:${two(t.getMinutes())}`;
  if (t.toDateString() === now.toDateString()) return `today ${time}`;
  const day = `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][t.getMonth()]} ${t.getDate()}`;
  return `${day}${t.getFullYear() === now.getFullYear() ? "" : `, ${t.getFullYear()}`}, ${time}`;
}

/** Why a trial shows no guaranteed value, where the server would give its reasons for a file that is not the project's. */
export const TRIAL_WHY = "A trial: guaranteed values come when this is the project's file";
/** The reason for either standing, in few words. A file that the project holds is never spoken of as one that it does not hold. */
export const whyNone = (as: Standing): string | null => (as === "trial" ? TRIAL_WHY : as === "taken" ? "The project holds this very file now: run the checks for guaranteed values" : null);
export const TAKE_OVER = "Make it the project's file and run";
/** What a trial is, in three sentences; what a result is whose file was taken over meanwhile. Null for every other result. */
export function trialText(r: Relation | null, as: Standing, doc: Pick<EvidenceDoc, "source">, now?: Date): string | null {
  if (!r || !as) return null;
  const when = ranAt(doc, now);
  if (as === "taken") return `${r.checked}${when ? `, calculated ${when},` : ""} has the same contents as the project's file. Run the checks for guaranteed values.`;
  const same = r.checked === r.holds;
  return `Trial with ${r.checked}${same ? " from another folder" : ""}, calculated${when ? ` ${when}` : ""}. The project holds ${same ? "another file of that name" : r.holds}. Guaranteed values come when you make it the project's file.`;
}

/** A trial (the run was given another file than the project's), or a file that was tried and has been taken over since. An earlier result of a file that the
 * project held itself is neither. `status`: the server's word for the result ("revision": it was given another file). */
export type Standing = "trial" | "taken" | null;
export const standing = (r: Relation | null, status: string | null | undefined): Standing => (r && status === "revision" && r.kind !== "own" ? r.kind : null);

/** The newest of these runs that checked other contents than `sha`: what a run is compared with. Never a file with itself. `list`: the newest first. */
export function lastOfAnother(list: Delivery[], role: string, sha: string | null | undefined): Delivery | null {
  if (!sha) return null;
  const of = (d: Delivery) => (d.files.find((x) => x.role === role) ?? d.files[0])?.sha256;
  return list.find((d) => { const s = of(d); return !!s && s !== sha; }) ?? null;
}
/** What opens with a project: the newest run of the file that it holds now, and the trial with another file that was made after it, if there is one. Null: none. A result of another project that
 * lies in the same folder is not one of this project (`claims`: what the server says of each file; `place` null: it is not this project that was moved, either). */
export function opensWith(all: string[], list: Delivery[], claims: Record<string, { status?: string; place?: string | null } | undefined> = {}): { first: string | null; later: Delivery | null } {
  const of = (p: string) => list.find((d) => d.result === p);
  const listed = all.filter((p) => !(claims[p]?.status === "foreign_project" && claims[p]!.place === null));
  const first = listed.find((p) => of(p)?.as_now) ?? listed[0] ?? null;
  const at = list.findIndex((d) => d.result === first), late = list.findIndex((d) => d.trial && !d.as_now);
  return { first, later: late >= 0 && at >= 0 && late < at ? list[late] : null };
}
