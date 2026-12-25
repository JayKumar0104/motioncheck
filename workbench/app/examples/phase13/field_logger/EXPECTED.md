# Field logger: expected outcomes (frozen before any check was run on this geometry)

Derived by hand from the numbers in `make_field_logger.py` (declared demo geometry; Z up, mm). No checker,
recognizer or Workbench output was consulted. The requirements are authored graphically in the Workbench (the project
file is the result); their declared values are fixed here first.

| # | check (as authored) | rev A | rev B |
|---|---|---|---|
| D1 | `board_mounts`: PCB mounting holes, board `pcb`, mounts `housing` (bosses); hole range 3.0..3.4, 4 holes, screw D 2.5, min radial clearance 0.1, max offset 0.25, max angle 0.5 deg, max seating gap 0.1 | **FAIL**: each boss axis is 0.6 from its hole axis (> 0.25); radial clearance 1.6 - 1.25 - 0.6 = -0.25 (< 0.1) | **PASS**: offset 0, clearance 0.35, seating gap 0 (board on the boss tops), angle 0 |
| D2 | `install_pcb`: rigid group `pcb_assy` = pcb + usb_c + c1 + j2, lowered along -Z from 30 above its seat to 0.5 above it (from -30 to -0.5), obstacles `housing`, floor 0.3 | **FAIL**: the receptacle reaches X 88.5, 1.0 into the end wall (inner face X 87.5); the window above it is closed (wall material Z 13.36..30), so the receptacle meets the wall top as it is lowered | **PASS**: the slot (Y 25..35) clears the receptacle by 0.53 at the sides; limiting about 0.5 (board above the boss tops at the end of the stroke; slot bottom 1.0 below the receptacle there) |
| D3 | `c1_to_cover`: static clearance, parts `c1`, against `cover`, min 0.5 | **FAIL**: rib bottom Z 23.8 over C1's top Z 23.6: 0.200 | **PASS**: 1.200 |
| D4 | `insert_usb_plug`: rigid group `usb_plug` = plug_shell + plug_boot, inserted along -X over 25 to the mated pose (from -25 to 0), obstacles `housing`, floor 0.3 | **FAIL**: the overmold (Y 23.8..36.2, Z 7.98..14.48) is larger than the window (Y 25..35, Z 9.1..13.36); its front reaches X 89.1, 0.9 inside the outer face X 90 | **PASS**: the overmold enters the recess; limiting 0.5 (overmold sides to the recess walls); recess floor 1.1 ahead of it |
| D5 | `driver_screw_2`: tool access to `screw_2` (axis and head face picked on it), driver envelope D 5.0 x 50, tip from 40 above the head to 0.5 above it, floor 0.3, every other part except `cover` (excluded: the board is serviced with the cover off) | **FAIL**: J2's face Y 12.2 is 2.2 from the screw axis (Y 10): 0.3 inside the 2.5 driver radius | **PASS**: J2 at Y 14.0: 1.5 clear; nothing else nearer |
| - | `remove_cover`: seated lift-off of `cover` from `housing` on the pair (cover underside, housing wall top), normal +Z, lift 25, near-seat 1.0 with floor 0.1, then floor 0.3, obstacles every other part | **PASS**: the rib starts 0.2 over C1 (>= 0.1 near the seat) and is 1.2 clear after 1.0 of lift | **PASS** |

**Comparison rev A -> rev B, project unchanged:** D1-D5 are **verified fixes**; `remove_cover` stays PASS. A project
copy in which a floor is lowered or a stroke shortened must earn no fix credit for that requirement.

**Tolerance stack (restricted calculation, rev B values):** clearance from C1's top to the rib = wall height
(30.00 +/- 0.10) - rib depth (5.20 +/- 0.10) - boss height (8.00 +/- 0.10) - PCB thickness (1.60 +/- 0.16)
- C1 height (14.0 +/- 0.5), required >= 0.30 mm, band 0.005. Nominal 1.20; worst case
29.90 - 5.30 - 8.10 - 1.76 - 14.50 = **0.24**, margin **-0.06 (violates)**; C1's height controls the variation
(span 1.00 of the total 1.92, 52 %). With a low-profile C1 limited to 14.3 max: worst 0.44, margin **+0.14
(clears)**. A calculation, not a verification (authority disabled pending review).

Known modelling choices (not defects): the plug shell overlaps the receptacle envelope at the mated pose (the
receptacle is drawn solid); the screw shanks are drawn at the major diameter (in rev A they overlap the offset pilots);
the PCB insertion stops 0.5 above the seat (the seating contact itself is not part of that check).
