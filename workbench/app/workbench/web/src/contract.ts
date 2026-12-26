/**
 * MotionCheck Workbench shared contract (phase11/SPEC.md sections 2-4). Lead-owned: lanes ask the lead for changes.
 *
 * Units: lengths in mm, angles in degrees, positions in the assembly frame of input slot 1.
 * A verdict shown anywhere comes from checker output; the app never computes one (SPEC 0).
 */

export type Vec3 = [number, number, number];
/** Rigid 4x4 transform, row-major, mm. Identity = CAD pose. */
export type Mat4 = number[];
export type Bbox = [number, number, number, number, number, number];

export type Verdict = "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR" | "NOT_RUN";

// ---------------------------------------------------------------------------------------------- 3.1 ModelInfo
export interface TreeNode {
  id: string;
  label: string;
  path: string;
  slot: number;
  kind: "file" | "assembly" | "part";
  /** null for the scene root and file nodes (no checker selector names them). */
  selector: string | null;
  children: TreeNode[];
  /** Solid keys ("@slot:path") inside this node, recursively for assemblies. */
  solids: string[];
}

export interface SolidMeta {
  key: string;
  slot: number;
  path: string;
  label: string;
  node_path: string;
  selector: string;
  faces: number;
  volume_mm3: number;
  bbox_mm: Bbox;
  centroid_mm: Vec3;
}

export interface ModelInfo {
  model_id: string;
  files: { slot: number; path: string; sha256: string; units: unknown[]; solids: number }[];
  root: TreeNode;
  solids: SolidMeta[];
  non_solid: string[];
  load_check: Record<string, unknown>;
  bbox_mm: Bbox;
  tessellation: { linear_deflection_mm: number; angular_deflection_rad: number; relative: boolean; note: string };
  warnings: string[];
  seconds: number;
}

// ---------------------------------------------------------------------------------------------- 3.2 MeshBundle
export type SurfaceKind = "plane" | "cylinder" | "cone" | "sphere" | "torus" | "bspline" | "other";

export interface FaceRange {
  /** 1-based, TopExp_Explorer order: the checker's face_index. */
  face_index: number;
  /** Offsets into `indices`, counted in indices (not triangles). */
  start: number;
  count: number;
  surface: SurfaceKind;
}

export interface SolidMeshB64 {
  key: string;
  positions: string; // base64 Float32 xyz
  normals: string; // base64 Float32 xyz
  indices: string; // base64 Uint32
  faces: FaceRange[];
  edges: string; // base64 Float32 segment endpoint pairs
  edge_count: number;
}

export interface MeshBundle {
  model_id: string;
  solids: SolidMeshB64[];
}

/** Decoded mesh, as the viewer consumes it. */
export interface SolidMesh {
  key: string;
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
  faces: FaceRange[];
  edges: Float32Array;
}

// ---------------------------------------------------------------------------------------------- 3.3 Exact queries
export interface EntityRef {
  solid: string;
  face_index?: number;
}

export interface FaceInfo {
  solid: string;
  face_index: number;
  surface: SurfaceKind;
  area_mm2: number;
  centroid_mm: Vec3;
  bbox_mm: Bbox;
  plane?: { normal: Vec3; offset_mm: number };
  cylinder?: { radius_mm: number; axis_point_mm: Vec3; axis_direction: Vec3 };
  cone?: Record<string, unknown>;
  sphere?: Record<string, unknown>;
  torus?: Record<string, unknown>;
  method: string;
}

export interface Measurement {
  distance_mm: number;
  point_a_mm: Vec3;
  point_b_mm: Vec3;
  a: EntityRef;
  b: EntityRef;
  posed: boolean;
  /** false for a distance the checker recorded (a sampled sweep's closest approach), shown as recorded, and for a measured one
   *  whose proof was not finished (`at_least_mm`) */
  exact: boolean;
  /** Phase 17: no two points are closer than this; the distance is the one of the closest two found */
  at_least_mm?: number;
  method: string;
  note: string;
  common_volume_mm3?: number | null;
  /** Is it an overlap? Beside every distance that can be 0 (evidence.py): true, a common volume or one part inside the other; false, neither; null, not looked at. */
  overlap?: boolean | null;
  /** Phase 17: the recorded distance is above what the checker measures exactly: an upper bound, not a clearance */
  upper_bound?: boolean;
}

