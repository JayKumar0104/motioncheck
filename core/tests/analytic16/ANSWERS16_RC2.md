# Phase 16 rc2 addendum answers (sealed before any run of the rc2 implementation)

Derived by derive16_rc2.py from cases16_rc2.py by elementary geometry; no kernel and no mccore was run. Keys as in ANSWERS16.md plus: no_interference (C1), contact onset at or before the 4e-7 mm pose (C3a), display keys (C3b, C3c) applied to every move.

| case | what | decision (accepted) | why |
|---|---|---|---|
| comb | review comb: four-finger combs, 5e-8 gap at four faces; no overlap | UNDECIDED (UNDECIDED) | no overlap (gap 5e-08); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| comb_swap | review swap: comb with the member order swapped | UNDECIDED (UNDECIDED) | no overlap (gap 5e-08); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| comb0 | review comb0: face contact at four faces; no overlap | UNDECIDED (UNDECIDED) | no overlap (gap 0); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| comb0_swap | comb0, member order swapped | UNDECIDED (UNDECIDED) | no overlap (gap 0); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| combfree | review combfree: 0.05 separation | PASS (PASS) | 0.05 mm separation >= the PASS line 0.01101 |
| combfree_swap | combfree, member order swapped | PASS (PASS) | 0.05 mm separation >= the PASS line 0.01101 |
| combdeep | review combdeep: 0.01 interpenetration at four fingers (0.036 mm3) | FAIL (FAIL) | genuine interpenetration 0.01 deep at four fingers: 4 x 0.01 x 0.9 x 1 = 0.036 mm3 |
| combdeep_swap | combdeep, member order swapped | FAIL (FAIL) | genuine interpenetration 0.01 deep at four fingers: 4 x 0.01 x 0.9 x 1 = 0.036 mm3 |
| comb_r3 | comb rotated about three axes at ~1111 | UNDECIDED (UNDECIDED) | no overlap (gap 5e-08); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| comb0_rz | comb0 rotated 30 deg about Z | UNDECIDED (UNDECIDED) | no overlap (gap 0); the FAIL line is negative and the distance is below the PASS line: UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once) |
| combdeep_r3 | combdeep rotated about three axes at ~1111 | FAIL (FAIL) | genuine interpenetration 0.01 deep at four fingers: 4 x 0.01 x 0.9 x 1 = 0.036 mm3 |
| combmove | review combmove: comb moving +Z 0.2 (gap kept) | UNDECIDED (UNDECIDED) | gap 5e-08 kept along the stroke, never an overlap: never FAIL, no first or earliest interference |
| comb0move | review comb0move: touching comb moving +Z 0.2 | UNDECIDED (UNDECIDED) | gap 0 kept along the stroke, never an overlap: never FAIL, no first or earliest interference |
| combfreemove | review combfreemove: 0.05 separation moving +Z | PASS (PASS) | 0.05 mm separation kept along the stroke |
| combdeepmove | combdeep moving +Z: interpenetrating from the start | FAIL (FAIL) | interpenetrating from the start of the stroke (0.036 mm3 at s = 0) |
| comb0back | comb0 pulled -X 0.1 out of contact | UNDECIDED (UNDECIDED) | pulled out of face contact: separation grows, the other side keeps >= 0.3 mm |
| comb0push | comb0 pushed +X 0.1 into the other comb (genuine overlap) | FAIL (FAIL) | face contact at s = 0, interpenetration 4 x s x 0.9 for s > 0: first entry at 0+ |
| comb0move_r3 | comb0move rotated about three axes at ~1111 | UNDECIDED (UNDECIDED) | gap 0 kept along the stroke, never an overlap: never FAIL, no first or earliest interference |
| flush | a box running through a boss, far faces 3.65e-7 apart (kernel Boolean failure band); genuine 1.8 mm3 overlap | FAIL (FAIL, UNDECIDED) | genuine 1.8 mm3 overlap (2 x 3 x 0.3) whose far faces lie 3.65e-7 apart, where the kernel's Boolean was measured to return 0: FAIL is the truth; UNDECIDED only with the stated reason |
| slice0 | review rc3 slice0: 3e-7 penetration, F 0.001 | FAIL (FAIL, UNDECIDED) | the true answer is FAIL; the penetration lies below the measured Boolean resolution (4.87e-7 reads 0), so UNDECIDED is acceptable only with the explicit unresolved-interpenetration reason; never PASS |
| slice0_r3 | slice0 rotated about three axes at ~1111 | FAIL (FAIL, UNDECIDED) | the true answer is FAIL; the penetration lies below the measured Boolean resolution (4.87e-7 reads 0), so UNDECIDED is acceptable only with the explicit unresolved-interpenetration reason; never PASS |
| block | review block: unit cubes, b at x 4; distance 3 - s; F 0.5 | FAIL (FAIL) | distance along x 3 - s (rate 1.0000) definitely below the FAIL line 0.494 after s* = 2.506; contact at 3 |
| precontact | review precontact: block starting 1.5e-7 from contact | FAIL (FAIL) | distance along x 3 - s (rate 1.0000) definitely below the FAIL line 0.494 after s* = 2.506; contact at 3 |
| skew | review skew: block with F 0.500000034 (crossing 2.505999966) | FAIL (FAIL) | distance along x 3 - s (rate 1.0000) definitely below the FAIL line 0.494000034 after s* = 2.505999966; contact at 3 |
| block_oblique | unit cube approaching a wall face at 45 deg (approach rate cos 45) | FAIL (FAIL) | distance along x 3 - s (rate 0.7071) definitely below the FAIL line 0.494 after s* = 3.54401918731; contact at 4.24264068712 |
| block_edge | coplanar edge approach: b offset by one unit in y (faces y = 1 coplanar) | FAIL (FAIL) | distance along x 3 - s (rate 1.0000) definitely below the FAIL line 0.494 after s* = 2.506; contact at 3; coplanar faces y = 1: touch only, never an overlap |
| land | review land: pad sliding on a rail over one raised feature | FAIL (FAIL) | sliding contact from s = 0, the raised feature overlaps for s in (3.0970, 3.1770): earliest witnessed there, first entry not established |
| two | review two: two raised features | FAIL (FAIL) | sliding contact from s = 0, the raised feature overlaps for s in (3.0970, 3.1770): earliest witnessed there, first entry not established |
| slide | review slide: pad sliding on a flat rail | UNDECIDED (UNDECIDED) | sliding touch on a flat rail: never FAIL; sub-resolution contact disclosed |
| lift | review lift: pad 1 mm above the rail | PASS (PASS) | pad 1 mm above the rail, 0.9 mm above the feature |
