# Sensor pod expected outcomes: errata (dated; EXPECTED.md is unchanged)

**E1 (2026-12-13T19:45Z): the DFMA screw-length tolerance.** EXPECTED.md derived the bottoming outcome from nominal
values (rev A 6.6 available under the head for an 8.0 screw; rev B 8.6, 0.6 to the pilot bottom against the declared
0.3 floor). The DFMA sidecar declares a screw length tolerance, which EXPECTED.md did not state. The example declares
**8 ± 0.2 mm** (a declared test value, not a supplier figure). Worst cases: rev A 6.6 − 8.2 − 0.3 = **−1.900** (FAIL);
rev B 8.6 − 8.2 − 0.3 = **+0.100** (PASS). The outcome is sensitive to that declaration: with ± 0.3 the rev B worst
margin is 0.000, inside the 0.005 band, and the honest verdict would be INCONCLUSIVE. A real design would deepen the
pilot further or use the supplier's tolerance. No other expectation changed.

**E2 (2026-12-13T19:55Z): DFMA identity across the revision.** The rev B repair moves the pilot bottom 2.0 mm
(Z 4.0 → 2.0). mcdfma binds a declared feature by its position along the screw axis (within 0.5 mm), so the rev A
binding run on rev B is **INCONCLUSIVE `cad_identity:feature_not_found`** (expected, a negative control). The PASS above
is for the joint re-bound on rev B (the one moved near point confirmed on the revision). Widening the window instead
would be unsafe: the nearest head-facing housing plane within 3 mm of the old position is the floor top, a wrong face.

**E3 (2026-12-25T03:51Z): what the command line states of `remove_battery` in rev B.** EXPECTED.md expects PASS. The housing beside
the battery is curved, and the command line has no second run that proves what its geometry kernel measured. Since then it
states **INCONCLUSIVE** for such a check, exit code 3, and names the checker's own word PASS beside it (`checker_verdict`). The margin
of +0.500 is unchanged. The comparison counts `connector_to_lid` alone as FAIL before and PASS after. No other expectation changed.
