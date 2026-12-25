# AutoScan checks: method, classes, evidence and limits

All values below are queries of the B-rep solids unless the evidence
column says otherwise; "exact" means that, and not that the value is proven: between flat faces and straight edges the kernel's distance is a
closed form, for cylinders, cones, balls, rings and free-form faces it is a search that can miss the closest place by millimetres. A
scan can therefore miss a clearance or an overlap there, and a direction that it calls free is not a proof. Verdicts come from the checker
runs of the Workbench, which prove such distances; thresholds come from the selected profile (`docs/PROFILES.md`). Kind: **D** defect, **R** review,
**I** information, **C** coverage. Priority P1..P4.

## Shared machinery

- **Loading**: the checker's `motioncheck.step_loader.load_steps` (placement cross-checked against OCCT).
- **Local frame**: every distance and Boolean runs with both shapes translated near the origin (whole millimetres;
  results are translation invariant, precision is not).
- **Verified Booleans**: a Boolean whose result a finding rests on is recomputed in a rotated frame; on disagreement a
  Cut-based value decides by agreement with one of the two, else the result is withheld (`unresolved`). A split of a
  solid must conserve its volume.
- **Broad phase**: sort-and-sweep on conservative boxes (`BRepBndLib.Add`, contain their shapes) within
  R = max(clearance, near band) + 0.05 mm.
- **Narrow phase**: exact distance on the faces that can be within R; containment by point classification; contact
  tolerance max(1e-4 mm, tolerance A + tolerance B); a Boolean decides touching (common volume <= 1e-3 mm^3) or
  interfering.
- **Features**: the Workbench's recognizer (holes, screws, hole groups, PCB patterns), imported unchanged.

## Checks

