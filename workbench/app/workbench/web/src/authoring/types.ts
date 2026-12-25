/**
 * Phase 12 contract types: requirement authoring (workbench/server/authoring.py), feature recognition
 * (workbench/server/features.py) and DFMA (workbench/server/dfma.py). Lead-owned.
 */
import type { Vec3 } from "../contract";

export type FormId =
  | "clearance"
  | "interference"
  | "pcb_mounting"
  | "move"
  | "insertion_requirement"
  | "swing"
  | "tool_approach"
  | "lift_off"
  | "slide"
  | "op_clearance";

export type PartRef = { alias: string } | { solid: string } | { node: string; slot: number } | { group: string };
export type FaceRef = { solid: string; face_index: number } | { point_mm: Vec3 } | { datum: Record<string, unknown> };

export interface FacePair {
  name?: string;
  kind?: "cylinder" | "plane";
  normal?: Vec3 | null;
  moving: FaceRef | null;
  base: FaceRef | null;
  note?: string | null;
}

export interface Spec {
  form: FormId;
  id: string;
  basis?: string | null;
  band_mm?: number | string | null;
  procedure?: string | null;
  state?: string | null;
  required?: boolean;
  container?: "requirement" | "operation";
  parts: Record<string, PartRef[] | "*">;
  values: Record<string, unknown>;
  faces: {
    pairs?: FacePair[];
    interfaces?: FacePair[];
    axis?: FaceRef | null;
    target?: FaceRef | null;
  };
  support: Record<string, string | null | undefined>;
  /** UI-only: where the spec came from (suggestion id, feature ids); never written to the TOML. */
  origin?: { suggestion?: string; features?: string[] } | null;
}

export interface CheckView {
  ref: string;
  container: "requirement" | "operation";
  id: string;
  procedure: string | null;
  kind: string;
  form: FormId | null;
  title: string;
  editable: boolean;
  not_editable_because: string | null;
  summary: string;
  spec: Spec | null;
  toml: string;
  state?: string | null;
  shared: { table: string; name: string; also_used_by: string[] }[];
  uses: Record<string, string>;
}

export interface AuthoringDoc {
  path: string;
  sha256: string;
  text: string;
  name: string | null;
  inputs: { role: string; declared: string; file: string; exists: boolean }[];
  parts: { alias: string; input: string; select: string[]; many: boolean }[];
  groups: { name: string; members: string[]; basis?: string | null; used_by?: string[] }[];
  /** phase 13 (J5): why the application may not write this project (a shipped example or hardware), else null */
  read_only?: string | null;
  states: { id: string; from?: string | null; present?: unknown; remove?: unknown; pose?: unknown }[];
  procedures: { id: string; basis?: string | null; operations: string[] }[];
  checks: CheckView[];
  preserved: { ref: string; what: string; toml: string; why: string }[];
  parse_error: string | null;
  dfma: string | null;
  validation?: Validation;
}

export type AuthoringAction =
  | { op: "put"; spec: Spec; replace?: string | null }
  | { op: "delete"; ref: string }
  | { op: "duplicate"; ref: string; new_id?: string }
  | { op: "set_input"; role: string; path: string }
  | { op: "put_group"; name: string; members: PartRef[]; basis?: string | null; replace?: string | null }
  | { op: "delete_group"; name: string };

export interface Validation {
  status: "ok" | "empty" | "setup_error" | "parse_error";
  message: string;
  code: string | null;
  next_step: string | null;
}

export interface Problem {
  where: string;
  side?: string;
  code: string;
  message: string;
}

export interface PreviewMotion {
  kind: "translation" | "rotation";
  moving: string[];
  translation?: { direction: Vec3; from_mm: number; to_mm: number };
  rotation?: { axis_point_mm: Vec3; axis_direction: Vec3; from_deg: number; to_deg: number };
  note?: string;
}

export interface ApplyResult {
  text: string;
  mode: "preserved" | "canonical";
  validation: Validation;
  bindings: Record<string, Record<string, unknown>> | null;
  problems: Problem[];
  notes: string[];
  anchors: Record<string, unknown>[];
  removed: string[];
  saved: boolean;
  history: string | null;
  sha256: string | null;
  ref: string | null;
  diff: string;
  document?: AuthoringDoc;
  preview?: PreviewMotion | null;
  roles?: Record<string, string[]>;
}

// ---------------------------------------------------------------------------------------------- features (lane C)
export type Confidence = "definite" | "probable" | "ambiguous";

export interface FeatureBase {
  id: string;
  confidence: Confidence;
  reasons: string[];
  [k: string]: unknown;
}

