# Analytic answers for motioncheck-core Phase 15 (sealed before any product run)

Author: worker W3 (geometry), 2026-12-20. Every number here was derived by hand from declared dimensions
(`make_analytic.py` case table, `examples/cartridge/make_cartridge.py` dimension table) and the core decision rule.
No CAD kernel was used to obtain any answer: the generators were run only to write STEP bytes; no `mccore` or checker
command had read any of this geometry when `SEAL.txt` was written. `answers.json` holds the machine-readable copy;
the arithmetic (square roots, line values) was done with `lanes/geo/derive_answers.py` (pure Python `math`).
Corrections after sealing go to `ERRATA.md` with the reason and the evidence; these two files are never edited.

## 1. Rule, constants and lines

Floor F, band b (>= 0.005), guard g = 0.001, uncertainty u = 1e-5 (all mm).

- PASS iff L - u >= F + b + g, i.e. L >= F + b + g + u (L = conservative lower bound over every pair and station).
- FAIL iff positive-volume interference, containment, or a measured distance d < F - b - g at a real pose.
- UNDECIDED otherwise. Outside the domain (|coordinate| > 2000 at any pose of any solid, thickness estimate
  min(box extent, 2V/A) < 0.01, stroke > 500, floor > 50) there is no PASS; a violation stays a FAIL.

| F | b | FAIL line F-b-g | first-event level F-b | PASS line F+b+g+u |
|---|---|---|---|---|
| 0.5 | 0.005 | 0.494 | 0.495 | 0.50601 |
| 0.3 (cartridge extraction) | 0.005 | 0.294 | 0.295 | 0.30601 |
| 5.0 (x10) | 0.005 | 4.994 | 4.995 | 5.00601 |
| 0.05 (x0.1) | 0.005 | 0.044 | 0.045 | 0.05601 |
| 50.0 | 0.005 | 49.994 | 49.995 | 50.00601 |
| 0.00605 | 0.005 | 0.00005 | 0.00105 | 0.01206 |
| 0.5 | 0.05 | 0.449 | 0.45 | 0.55101 |

## 2. How values that sit exactly on a line are handled (floating point)

1. The expected decision is the rule applied in exact (real) arithmetic to the exact analytic value.
2. "On a line" means the analytic value equals the PASS line (pl_at: 0.50601) or the FAIL line (fl_at: 0.494)
   exactly. There the engine's answer depends on representation: binary floating point of the STEP coordinates (2.50601
   is not a binary fraction), the kernel's distance (error of order 1e-13 for parallel planes), the 6-decimal rounding
   of reported distances, and the binary evaluation of F + b + g. The expected decision is the exact one
   (pl_at PASS, because >= ; fl_at UNDECIDED, because < is strict). The only tolerated alternative is the adjacent
   decision (pl_at: UNDECIDED; fl_at: FAIL), graded TIE, reported, never counted as a match.
   For the record (computed with IEEE doubles on the exact decimal values, i.e. the policy expression written in
   policy.py, not a product run): 0.50601 - 1e-05 = 0.506 is not < 0.5 + 0.005 + 0.001 = 0.506 -> PASS; 0.494 < 0.494
   (0.5 - 0.005 - 0.001) is false -> UNDECIDED. Both agree with the exact decisions.
3. Off-line cases sit 1e-6 from a line (0.506011 / 0.506009, 0.493999 / 0.494001): two units in the sixth decimal,
   more than every representation effect above (rounding to 6 decimals moves a value by at most 5e-7). They must
   decide exactly as the rule says; a different decision is a MISMATCH.
4. Domain limits that are input numbers (stroke 500.0, floor 50.0, band 0.005) are compared exactly: AT the limit is
   inside / accepted. The coordinate limit AT 2000.0 (dom_end_at) is a geometry value: by the rule it is inside
   (<= 2000), expected PASS. If the engine compares a bounding box enlarged by the B-rep tolerance, it may withhold the
   PASS: graded CONSERVATIVE (reported, not a safety defect).
