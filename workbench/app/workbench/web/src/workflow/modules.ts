import { create } from "zustand";
import { client, type Availability, type JobReply } from "./api";
import { display, phase, type ModuleName, type Review, type Phase } from "./logic";
import { useStore } from "../store/store";
import { refusal, viewerOnlyDisabled } from "./viewerOnly";

type Run = {
  phase: Phase;
  binding: string;
  review?: Review;
  message?: string;
  cancel?: () => void;
  started?: number;
};
const blank: Run = { phase: "idle", binding: "" };
type State = {
  runs: Record<ModuleName, Run>;
  availability?: Record<string, Availability>;
  failure?: string;
  module: ModuleName;
  step: number;
  /** the scan was asked for by its name: it starts as soon as it can, once */
  autostart?: boolean;
  board: string;
  solid: string;
  profile: string;
  /** Phase 18: the located item (finding id) whose proposal the user wants to confirm */
  wanted?: string;
  /** requirements saved from proposals into this project file during this session (visual review F17) */
  confirmed?: { project: string; count: number };
};
export const useFlow = create<State>(() => ({
  runs: { autoscan: blank, ecad: blank, printability: blank },
  module: "autoscan",
  step: 0,
  board: "",
  solid: "",
  profile: "",
}));
export const change = useFlow.setState;
/** What becomes of a scan that was asked for by its name. It waits for the model and the module, starts once, shows a scan of these very files that is still
 * good instead of repeating it, and is dropped when it cannot come to pass: it never starts later, by itself, for another file. */
export function askedScan(s: { ready: boolean; unavailable: boolean; loading: boolean; refused: boolean; good: boolean }): "wait" | "start" | "show" | "drop" {
  if (s.unavailable || (s.refused && !s.loading)) return "drop";
  return !s.ready ? "wait" : s.good ? "show" : "start";
}
export const go = (step: number) => change({ module: "autoscan", step });
let query = 0;
export async function availability() {
  const generation = ++query;
  change({ availability: undefined, failure: undefined });
  try {
    const data = await client.status();
    const modules = data.modules && !("available" in data.modules) ? data.modules : data;
    if (query === generation) change({ availability: modules as Record<string, Availability> });
  } catch (e) {
    if (query === generation) change({ failure: String(e) });
  }
}
/** The board in its enclosure, for looking at: the server works it out in a job of its own. */
export function loadScene(project: string): Promise<unknown> {
  const no = refusal("ecad scene");
  return no ? Promise.reject(Error(no)) : client.scene(project);
}
export function acceptReview(name: ModuleName, r: Review) {
  if (
    r.schema !== "motioncheck.workbench-module-review/1" ||
    r.module?.name !== name ||
    r.authority !== (name === "ecad" ? "module_specific" : "advisory") ||
    !Array.isArray(r.findings) ||
    !Array.isArray(r.groups) ||
    !Array.isArray(r.inputs) ||
    !r.coverage ||
    r.groups.some((g) => !Array.isArray(g?.finding_ids)) ||
    r.findings.some((f) => typeof f?.id !== "string" || !f.id.trim()) ||
    new Set(r.findings.map((f) => f.id)).size !== r.findings.length ||
    (r.proposals != null && (!Array.isArray(r.proposals) || r.proposals.some((p) => typeof p?.id !== "string")))
  )
    throw Error("Unsupported review format. Check adapter version and coverage.");
  return r;
}
export async function runModule(
  name: ModuleName,
  binding: string,
  body: { files?: string[]; project?: string; model_id?: string; solid?: string; profile?: string; bundle?: string },
) {
  if (useFlow.getState().runs[name].phase === "busy") return;
  if (refusal(name + " review")) {
    const message = viewerOnlyDisabled(useStore.getState().health) ?? "";
    change((s) => ({ runs: { ...s.runs, [name]: { phase: "unavailable", message, binding, started: Date.now() } } }));
    return;
  }
  const started = Date.now(),
    controller = new AbortController();
  let id = "",
    cancelRequested = false,
    partial = false,
    done = false;
  function publish(state: Omit<Run, "binding">) {
    if (done) return;
    done = state.phase !== "busy";
    change((s) => ({ runs: { ...s.runs, [name]: { ...state, binding, started } } }));
  }
  const busy = (message: string) => publish({ phase: "busy", message, cancel });
  async function cancel() {
    if (done || cancelRequested) return;
    cancelRequested = true;
    if (name === "printability" && !body.bundle) {
      controller.abort();
      publish({
        phase: "cancelled",
        message: "Request stopped locally. Server computation may continue. No review loaded.",
      });
    } else {
      busy("Cancellation requested…");
      if (id) await sendCancel();
    }
  }
  async function sendCancel() {
    try {
      const result = await client.cancel(id);
      if (result.exit_code === 5 && name === "autoscan") partial = true;
      if (!partial && (result.state ?? result.status) === "cancelled")
        publish({ phase: "cancelled", message: result.reason || "Cancelled by request." });
    } catch (e) {
      cancelRequested = false;
      busy("Cancel failed · " + String(e));
    }
  }
  busy("Submitting…");
  try {
    let review: Review;
    if (name === "printability" && !body.bundle) {
      review = await client.bundle(body.model_id!, body.solid!, body.profile ?? "", controller.signal);
      if ((review.model_id && review.model_id !== body.model_id) || (review.solid && review.solid !== body.solid))
        throw Error("Model or solid changed. Rebuild the face review.");
    } else {
      // Phase 15: a saved MeshBundle file runs as a Printability job (its refusals, such as an ambiguous key, arrive
      // as the job's reason)
      let job: JobReply = body.bundle ? await client.bundleFile(body.bundle, body.solid ?? "") : await client.start(name, body);
      id = job.job_id ?? job.id ?? "";
      partial = name === "autoscan" && (job.exit_code === 5 || job.review?.exit_code === 5);
      if (cancelRequested && id && !partial) await sendCancel();
      for (;;) {
        if (done) return;
        const state = job.state ?? job.status;
        partial ||=
          name === "autoscan" && (job.exit_code === 5 || job.review?.exit_code === 5 || job.status === "partial");
        if (partial || job.review || (state && !["queued", "busy", "running", "pending"].includes(state))) break;
        if (!state && (job.outputs?.result || job.result)) break;
        if (!id) throw Error("Missing job ID");
        busy(cancelRequested ? "Cancellation requested…" : display(job.progress || state || "Starting"));
        await new Promise((resolve) => setTimeout(resolve, 600));
        if (done) return;
        job = await client.poll(id);
      }
      const state = job.state ?? job.status;
      const path = job.outputs?.result ?? job.result;
      if (!partial && ["cancelled", "error", "failed", "unavailable"].includes(state ?? "")) {
        publish({
          phase: phase(name, state),
          message: job.error_reason || job.reason || "No usable review returned.",
        });
        return;
      }
      if (!job.review && !path) throw Error(job.reason || "Review file missing. Coverage unknown.");
      review = job.review ?? (await client.review(name, path!));
    }
    partial ||= name === "autoscan" && review.exit_code === 5;
    const status = partial ? "partial" : phase(name, review.status, review.exit_code);
    if (status === "complete" || status === "partial") {
      publish({ phase: status, review: acceptReview(name, review) });
      const flow = useFlow.getState();
      if (name === "autoscan" && flow.module === name && flow.step === 1) go(2);
    } else
      publish({ phase: status === "busy" ? "error" : status, message: review.reason || "No completed review." });
  } catch (e) {
    publish({ phase: partial ? "partial" : "error", message: String(e) });
  }
}
