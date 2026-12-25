# Lead adjudications of the analytic suite (Phase 15)

W3 sealed `answers.json` / `ANSWERS.md` (2026-12-20 19:58:16 UTC) before any product run. Those files and W3's
`errata.json` are never edited. After W3's first full run (findings F1–F8 in `lanes/geo/REPORT.md`), the lead changed
the product for F1, F2, F3 and F5. Two of those changes alter what some sealed rows can observe; each such case is
graded through an entry of `adjudications.json` and labelled ADJUDICATED or LIMITATION, so it never reads as MATCH.

- **D-L11 (definition, first event).** The core now hands the checker's sweep `band + guard + u (+1e-9)`, so the sweep
  proves the core's PASS line (fixes F3: a clear stroke left UNDECIDED) and the first event is the first pose
  definitely below the FAIL line (F5: a first event below floor − band was not itself a violation). The sealed answers
  already contain, for every move with a first event, the hand-derived crossing of the FAIL line (`s_fail_line_mm`)
  next to the floor − band crossing (`s_star_mm`). The expected station becomes
  `s_fail + (s_fail − s_star) · (u + 1e-9) / guard`: linear between the two sealed crossings, extrapolated by u. No new
  derivation, no engine output used. Where `s_fail_line_mm` is null the clearance never goes below the FAIL line, and a
  first event must be absent.
- **L1 (reason, mv_guard_zone).** True clearance 0.4945 mm lies between the FAIL line 0.494 and the PASS line 0.50601.
  With the sweep refining to the PASS line, the engine no longer produces an in-band certified bound; it reports
  `measured_inside_band` (new in Phase 15), `incomplete`, `no_lower_bound`. Decision and exit (UNDECIDED, 3) unchanged.
- **L2 (limitation, near_tinyfloor).** The checker records distances at or below 1e-4 mm as contact (0.0); the sealed
  measured value 8e-05 cannot be reported. Since F1 is fixed the decision is UNDECIDED as sealed, and the record states
  "recorded as contact: at most 0.0001 mm". The numeric rows are graded LIMITATION.
- **D-L14 (definition, first event; supersedes D-L11; Phase 15 rc3).** review rc2 (C-D) showed that a first event at
  floor − band − guard − u and a FAIL decision at floor − band − guard are two definitions: a stroke whose minimum lies
  between them FAILed without a first event (graze), and a rounded record hid a crossing (epsilon). The core now probes
  the move itself and reports the first station whose exact distance is below the FAIL line, by certified tracing, with
  that exact distance. The expected station is the sealed `s_fail_line_mm` itself (no extrapolation); where it is null
  no first event may be reported; "first event carries no distance" is graded as "first event distance is below the
  FAIL line". This entry was written after the rc3 development run showed the D-L11 rows no longer apply; it uses only
  the sealed `s_fail_line_mm` values (sealed by W3 before any product run), never an engine output.
