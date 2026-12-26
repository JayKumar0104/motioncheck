# Verdicts, evidence and information classes

motioncheck-ecad follows MotionCheck's verdict rules. A verdict is never better than the evidence behind it.

| Verdict | Exit | Meaning |
|---|---|---|
| PASS | 0 | Every finding is proved: the clearance, net of the declared tolerances and the registration uncertainty, is at least the requirement plus the band (0.005 mm), on geometry that can prove it. For distances that means a closed form between flat faces and straight edges, and a proven closest place where a part is curved (below). |
| FAIL | 1 | At least one demonstrated violation: exact geometry on both sides, a violation larger than the band and the registration uncertainty, or a tolerance scenario re-measured exactly that violates. |
| INCONCLUSIVE | 3 | Anything unproven: missing models, approximations, values within the band, unresolved tolerance ranges, an ambiguous or uncertain registration, unsupported input, kernel failures. A setup error (an unreadable or contradictory project) is also exit 3 and never PASS. |
| (internal error) | 4 | A crash; the result says `"status": "internal_error"`. |

Exit 2 is command-line misuse or an unreadable input given on the command line.

The run's overall verdict is the worst check verdict (FAIL > INCONCLUSIVE > PASS). A run whose registration is
ambiguous, failed or in conflict does not run any geometric check: `"verdict": "INCONCLUSIVE"` with `"blocked"`
naming the reason (`registration_ambiguous`, `registration_failed`, `registration_conflict`).

## Distances: what is proven, and what is the kernel's

Between flat faces and straight edges the kernel's distance is a closed form. For cylinders, cones, balls, rings and free-form faces the kernel
only searches the closest place, and can miss it by millimetres. Every distance of a check, and every stroke, with such a part is therefore
held against the Workbench's own search (`app/workbench/server/closest.py`, which the module finds beside itself): a PASS rests on what that
search proves, a FAIL on two points that lie on both parts. What it cannot prove (an offset surface, too much work) is INCONCLUSIVE
`not_proven`, or `coverage_gap` for a stroke. Without that file nothing about curved parts passes.

Not proven by anybody: Boolean results. These are common volumes (interference is a volume above 0.001 mm³), the part of a body above or
below the board, the material beside the board's edge, the available height; and which faces belong to a hole, a boss or a support.

## Evidence classes of component geometry

| Class | What it is | Can prove PASS | Can demonstrate FAIL |
|---|---|---|---|
| `exact` | B-rep of a STEP/IGES model (KiCad library model, declared model file, or a solid taken from the assembly) placed by the footprint transform | yes | yes |
| `envelope` | a declared outer envelope (boxes, cylinders) or the declared lead protrusions; conservative | yes | **no**: an overlap is `envelope_overlap`, INCONCLUSIVE |
| `courtyard` | the courtyard extruded to a stated height; an approximation | no | no |
| `none` | no body above the copper: board-only footprints, footprints excluded from both BOM and position files, DNP parts, declared `no_body`; always listed with the basis | (nothing to check) | |
| `missing` | the part has a body and no usable geometry. **Never treated as empty space**: its findings are INCONCLUSIVE `missing_model`, the sweep lists it, and the available height over it is reported | no | no |

Declared check envelopes (a screw head, a driver, a plug overmold, an access profile) are the requirement itself: they
are treated as exact for that check.

A model with a non-unity scale is placed as KiCad places it (KiCad 10 applies the scale) and every finding that uses it
is at best INCONCLUSIVE `model_scale_suspect` until the scale is confirmed.

## Information classes

Every finding lists what it rests on, in four classes:

* **measured** - read from the design files or computed from their geometry (KiCad outline, holes, footprint
  placements and models; STEP solids; exact distances);
* **declared** - stated in the project file (requirements, tolerances, envelopes, profiles, plug geometry, assembly
  states, explicit transforms, datum offsets);
* **inferred** - derived by a rule that may be wrong (mounting-hole classification from library names, a connector
  axis from the nearest board edge, "no body" from BOM/position exclusions, a profile from a model section);
* **missing** - needed and absent (a model, a screw size, a plug geometry). Missing information never produces PASS.

## Tolerances

`[tolerances]` values are worst-case ranges (no statistics):

* `board_position_mm = [x, y, z]` - the board's float in its mounts, a box in the board frame. Rigid translations
  change any distance by at most their length, so the first bound is `clearance - |box|`; when that is not enough, the
  box is split into Lipschitz cells (exact distances at the cell centres) until the requirement is proved over the
  whole box, a shifted pose violates it (FAIL `fails_within_tolerance`), or the budget runs out (INCONCLUSIVE
  `tolerance_unresolved`).
* `enclosure_profile_mm`, `component_profile_mm`, `board_outline_mm`, `board_thickness_mm` - uniform surface offsets; each reduces a distance
  by exactly its value (exact, no bound needed).
* `hole_position_mm` (position zone diameter), `hole_diameter_mm` (±), `mount_position_mm` - mounting hole fit.

Rotational tolerances are not supported (as in MotionCheck for boards and mounts). Which tolerances each check applies is listed in
`docs/CHECKS.md` ("Tolerances per check"); installation sweeps are evaluated at the nominal pose.

## Registration uncertainty

Registration residuals become an uncertainty `u` (the largest residual plus its rotation lever arm across the board).
PASS needs `clearance - tolerances - u >= requirement + band`; FAIL needs a violation larger than `u + band`. A board
registered on an exact board solid or exact mount axes has `u = 0`.

## Reason codes

`missing_model`, `approximate_geometry`, `not_proven`, `envelope_overlap`, `near_threshold`, `tolerance_unresolved`,
`fails_within_tolerance`, `enters_in_the_play`, `opening_not_located`, `selector_unmatched`, `no_minimum`, `proved_with_cells`, `registration_uncertain`, `interference`, `contact`, `clear`,
`model_scale_suspect`, `hole_misaligned`, `not_seated`, `support_penetrates`, `no_support_face`, `no_partner`,
`ambiguous_partner`, `screw_unknown`, `seating_unknown`, `unsupported`, `unstable`, `stable`, `no_wall`, `bad_profile`,
`plug_geometry_missing`, `plug_blocked`, `certified`, `coverage_gap`, `blocked`, `keepout_violation`,
`mcad_board_differs`, `board_revision_changed`, `electrical_only`, `enclosure_changed`, `mate_out_of_range`,
`unverified_datums`, `in_range`, `evaluation_failure`, `fastener_seat_mismatch`, `model_scale_suspect`, `module_not_found`, `unknown_ref`, `transform_missing`.

Registration problem codes: `ambiguous`, `mirrored`, `unit_mismatch`, `scale_mismatch`, `not_rigid`, `no_match`,
`no_board_solid`, `no_mount_features`, `no_support_plane`, `too_few_holes`, `hole_outlier`, `holes_unmatched`,
`outline_mismatch`, `explicit_contradicted`, `unexpected_placement`, `degenerate`, `residual_high`.
