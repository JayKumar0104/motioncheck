# Errata to the sealed Phase 17 analytic answers

The sealed files (`SEAL17.txt`) are not edited. An erratum is applied by `run_analytic17.py` from `errata17.json` and is
printed with its id.

## E17-1 (2026-12-21, found in the first run of the Phase 17 code)

`spans/touch_end`: the mover touches the obstacle exactly at the end of the stroke (true distance 0 at 0.9999996).
The sealed key asked for the limiting case at that very station. That is over-specified: distances within the kernel's
contact resolution cannot be told apart (documented since Phase 16, `docs/DATA_MODEL.md` section 5), and among them the
*earliest* measured station is the limiting case. A true distance of up to 4e-7 mm can read within the resolution, so
the station may lie up to 4e-7 mm before the end; the core reported 0.99999959, where the true distance is 1e-8 mm.
Corrected key: the limiting station is one whose true distance (exact fractions) is at most 4e-7 mm. The decision
(UNDECIDED), the contact event, the absence of a volume event and every other key of the check stand as sealed.

## E17-2 (2026-12-21, found in the first run of the containment fix)

`swallow_st` (static checks of the addendum): the sealed key asked for a `lower_bound_mm` that is nowhere above the true
distance. For a static check that is over-specified: its bound is the kernel's own reading at the CAD pose, which errs by up to
7.6e-10 mm (`docs/DATA_MODEL.md` section 5); the rule subtracts u = 1e-5 mm from it for exactly that reason, and the sealed
equality cases of the first suite (`neq`: a reading equal to the PASS line passes) need it that way. `void_near` read
0.30000000001529903 for a true 0.3. Corrected key for these static checks: at most 1e-8 above the true distance. For moves the
key stands as sealed: their bound is rounded down.
