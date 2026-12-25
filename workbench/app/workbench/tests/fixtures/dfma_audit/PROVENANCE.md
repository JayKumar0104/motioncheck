# Results of the quarantined DFMA engine (test data)

Each `ID.json` is one adversarial synthetic probe of the DFMA engine: the probe's id, what it requires and why, the engine's exit code and
the engine's own `mcdfma.result/1` document, unchanged. `cli_expected.tsv` is the key.

12 of the 14 results are an engine PASS where the probe requires NOPASS or INCONCLUSIVE (G1 obstructed stepped bore, G2 lateral offset,
G4 ambiguous cylinders, G8 round at the bearing zone, L5 missing bottom, L7 no radial interference, T3 coupled to an unverified
dimension, U1 tilted bore, U3 selection inheriting an obstruction, U4 threshold arithmetic, U5 CAD disabled on a colliding project,
U6 wrong shank identity). `workbench/tests/test_dfma_quarantine.py` uses them to prove the quarantine: none of them can become an
engineering PASS, a verified fix, a purchasing recommendation or a manufacturing approval.