export interface ProbeSample {
  value: number;
  distance_mm: number;
  pair: [string, string];
  point_a_mm: Vec3;
  point_b_mm: Vec3;
  /** as in Measurement */
  overlap?: boolean | null;
}

export interface ProbeResult {
  motion: Motion;
  samples: ProbeSample[];
  kind: "sampled";
  note: string;
  truncated?: boolean;
}

// ---------------------------------------------------------------------------------------------- 3.4 EvidenceDoc
export interface JsonRef {
  json_path?: string;
}

export interface Reason extends JsonRef {
  /** the part of the way that the reason is about, in the motion's own parameter */
  interval?: [number, number];
  code: string;
  status: string;
  message: string;
  /** The pair a straight-line check states it for. */
  moving?: string;
  obstacle?: string;
}

/** Phase 17: a case other than the nominal geometry the view shows (a tolerance combination, a height variation). */
export interface Scenario extends JsonRef {
  text: string;
  values?: unknown;
}

/** Phase 17: a location the checker recorded, with the pair and the motion value it belongs to. */
export interface Located extends JsonRef {
  xyz_mm?: Vec3;
  /** The mover's point; only when both points come from the same recorded pose. */
  mover_xyz_mm?: Vec3;
  /** (moving, obstacle) solid keys. */
  pair?: string[];
  pair_id?: string;
  /** Motion value (mm or deg) of that pose; absent when the record does not state it. */
  value?: number;
  source?: string;
  note?: string;
  scenario?: Scenario;
  section?: Record<string, unknown>;
  /** Comparison rows: the result this was recorded in, and the pose as that record states it. */
  side?: "before" | "after";
  at_stroke_mm?: number;
  at_s_mm?: number;
  at_t_mm?: number;
  at_deg?: number;
}

export interface FaceRole {
  solid: string;
  face_index: number;
  role: "moving" | "base" | "obstacle" | "other";
  label?: string;
}

export interface PosedSolids {
  solids: string[];
  mat4: Mat4;
  hinge?: string;
  angle_deg?: number;
}

export interface SceneState {
  id?: string;
  /** "*" = every solid present. */
  present: string[] | "*";
  removed: string[];
  posed: PosedSolids[];
}

export interface Correction {
  item: string;
  label?: string;
  pair: string[] | null;
  text: string | null;
  part?: string | null;
  /** enough for a PASS of this pair, rounded up (with `contains`); null: not known. Without `contains`: only what is missing */
  amount_mm?: number | null;
  /** what the amount is made of; the parts that are not null add up to it */
  contains?: { overlap_mm?: number | null; missing_mm?: number | null; required_mm?: number | null; band_mm?: number | null; proof_mm?: number | null; tilt_mm?: number | null } | null;
  /** the checker's own smaller amount */
  checker_mm?: number | null;
  /** the amount is enough only under this condition, never null with an amount: "no other face of base is too close to card as well" */
  only_if?: string | null;
  /** the checker's own sentence with its smaller amount: for the technical evidence only */
  checker_text?: string | null;
  direction?: string | null;
  at?: { axis: string; mm: number } | null;
  included_in?: string | null;
  stretches?: { param: string; unit: string; from: number; to: number; below_mm?: number | null; about?: { from: number; to: number } | null }[];
  value_mm?: number | null;
  requirement_mm?: number | null;
  margin_mm?: number | null;
  [k: string]: unknown;
}

/** One statement about a finding (motioncheck/statements.py): everything in it comes from ONE row of the result, and what that row does not have is null. The page prints it and puts nothing
 * together from other fields (browser review of rc3, B2). Read through statementsOf (workflow/statement.ts). */
