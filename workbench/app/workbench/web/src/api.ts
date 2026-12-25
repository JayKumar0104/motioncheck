/**
 * Typed client for the Workbench server (phase11/SPEC.md 2). Lead-owned.
 * Every call carries the per-launch token from <meta name="mc-token">. Errors throw ApiError; the UI shows them as
 * errors, never as results.
 */
import { assertAllowed } from "./workflow/viewerOnly";
import type {
  Delivery,
  EntityRef,
  EvidenceDoc,
  ExampleEntry,
  FaceInfo,
  FsListing,
  Health,
  Job,
  JobRequest,
  Mat4,
  Measurement,
  MeshBundle,
  ModelInfo,
  Motion,
  ProbeResult,
  ProjectSummary,
  Staleness,
} from "./contract";
import type {
  ApplyResult,
  AuthoringAction,
  AuthoringDoc,
  DfmaApplyResult,
  DfmaDoc,
  DfmaView,
  DfmaStatus,
  FeatureReport,
} from "./authoring/types";

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(code: string, message: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

function token(): string {
  const m = document.querySelector('meta[name="mc-token"]') as HTMLMetaElement | null;
  const t = m?.content ?? "";
  // Development (vite dev server): the page is not served by app.py, so the placeholder stays; use the dev token.
  return t && t !== "__MC_TOKEN__" ? t : "devtoken";
}

async function call<T>(method: string, path: string, body?: unknown, query?: Record<string, string | number>, limit_ms?: number): Promise<T> {
  try {
    assertAllowed(method, path);
  } catch (e) {
    throw new ApiError("viewer_only", (e as Error).message, 503);
  }
  let url = path;
  if (query) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) q.set(k, String(v));
    url += "?" + q.toString();
  }
  let res: Response, text: string;
  const end = new AbortController(), clock = limit_ms ? setTimeout(() => end.abort(Error(`no answer in ${limit_ms / 1000} s`)), limit_ms) : null;
  try {
    res = await fetch(url, {
      method,
      ...(limit_ms ? { signal: end.signal } : {}),
      headers: { "X-MC-Token": token(), ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    text = await res.text();
  } catch (e) {
    throw new ApiError("network", `The Workbench server is not reachable (${String(e)}). Is bin/motioncheck-app running?`, 0);
  } finally {
    if (clock) clearTimeout(clock);
  }
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    throw new ApiError("bad_response", `Unreadable server response (${res.status})`, res.status);
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(err?.code ?? "http_" + res.status, err?.message ?? `HTTP ${res.status}`, res.status);
  }
  return data as T;
}

export const api = {
  /** A server that is stopped, not ended, takes the connection and never answers: no error comes by itself. After as long as a claim stays fresh it counts as not
   * answering (a long calculation of the server can hold an answer up for some seconds). */
  health: () => call<Health>("GET", "/api/health", undefined, undefined, 15000),
  examples: () => call<ExampleEntry[]>("GET", "/api/examples"),
  fsList: (path?: string) => call<FsListing>("GET", "/api/fs/list", undefined, path ? { path } : undefined),
  async upload(file: File): Promise<{ path: string; sha256: string }> {
    const res = await fetch("/api/fs/upload", {
      method: "POST",
      headers: { "X-MC-Token": token(), "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" },
      body: file,
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(data?.error?.code ?? "upload", data?.error?.message ?? `HTTP ${res.status}`, res.status);
    return data;
  },
  loadModel: (files: string[]) => call<ModelInfo>("POST", "/api/model/load", { files }),
  mesh: (modelId: string) => call<MeshBundle>("GET", `/api/model/${encodeURIComponent(modelId)}/mesh`),
  face: (modelId: string, solid: string, face_index: number) =>
    call<FaceInfo>("GET", `/api/model/${encodeURIComponent(modelId)}/face`, undefined, { solid, face_index }),
  measure: (model_id: string, a: EntityRef, b: EntityRef, poses?: Record<string, Mat4>) =>
    call<Measurement>("POST", "/api/measure", { model_id, a, b, poses }),
  probe: (req: {
    model_id: string;
    motion: Motion;
    moving: string[];
    against: string[];
    values: number[];
    present?: string[];
    poses?: Record<string, Mat4>;
  }) => call<ProbeResult>("POST", "/api/probe", req),
  evidence: (path: string) => call<EvidenceDoc>("POST", "/api/evidence/load", { path }),
  project: (path: string) => call<ProjectSummary>("GET", "/api/project", undefined, { path }),
  runJob: (req: JobRequest) => call<Job>("POST", "/api/jobs", req),
  jobs: () => call<Job[]>("GET", "/api/jobs"),
  job: (id: string) => call<Job>("GET", `/api/jobs/${encodeURIComponent(id)}`),
  cancelJob: (id: string) => call<Job>("POST", `/api/jobs/${encodeURIComponent(id)}/cancel`, {}),
  stale: (path: string) => call<Staleness>("POST", "/api/stale", { path }),
  // phase 12: requirement authoring
  authoringDoc: (path: string) => call<AuthoringDoc>("GET", "/api/authoring/doc", undefined, { path }),
  authoringNew: (folder: string, name: string, steps: string[]) =>
    call<AuthoringDoc>("POST", "/api/authoring/new", { folder, name, steps }),
  authoringApply: (req: { path: string; action: AuthoringAction; base_sha256?: string; model_id?: string | null; commit?: boolean }) =>
    call<ApplyResult & { refused?: { code: string; message: string } }>("POST", "/api/authoring/apply", req).then((r) => {
      if (r?.refused) throw new ApiError(r.refused.code, r.refused.message, 422);
      return r;
    }),
  units: (kind: string, text: string) => call<{ value: number; entry: string }>("POST", "/api/units", { kind, text }),
  features: (model_id: string) => call<FeatureReport>("POST", "/api/features", { model_id }),
  dfmaDoc: (path: string) => call<DfmaDoc>("GET", "/api/dfma/doc", undefined, { path }),
  dfmaStatus: () =>
    call<DfmaStatus & { audit_files: string[]; checked_utc?: string }>(
      "GET",
      "/api/dfma/status",
    ),
  dfmaProfile: (model_id: string, solid: string) =>
    call<{ profile: import("./authoring/dfma").Profile; proposal: import("./authoring/dfma").Proposal }>("POST", "/api/dfma/profile", { model_id, solid }),
  dfmaSelection: (path: string, selection: Record<string, unknown>, commit: boolean) =>
    call<{ path: string; text: string; saved: boolean }>("POST", "/api/dfma/selection", { path, selection, commit }),
  dfmaResult: (path: string) => call<DfmaView>("POST", "/api/dfma/result", { path }),
  dfmaApply: (req: { path: string; action: Record<string, unknown>; base_sha256?: string; commit?: boolean; project_path?: string }) =>
    call<DfmaApplyResult>("POST", "/api/dfma/apply", req),
  reportBundle: (req: {
    project: string;
    results?: string[];
    dfma_results?: string[];
    /** Phase 14: the selected result snapshot the report must state (its claim is computed for these bytes) */
    result?: string;
    result_sha256?: string;
    /** audit A05: a selected result that is not current is printed only as an explicit, labelled historical export */
    historical?: boolean;
  }) =>
    call<{ path: string; sha256: string }>("POST", "/api/report/bundle", req),
  /** Phase 19: the runs of a project with the files they checked, the newest first; told apart by the contents of the files */
  deliveries: (path: string) => call<{ deliveries: Delivery[] }>("GET", "/api/authoring/deliveries", undefined, { path }),
  latestResults: (path: string) => call<{ motioncheck: string[]; dfma: string[]; claims?: Record<string, { status?: string; place?: string | null }> }>("GET", "/api/authoring/results", undefined, { path }),
  // phase 13: restricted tolerance calculator (never a verdict), working copies, recent projects
  stackList: (folder: string) => call<import("./stacks/types").StackList>("GET", "/api/stacks/list", undefined, { folder }),
  stackDoc: (path: string) => call<import("./stacks/types").StackDoc>("GET", "/api/stacks/doc", undefined, { path }),
  stackCompute: (model: import("./stacks/types").StackModel, path?: string | null) =>
    call<import("./stacks/types").StackCompute>("POST", "/api/stacks/compute", { model, path: path ?? null }),
  stackSave: (path: string, model: import("./stacks/types").StackModel, base_sha256: string | null) =>
    call<import("./stacks/types").StackDoc>("POST", "/api/stacks/save", { path, model, base_sha256 }),
  stackNew: (folder: string, id: string, title: string) =>
    call<import("./stacks/types").StackDoc>("POST", "/api/stacks/new", { folder, id, title }),
  stackDelete: (path: string) => call<{ deleted: string; kept_as: string }>("POST", "/api/stacks/delete", { path }),
  stackRecord: (path: string) =>
    call<{ record: string; status: import("./stacks/types").StackRecordStatus }>("POST", "/api/stacks/record", { path }),
  exampleCopy: (id: string) =>
    call<ExampleEntry & { folder: string; copy_of: string; note: string }>("POST", "/api/examples/copy", { id }),
  projectCopy: (path: string) => call<{ project: string; folder: string; copy_of: string }>("POST", "/api/projects/copy", { path }),
  recent: () =>
    call<{ items: { path: string; kind: string; name: string; at: string; exists: boolean; read_only: boolean }[] }>(
      "GET",
      "/api/recent",
    ),
  recentAdd: (path: string, kind: string, name?: string) => call<unknown>("POST", "/api/recent", { path, kind, name }),
  recentClear: (path?: string) => call<unknown>("POST", "/api/recent", { clear: true, path: path ?? "*" }),
  /** URL for opening a generated HTML report in a new tab (token in the query: a plain link cannot send headers). */
  fileUrl: (path: string) => `/api/file?${new URLSearchParams({ path, token: token() }).toString()}`,
};
