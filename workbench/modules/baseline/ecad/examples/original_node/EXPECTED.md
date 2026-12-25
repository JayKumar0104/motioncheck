# Original field sensor node: expected values (worked out from the design parameters)

These values were derived by hand from `make_enclosure.py` (parameters `P`) and `board_spec.json` while the example was
designed. They were **not** frozen before the tool first ran on this assembly. One hand value was wrong and exact geometry corrected it (perimeter,
below).

| Quantity | Derivation | Expected | Tool |
|---|---|---|---|
| Registration | enclosure built in the board frame, turned +90° about Z, cavity centre to the origin, board bottom at ZB = 6 | T(p) = (-y - 23, x - 36, z + 6), residual 0 (holes method; no board solid in the STEP) | equal |
| Mounting H1-H4 | M3 (3.0) in 3.2 mm holes on the standoff axes | radial clearance (3.2 - 3.0)/2 = 0.100, offset 0, seating gap 0 | equal |
| USB-C opening (J1) | opening 10.0 x 4.2 mm, corner radius 1.0, centred on the 8.94 x 3.26 profile | corner gap 1 - sqrt(0.53² + 0.47²) = 0.29162 mm nominal. **Hand value: PASS against 0.25 (wrong).** Net of the declared tolerances (0.1 profile, ±0.1 board float) the worst case is 0.1217 mm: **FAIL `fails_within_tolerance`** - the independent QA lane's frozen key, which exposed that the tool then ignored tolerances here (E18) | 0.291622 nominal, 0.121668 worst: FAIL |
| Jack opening (J2) | 8 mm plug body in a 9 mm hole on the socket axis | 0.500 | 0.500 |
| Perimeter | gaps 0.5 (top, bottom, right), 1.0 (left); corner radius 3 in a 3.5 mm cavity corner | **hand value 0.4586** at the left corners (circle-to-circle formula); **corrected to 0.500**: on the left the cavity corner circle's nearest point lies outside its quarter arc, so the tangent edge (0.5 mm) is the minimum | 0.500 |
| USB plug | overmold face 2.9 mm from the receptacle mouth (-0.575) = -3.475; wall exterior at -3.0 | 0.475 axial | ≥ 0.475 (proved) |
| Lid over C1 / J3 / BZ1 | lid underside 10.5 above the board; C1 8.0, J3 8.54, BZ1 declared 9.5 | C1 2.5 vertical but 0.69 to the rib edge; J3 1.96; BZ1 1.0 | 0.771 (rib edge to the can's rim), 1.96, 1.0 |
| Install | lift +Z 25 mm, lid off; nothing overhangs a wall; J1 mouth 0.425 mm inside the wall face | PASS; first evaluated clearance 0.15 at the end of the 0.15 mm seat zone (standoffs) | PASS |
| Overall (rev A) | | FAIL (USB opening within tolerance) | FAIL |
| **Enclosure rev B** (`revB/`) | opening 10.6 x 4.8, r 1.0: corner gap 1 - sqrt(0.17² + 0.23²) = 0.714; worst 0.714 - 0.1 - 0.1414 = 0.473 bound | PASS on every check | 0.713993 nominal, proved 0.472572: PASS |