export interface Statement {
  /** path of the row, from the requirement: "result.holes[0]"; a hole has several statements */
  row: string;
  /** "first": the first violation on a way, a statement of its own with its own numbers */
  role: "deciding" | "first" | "other";
  status: string;
  /** "gap" between two parts, which can be measured again on the model; every other one is a quantity of its own: screw_room, hole_offset, seating_gap, seating_overlap, hole_angle, hole_count, plug_room, stop_gap, stop_early (of a declared end stop: contact is asked for at the end of the way) */
  quantity: string;
  /** the quantity in words */
  says: string;
  between: string[] | null;
  /** the hole, screw or face, by name */
  of: string | null;
  value: number | null;
  unit: "mm" | "deg" | "count";
  /** the value is only an upper bound */
  at_most?: boolean;
  overlap?: boolean | null;
  overlap_mm?: number | null;
  limit: number | null;
  /** at least the limit, or at most */
  sense: "min" | "max";
  /** never below 0; "missing" of something that has an upper limit is too much */
  difference: number | null;
  side: "missing" | "spare" | null;
  /** an overlap of unknown depth: more than the difference is missing */
  difference_at_least?: boolean;
  /** no value: nothing was measured, but this much is proven for the whole way. Only in a result that is current */
  at_least_mm?: number | null;
  /** found at tried positions of a way: between them it can be smaller. The number is measured and rounded, no bound: "at least" is not said of it */
  sampled?: boolean;
  /** an overlap of unknown depth: `at` is where it begins. With a depth, `at` is where that was measured */
  begins?: boolean;
  at: { param: string; value: number; unit: "mm" | "deg" } | null;
  point_mm: number[] | null;
  points_mm?: number[][] | null;
  /** a tolerance case, in words: its place is not the one of the parts as drawn */
  scenario?: string | null;
}

/** Which parts a check held the moving ones against, from the record of the run (motioncheck/scope.py); read through workflow/coverage.ts. `left_out` null: the record has no list of what else was there. */
export interface Coverage {
  against: string[] | null;
  /** a `solid` can be a branch of the tree with several solids */
  left_out: { solid: string; why: string }[] | null;
  /** the declared end stop of a move: no part that room was asked for. `state`: what was measured of it where the way ends; `says`: the server's words for that. A stop without a state is of an older
   * server, whose words claim the touch that was only declared. Absent: there is none, if `subject` is there; else it is not recorded */
  stops?: { solid: string; state?: "touches" | "not_reached" | "early" | "unknown"; says: string }[];
  /** what the check is about: only a record whose list of roles is whole has it */
  subject?: string[];
  /** how many more solids of the files the project does not name (an insertion or a plug outside of a procedure); absent: none */
  others?: number;
}