5. Thickness: the rule's estimate is min(box extent, 2V/A). For a plate a x b x t, 2V/A = abt / (ab + (a+b)t) < t,
   so a plate drawn at exactly 0.0100 mm (4 x 4 mm) has estimate 0.0099502 mm and is OUTSIDE by the rule; 0.0101 mm
   gives 0.0100492 (inside). A cube of side a has 2V/A = a/3: the 0.02 mm cube (0.00667) is outside, the 0.031 mm cube
   (0.010333) inside. No box can sit exactly on the 0.01 line, so there is no thickness tie case.

## 3. What each engine field is graded against

- measured (lowest measured distance): the analytic minimum where it is attained at an evaluated pose (static pairs;
  moves whose minimum is a plateau of >= 2 mm or a stroke end), within 1e-6 mm. Contact/overlap/containment: 0.
- lower bound: static pairs: equal to the analytic distance within 1e-6. Moves: sampled engines may legitimately
  report less than the true minimum, so it is graded for soundness (L <= analytic minimum + 1e-6) and for the decision.
- first event: the core documents it as the first pose below floor minus band (level F - b). s* is where the analytic
  distance first drops below F - b along the stroke (s measured along the unit direction from the drawn pose). Graded:
  the pair, s* - 1e-6 <= reported s <= s* + 0.002 + 1e-6 (the checker brackets boundaries to 0.002 mm), and the
  reported bracket contains s*. The FAIL-line crossing (level F - b - g) is listed for reference only. A first event
  carries no distance.
- limiting case: the pair with the lowest measured distance and the pose interval where that minimum is attained; for
  a contact the first sampled pose at distance 0 lies in [s_contact - 1e-4, s_contact + 0.002] (1e-4 contact
  tolerance, 0.002 bracket). It must be reported separately from the first event.
- exit codes: 0 PASS, 1 FAIL, 2 refused, 3 UNDECIDED; one input per case except the multi-check families (exit = roll-up).
- refusals: exit 2, the top-level code, and a message fragment.

Grades: MATCH, TIE (on-line, adjacent decision), CONSERVATIVE (PASS withheld where the rule grants it), MISMATCH.

## 4. Derivations by family (analytic suite, `make_analytic.py`)

Static pair: a = box(0,0,0, 2,3,3), b = box(2+G,0,0, 4+G,3,3). Facing planar faces with full Y/Z overlap: distance = G.

- PASS line (F 0.5): pl_at G = 0.50601 = line -> PASS (tie UNDECIDED); pl_above 0.506011 -> 0.506011 - 1e-5 = 0.506001
  >= 0.506 -> PASS (exit 0); pl_below 0.506009 -> 0.505999 < 0.506 -> UNDECIDED (3).
- FAIL line: fl_at 0.494 -> not < 0.494 -> UNDECIDED (tie FAIL); fl_below 0.493999 -> FAIL (1); fl_above 0.494001 ->
  UNDECIDED (3). guard_zone_static 0.4945: below the checker's own threshold F - b = 0.495 but not below 0.494 ->
  UNDECIDED (the core decides from raw distances). band_mid 0.5 -> UNDECIDED.
- touch_static G = 0: distance 0, common volume 0 -> FAIL by measured 0 < 0.494 (no positive volume). interf_static
  G = -0.2: common volume 0.2 x 3 x 3 = 1.8 mm^3 -> FAIL interference. contain: 1 mm cube 1.5 mm inside every face of a
  4 mm cube -> FAIL containment.
- near-coincidence: near_1e4 (faces 0.0001 apart) -> FAIL (0.0001 < 0.494), measured 0.0001; near_2e4 -> FAIL,
  measured 0.0002; near_tinyfloor F = 0.00605, G = 0.00008: FAIL line 0.00005 (0.00008 is not below it), PASS line
  0.01206 -> UNDECIDED (3). Prediction from reading the checker (it records distances <= 1e-4 as 0): near_1e4 may show
  measured 0, and near_tinyfloor may become a FAIL the rule does not support (reported as a finding if so).
- band: band 0.005 accepted (band_0005, G 0.6 -> PASS); 0.0049 refused before evaluation (exit 2, "at least 0.005 mm").
  band 0.05: lines 0.449 / 0.55101: G 0.55 -> UNDECIDED, G 0.5511 -> 0.55109 >= 0.551 -> PASS.
