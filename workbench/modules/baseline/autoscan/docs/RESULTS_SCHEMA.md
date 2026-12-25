# AutoScan result: `motioncheck.autoscan/1`

`autoscan scan ... --out scan.json` writes one JSON object (UTF-8, no NaN or Infinity; a value that could not be
established is `null`). Lengths are mm, volumes mm^3, areas mm^2, angles degrees; coordinates are in the assembly frame
at the CAD pose. Solid keys (`@slot:path`), selectors and face indices (1-based, `TopExp_Explorer` order) are the
MotionCheck checker's and the Workbench's, so any finding can be shown, measured and turned into a project without
translation.

A result never contains a PASS, a verdict or a verified fix. Verdicts come only from `bin/motioncheck`.

## Top level

| key | type | meaning |
|---|---|---|
| `schema` | string | `motioncheck.autoscan/1` |
| `tool` | object | `name`, `version`, `source_sha256` (hash of the `autoscan` package source and profiles), `checker` (path of the imported `motioncheck` package and SHA-256 of `step_loader.py` and the Workbench's `features.py`), `python`, `platform` |
| `run` | object | `status` (`complete` or `partial`), `complete` (bool), `started_utc`, `seconds`, `budget_s`, `stopped_because` (null, or why the scan stopped: cancel signal, cancel file, budget), `argv` |
| `inputs` | list | per STEP file: `slot`, `path`, `sha256`, `bytes`, `schema`, `originating_system`, `length_units` (`[{unit, mm_per_unit}]` as declared), `unit_conversion` (`file_unit`, `mm_per_unit`, `loaded_over_raw`, `consistent`), `loaded_extent_mm`, `placement_check` (the loader's cross-check), `bodies_in_text` |
| `profile` | object | `name`, `title`, `description`, `source`, `sha256`, `values` (every threshold used), `basis` (one line per value), `assumptions` (sentences printed in every output) |
| `coverage` | object | see Coverage |
| `summary` | object | `findings`, `groups`, `by_priority` (`P1`..`P4`), `by_kind`, `by_check`, `needs_user_input` |
| `findings` | list | see Finding; sorted by priority, check, descending score, id |
| `groups` | list | see Group; sorted the same way |
| `proposals` | list | see Proposal |
| `intent` | object or null | the intent file applied: `path`, `acknowledgments`, `applied_to` (finding ids), `stale` (acknowledgments whose geometry changed), `groups` |
| `inventory` | object | see Inventory |
| `motion` | object or null | see Motion |
| `never_covered` | list of strings | what no AutoScan finding covers |

A scan stopped by a setup error (unreadable, empty or truncated STEP) writes `{"schema", "run": {"status":
"setup_error", "complete": false, "error", "kernel_messages"}, "findings": [], "proposals": []}` and exits 3. In the
CLI, lines OCCT's STEP reader prints are collected into `run.kernel_messages` (and shown on stderr), never mixed into
the summary on stdout.

## Coverage

`coverage.complete` is true only when every stage finished and no planned unit was skipped. Otherwise
`run.status` is `partial` everywhere (JSON, text, HTML) and the exit code is 5.

| key | meaning |
|---|---|
| `planned_units`, `evaluated_units`, `skipped_units`, `unresolved_units` | totals over stages; unresolved = evaluated but undecided (listed as `coverage` findings or in the stage's errors) |
| `evaluated_fraction` | evaluated / planned |
| `incomplete_stages`, `failed_stages` | stage names |
| `stopped_because` | present when the run stopped early |
| `stages` | per stage: `stage`, `title`, `status` (`done`, `partial`, `skipped`, `failed`), `planned`, `done`, `unresolved`, `skipped`, `seconds`, `notes`, `errors` |
| `kernel_verification` | Boolean bookkeeping: `verified` (recomputed in a rotated frame), `disagreements`, `resolved_by_third` (a Cut decided), `unresolved` (withheld after disagreement or contradiction, never read as zero), `aligned_rechecks` (results at or below the volume tolerance rechecked in frames aligned with the geometry's axis: a corridor's axis, a contact cylinder's axis), `aligned_accepted` (general-frame results replaced by two agreeing aligned-frame values whose result lies in both solids), `zero_contradicted` (results disproved by an exact ball inside both solids), `proofs` (those balls: point, radius, lower bound), `aligned` (each accepted aligned-frame volume: what, both aligned values, the general-frame value, the frame), `withheld` (why each withheld corridor volume was withheld), `untrusted_for_classification` (open or inside-out solids: no point classification is drawn from them) |

Stages in order: `load`, `inventory`, `features`, `broadphase`, `pairs`, `geometry_checks`, `interference`,
`connectivity`, `clearance`, `alignment`, `openings`, `directions`, `sequence`, `motion_findings`, `tool_access`,
`repeated` (and `proposals` when it fails).

## Finding

| key | type | meaning |
|---|---|---|
| `id` | string | `F-<check>-<10 hex>`: hash of check, class, sorted component keys and a float-free geometric key (face indices, feature ids, direction label). Stable for the same inputs |
| `check`, `check_name` | string | `C00`..`C13` (C00 identity was added by erratum) |
| `also_checks` | list | other checks this one finding also answers (a shallow planar overlap is C04 and C06) |
| `classification` | string | the class within the check (see `docs/CHECKS.md`) |
| `kind` | string | `defect` (a geometric fact that is very likely wrong), `review` (needs engineering judgement or intent), `info` (a classified intended condition), `coverage` (something that could not be decided) |
| `title`, `explanation` | string | one line; full explanation with the measured facts |
| `components` | list | `{key, selector, label, component, role}`; for removal findings also `unit` and `solids` |
| `faces` | list | `{solid, face_index, surface}` |
| `location_mm` | [x, y, z] or null | where to look |
| `witness` | object or null | the reproducible evidence; `query` names its type (below) |
| `measured` | list | `{name, value, unit}`; the first entry is the primary value used for grouping |
| `thresholds` | list | `{name, value, profile, basis}` |
| `assumptions` | list of strings | every assumption the finding rests on |
| `evidence` | string | `exact_measurement`, `exact_witness`, `exact_certificate`, `inferred_intent`, `screening_threshold`, `unresolved` |
| `confidence` | string | `high`, `medium`, `low`: how sure the interpretation is. The measurements are taken on the B-rep solids and not on a mesh; between curved parts the geometry kernel searches the closest place and can miss it (`docs/CHECKS.md`) |
| `priority` | int | 1 likely defect, measured; 2 review, measured; 3 review resting on inference or a screening band; 4 information |
| `score` | float | ordering within a priority (larger first) |
| `action` | string | what to investigate or change |
| `needs_user_input`, `user_input` | bool, string | whether a designer's answer is needed, and the question |
| `group`, `related`, `proposals` | ids | its group, linked findings, proposals derived from it |
| `acknowledged` | object or null | set by an intent file: `by`, `date`, `reason`, `proposal`, `intent_file`; or `{stale: true, note}` when the geometry changed since. An acknowledged finding is P4 and keeps `priority_before_acknowledgment` |
| `interference` | object | C04/C03 only: the classification record (`cls`, and `fit`, `insertion`, `remainder`, `planar` when present) |

### Witness queries (`autoscan replay` re-measures the first six from the STEP files)

| `query` | fields | replay |
|---|---|---|
| `exact_distance` | `a`, `b`, `pose`, `distance_mm`, `points_mm` | full-solid distance |
| `boolean_common` | `a`, `b`, `pose`, `volume_mm3`, `common_bbox_mm`, and `aligned_frame` (`origin_mm`, `axis`, `x`) when the volume came from aligned frames | the same decision: verified Boolean, then the recorded aligned frame |
| `point_inside` | `a`, `b`, `point_mm`, and for ball proofs `ball_radius_mm`, `volume_lower_bound_mm3`, `note` | exact classification and depth of the point |
| `face_gap` | `a`, `b`, `face_a`, `face_b`, `gap_mm`, `area_mm2` | plane offsets of the two faces |
| `corridor_common` | `start_mm`, `direction`, `radius_mm`, `length_mm`, `blocker`, `volume_mm3`, `first_hit_mm`, `first_hit_bound_mm` (a proven upper bound when the hit was not measured), `common_bbox_mm` | rebuilt cylinder, the same decision (verified Boolean, then frames aligned with the corridor); a blocker proven by a ball (volume null) is not replayable by a Boolean |
| `translation_witness` | `moving`, `obstacle`, `direction`, `first_contact_s_mm`, `witness_s_mm`, `common_volume_mm3`, `contact_point_mm` | the moving solids translated by `witness_s_mm`, verified Boolean |
| `hole_axes` | `hole_a`, `hole_b`, `axis_a`, `axis_b` | axis offset, holes re-recognised |
| `contact_graph`, `removal_analysis`, `hole_diameters`, `definition_signatures`, `instance_relationships`, `hole_group`, `witness_verification` | composite evidence | not replayable by one query |

## Group

`{id, check, check_name, classification, kind, count, priority (lowest of members), score, title, representative,
members, components}`. Members share check, class and kind, and either (a) components that are instances of the same
definitions in the same roles with the primary value in the same 2-significant-digit bucket, or (b) for C05, C06 and
C12, the same anchor solid (the largest involved) and the same value to 0.001 mm, whatever the other parts are (a
systematic offset such as an ECAD export convention).

## Proposal

| key | meaning |
|---|---|
| `id` | `P-<10 hex>`, hash of kind and construct |
| `kind` | `clearance`, `move`, `tool_approach`, `pcb_mounting`, `group` (with its insertion), `intent` (an acknowledgment) |
| `status`, `authoritative` | always `proposed` and `false` in a scan result; `autoscan confirm` sets `confirmed`/`true` in the audit record it writes |
| `title`, `rationale`, `inferred` | what it is, why, and what was inferred |
| `fields` | editable values: `{value, unit, source (profile:NAME, inferred, autoscan default), basis, confirm_required}` |
| `construct` | the structured requirement (solid keys, directions, strokes, obstacles) |
| `from_findings` | finding ids |
| `toml` | the checker project text (a minimal project around this proposal) or the intent-file entry |
| `validation` | `{validated, by, error}`: `motioncheck.project.load_project` on the TOML (null for intent entries) |

## Inventory

`loader`, `files`, `non_solid_bodies`, `counts` (files, solids, components, definitions, repeated_definitions, faces,
multi_solid_components, max_depth), `model_bbox_mm`, `solids` (key, selector, label, component, slot, path,
definition, volume, area, centroid, bbox, principal moments, faces, face_types, max_tolerance_mm, valid, free_edges),
`components`, `definitions` (`{id, instances, count, volume_mm3, label, shared_shape_definition}`), `tree` (files,
assemblies, components, solids), `features` (summary of the Workbench recognizer's report: counts, notes, errors),
`duplicate_solid_keys`, `relationships`: `pairs` (every non-far pair: status touching / interfering / near /
unresolved, distance, contact type and area, common volume), `coaxial_fits` (shank or pin in a clearance hole: radial
gap, diameters, axis), `other` (aligned holes, hole access per mouth, tool access per fastener).

## Motion

`units` (per unit: `unit`, `kind` (component or joined), `solids`, `joined` (why), `directions`: `{label, vector,
reasons, natural, assembled_state (free, blocked, unresolved, assumed), first_blocker, first_blocker_relation (status,
rule, s_contact, s_witness, volume, intrusion, point, verified ...), unresolved_against, assumed}`,
`removal_order`), `sequence` (`{step, unit, direction, status}`), `not_removed`, `relations_evaluated` (counts by
status and rule, seconds), `method`.

## Exit codes

0 complete; 1 complete and `--fail-on` matched; 2 usage; 3 input or setup error; 4 internal error; 5 partial.

## Hole access records (`inventory.relationships.other`, kind `hole_access`)

`mouths` maps each open end (`entry`, `exit`) to `open`, `interface` (it meets a coaxial hole of the stack),
`covered` (blocking material within `mouth_zone_mm`, measured or proven by a bound), `obstructed` (blocking material
farther out, measured), or `blocked` (material proven in the corridor by an exact ball, its distance not measured and
not provably within the mouth zone); or `filled_by` (parts passing through the hole). A corridor whose volume was
withheld leaves the mouth undecided and gives a C07 `access_unresolved` coverage finding.
