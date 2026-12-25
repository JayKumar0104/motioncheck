# Errata to the sealed analytic answers (answers.json / ANSWERS.md, SEAL.txt of 2026-12-20 19:58:16 UTC)

The sealed files are never edited. Each erratum corrects an expectation of mine that was over-specified, with the
reason and the evidence; `errata.json` applies it to reason-code rows only (never to a decision, exit code or
number), and `run_analytic.py` grades such a case `ERRATUM`, not `MATCH`, so the correction stays visible.
Engine discrepancies are NOT errata: they stay graded MISMATCH or CONSERVATIVE and are reported to the lead.

## E1 - contain: reason code (found in the first full run, 2026-12-20 20:02 UTC)

- Sealed: decision FAIL (exit 1) with reason in {containment}.
- Observed: FAIL, exit 1, reason `interference` ("positive-volume interference measured"), measured 0, limiting
  inner / outer 0 at the CAD pose.
- Why the expectation was wrong: a 1 mm cube strictly inside a 4 mm cube has a common volume of 1 mm^3, so it is
  positive-volume interference as well as containment; the rule lists both as grounds for FAIL and does not say which
  one a nested solid must be reported under. The decision and exit code were right; only my reason set was too narrow.
- Correction: accept `interference` for this row (decision, exit and numbers unchanged).
- Note for the lead (observation, not a defect): for static pairs the checker measures solid-to-solid distance, which
  is 0 for a nested solid, so the static `containment` branch is not reached for solids; `containment` appears only on
  move paths (face-based distances). The action line then asks to "open the gap between inner and outer", which does
  not describe a nested part well.

## E2 - mv_band: reason code (found in the first full run)

- Sealed: UNDECIDED (exit 3) with reason in {inside_protected_band}.
- Observed: UNDECIDED, exit 3, measured 0.500000 (the analytic value), proven lower bound none, reasons `incomplete`
  and `no_lower_bound`.
- Why the expectation was wrong: the rule's UNDECIDED covers "inside the protected band, an unproven interval, or
  incomplete evidence". A sampled engine that has already measured 0.500 (no PASS possible) may stop proving the
  intervals, and then reports incomplete evidence instead of a bound inside the band. Both reasons are correct by the
  rule; my reason set was too narrow.
- Correction: accept `incomplete` / `no_lower_bound` for this row.
- Note for the lead (reporting, low): the reasons then never mention that the lowest measured distance (0.500) sits in
  the band; only the generic action line does.