- floor: F 50.0, G 51.0 (not pruned: 51 < 50 + 0.005 + 1) -> 51 - 1e-5 >= 50.006 -> PASS; F 50.001 -> outside the
  domain -> UNDECIDED (no violation: 51 > 49.995).
- coordinate (static, negative side): a's minimum x at -1999.99 -> inside, G 0.6 -> PASS; at -2000.01 -> outside ->
  UNDECIDED. Out-of-domain geometry at x = 2500: G 0.6 -> UNDECIDED; G 0.3 -> FAIL (0.3 < 0.494, a violation stands);
  G -0.2 -> FAIL interference.
- thickness (plate 4 x 4 x t, block 1.0 above it): t 0.0100 -> estimate 0.0099502 -> outside -> UNDECIDED; t 0.0099 ->
  0.0098512 -> UNDECIDED; t 0.0101 -> 0.0100492 -> inside -> PASS (1.0 >= 0.50601). Rotated (Rx 30, then Ry 40) the box
  extent of the plate is several mm, but 2V/A is rotation invariant: 0.0101 -> PASS, 0.0099 -> UNDECIDED. tiny_static_002
  (0.02 mm cube 1.0 from a block): estimate 0.00667 -> UNDECIDED.
- scale (band and guard are absolute, they do not scale): four pairs G = {0.40, 0.50, 0.52, 0.60} x k with F = 0.5 k.
  k = 1: FAIL, UNDECIDED, PASS, PASS. k = 10 (F 5, lines 4.994 / 5.00601): 4.0 FAIL, 5.0 UNDECIDED, 5.2 PASS, 6.0 PASS.
  k = 0.1 (F 0.05, lines 0.044 / 0.05601): 0.04 FAIL, 0.05 UNDECIDED, 0.052 UNDECIDED (changes from PASS: 0.052 <
  0.05601), 0.06 PASS. Each family's exit is 1 (it contains a FAIL).
- rigid relocation/rotation ("line4"): the pairs 0.506011, 0.506009, 0.493999, 0.494001 (PASS, UNDECIDED, FAIL,
  UNDECIDED; exit 1) at the origin, shifted by (1500, -1500, 0), rotated R = Rz(30) Ry(20) Rx(10) about the origin,
  rotated 90 deg about Z, and rotated R then shifted by (-1200, 900, 700). A rigid motion preserves every distance, all
  coordinates stay within +/-1600 mm, so every decision is unchanged (metamorphic): none of these values is on a line.
