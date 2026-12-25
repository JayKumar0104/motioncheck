/** Contract types of the restricted tolerance calculator (workbench/server/stackcalc, phase13/SPEC.md S1-S6). */

export interface StackSource {
  kind?: string | null;
  ref?: string | null;
  revision?: string | null;
  uncertainty?: string | null;
}

export interface StackDimensionModel {
  name: string;
  title?: string | null;
  nominal?: string | null;
  lower?: string | null;
  upper?: string | null;
  source?: StackSource | null;
  source_lower?: StackSource | null;
  source_upper?: StackSource | null;
  note?: string | null;
  /** UI only (never written): how the range was entered */
  _mode?: "symmetric" | "deviations" | "limits";
}

export interface StackTermModel {
  dimension?: string | null;
  coefficient?: string | null;
  constant?: string | null;
  source?: StackSource | null;
  note?: string | null;
}

export interface StackModel {
  schema?: string | null;
  stack: { id?: string | null; title?: string | null; band?: string | null; variables?: string | null; note?: string | null };
  requirement: { kind?: string | null; limit?: string | null; source?: StackSource | null };
  dimensions: StackDimensionModel[];
  terms: StackTermModel[];
}

export interface Num {
  exact: string;
  decimal: string;
  terminating: boolean;
}

export interface StackProblem {
  code: string;
  path: string;
  message: string;
}

export interface DimResult {
  name: string;
  title: string;
  net_coefficient: Num;
  nominal: Num;
  lower: Num;
  upper: Num;
  effective_lower: Num;
  effective_upper: Num;
  widened: boolean;
  text: { nominal: string; lower: string; upper: string };
  cancelled: boolean;
  active: "lower" | "upper" | null;
  active_value: Num | null;
  contribution: Num;
  shift_from_nominal: Num;
  span: Num;
  share: Num;
  margin_sensitivity: Num;
  source_lower: StackSource;
  source_upper: StackSource;
  shared_source: boolean;
  active_source: StackSource | null;
}

export type StackOutcome = "clears" | "violates" | "open_band" | "open_assumption";

export interface StackResult {
  id: string;
  kind: "min" | "max";
  limit: Num;
  band: Num;
  constant: Num;
  worst: Num | null;
  best: Num | null;
  nominal: Num;
  margin: Num | null;
  nominal_margin: Num | null;
  outcome: StackOutcome | null;
  band_outcome: StackOutcome;
  assumptions: { where: string; dimension: string | null; endpoint: string | null; ref: string }[];
  witness: Record<string, Num>;
  dimensions: DimResult[];
  controlling: string[];
  cancelled: string[];
  total_span: Num;
}

export interface Verification {
  status: "agrees" | "disagrees" | "refused";
  method: string;
  corners: number;
  checks: { check: string; ok: boolean; detail: string }[];
  reason?: string;
}

export interface Authority {
  enabled: boolean;
  state: string;
  label: string;
  reason: string | null;
  policy_sha256: string | null;
  basis?: string;
  never?: string[];
}

export interface StackCompute {
  problems: StackProblem[];
  valid: boolean;
  result: StackResult | null;
  verification: Verification | null;
  authority: Authority;
  calculator: { version: string; source_sha256: string };
  input_sha256: string | null;
  expression: string | null;
  outcome_text: string | null;
  withheld: string | null;
  text?: string;
}

export interface StackRecordStatus {
  path: string;
  status: "matches" | "STALE" | "FOREIGN";
  why: string | null;
  created_at?: string;
  nonce?: string;
  recorded_margin?: Num | null;
  recorded_outcome?: string | null;
  count?: number;
}

export interface StackDoc {
  path: string;
  folder: string;
  sha256: string;
  text: string;
  model: StackModel | null;
  comments: boolean;
  compute: StackCompute;
  record: StackRecordStatus | null;
  read_only?: string | null;
}

export interface StackListEntry {
  path: string;
  id: string;
  title: string | null;
  valid: boolean;
  problems: number;
  outcome: StackOutcome | null;
  margin: Num | null;
  verification: string | null;
  error?: string;
}

export interface StackList {
  folder: string;
  stacks_dir: string;
  exists: boolean;
  stacks: StackListEntry[];
  authority: Authority;
  read_only?: string | null;
}