export interface Finding extends JsonRef {
  id: string;
  requirement_id: string;
  procedure?: string;
  operation?: string;
  kind: string;
  verdict: Verdict;
  raw_verdict?: string;
  verdict_raw?: unknown;
  /** JSON path of the string the verdict was copied from. */
  verdict_path?: string;
  aspect: "nominal" | "tolerance" | "procedure" | "operation" | string;
  headline: string;
  basis?: string;
  reasons: Reason[];
  /** Phase 17: the declared floor of an operation, also when its record states no margin */
  floor_mm?: number | null;
  /** what is said of this check: the deciding row first */
  statements?: Statement[];
  /** which parts the check looked at, and which it left out */
  coverage?: Coverage | null;
  /** a step that its procedure does not require decides nothing: false. Read through isOptional (store/logic.ts) */
  effective_required?: boolean | null;
  required?: boolean | null;
  /** a check without an answer: what the reader can do next, in the server's words */
  next_steps?: string[];
  margin?: {
    value_mm?: number | null;
    /** beside value_mm: is it an overlap? As in Measurement */
    overlap?: boolean | null;
    overlap_mm?: number;
    requirement_mm?: number | null;
    margin_mm?: number | null;
    /** A proven lower bound on the margin over every pair the check requires, never above the true one (bounds.py); absent when one
     * of them has none. With kind "at_least" margin_mm is one, too. Written with fmtLower. */
    proved_mm?: number | null;
    /** Why the certified margin the result states is not shown: its own record does not support it. */
    proved_withheld?: string;
    kind?: string;
    label?: string;
    item?: string;
    /** Phase 17: the pair the numbers belong to, and for a lift-off the stage. */
    pair?: string[];
    /** Set on a procedure's margin: its pair is the first blocked (or unresolved) one, which need not be limiting. */
    role?: "first_blocked" | "first_unresolved";
    /** The scenario the numbers were recorded in, when it is not the nominal geometry. */
    scenario?: Scenario;
    stage?: string;
    /** "suggested_change": the margin is the checker's needed change (overlap plus requirement), not value - requirement. */
    basis?: string;
    /** The value is above what the checker measures exactly: an upper bound. */
    upper_bound?: boolean;
    /** Phase 17: ... or a second run, with every answer of its kernel proven, has other values, or could not prove them. */
    searched?: boolean;
    /** Phase 17: which of the two, and for what reason. */
    searched_note?: string;
    /** Where proved_mm holds, when that is not between every pair over the whole stroke: "from 2 mm on; before that …", "not between … at the declared hinge h", "apart from 1 pair with a declared
     * contact". Stands beside every proven number (provenWhere, workflow/coverage.ts) */
    proved_where?: string;
    /** Pairs behind proved_mm (rule results); declared contacts are judged by their own certificates. */
    proved_scope?: { pairs: number; evaluated: number; pruned: number; contact_pairs: number };
    /** Proven distance of this one pair (rule results): a distance, never a margin, and no other pair's. */
    pair_bound?: { distance_mm: number; pair?: string[] } & JsonRef;
  } & JsonRef;
  parts: string[];
  faces: FaceRole[];
  where?: Located;
  change?: { text: string; [k: string]: unknown };
  /** one per failing item, in the order of the result (evidence.py). null: the checker did not say it. `included_in`: another entry covers this one, for the
   * same face of the same part in the same direction only. */
  changes?: Correction[];
  /** how the entries relate, ready to show */
  changes_note?: string;
  motion_id?: string;
  /** The pose of one recorded event of this finding; `kind` says of which. */
  at?: { param: string; value: number; unit: "mm" | "deg"; kind?: string; bracket?: [number, number]; scenario?: Scenario };
  state?: SceneState;
  not_claimed?: string[];
  claims?: string[];
  /** phase 12: the requirement's band as the result states it. */
  band_mm?: number | null;
  scenario?: unknown;
  /** P11-E2: the checker's PASS depends on an unmet prerequisite (conditional_note names it). */
  conditional?: boolean;
  conditional_note?: string;
  [extra: string]: unknown;
}

export type IntervalKind = "proved_clear" | "violation" | "unproved" | "contact_window" | "interference";

export interface Interval extends JsonRef {
  lo: number;
  hi: number;
  kind: IntervalKind;
  /** the limit of the stage that this interval comes from; null when its row has none */
  requirement_mm?: number | null;
  note?: string;
  /**
   * P11-E2. "operation": stated for (or synthesized over) every pair the operation evaluates. "stage": true only for
   * `pairs` of stage `stage`; a stage-scoped proved_clear is never drawn on the operation row.
   */
  scope?: "operation" | "stage" | string;
  stage?: string;
  pairs?: unknown[];
  pairs_note?: string;
  pair?: string[];
  /** P11-E2: a proved_clear of a PASS whose prerequisite is unmet; note names it. */
  conditional?: boolean;
}

export interface Sample extends JsonRef {
  value: number;
  distance_mm: number;
  /** Is it an overlap? Beside every distance that can be 0 (evidence.py): true, a common volume or one part inside the other; false, neither; null, not looked at. */
  overlap?: boolean | null;
  pair?: [string, string];
  source: "checker_evaluated";
  /** Phase 17: the row of Motion.pairs it belongs to. */
  pair_id?: string;
  /** The recorded distance is above what the checker measures exactly for this pair: an upper bound, never a clearance. */
  upper_bound?: boolean;
  /** Stage results: the search it comes from; a scenario other than the nominal geometry. */
  stage?: string;
  scenario?: string;
}

export interface PoseMark extends JsonRef {
  value: number;
  bracket?: [number, number];
  /** (moving, obstacle). */
  pair?: string[];
  pair_id?: string;
  faces?: Record<string, unknown> | FaceRole[];
  kind?: string;
  distance_mm?: number;
  /** Is it an overlap? Beside every distance that can be 0 (evidence.py): true, a common volume or one part inside the other; false, neither; null, not looked at. */
  overlap?: boolean | null;
  /** how deep, where the record has it */
  overlap_mm?: number;
  /** Proven for this one pair; `proved_withheld`: why the bound the result states is not shown. */
  proved_bound_mm?: number | null;
  proved_withheld?: string;
  worst_observed_mm?: number | null;
  requirement_mm?: number | null;
  upper_bound?: boolean;
  searched?: boolean;
  stage?: string;
  /** "nominal geometry": the record leaves out the operation's height variation, which is judged apart from it. */
  scope?: string;
  scenario?: Scenario;
  /** The recorded location of this event. */
  near?: Located;
}

