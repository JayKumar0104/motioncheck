"""Build the holecheck fixtures with build123d: one STEP and one rule file per variant.

    py make_fixtures.py OUTDIR

Geometry (assembly frame, mm), identical in every variant except where noted:

  enclosure_base   open box 70 x 50 x 12 (z 0..12), floor 2 thick (z 0..2), walls 2 thick.
                   Four bosses, radius 3.0 (6 mm OD), z 2..7, at (+-21, +-11).
                   Each boss has a pilot hole, radius 1.25 (2.5 mm drill for an M3
                   self-tapping screw), z 3..7 (4 mm deep, flat bottom).
  board_assy/pcb   PCB 50 x 30 x 1.6. The assembly node board_assy is placed at
                   z = 7 (top of the bosses); pcb sits at its local origin, z 0..1.6.
                   Four mounting holes, radius 1.6 (3.2 mm, M3 clearance), at (+-21, +-11).
                   One via, radius 0.4, at (10, 5): outside the candidate range.
                   One rectangular cut-out 12 x 8 centred at (-5, 0): outside the range.

Variants:
  nominal         as above.
  shifted         board hole at (21, 11) moved +0.6 mm in x, to (21.6, 11).
  near_threshold  board hole at (21, -11) moved -0.05 mm in y, to (21, -11.05).
  unpaired        boss and pilot at (-21, -11) removed from the base.
  lifted          board_assy placed at z = 7.3 (0.3 mm above the bosses).
  slot            board hole at (-21, 11) replaced by a slot 3.2 wide, 5.0 long in x.

The generator knows nothing about the checker. Expected results are in ../expected/.
"""
from __future__ import annotations

import os
import sys

from build123d import (Align, Box, Compound, Cylinder, Location, Pos, SlotCenterToCenter,
                       export_step, extrude)

HOLES = [(21.0, 11.0), (-21.0, 11.0), (-21.0, -11.0), (21.0, -11.0)]
BOSS_R, BOSS_TOP = 3.0, 7.0
PILOT_R, PILOT_DEPTH = 1.25, 4.0
BOARD_HOLE_R, BOARD_T = 1.6, 1.6

RULE = """[check]
name = "{name}"
assembly = "{step}"

[board]
parts = ["pcb"]
hole_diameter_range = [2.4, 6.0]
expected_holes = 4

[mating]
parts = ["enclosure_base"]
search_radius = 1.5
search_depth = 10.0

[screw]
diameter = 3.0

[limits]
min_radial_clearance = 0.05
max_offset = 0.25
max_angle_deg = 0.5
max_seating_gap = 0.1
band = 0.005
angle_band_deg = 0.01
seat_annulus = 1.0
"""


def enclosure(bosses):
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Box(70, 50, 12, align=mn) - Pos(0, 0, 2) * Box(66, 46, 10, align=mn)
    for x, y in bosses:
        body = body + Pos(x, y, 2) * Cylinder(BOSS_R, BOSS_TOP - 2, align=mn)
    for x, y in bosses:
        body = body - Pos(x, y, BOSS_TOP - PILOT_DEPTH) * Cylinder(PILOT_R, PILOT_DEPTH, align=mn)
    return body


def board(holes, slot_at=None):
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    pcb = Box(50, 30, BOARD_T, align=mn)
    for x, y in holes:
        pcb = pcb - Pos(x, y, 0) * Cylinder(BOARD_HOLE_R, BOARD_T, align=mn)
    if slot_at is not None:
        x, y = slot_at
        pcb = pcb - Pos(x, y, 0) * extrude(SlotCenterToCenter(1.8, 2 * BOARD_HOLE_R), BOARD_T)
    pcb = pcb - Pos(10, 5, 0) * Cylinder(0.4, BOARD_T, align=mn)
    pcb = pcb - Pos(-5, 0, 0) * Box(12, 8, BOARD_T, align=mn)
    return pcb


def variant(name):
    holes = list(HOLES)
    bosses = list(HOLES)
    z = BOSS_TOP
    slot_at = None
    if name == "shifted":
        holes[0] = (21.6, 11.0)
    elif name == "near_threshold":
        holes[3] = (21.0, -11.05)
    elif name == "unpaired":
        bosses.remove((-21.0, -11.0))
    elif name == "lifted":
        z = BOSS_TOP + 0.3
    elif name == "slot":
        slot_at = holes.pop(1)
    elif name != "nominal":
        raise ValueError(name)
    base = enclosure(bosses)
    base.label = "enclosure_base"
    pcb = board(holes, slot_at)
    pcb.label = "pcb"
    board_assy = Compound(children=[pcb], label="board_assy")
    board_assy.location = Location((0, 0, z))
    return Compound(children=[base, board_assy], label="pcbfit_fixture")


VARIANTS = ["nominal", "shifted", "near_threshold", "unpaired", "lifted", "slot"]


def main(out):
    os.makedirs(out, exist_ok=True)
    for name in VARIANTS:
        step = f"{name}.step"
        export_step(variant(name), os.path.join(out, step))
        with open(os.path.join(out, f"{name}.toml"), "w") as fh:
            fh.write(RULE.format(name=f"fixture_{name}", step=step))
        print(f"wrote {os.path.join(out, step)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