| check | classes (kind, priority) | method | evidence | limits |
|---|---|---|---|---|
| C00 identity | `ambiguous_identity` (R, P2) | two solids with one occurrence path | exact | |
| C01 invalid geometry | `invalid_brep`, `open_shell`, `negative_volume`, `sliver` (D, P1); `surface_body`, `not_measured`, `validity_unknown` (C) | `BRepCheck_Analyzer`, free edges, volume, extents | exact | a surface body is never analysed by any check |
| C02 units and coordinates | `placement_mismatch`, `unknown_units`, `unit_not_applied`, `frame_mismatch` (D, P1); `mixed_units`, `implausible_size` (R, P2); `loose_tolerance`, `far_from_origin`, `frame_suspect` (R, P3); `non_mm_units` (I) | declared units from the STEP text (`motioncheck.doctor.StepText`), loaded/raw size ratio, extents, shape tolerances, the doctor's multi-file frame rule | exact | far = beyond 10 m; implausible = under 1 mm or over 5 m |
| C03 duplicates | `duplicate` (same definition, common >= 99 % of the smaller), `coincident` (>= 90 % of the larger) (D, P1) | pair Boolean | exact | |
| C04 interference | `unexplained`, `contained`, `fastener_overrun` (D, P1); `interference_unresolved` (coverage, P2: a pair the kernel could not decide, named); `nested_insertion` (R, P2); `shallow_planar_overlap`, `cylindrical_fit_ambiguous`, `intra_component` (R, P3); `thread_engagement`, `press_fit` (I, P4) | verified common volume (rechecked in the contact cylinder's frame when at or below the tolerance at a curved contact, E11); classes by coaxial cylinder fits (radius ratio, press-fit band), Boolean subtraction of the fit annulus (the remainder is measured; the annulus carries 1e-4 mm radial and 0.002 mm axial slack, so a remainder adjoining the fit can read low by at most that shell's volume, 0.0043 mm^3 on a 6 mm fit), planar overlap depth, insertion slab test | exact volumes; class = inferred intent | threads, fit length and fastener strength are not modelled; a modelled helical thread is B-spline and cannot be classified (it reads as unexplained) |
| C05 clearance | `below_screening_clearance` (R, P3) | exact minimum distance below the profile's static clearance, at the CAD pose | exact distance, screening threshold | one condition per pair (a pair that touches elsewhere is not re-examined for local clearance); coaxial clearance fits (a shank in its clearance hole) are relationships, not findings; a floating part's gap is reported once, by C12 |
| C06 near-coincident | `near_coincident_gap` (parts do not touch), `secondary_seat_gap` (they touch elsewhere) (R, P3) | anti-parallel planar face pairs with gap in (contact tol, near band], positive exact overlap area | exact | faces tilted by more than 0.5 deg are not paired |
| C07 openings | `enclosed_opening` (R, P2), `covered_mouth`, `obstructed_mouth` (R, P3); holes under 1.6 mm are I, P4 | corridor cylinder (hole radius - 0.01) outward from each open mouth for `corridor_length_mm`; verified Boolean, rechecked in frames aligned with the corridor when at or below the tolerance (E11); first hit = exact extent | exact | interfaces inside a coaxial hole group and parts that engage or pass through the hole (coaxial cylinder, span of 80 % of the bore, or containing its axis: fastener, pin, wire, lead, locating stub) are excluded; other intrusions into the bore are listed (`intruded_by`) and blockers like any other (E14); an intrusion entirely inside the bore is not reported; round holes only |
| C08 hole alignment | `hole_offset` (R, P2 when fastener-like, else P3) | hole pairs of different solids: parallel axes (<= 1 deg), offset in (alignment tol, larger radius], ends within 1 mm along the axis; free passage diameter; linked to the fastener interference | exact offsets; "meant to be coaxial" is inferred | |
| C09 fastener access | `tool_blocked_near_head` (R, P2), `tool_tight`, `tool_blocked` (R, P3), `tool_needs_removal_first`, `joint_without_fastener` (I, P4) | tool corridor (head d + 2 x margin) along the screw axis; inner corridor (head d) separates a blocked head from a tight margin; removability from the removal analysis | exact | only recognised screws (cylindrical shank and head) |
| C10 directions | `natural_direction_blocked` (R, P2; P3 when the blocker's own removal was undecided), `near_miss_direction` (R, P3), `witness_unconfirmed` (C) | see below | exact witness, verified Boolean | single straight translations only |
| C11 trapped | `potentially_trapped` (R, P2), `removal_undecided` (C) | see below | exact witnesses, verified | restricted analysis, not assembly planning |
| C12 connectivity | `floating`, `disconnected_group` (R, P2), `connection_unresolved` (C) | contact graph of touching or interfering pairs (multi-solid components joined); nearest exact gap; near-coincident faces folded in | exact | gravity and stability are not analysed |
| C13 repeated features | `hole_size_outlier`, `near_identical_parts`, `instance_differs` (R, P3) | hole families (kind, depth) with a clear majority size; definitions with equal face-type counts, volume within 2 %, at least 10 faces; sibling instances with a different contact/interference signature (duplicates ignored) | exact sizes; "meant to be equal" is inferred | |

## Removal directions and trapped parts (C10, C11)

Units: components; press-fitted components joined; confirmed rigid groups (intent file) joined. Candidate directions
(at most 14): +-X, +-Y, +-Z, away-normals of planar contacts, both ways along the axes of cylinder fits (pins and bores touching or within the screening radius, coaxial to within 2 degrees, E12/E13), inferred insertion axes, fastener withdrawal axes. Only numerically identical directions are merged (E13), so a fit axis close to a world axis is tried as itself.

Relation of unit A moving along d to unit B, first rule that applies:
1. projection disjoint (exact extents on two perpendicular axes): free;
2. behind (exact extents along d): free; 2b. a separating plane with A on one side, B on the other, d . n <= 0: free;
3. existing interference: an assumed withdrawal (fastener along its axis outward; inferred insertion along its axis)
   or unresolved;
4. contact: planar contacts moving apart or sliding, and line-to-line cylinders moving along their axis (only when the
   move stays on the axis to within the tolerance over the whole stroke, E13) are set aside;
   if the sweep still meets a contact, both units are cut by the contact plane or cylinder (verified pieces) and the
   piece pairs that can meet are swept;
5. sweep: conservative advancement on the exact distance (1-Lipschitz): free when proved over the whole stroke;
6. witness: at first contact, a point of A carried a small step ahead and classified strictly inside B, or a Boolean
   with volume: blocked. A finding re-verifies its witness with a verified Boolean.
7. anything else: unresolved.

Sequence: event-driven greedy removal of units with a free (or assumed) direction against the units still present.
A **natural direction** is the inferred insertion axis, else the fastener axis, else away from the larger part the
unit rests on. C10 (a) reports a blocked natural direction when the blocker cannot be removed while the unit is in place
(a separate greedy run holds the unit fixed). C10 (b) reports a unit with no free direction in the assembled state whose
one direction is blocked only by one part's one-sided intrusion of at most `near_miss_mm` (not the base, and at least
5 % of the model's size). C11 reports clusters of units that remain, block one another and are blocked in every
direction by verified witnesses; anything else left is one `removal_undecided` coverage finding.

## Never covered

See the `never_covered` list in every result: unrestricted assembly planning, curved or multi-step paths, flexible
parts, forces, gravity, threads, tolerances, surface bodies, secondary clearances within a pair, and design intent
beyond the stated inferences.