/** Phase 17: one row of the checker's pair table. Names may repeat between rows; `id` never does. */
export interface PairRow extends JsonRef {
  id: string;
  /** (moving, obstacle). */
  pair: string[];
  roles: ("limiting" | "first_violation")[];
  evaluated: boolean;
  /** Declared contact ("end_of_travel", "usb_mating"): judged by its own certificate, never the limiting pair. */
  contact?: string;
  status?: string;
  requirement_mm?: number | null;
  exact_up_to_mm?: number;
  bound_mm?: number;
  bound_withheld?: string;
}

/**
 * Phase 17 (contract P1, P4, P5): the one curve a motion credits to its limiting pair, decided by the server. When it is
 * not available the view says why; no other pair takes its place.
 */
export interface LimitingCurve extends JsonRef {
  role: "limiting";
  available: boolean;
  reason?: { code: string; message: string };
  pair?: string[];
  pair_id?: string;
  /** Proven lower bound of this pair between its evaluated poses: nowhere above the proof, straight from point to point. */
  envelope?: [number, number][];
  /** How far it is drawn below the recorded values, because these are rounded. */
  lowered_mm?: number;
  /** Range of the motion the envelope covers. */
  covers?: [number, number];
  /** It does not cover the whole range; `partial_note` says why. */
  partial?: boolean;
  partial_note?: string;
  floor_mm?: number;
  band_mm?: number;
  /** The most the checker measures exactly for this pair; recorded distances above it are upper bounds. */
  exact_up_to_mm?: number;
  bound_mm?: number;
  bound_withheld?: string;
  /** false: every recorded distance is an upper bound, so the closest pair and pose are not established. */
  established?: boolean;
  message?: string;
  stage?: string;
  /** As PoseMark.scope of the limiting record. */
  scope?: string;
  coverage?: { scope: "pair"; pairs: number; evaluated: number; pruned: number; contact_pairs: number };
  note?: string;
}

export interface Motion {
  id: string;
  finding_id: string;
  kind: "translation" | "rotation";
  moving: string[];
  group?: { name: string; members: { alias: string; solid: string }[] };
  translation?: { direction: Vec3; from_mm: number; to_mm: number };
  rotation?: { axis_point_mm: Vec3; axis_direction: Vec3; from_deg: number; to_deg: number };
  param: { name: string; unit: "mm" | "deg"; min: number; max: number; convention: string };
  state?: SceneState;
  /**
   * Non-motion part of a moving solid's pose, as the JSON states it (origin offset, state rotation, tolerance
   * scenario). pose(key, v) = compose(motionPose(motion, v), base_poses[key] ?? I). See poses.ts scenePoses.
   */
  base_poses?: Record<string, Mat4>;
  /** tool_approach: the declared envelope (moving = "@env:NAME"); not a STEP solid, the viewer may draw it. */
  envelope?: Record<string, unknown>;
  tracks: {
    certified: Interval[];
    sampled: Sample[];
    /** The available Motion.curve's envelope and pair, repeated for documents and readers that predate it. */
    envelope?: [number, number][];
    envelope_pair?: string[];
    envelopes?: Record<string, [number, number][]> | unknown;
  };
  /** Phase 17: absent in documents of an older adapter. */
  curve?: LimitingCurve;
  pairs?: PairRow[];
  /** Does the record support what the result certifies for all its pairs together? If not, none of it is shown. `foreign`:
   * the file is not an unaltered run of this Workbench, so nothing it states is certified here. */
  certificate?: { complete: boolean; why: string[]; foreign?: boolean };
  /** The requirement the limiting record is judged against (its pair's, or its lift-off stage's). */
  floor?: { mm: number; pair?: string[]; pair_id?: string; stage?: string } & JsonRef;
  /** A lift-off asks for less near its seat: the limits along the way, against the part it sits on ("base") and against all others. Such a movement has no `pairs`. */
  limits?: { lo: number; hi: number; mm: number; against?: "base" | "others" | string }[];
  first_failure?: PoseMark;
  worst?: PoseMark;
  limiting?: PoseMark;
  witness_poses: { witness_id: string; value: number; mat4: Mat4; json_path?: string; base?: Mat4; precision_mm?: number }[];
  [extra: string]: unknown;
}

