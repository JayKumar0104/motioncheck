import { create } from "zustand";
import type { JobRequest } from "../contract";
export type CheckRequest = Extract<JobRequest, { kind: "project_check" }>;
/** `ask`: the user wants to see the options; without it the run starts by itself as soon as everything it needs has been looked at, and the
 * question comes up only when something is in the way (ui/workflow/Check.tsx, Preflight). */
type Pending = { req: CheckRequest; ask: boolean; resolve: (answer: boolean) => void };
export const usePreflight = create<{ pending: Pending | null }>(() => ({ pending: null }));
let ask = false;
export const askOptions = () => void (ask = true);
export function decide(answer = false) {
  const pending = usePreflight.getState().pending;
  usePreflight.setState({ pending: null });
  pending?.resolve(answer);
}
export function previewRun(req: CheckRequest) {
  const stamp = new Date().toISOString().replace(/[-:.]/g, "");
  req.out ??= req.project.replace(/[^/]+$/, "") + "results/" + stamp + "-motioncheck.json";
  decide();
  const options = ask;
  ask = false;
  return new Promise<boolean>((resolve) => usePreflight.setState({ pending: { req, ask: options, resolve } }));
}
