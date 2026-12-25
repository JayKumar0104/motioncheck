# Field logger enclosure: from a STEP file to a recorded repair

> **Preview note.** MotionCheck does not verify repairs. A comparison shows what was recorded before and after, and what is not established. Engineering decisions need the checks rerun and reviewed.

An original electronics enclosure, made for this example. Every dimension is declared demo geometry
(`make_field_logger.py`), not a product. It has a housing with four PCB bosses and a USB-C end wall, a populated board
(USB-C receptacle, a tall electrolytic C1, a 2x5 header J2, four M2.5 screws), a removable cover with a stiffening rib,
and a USB-C cable plug.

**Rev A** (`field_logger_revA.step`) is a designer's first layout, with five mistakes real designers make:

| # | mistake | check (authored in the Workbench GUI) |
|---|---|---|
| D1 | bosses placed from an old board outline, 0.6 mm off the PCB holes | `board_mounts` (PCB mounting-hole alignment) |
| D2 | the USB-C receptacle reaches into a closed end-wall window: the populated board cannot be lowered in | `install_pcb` (rigid group `pcb_assy` lowered along -Z) |
| D3 | the cover rib passes 0.2 mm over C1 (0.5 required) | `c1_to_cover` (minimum clearance), and `remove_cover` (FL-E1) |
| D4 | the window passes only the plug's shell: the cable overmold meets the wall before the plug mates | `insert_usb_plug` (rigid group `usb_plug` along -X) |
| D5 | J2 sits 2.2 mm from screw 2's axis: a 5 mm driver cannot reach the screw | `driver_screw_2` (tool access) |

**Rev B** (`field_logger_revB.step`) repairs them: bosses on the hole pattern, a slot open through the wall top and an
outer recess for the overmold, the rib raised 1.0, J2 moved 1.8 away from the screw.

## Results

| check | rev A | rev B |
|---|---|---|
| board_mounts | FAIL (offset 0.6 > 0.25; margin -0.35) | PASS |
| c1_to_cover | FAIL (0.200 < 0.5) | PASS (1.200) |
| install_pcb | FAIL (receptacle 1.0 into the wall; margin -1.3) | PASS (+0.2, board 0.5 above the bosses) |
| insert_usb_plug | FAIL (overmold against the wall; margin -0.3) | PASS (+0.2, 0.5 to the recess walls) |
| driver_screw_2 | FAIL (J2 0.3 inside the driver; margin -0.6) | PASS (+0.2: the parked gap above the head, FL-E2) |
| remove_cover | FAIL (rib 0.2 over C1 against the 0.3 lift floor, FL-E1) | PASS |

Comparison rev A -> rev B (project unchanged): **6 checks FAIL before and PASS after**, 0 new failures. A control with the C1 floor
lowered to 0.1 does not count that requirement (`definition_changed`).

On the command line rev A ends with exit code 1 and rev B with 3: the checks beside the curved housing and C1 are INCONCLUSIVE there. No violation was found, and that is not
proven (`not_proven`, `checker_verdict` in the result). The Workbench repeats them in its second run and
shows which of them that run could confirm. The comparison on the command line counts only the others as FAIL before and PASS after.

Expected outcomes were frozen before the checker first ran (`EXPECTED.md`, `EXPECTED.FROZEN_AT`, `EXPECTED.sha256`).
Two rows of the frozen table were wrong about the checker's own rules; they are recorded, not edited, in
`EXPECTED_ERRATA.md` (FL-E1 near-seat floor scope, FL-E2 limiting value of the driver approach).

**Tolerance stacks** (`stacks/`, restricted calculation, never a verdict): the CAD repair leaves 1.2 mm nominal
between the rib and C1, but the worst case of the declared tolerances (wall, rib, boss, PCB 1.6 +/-10 %, C1
14.0 +/-0.5) is **0.24 mm, margin -0.06 against the 0.3 mm requirement** (`cover_rib_to_c1_worst_case`): C1's height
is 52 % of the variation. With a low-profile C1 limited to 14.3 mm the margin is **+0.14**
(`cover_rib_to_c1_lowprofile`). A nominal CAD PASS is not a tolerance guarantee; the calculator shows by how much.

## Reproduce

In the Workbench: launcher -> **Field logger enclosure** (opens a working copy), or start from
`field_logger_revA.step` with **New project** and author the checks yourself (docs/WORKBENCH.md).

From a terminal (no Workbench): `examples/phase13/field_logger/run.sh [OUT]` (about 30 s) runs rev A, rev B with the
rev A baseline, the floor-lowered control and both stacks, then `check_expected.py` prints `field logger: ALL HOLD`.

`field_logger.toml` is the project as the GUI wrote it (input pointed back at rev A). Modelling choices, not defects:
the receptacle is drawn solid and the plug shell overlaps it at the mated pose; screw shanks are drawn at the major
diameter; the PCB insertion stops 0.5 above its seat.
