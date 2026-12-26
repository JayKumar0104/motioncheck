/** An open form belongs to one project, and to the check as it stood in that project's file when the form was opened (browser review of rc4, N0: the form of one
 * project stayed open beside another one, whose check has the same name, and was saved into it). Everything that replaces the open project goes through `afterChange`. */
import type { AuthoringDoc, Spec } from "./types";

export interface Belongs {
  /** every opened form has its own number: what comes back late (a preview, a save, a picked face) is for this one only */
  form: number;
  path: string;
  sha256: string;
  /** the check in the file when the form was opened; null: it is a new one */
  was: string | null;
}
type File = Pick<AuthoringDoc, "path" | "sha256" | "checks">;

/** The check of this name as the file has it; null: it is not in there. */
export function standsAs(doc: File, ref: string | null): string | null {
  const c = ref === null ? undefined : doc.checks.find((x) => x.ref === ref);
  return c ? JSON.stringify({ ...(c.spec ?? {}), origin: undefined } as Partial<Spec>) : null;
}
export const belongsTo = (doc: File, ref: string | null, form: number): Belongs => ({ form, path: doc.path, sha256: doc.sha256, was: standsAs(doc, ref) });

/** What the file has now, against what stands in the form: "Required gap 0.35 mm, here 0.2 mm". For the question whose values count. */
export function differences(mine: Spec, file: Spec, fields: readonly { key: string; label: string; unit?: string }[]): string[] {
  const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  const say = (v: unknown, unit?: string) => (v === undefined || v === null || v === "" ? "nothing" : typeof v === "number" ? `${v}${unit ? ` ${unit}` : ""}` : Array.isArray(v) ? `[${v.join(", ")}]` : String(v));
  const out = fields.filter((f) => !same(mine.values[f.key], file.values[f.key])).map((f) => `${f.label} ${say(file.values[f.key], f.unit)}, here ${say(mine.values[f.key], f.unit)}`);
  if (!same(mine.parts, file.parts) || !same(mine.faces, file.faces)) out.push("other parts");
  if (!same(mine.basis, file.basis)) out.push("another reason");
  if (mine.id !== file.id) out.push(`the name ${file.id}`);
  return out;
}

/** What becomes of an open form when the open project is another one, or another version of the same one.
 * close: it is another project, or this check is gone and nothing was typed. rebind: the same project, and this check in it is as it was. reopen: the file has other
 * values, and nothing was typed. hold: the file has other values and so has the user: nothing is sent until the user has said whose
 * count (store.ts, heldBack), and the form keeps the version that it was opened on, so the server would refuse to save it, too. */
export function afterChange(ed: { on: Belongs; replace: string | null; dirty: boolean }, doc: File | null): "same" | "close" | "rebind" | "reopen" | "hold" {
  if (!doc || doc.path !== ed.on.path) return "close";
  if (doc.sha256 === ed.on.sha256) return "same";
  const now = standsAs(doc, ed.replace);
  if (now === ed.on.was) return "rebind";
  return ed.dirty ? "hold" : now === null ? "close" : "reopen";
}
