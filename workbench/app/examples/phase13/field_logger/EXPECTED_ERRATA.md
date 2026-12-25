# Field logger: expectation errata (dated; EXPECTED.md stays as frozen)

> **Preview note.** "Verified fix" below is the historical checker's own wording, quoted as it was recorded. This version verifies no repair: its comparison lists these checks as FAIL before and PASS after (`fail_to_pass`). Engineering decisions need the checks rerun and reviewed.

## FL-E1 (2026-12-19T04:08Z) `remove_cover` on rev A: expected PASS, the checker reports FAIL

**Observed** (`results/<stamp>-motioncheck.json`, operation `checks/remove_cover`): FAIL, reason `below_minimum`,
stage `others`, pair cover / c1, 0.200 mm against the 0.3 floor from t = 0 to t = 0.094 mm (witness (49, 39, 23.6) on
C1, (49, 39, 23.8) on the rib).

**Cause: the expectation, not the checker.** EXPECTED.md applied the near-seat floor (0.1) to every pair during the
first 1.0 mm of lift. The checker applies it only to the declared seat pair (cover / housing, stage `seat`); every
other pair (stage `others`) must keep the full floor (0.3) from t = 0. That is the documented lift-off rule (phase-6
lift-off stages) and the conservative reading: a near-seat allowance is for the resting contact, not for an unrelated
part that starts 0.2 mm away. The checker is right; the frozen expectation was wrong on this row.

**Consequence.** Rev A `remove_cover` FAIL is the same physical defect as D3 (the rib 0.2 over C1). Rev B is
unchanged (rib 1.2 over C1: PASS). The comparison therefore lists `remove_cover` as a sixth verified fix; it is not a
separate design change.

## FL-E2 (2026-12-19T04:09Z) `driver_screw_2` on rev B: verdict as expected, limiting value not

**Observed:** PASS, margin +0.200 (limiting 0.5 mm). EXPECTED.md named J2 at 1.5 mm as the limiting clearance and
said "nothing else nearer". The driver tip is parked 0.5 above screw 2's own head at the end of the approach
(`to_mm = -0.5`), and the head is an obstacle like every other present part, so 0.5 is the limiting value. The verdict
(PASS) and the defect repair (J2 moved from 2.2 to 4.0 off the axis) are as expected; the stated limiting value in the
frozen table was incomplete.

## Summary against EXPECTED.md

Rev A: D1-D5 FAIL as frozen, with the predicted magnitudes (board_mounts offset 0.6 -> margin -0.35; install_pcb
receptacle 1.0 into the wall -> -1.3; c1_to_cover 0.200 -> -0.3; insert_usb_plug contact -> -0.3; driver_screw_2 J2
0.3 inside the driver -> -0.6); remove_cover FAIL (FL-E1). Rev B: all PASS (install_pcb +0.2 and insert_usb_plug
+0.2 at the predicted 0.5 limits; c1_to_cover 1.2; board_mounts offset 0). Comparison: 6 verified fixes, 0 new
failures.
