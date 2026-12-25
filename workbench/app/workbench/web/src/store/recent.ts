/** The list of what was opened lately. Every run opens its result, so that a morning's work was ten equal lines and no project any more. The results of one design in
 * one folder are one line, the newest; the older ones are in that folder and among the results of the project. */
import { basename, dirname } from "../format";
import type { RecentItem } from "./store";

/** What makes two entries the same line. A result without a known design stands for itself. */
function lineOf(r: RecentItem): string {
  const design = r.kind === "result" ? r.label?.split(": ")[0] : null;
  return design ? `${dirname(r.path)}\n${design}` : r.path;
}
/** The newest of each line, in the order of the list; a file that is gone gives way to one that is there. */
export function tidyRecent(items: RecentItem[]): RecentItem[] {
  const lines = new Map<string, RecentItem>();
  for (const r of items) {
    const key = lineOf(r), has = lines.get(key);
    if (!has || (has.exists === false && r.exists !== false)) lines.set(key, r);
  }
  return [...lines.values()];
}
/** "Newest result of G13_plates": a project keeps its results in the folder "results" beside its file. Null where the path does not say it. */
export function placeOf(r: RecentItem): string | null {
  const folder = dirname(r.path);
  return r.kind === "result" && r.label && basename(folder) === "results" ? `Newest result of ${basename(dirname(folder))}` : null;
}