export interface ComparisonRow extends JsonRef {
  id: string;
  kind: string;
  presence: string;
  nominal?: { before?: string | null; after?: string | null };
  overall?: { before?: string | null; after?: string | null };
  /** null: the comparison does not record it */
  definition_changed?: boolean | null;
  margin_delta_mm?: number | null;
  /** the deciding statement of this check in each of the two results, each with its own limit; null: that side has none, or its result could not be read */
  statements?: { before: Statement | null; after: Statement | null } | null;
  coverage?: { before: Coverage | null; after: Coverage | null } | null;
  parts: string[];
  where?: Finding["where"];
  [extra: string]: unknown;
}

/** What is left of a comparison on the page: workflow/compared.ts lets nothing else through. */
export interface ComparisonView {
  before: { file?: string | null; project?: string | null; inputs?: unknown[]; verdict?: string | null };
  after: { file?: string | null; project?: string | null; inputs?: unknown[]; verdict?: string | null };
  /** null: the comparison does not record it */
  same_project?: boolean | null;
  same_requirements?: boolean | null;
  rows: ComparisonRow[];
  parts: {
    alias: string;
    change: string;
    moved_mm?: Vec3 | null;
    same_shape?: boolean | null;
    same_place?: boolean | null;
    /** true: proven the same (the same bytes of its file, and the same nodes in it); false: known to differ; null: not known. "unchanged" alone says only that volume, size and centre are equal */
    same_geometry?: boolean | null;
    /** what is known about the change, ready to show: "0.800 mm less in Z; the lower Z side of its box has not moved" */
    what?: string | null;
    solids_before: string[];
    solids_after: string[];
    /** Node selectors exactly as each side's result JSON states them; resolve via TreeNode.selector -> solids. */
    selectors_before?: string[];
    selectors_after?: string[];
    nodes_before?: { slot: number; node_path: string; selector: string; solids?: number }[];
    nodes_after?: { slot: number; node_path: string; selector: string; solids?: number }[];
  }[];
  /** the sides whose parts could not be read from their own result */
  unread?: ("before" | "after")[];
}

export interface EvidenceDoc {
  source: { path: string; sha256: string; kind: string };
  tool: Record<string, unknown>;
  verdict: { overall: Verdict | string; nominal?: string | null; tolerance?: string | null; procedures?: string | null };
  inputs: { slot: number; role?: string; file: string; sha256: string; solids?: number }[];
  /** `sha256`: of the project file as the run read it */
  project?: { name: string; file: string; sha256?: string };
  findings: Finding[];
  motions: Motion[];
  comparison?: ComparisonView;
  unsupported: ({ code: string; message: string } & JsonRef)[];
  warnings: string[];
  /** The step in which the checker records its numbers, and what that means for the certified ones. */
  precision?: { step_mm: number; note: string };
  [extra: string]: unknown;
}

// ---------------------------------------------------------------------------------------------- 3.6 / 3.7
/** One run of a project and the STEP files that it checked (server/deliveries.py). */
export interface Delivery {
  result: string;
  result_sha256: string | null;
  verdict: string | null;
  /** ISO, UTC */
  finished_at: string | null;
  files: { role: string; name: string; sha256: string }[];
  /** the same contents as the project holds now, wherever the file lies */
  as_now: boolean;
  /** another file than the project declared then or declares now */
  trial: boolean;
}

export interface ProjectSummary {
  path: string;
  /** of the project file's bytes; absent: the server does not say it */
  sha256?: string;
  name: string;
  inputs: { role: string; file: string; exists: boolean }[];
  /** per input, of the bytes now; null: unreadable */
  input_sha256?: Record<string, string | null>;
  parts: { alias: string; input: string; select: string | string[] }[];
  requirements: { id: string; kind: string }[];
  procedures: { id: string; operations: { id: string; kind: string; state?: string }[] }[];
  tolerances: { id: string; kind: string }[];
  raw_errors: string[];
}