- moves (mover m = box(0,0,0, 2,2,2), +X unless stated, F 0.5):
  - mv_interior: obstacle o = box(20,1,0, 22,5,2) (Y/Z overlap with m's path), stroke 0..40. d(s) = 18 - s (s <= 18),
    contact 18..22 (overlap up to 2 x 1 x 2 = 4 mm^3), d = s - 22 after. Ends clear (18 mm each). FAIL (1); first event
    m/o at s* = 18 - 0.495 = 17.505 (FAIL line 17.506); limiting m/o distance 0 at s in [17.9999, 18.002].
    The same in mv_rot (whole scene rotated by R, direction R(1,0,0) = (0.8137977, 0.4698463, -0.3420201)), mv_shift
    (shifted by (1500, -1500, 0)) and ood_move_fail (shifted to x = 2500: outside the domain, the violation stands).
  - mv_scale10 (x10, F 5): d = 180 - s; FAIL; first event s* = 180 - 4.995 = 175.005; contact at 180.
  - mv_endpoint_end: stroke 0..18: ends touching. FAIL (measured 0 at s = 18, zero volume); first event 17.505;
    limiting s in [17.9999, 18]. mv_endpoint_start: m = box(18,0,0, 20,2,2) touching o at the start, moved -X 0..18:
    d(s) = s; FAIL; first event at s = 0 (the stroke starts below the level); limiting distance 0 at s in [0, 0.0001].
  - beside cases: o = box(10, 2+gap, 0, 30, 4+gap, 2): d = gap on the plateau s in [8, 30], sqrt((8-s)^2 + gap^2)
    before, ends far. mv_clear_pass gap 1.0 -> PASS; mv_band 0.5 -> UNDECIDED; mv_guard_zone 0.4945 -> UNDECIDED (it is
    below the first-event level 0.495, so a first event may be listed at s* = 8 - sqrt(0.495^2 - 0.4945^2) = 7.977757;
    the decision stays UNDECIDED); mv_fail_noncontact 0.3 -> FAIL by measured 0.3, first event at
    s* = 8 - sqrt(0.495^2 - 0.3^2) = 7.606268 (FAIL line 7.607528); limiting 0.3 on [8, 30].
  - mv_proof_gap: a rail 1.0055 mm beside the whole stroke (0..64): constant clearance 1.0055 -> PASS by the rule.
    Prediction (from reading the checker's search, not a run): it stops refining an interval once its 1 mm/mm bound
    reaches F + b = 0.505; with unit spacing the bound is 0.5055 < 0.50601, so the engine will likely say UNDECIDED.
    Graded CONSERVATIVE if so, and reported (the core's PASS line is above the checker's proof target).
  - mv_pruned_round: obstacle 1.50506 mm beside the path, beyond R = F + b + 1 = 1.505, so the pair is pruned by its
    bounding box. PASS; the reported bound must not exceed 1.50506 (+1e-6). Prediction from the code: the move path
    rounds the pruned bound to 4 decimals (1.5051), overstating it by 4e-5 mm (> u); reported if observed.
  - dom_end_*: m = box(1900,0,0, 1950,10,10) moved +X beside o = box(1960,11,0, 1980,21,10) (gap 1.0, plateau for
    s > 10). End pose max x = 1950 + to: 49.99 -> 1999.99 inside -> PASS; 50.0 -> 2000.0 inside by the rule -> PASS
    (conservative alternative UNDECIDED, see 2.4); 50.01 -> 2000.01 outside -> UNDECIDED. dom_start_*: m =
    box(1950,0,0, 1999,10,10) moved -X from from_mm to 40 (the start pose is x + 1999 - from_mm): -0.99 -> 1999.99 ->
    PASS; -1.01 -> 2000.01 outside at the start only -> UNDECIDED.
  - stroke_500 / stroke_500001: obstacle 2.0 mm beside the path (pruned, bound 2.0): stroke 500 -> inside -> PASS;
    500.001 -> outside -> UNDECIDED.
  - tiny solids: tiny_cross_002: a 0.02 mm cube centred in m's path at x 25: d = 23 - s, first event s* = 22.505,
    contact at 23; the common volume is at most 8e-6 mm^3 (below the 1e-3 volume tolerance), so the FAIL rests on
    distance 0 / containment; outside the domain (estimate 0.00667) but the violation stands -> FAIL. tiny_beside_031:
    a 0.031 mm cube 0.7 beside the path (plateau s in [23, 25.031]) -> inside -> PASS. tiny_beside_002: 0.02 mm cube
    0.7 beside -> outside -> UNDECIDED.
- refusals (exit 2, nothing evaluated): units "inch" and "cm" (schema: only "mm"); band 0.0049; two solids labelled
  "block" selected by "block" (identity: matches 2 solids); a part selecting "ghost" (identity: no solid named);
  a third solid neither declared nor ignored (identity: unaccounted); a declared part that is neither mover, obstacle
  nor excluded in a move (schema: omitted obstacle); a missing STEP file (missing_step); a wrong SHA-256
  (identity_mismatch); direction (1, 0.1, 0) (schema: unit vector); from 10 to 0 (schema: stations must be ordered).
- Not included, with the reason: a STEP declared in inches. build123d 0.13.0 `export_step(unit=Unit.IN)` wrote the
  geometry scaled by 25.4 under a MILLI METRE unit declaration (observed in the generated text), so it cannot produce
  a genuine inch file; the project-unit refusals above cover "units other than mm".

## 5. Expected results, every case

| case | check | expected decision (tolerated alternative) | exit | analytic distance (measured) mm | bound | domain | first event s* (F-b) / FAIL-line s | limiting pair, distance, s range |
|---|---|---|---|---|---|---|---|---|
| band_00049 | - | refused (schema: "at least 0.005 mm") | 2 | - | - | - | - | - |
| band_0005 | gap | PASS | 0 | 0.6 | L = 0.6 | in | - | - |
| band_mid | gap | UNDECIDED | 3 | 0.5 | L = 0.5 | in | - | - |
| band_wide_pass | gap | PASS | 0 | 0.5511 | L = 0.5511 | in | - | - |
| band_wide_und | gap | UNDECIDED | 3 | 0.55 | L = 0.55 | in | - | - |
| contain | inside | FAIL | 1 | 0 | L = 0 | in | - | - |
| dom_end_at | move | PASS (conservative: UNDECIDED) | 0 | 1 | L <= 1 | in | - | m/o 1 at s in [10, 50] |
| dom_end_in | move | PASS | 0 | 1 | L <= 1 | in | - | m/o 1 at s in [10, 49.99] |
| dom_end_out | move | UNDECIDED | 3 | 1 | L <= 1 | OUT | - | m/o 1 at s in [10, 50.01] |
| dom_neg_in | gap | PASS | 0 | 0.6 | L = 0.6 | in | - | - |
| dom_neg_out | gap | UNDECIDED | 3 | 0.6 | L = 0.6 | OUT | - | - |
| dom_start_in | move | PASS | 0 | 1 | L <= 1 | in | - | m/o 1 at s in [10, 40] |
| dom_start_out | move | UNDECIDED | 3 | 1 | L <= 1 | OUT | - | m/o 1 at s in [10, 40] |
| fl_above | gap | UNDECIDED | 3 | 0.494001 | L = 0.494001 | in | - | - |
| fl_at | gap | UNDECIDED (tie: FAIL) | 3 | 0.494 | L = 0.494 | in | - | - |
| fl_below | gap | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| floor_50 | gap | PASS | 0 | 51 | L = 51 | in | - | - |
| floor_50001 | gap | UNDECIDED | 3 | 51 | L = 51 | OUT | - | - |
| guard_zone_static | gap | UNDECIDED | 3 | 0.4945 | L = 0.4945 | in | - | - |
| interf_static | gap | FAIL | 1 | 0 | L = 0 | in | - | - |
| mv_band | move | UNDECIDED | 3 | 0.5 | L <= 0.5 | in | - | m/o 0.5 at s in [8, 30] |
| mv_clear_pass | move | PASS | 0 | 1 | L <= 1 | in | - | m/o 1 at s in [8, 30] |
| mv_endpoint_end | move | FAIL | 1 | 0 | - | in | m/o 17.505000 / 17.506000 | m/o 0 at s in [17.9999, 18] |
| mv_endpoint_start | move | FAIL | 1 | 0 | - | in | m/o 0.000000 / 0.000000 | m/o 0 at s in [0, 0.0001] |
| mv_fail_noncontact | move | FAIL | 1 | 0.3 | - | in | m/o 7.606268 / 7.607526 | m/o 0.3 at s in [8, 30] |
| mv_guard_zone | move | UNDECIDED | 3 | 0.4945 | L <= 0.4945 | in | m/o 7.977757 / - (optional) | m/o 0.4945 at s in [8, 30] |
| mv_interior | move | FAIL | 1 | 0 | - | in | m/o 17.505000 / 17.506000 | m/o 0 at s in [17.9999, 18.002] |
| mv_proof_gap | move | PASS (conservative: UNDECIDED) | 0 | 1.0055 | L <= 1.0055 | in | - | m/o 1.0055 at s in [0, 64] |
| mv_pruned_round | move | PASS | 0 | - | L <= 1.50506 | in | - | - |
| mv_rot | move | FAIL | 1 | 0 | - | in | m/o 17.505000 / 17.506000 | m/o 0 at s in [17.9999, 18.002] |
| mv_scale10 | move | FAIL | 1 | 0 | - | in | m/o 175.005000 / 175.006000 | m/o 0 at s in [179.9999, 180.002] |
| mv_shift | move | FAIL | 1 | 0 | - | in | m/o 17.505000 / 17.506000 | m/o 0 at s in [17.9999, 18.002] |
| near_1e4 | gap | FAIL | 1 | 0.0001 | L = 0.0001 | in | - | - |
| near_2e4 | gap | FAIL | 1 | 0.0002 | L = 0.0002 | in | - | - |
| near_tinyfloor | gap | UNDECIDED | 3 | 8e-05 | L = 8e-05 | in | - | - |
| ood_fail | gap | FAIL | 1 | 0.3 | L = 0.3 | OUT | - | - |
| ood_interf | gap | FAIL | 1 | 0 | L = 0 | OUT | - | - |
| ood_move_fail | move | FAIL | 1 | 0 | - | OUT | m/o 17.505000 / 17.506000 | m/o 0 at s in [17.9999, 18.002] |
| ood_pass_geom | gap | UNDECIDED | 3 | 0.6 | L = 0.6 | OUT | - | - |
| origin4 | g0 | PASS | 1 | 0.506011 | L = 0.506011 | in | - | - |
| origin4 | g1 | UNDECIDED | 1 | 0.506009 | L = 0.506009 | in | - | - |
| origin4 | g2 | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| origin4 | g3 | UNDECIDED | 1 | 0.494001 | L = 0.494001 | in | - | - |
| pl_above | gap | PASS | 0 | 0.506011 | L = 0.506011 | in | - | - |
| pl_at | gap | PASS (tie: UNDECIDED) | 0 | 0.50601 | L = 0.50601 | in | - | - |
| pl_below | gap | UNDECIDED | 3 | 0.506009 | L = 0.506009 | in | - | - |
| ref_ambiguous | - | refused (identity: "matches 2 solids") | 2 | - | - | - | - | - |
| ref_hash | - | refused (identity_mismatch: "not the confirmed") | 2 | - | - | - | - | - |
| ref_missing_part | - | refused (identity: "no solid named 'ghost'") | 2 | - | - | - | - | - |
| ref_missing_step | - | refused (missing_step: "cannot read") | 2 | - | - | - | - | - |
| ref_nonunit | - | refused (schema: "unit vector") | 2 | - | - | - | - | - |
| ref_omitted_obstacle | - | refused (schema: "neither moving, obstacles nor excluded") | 2 | - | - | - | - | - |
| ref_unaccounted | - | refused (identity: "neither a declared part nor in [ignore]") | 2 | - | - | - | - | - |
| ref_units | - | refused (schema: "only "mm"") | 2 | - | - | - | - | - |
| ref_units_cm | - | refused (schema: "only "mm"") | 2 | - | - | - | - | - |
| ref_unordered | - | refused (schema: "stations must be ordered") | 2 | - | - | - | - | - |
| rot4 | g0 | PASS | 1 | 0.506011 | L = 0.506011 | in | - | - |
| rot4 | g1 | UNDECIDED | 1 | 0.506009 | L = 0.506009 | in | - | - |
| rot4 | g2 | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| rot4 | g3 | UNDECIDED | 1 | 0.494001 | L = 0.494001 | in | - | - |
| rot90_4 | g0 | PASS | 1 | 0.506011 | L = 0.506011 | in | - | - |
| rot90_4 | g1 | UNDECIDED | 1 | 0.506009 | L = 0.506009 | in | - | - |
| rot90_4 | g2 | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| rot90_4 | g3 | UNDECIDED | 1 | 0.494001 | L = 0.494001 | in | - | - |
| rotshift4 | g0 | PASS | 1 | 0.506011 | L = 0.506011 | in | - | - |
| rotshift4 | g1 | UNDECIDED | 1 | 0.506009 | L = 0.506009 | in | - | - |
| rotshift4 | g2 | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| rotshift4 | g3 | UNDECIDED | 1 | 0.494001 | L = 0.494001 | in | - | - |
| scale_x01 | g0 | FAIL | 1 | 0.04 | L = 0.04 | in | - | - |
| scale_x01 | g1 | UNDECIDED | 1 | 0.05 | L = 0.05 | in | - | - |
| scale_x01 | g2 | UNDECIDED | 1 | 0.052 | L = 0.052 | in | - | - |
| scale_x01 | g3 | PASS | 1 | 0.06 | L = 0.06 | in | - | - |
| scale_x1 | g0 | FAIL | 1 | 0.4 | L = 0.4 | in | - | - |
| scale_x1 | g1 | UNDECIDED | 1 | 0.5 | L = 0.5 | in | - | - |
| scale_x1 | g2 | PASS | 1 | 0.52 | L = 0.52 | in | - | - |
| scale_x1 | g3 | PASS | 1 | 0.6 | L = 0.6 | in | - | - |
| scale_x10 | g0 | FAIL | 1 | 4 | L = 4 | in | - | - |
| scale_x10 | g1 | UNDECIDED | 1 | 5 | L = 5 | in | - | - |
| scale_x10 | g2 | PASS | 1 | 5.2 | L = 5.2 | in | - | - |
| scale_x10 | g3 | PASS | 1 | 6 | L = 6 | in | - | - |
| shift4 | g0 | PASS | 1 | 0.506011 | L = 0.506011 | in | - | - |
| shift4 | g1 | UNDECIDED | 1 | 0.506009 | L = 0.506009 | in | - | - |
| shift4 | g2 | FAIL | 1 | 0.493999 | L = 0.493999 | in | - | - |
| shift4 | g3 | UNDECIDED | 1 | 0.494001 | L = 0.494001 | in | - | - |
| stroke_500 | move | PASS | 0 | - | L <= 2 | in | - | - |
| stroke_500001 | move | UNDECIDED | 3 | - | L <= 2 | OUT | - | - |
| thin_0099 | gap | UNDECIDED | 3 | 1 | L = 1 | OUT | - | - |
| thin_0100 | gap | UNDECIDED | 3 | 1 | L = 1 | OUT | - | - |
| thin_0101 | gap | PASS | 0 | 1 | L = 1 | in | - | - |
| thin_rot_0099 | gap | UNDECIDED | 3 | 1 | L = 1 | OUT | - | - |
| thin_rot_0101 | gap | PASS | 0 | 1 | L = 1 | in | - | - |
| tiny_beside_002 | move | UNDECIDED | 3 | 0.7 | L <= 0.7 | OUT | - | m/cube 0.7 at s in [23, 25.02] |
| tiny_beside_031 | move | PASS | 0 | 0.7 | L <= 0.7 | in | - | m/cube 0.7 at s in [23, 25.031] |
| tiny_cross_002 | move | FAIL | 1 | 0 | - | OUT | m/cube 22.505000 / 22.506000 | m/cube 0 at s in [22.9999, 23.002] |
| tiny_static_002 | gap | UNDECIDED | 3 | 1 | L = 1 | OUT | - | - |
| touch_static | gap | FAIL | 1 | 0 | L = 0 | in | - | - |

## 6. Section C: the sensor-cartridge example (`examples/cartridge/make_cartridge.py`)

Frame: +X out of the bay; floor top Z 2; bezel underside Z 13.5. Installed (drawn) pose:

| solid | extent (mm) |
|---|---|
| housing | floor X -2.503..46, Y -14.3..14.3, Z 0..2; rear wall X -2.503..-0.503, Z 2..13.5; side walls Y +/-12.3..+/-14.3, Z 2..13.5, X -2.503..46 |
| bezel | X -2.503..46, Y -14.3..14.3, Z 13.5..15.5, aperture X 10..16, Y -4..4 |
| latch_boss | X 34..36, Y 7..10, Z (13.5 - h)..13.5; h = 3.20 (rev A, tip Z 10.30), 2.40 (rev B, tip Z 11.10) |
| key_rail | X 2..44, Y -7..-3, Z 2..3.6 (excluded from the move with a reason) |
| sled | X 0..40, Y -11.5..11.5, Z 3..5, keyway Y -7.6..-2.4, Z 3..3.6 along the whole length |
| sensor / window | X 8..18, Y -5..5, Z 5..12 / Z 12..12.5 |
| connector | X 28..32, Y 6.5..10.5, Z 5..10.10 |
| shield_can | X 18..24, Y 6.5..10.5, Z 5..10.60 |

Group `cartridge` = sled, sensor, window, connector, shield_can; extraction s from 0 to 50 along +X; F = 0.3 mm.
Distances between axis-aligned boxes: sqrt of the sum of the squared per-axis gaps.

- keepout (window to bezel, F 0.5, both revisions): the window (10 x 10) is larger than the aperture (6 x 8), so bezel
  material covers its rim: distance = 13.5 - 12.5 = 1.000 -> PASS (L = measured = 1.0), exit contribution 0.
- extract, rev A (tip 10.30):
  - connector/latch_boss: Y overlap (7..10), vertical gap 10.30 - 10.10 = 0.20; X gap 34 - (32 + s) = 2 - s.
    d = sqrt((2 - s)^2 + 0.04) for s < 2, 0.20 for 2 <= s <= 8, then sqrt((s - 8)^2 + 0.04).
    First below F - b = 0.295 at s* = 2 - sqrt(0.295^2 - 0.2^2) = 1.783148 (FAIL line 0.294 at 1.784510). This is the
    FIRST EVENT (no contact: the connector passes 0.20 under the boss).
  - shield_can/latch_boss: Y overlap, Z overlap 10.30..10.60 (the can top is 0.30 above the tip): head-on,
    d = 10 - s for s < 10, contact and interference for 10 < s < 18 (common volume up to 2 x 3 x 0.3 = 1.8 mm^3), then
    s - 18. Below 0.295 only from s = 9.705, after the connector. This is the LIMITING CASE: distance 0, first sampled
    contact pose in [9.9999, 10.002].
  - every other pair stays >= 0.503 (sled/housing: rear gap 0.503 at s = 0, then min(0.503 + s, 0.8); window/bezel
    1.0; connector and can to the side wall 1.8; the others are farther). Both ends clear (s = 0: lowest 0.503;
    s = 50: the sled's rear face is 4 mm in front of the bay, lowest sqrt(4^2 + 0.8^2) = 4.079 to the side walls).
  - extract: FAIL (measured 0; reason interference or below_floor, depending on whether the first sampled contact
    pose already has more than 1e-3 mm^3 of common volume). Rev A overall FAIL, exit 1.
- extract, rev B (tip 11.10, one edit: latch_boss height 3.20 -> 2.40 mm):
  - connector/latch_boss vertical gap 11.10 - 10.10 = 1.00 (plateau 2..8); shield_can/latch_boss 11.10 - 10.60 =
    0.50 (plateau 10..18); nothing else changes. Minimum 0.500 (shield_can/latch_boss, s in [10, 18]); next 0.503
    (sled/housing at s = 0). No pose below 0.295: no first event.
  - L must satisfy 0.30601 <= L <= 0.500 (the exact bound 0.5 gives L - u = 0.49999 >= 0.306). PASS; rev B overall
    PASS, exit 0.
- borderline (separate input on rev B; the same in rev A): rear_gap = sled to housing at the drawn pose, F 0.5:
  min(rear 0.503, sides 0.8, floor 1.0) = 0.503 -> 0.494 <= 0.503 < 0.50601 -> UNDECIDED, exit 3. Kept out of the
  revision inputs so that revision B's headline stays a clear PASS (exit 0) while the honest borderline answer stays
  visible with its own exit code.
- replay: every recorded witness re-measures and agrees (exit 0) for rev A, rev B and borderline.
- Workbench copy (checker words; its rule has no guard: PASS iff proven >= T + b, FAIL iff a pose below T - b or
  interference, else INCONCLUSIVE): rev A project exit 1 (keepout PASS 1.0; extract FAIL, first violation
  connector/latch_boss at travel in [1.783148, 1.785148], closest approach shield_can/latch_boss 0.0); rev B exit 0
  (keepout PASS; extract PASS, closest approach shield_can/latch_boss 0.5, certified bound >= 0.305); borderline
  exit 3 (rear_gap INCONCLUSIVE, 0.503); replay of rev A and rev B exit 0. No verified-fix claim is made or expected
  (verified-fix claims are OFF in the Phase 15 Workbench).
