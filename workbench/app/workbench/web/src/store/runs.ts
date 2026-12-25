/** Whose run is it, and what became of it? A run of the checker belongs to the project that its request names. The page of another project shows its own state, names
 * such a run with its project, and lets it be cancelled only where it says whose it is. A run whose server ended has no end of its own: the page remembers the runs
 * that it started or saw going on, for this tab. When a server answers that does not know one, the run is lost if its result was never written; if it was, the run has
 * finished unseen, and its result is offered. */
import type { Job } from "../contract";
import { basename } from "../format";

type State = { jobs: Job[]; project: { path: string } | null };
export const unfinished = (j: Pick<Job, "state">): boolean => j.state === "queued" || j.state === "running";
/** The project that a job names. A trial names its own; a comparison names two results and no project. */
export const projectOf = (j: Pick<Job, "request">): string | null =>
  j.request && "project" in j.request && typeof j.request.project === "string" ? j.request.project : null;
/** A project as its file is called, without the ending: "G13_plates". */
export const projectWord = (path: string): string => basename(path).replace(/\.toml$/i, "");
export const runName = (j: Pick<Job, "request">): string | null => (projectOf(j) ? projectWord(projectOf(j)!) : null);

const goesOn = (j: Job) => j.kind === "project_check" && unfinished(j);
/** The unfinished check of the open project. */
export const ownRun = (s: State): Job | undefined => (s.project ? s.jobs.find((j) => goesOn(j) && projectOf(j) === s.project!.path) : undefined);
const isOther = (s: State) => (j: Job) => goesOn(j) && (!s.project || projectOf(j) !== s.project.path);
/** The first unfinished check of a project that is not open, and how many there are. */
export const otherRun = (s: State): Job | undefined => s.jobs.find(isOther(s));
export const unfinishedOthers = (s: State): number => s.jobs.filter(isOther(s)).length;

// ---- the runs that this tab saw going on. Kept over a reload: a restarted server makes the page load again
const KEY = "mc.runs.v1";
export interface SeenRun { id: string; project: string; result: string | null; end?: "lost" | "finished" }
let seen: SeenRun[] | null = null;

function read(): SeenRun[] {
  if (seen) return seen;
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) ?? "[]") as unknown;
    seen = Array.isArray(kept) ? kept.filter((r): r is SeenRun => !!r && typeof (r as SeenRun).id === "string" && typeof (r as SeenRun).project === "string") : [];
  } catch {
    seen = [];
  }
  return seen;
}
function write(next: SeenRun[]): void {
  seen = next;
  try {
    if (next.length) sessionStorage.setItem(KEY, JSON.stringify(next));
    else sessionStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: a run is then remembered until the page is loaded again */
  }
}

const seenRun = (j: Job): SeenRun => ({ id: j.id, project: projectOf(j)!, result: j.outputs?.result ?? null });
/** A run was accepted. It is remembered at once: its server can end before the list is asked for the first time. */
export function rememberRun(j: Job): void {
  if (goesOn(j) && projectOf(j)) write([...read().filter((r) => r.id !== j.id), seenRun(j)]);
}
/** The runs known now, to be taken before the list is asked for: a list says nothing about a run that was started after the question. */
export const knownRuns = (): ReadonlySet<string> => new Set(read().map((r) => r.id));
/** The list of a server that answers, and the runs known when it was asked for. Remembers what goes on, forgets what ended, and returns the runs that this server
 * does not know. */
export function missingRuns(jobs: Job[], known: ReadonlySet<string>): SeenRun[] {
  const here = new Set(jobs.map((j) => j.id));
  const kept = read().filter((r) => !here.has(r.id));
  write([...kept, ...jobs.filter((j) => goesOn(j) && projectOf(j)).map(seenRun)]);
  return kept.filter((r) => !r.end && known.has(r.id));
}
/** What became clear about a run that the server did not know. */
export function settleRun(id: string, end: "lost" | "finished"): void {
  write(read().map((r) => (r.id !== id ? r : { ...r, end })));
}
/** The runs whose end nobody saw and that nobody has put away yet, one of each project. */
export function endedRuns(): SeenRun[] {
  const ended = read().filter((r) => r.end);
  return ended.filter((r, i) => ended.findIndex((x) => x.project === r.project) === i);
}
/** Read, opened, or run again: there is nothing more to say of the project's last run. */
export function putAway(project: string): void {
  write(read().filter((r) => !(r.end && r.project === project)));
}
/** For tests: as in a tab that has just been opened. */
export function forgetRuns(): void {
  seen = null;
}