export type JobRequest =
  | { kind: "project_check"; project: string; out?: string; inputs?: Record<string, string>; baseline?: string; no_tolerance?: boolean }
  | { kind: "compare"; before: string; after: string; out?: string }
  | { kind: "report"; result: string; out?: string }
  | { kind: "replay"; result: string; out?: string }
  | { kind: "dfma_check"; project: string; out?: string; cad_inputs?: string[] }
  | { kind: "dfma_select"; project: string; out?: string }
  | { kind: "dfma_fdm"; project: string; out?: string };

export interface Job {
  id: string;
  /** Phase 16 rc2: false once the run is past its commit point (a cancel is then refused as too late) */
  cancellable?: boolean;
  kind: JobRequest["kind"];
  argv: string[];
  cwd: string;
  started_at: number;
  finished_at?: number | null;
  state: "queued" | "running" | "done" | "cancelled";
  exit_code?: number | null;
  verdict?: Verdict | null;
  /** a quarantined engine's own word (DFMA, P12-E4): never a verdict */
  engine_verdict?: string | null;
  /** P13-E6: the results the output rests on (baseline; compared pair), with their provenance at submission */
  basis?: { role: string; file: string; sha256: string | null; provenance: string }[];
  uncertified?: boolean;
  error_reason?: string | null;
  outcome?: string | null;
  outputs: { result?: string; html?: string; log?: string };
  /** Phase 18: what the files of a run are not: certificates */
  outputs_note?: string;
  log_tail: string;
  request?: JobRequest;
  /** Last progress line of the log (phase 12). */
  progress?: string;
  elapsed_s?: number | null;
  inputs_sha?: Record<string, string | null>;
  changed_during_run?: string[];
}

/** POST /api/stale (phase12/SPEC.md I3): is a result still evidence for the files on disk? */
export interface Staleness {
  stale: boolean | null;
  reasons: string[];
  checked: { file: string; what: string; recorded: string; now: string | null }[];
  /** phase 13 (lane Q D1): whether this Workbench's own run wrote the result (only "run" can be current) */
  provenance?: {
    status: "run" | "imported" | "altered";
    why: string | null;
    /** P13-E6: a run whose embedded revision comparison rests on a baseline this Workbench did not run */
    baseline?: { status: "imported" | "altered"; why: string } | null;
  } | null;
}

// ---------------------------------------------------------------------------------------------- 2 misc endpoints
export interface Health {
  app: string;
  version: string;
  tool_version: string;
  kernel: string;
  python: string;
  token_ok: boolean;
  /** where the server keeps the results of runs that belong to no project folder */
  runs_folder?: string;
  /** Phase 16 (W3): "viewer_only" when the server has no qualified result channel (jobs, compare, current status and
   * report export are refused with 503 viewer_only); absent on older servers (treated as full). */
  mode?: "full" | "viewer_only";
  viewer_only?: { reason: string; note: string } | null;
  result_channel?: { qualified: boolean; method: string; reason: string | null; checked_at: number | null; simulated: boolean };
  transport?: string;
}

export interface ExampleEntry {
  id: string;
  title: string;
  description: string;
  kind: string;
  files: { step: string[]; project?: string; results: string[]; comparison?: string };
}

export interface FsEntry {
  name: string;
  path: string;
  kind: "dir" | "step" | "toml" | "json" | "html";
  size: number;
  mtime: number;
}

export interface FsListing {
  path: string;
  parent: string | null;
  entries: FsEntry[];
}

// ---------------------------------------------------------------------------------------------- 4 Viewer
export interface FaceSel {
  solid: string;
  face_index: number;
}

export interface Selection {
  solids: string[];
  faces: FaceSel[];
}

export type HighlightRole =
  | "selected"
  | "hover"
  | "moving"
  | "base"
  | "obstacle"
  | "limiting"
  | "fail"
  | "inconclusive"
  | "pass"
  | "changed"
  | "unsupported";

export interface Highlight {
  solid: string;
  face_index?: number;
  role: HighlightRole;
  /** Optional override; otherwise the viewer's palette for the role. CSS color string. */
  color?: string;
}

export interface Marker {
  id: string;
  xyz_mm: Vec3;
  kind: "failure" | "limiting" | "where" | "probe" | "measure";
  label?: string;
}