export interface FeatureReport {
  kind: "workbench.features";
  version: number;
  model_id: string;
  seconds: number;
  method: string;
  holes: FeatureBase[];
  hole_groups: FeatureBase[];
  mounting_surfaces: FeatureBase[];
  screw_candidates: FeatureBase[];
  pcb_patterns: FeatureBase[];
  hinge_candidates: FeatureBase[];
  slide_candidates: FeatureBase[];
  unsupported: { solid: string; face_index: number; surface: string; reason: string }[];
  notes: string[];
  truncated: boolean;
  suggestions?: Suggestion[];
}

export interface Suggestion {
  id: string;
  form: FormId | "fastener_joint";
  title: string;
  feature_ids: string[];
  parts: { role: string; solids: string[] }[];
  faces: { role: string; solid: string; face_index: number; point_mm?: Vec3 }[];
  params: Record<string, unknown>;
  confidence: Confidence;
  reasons: string[];
  ambiguities: string[];
  label: string;
}

// ---------------------------------------------------------------------------------------------- DFMA
export type DfmaVerdict = "PASS" | "FAIL" | "INCONCLUSIVE";

export interface DfmaCheck {
  id: string;
  kind: string;
  label?: string;
  /** the quarantined engine's word (P12-E4): data, never rendered as an engineering verdict */
  engine_verdict: DfmaVerdict;
  engine_verdict_path?: string;
  /** "UNCERTIFIED" while the engine is quarantined */
  display: string;
  capability?: string | null;
  capability_audit?: string | null;
  family: string;
  experimental: boolean;
  experimental_reason?: string | null;
  nominal_margin_mm?: string | null;
  worst_margin_mm?: string | null;
  requirement?: { quantity?: string; relation?: string; limit_mm?: string; source?: Record<string, unknown> };
  reasons: string[];
  inputs?: Record<string, unknown>[];
  contributions?: Record<string, unknown>[];
  witness?: Record<string, unknown> | null;
  envelope?: unknown;
  json_path: string;
  [k: string]: unknown;
}

export interface DfmaJoint {
  id: string;
  fastener: string;
  engine_verdict: DfmaVerdict;
  engine_verdict_path?: string;
  display: string;
  checks: DfmaCheck[];
  limiting?: Record<string, unknown> | null;
  section?: { frame?: string; primitives: Record<string, unknown>[]; limiting?: Record<string, unknown>; bottom_s?: number } | null;
  corrections: (Record<string, unknown> & { re_evaluated: boolean; engine_verdict_after?: DfmaVerdict | null })[];
  advisories: Record<string, unknown>[];
  axis?: { point_xyz: Vec3; direction: Vec3; shank_radius_mm?: number; head_radius_mm?: number; screw_solid?: string } | null;
  reasons?: string[];
  variables?: Record<string, unknown>[];
  unknown_dimensions?: Record<string, unknown>[];
  /** requested limits mcdfma never evaluated (review12, audit L5): the joint verdict does not include them */
  unevaluated_requirements?: { requirement: string; check: string; note: string }[];
  json_path: string;
}

export interface DfmaStatus {
  engine: string;
  audit: string;
  audit_dir?: string | null;
  experimental_families: Record<string, string>;
  default_experimental?: string | null;
  integration?: string;
  quarantined?: boolean;
  never?: string[];
  blocked_operations?: Record<string, string>;
  capabilities?: Record<string, { audit: string; workbench: string }>;
  audit_archive?: Record<string, unknown> | null;
}

export interface DfmaView {
  path: string;
  sha256: string;
  tool: string;
  version: string;
  schema: string;
  command: string;
  project_name: string | null;
  input: { path: string; sha256: string } | null;
  engine_verdict: DfmaVerdict;
  display: string;
  quarantined: boolean;
  certified: false;
  never?: string[];
  joints: DfmaJoint[];
  cad_checks: DfmaCheck[];
  captive_nuts: Record<string, unknown>[];
  hardware: Record<string, unknown>;
  advisories: Record<string, unknown>[];
  reasons: string[];
  summary: Record<string, unknown>[];
  selection?: Record<string, unknown> | null;
  status: DfmaStatus;
  experimental?: boolean;
  experimental_note?: string | null;
}

export interface DfmaDoc {
  path: string;
  sha256: string;
  text: string;
  name: string | null;
  screws: Record<string, Record<string, unknown>>;
  nuts: Record<string, Record<string, unknown>>;
  washers: Record<string, Record<string, unknown>>;
  joints: Record<string, Record<string, unknown>>;
  cad_joints: Record<string, Record<string, unknown>>;
  access: Record<string, Record<string, unknown>>;
  inventory: string[];
  selection: Record<string, unknown> | null;
  fdm: Record<string, unknown> | null;
  parse_error: string | null;
  exists: boolean;
  selection_path?: string;
}

export interface DfmaApplyResult {
  text: string;
  saved: boolean;
  sha256: string | null;
  history: string | null;
  validation: { status: string; message: string };
  document?: DfmaDoc;
}
