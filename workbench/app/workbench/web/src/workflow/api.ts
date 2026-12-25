import type { EvidenceDoc } from "../contract";
import type { Claim, ModuleName, Review } from "./logic";
import type { Destination } from "./product";
import { assertAllowed } from "./viewerOnly";

export async function request<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  assertAllowed(body === undefined ? "GET" : "POST", path);
  const token = document.querySelector<HTMLMetaElement>('meta[name="mc-token"]')?.content;
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    signal,
    headers: {
      "X-MC-Token": token && token !== "__MC_TOKEN__" ? token : "devtoken",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data)
    throw Error(
      data?.error?.message ??
        data?.reason ??
        data?.message ??
        (data?.refusals ? JSON.stringify(data.refusals) : null) ??
        (response.status === 404
          ? "Adapter unavailable on this server"
          : "Unreadable response · HTTP " + response.status),
    );
  return data;
}

export type JobReply = {
  job_id?: string;
  id?: string;
  state?: string;
  status?: string;
  progress?: unknown;
  exit_code?: number;
  reason?: string;
  error_reason?: string;
  outputs?: { result?: string };
  review?: Review;
  result?: string;
};
export type Availability = { available: boolean; reason?: string; adapter_version?: string };
export type Confirmation = {
  scan: string;
  project: string;
  ids: string[];
  reason: string;
  /** Phase 14: identity of the reviewed draft; a commit without it, or for another draft, is refused */
  expect_draft_sha256?: string;
};
export type Decision = {
  draft_sha256?: string;
  diff?: unknown;
  draft?: unknown;
  committed?: boolean;
  saved?: boolean;
  ok?: boolean;
  valid?: boolean;
  reason?: string;
  refusals?: unknown[];
  error?: unknown;
  status?: string;
};
/** A check that the open project has already, beside a suggestion for the same pair of parts. Every sentence is the server's. */
export interface OwnCheck {
  id: string;
  kind: string;
  at_rest: boolean;
  asks_mm: number | null;
  suggests_mm: number | null;
  measured_mm: number | null;
  missing_mm: number | null;
  /** the suggestion asks for less than this check, and both are of the same kind */
  weaker: boolean;
  preselect: boolean;
  say: string;
  say_form: string | null;
}
export interface Against {
  proposals: Record<string, OwnCheck[]>;
  findings: Record<string, OwnCheck[]>;
}
export const client = {
  status: () =>
    request<Record<string, Availability> | { modules: Record<string, Availability> }>("modules/status"),
  start: (name: ModuleName, body: unknown) => request<JobReply>("modules/" + name + "/jobs", body),
  poll: (id: string) => request<JobReply>("modules/jobs/" + encodeURIComponent(id)),
  cancel: (id: string) => request<JobReply>("modules/jobs/" + encodeURIComponent(id) + "/cancel", {}),
  review: (name: ModuleName, path: string) => request<Review>("modules/" + name + "/review", { path }),
  confirm: (data: Confirmation, commit: boolean) =>
    request<Decision>("modules/autoscan/confirm", { ...data, commit }),
  /** Phase 19: the checks of the open project that are about the same pair as a suggestion; only ids that have one are named */
  against: (scan: string, project: string) =>
    request<Against>(`modules/autoscan/against?scan=${encodeURIComponent(scan)}&project=${encodeURIComponent(project)}`),
  scene: (project: string) => request<Record<string, unknown>>("modules/ecad/scene", { project }),
  bundle: (model_id: string, solid: string, profile: string, signal: AbortSignal) =>
    request<Review>(
      "modules/printability/review_bundle",
      { model_id, solid, ...(profile ? { profile } : {}) },
      signal,
    ),
  load: (path: string, project: string | null, generation: number) =>
    request<{ document: EvidenceDoc; claim: Claim; withheld?: EvidenceDoc | null } | EvidenceDoc>("evidence/load", { path, project, generation }),
  claim: (path: string, project: string | null, sha256: string, generation: number) =>
    request<Claim>("claim", { path, project, sha256, generation }),
  /** Phase 15: read-only check of a run's destination (the server still refuses at submission as before) */
  destination: (project: string, out: string | undefined) =>
    request<Destination>("preflight/destination", { project, ...(out ? { out } : {}) }),
  /** Phase 15: Printability on a saved MeshBundle file (the route applies its path policy to `path`) */
  bundleFile: (path: string, solid: string) =>
    request<JobReply>("modules/printability/jobs", { action: "review_bundle", path, solid }),
};