export interface SectionState {
  enabled: boolean;
  /** Unit normal in the assembly frame. */
  normal: Vec3;
  offset_mm: number;
  flip: boolean;
  cap: boolean;
}

export type StandardView = "front" | "back" | "left" | "right" | "top" | "bottom" | "iso";

export interface PickEvent {
  solid: string | null;
  face_index: number | null;
  point_mm: Vec3 | null;
  button: number;
  shift: boolean;
  ctrl: boolean;
  alt: boolean;
  meta: boolean;
  /** Client coordinates, for context menus. */
  client: [number, number];
}

export interface CameraEvent {
  projection: "perspective" | "orthographic";
  /** World-space mm per screen pixel at the target, for scale readouts. */
  mm_per_px: number;
}

export type ViewerEvent = "pick" | "hover" | "camera" | "dblpick";

export interface ViewerAPI {
  mount(el: HTMLElement): void;
  loadModel(info: ModelInfo, meshes: SolidMesh[]): void;
  clearModel(): void;
  setVisibility(keys: string[], visible: boolean): void;
  showAll(): void;
  isolate(keys: string[] | null): void;
  setOpacity(keys: string[], opacity: number): void;
  setSelection(sel: Selection): void;
  highlight(h: Highlight[]): void;
  /** the measuring tool is on: faded parts can be picked, too */
  setMeasuring?(on: boolean): void;
  setPose(poses: Record<string, Mat4>): void;
  setProjection(p: "perspective" | "orthographic"): void;
  getProjection(): "perspective" | "orthographic";
  viewStandard(v: StandardView): void;
  viewStandardAt(v: StandardView, xyz: Vec3, radius_mm: number): void;
  fit(keys?: string[]): void;
  focusPoint(xyz: Vec3, radius_mm: number): void;
  /** Frame two parts from a direction in which the gap between two points of them is seen across, not end on, and is not covered by either. */
  lookAtGap?(a: Vec3, b: Vec3, keys: string[], along: Vec3 | null): void;
  setSection(s: SectionState): void;
  setAxesVisible(b: boolean): void;
  setEdgesVisible(b: boolean): void;
  showMotionAxis(m: Motion | null): void;
  /** `needs_mm`: the gap a requirement asks for between these parts; written under the measured one. */
  /** `tentative`: no finding, but the preview of a form or a place that the scan suggests; drawn dashed and called so */
  showMeasurement(m: Measurement | null, needs_mm?: number | null, tentative?: "preview" | "scan" | null): void;
  showMarkers(markers: Marker[]): void;
  /**
   * Revision overlay: draws `meshes` (solids of another revision, e.g. the changed parts before the change) as a
   * translucent ghost over the main model, in their own CAD pose. null removes it.
   */
  setOverlay(meshes: SolidMesh[] | null, opts?: { color?: string; opacity?: number; label?: string }): void;
  on(event: "pick" | "dblpick" | "hover", cb: (e: PickEvent) => void): () => void;
  on(event: "camera", cb: (e: CameraEvent) => void): () => void;
  screenshot(): string;
  /** The graphics context was lost (false) or is back (true). */
  onContext?(cb: (alive: boolean) => void): () => void;
  /** Solids drawn as faint ghosts at another pose (the end of a travel), over the model. null removes them. */
  /** Names written at some parts (the pair of a finding). */
  setNames?(names: { key: string; text: string; color: string }[]): void;
  setGhosts?(ghosts: { keys: string[]; mat4: Mat4 } | null): void;
  resize(): void;
  dispose(): void;
}

// ---------------------------------------------------------------------------------------------- helpers
export function decodeMesh(m: SolidMeshB64): SolidMesh {
  return {
    key: m.key,
    positions: new Float32Array(b64ToBuffer(m.positions)),
    normals: new Float32Array(b64ToBuffer(m.normals)),
    indices: new Uint32Array(b64ToBuffer(m.indices)),
    faces: m.faces,
    edges: new Float32Array(b64ToBuffer(m.edges)),
  };
}

export function b64ToBuffer(b64: string): ArrayBuffer {
  if (!b64) return new ArrayBuffer(0);
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

export const IDENTITY: Mat4 = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
