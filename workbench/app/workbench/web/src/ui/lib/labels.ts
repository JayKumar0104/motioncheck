/** Display strings shared by several panels (kept out of component modules for Fast Refresh). */
import type { Finding } from "../../contract";
import { isConditional } from "../../store/tracks";

/** Tooltip for a finding's verdict badge: where the verdict string came from in the result JSON. */
export function verdictTip(f: Finding): string {
  const lines = [`Verdict from the result JSON${f.verdict_path ? `: ${f.verdict_path}` : ""}`];
  if (f.raw_verdict) lines.push(`checker wrote: ${f.raw_verdict}`);
  else if (typeof f.verdict_raw === "string" && f.verdict_raw !== f.verdict)
    lines.push(`checker wrote: ${f.verdict_raw}`);
  if (isConditional(f) && f.conditional_note) lines.push(String(f.conditional_note));
  return lines.join("\n");
}
