"""Synthetic rigs for the phase-10 geometry lane (tests/test_swing10.py). Own geometry only, built with build123d in a
temporary folder; never examples/phase10/ or lanes/review10/. All lengths mm and angles deg; every value is a declared
test value. The hinge axis is Z through the origin in every rig.

Rig D (door on an integral pin; the moving side of the cylinder separator is the inside):
  frame (base): back plate x -8..125, y -10..-8, z 0..45; jamb post x -8..-4, y -10..5; web x -4..-2.5, y -1..1, z 0..10;
         knuckle R 3.5, z 0..10; free-edge bar x 120.5..125, y -8..1.5; lintel x -4..125, y -8..1.5, z 40.5..45; sill
         x 3.8..125, y -8..1.5, z 0..9.7; a bore r 2 (line-to-line with the pin).
  door (moving): knuckle R 3.5, z 10+g..20 (g = knuckle-end gap 0.3); integral pin r 2, z 1..10+g; panel x 3..120,
         y -1.5..1.5, z 10+g..40. Closed-pose gaps: knuckle end g, panel to lintel 0.5, free edge to bar 0.5.
  screw (fixed, behind the door): a head r 3, y -8..-5 at x 60, z 25 (reachable only through the opening).
  Variants (keyword v): base; bump (a frame bracket over the door with a pendant x 60..70, y 70..75, z 30..40.5, met
  only near 45..51 deg); repaired (the pendant raised to z 40.3..40.5); touch (g = 0: the knuckle ends touch); ledge
  (STEP_A K7: the frame knuckle split into z 0..4 and 6..10 joined by a ledge x 2..3.5, y -1.5..1.5, z 4..6 whose face
  x = 2 is tangent to the pin); halfbore (the bore cut as two half-cylinder faces); pin_over (pin r 2 + 3e-6); pin_big
  (pin r 2 + 5e-5); ecc (pin axis 1e-5 off the bore axis); loose (pin r 1.998: not seated).
Rig F (door knuckle bore on a fixed pin of its own; the moving side is the outside; base = group {frame, pin}):
  frame: back plate x -10..90, y -12..-10, z -5..45; jamb x -10..-6, y -12..5, z -5..45; knuckles R 4 at z 0..10 and
         20.5..30 with webs x -6..-3, bores r 1.5; sill x 5..90, y -10..1.5, z -5..0; lintel x -6..90, y -10..1.5,
         z 40..45; bar x 80.4..90, y -10..1.5.
  pin (own solid): r 1.5, z 0..30. door: knuckle R 4, z 10.5..20, bore r 1.5; arm x 3..8.5, y -1.5..1.5, z 10.5..20;
         panel x 8..80, y -1.5..1.5, z 0.5..39.5. Variants: cap (a door cap 0.1 above the pin top); bore_ecc_tiny /
  bore_ecc_fail (the door bore's axis 1e-5 / 5e-5 off the pin axis, within the 1e-4 coaxial tolerance).
Rig W (a lever on an integral pin above a plate; nothing else in its path: full turns): plate x -20..20, y -20..20,
  z -5..0 with a bore r 2; lever: hub R 4, z 0.5..5, arm x 0..15, y -2..2, z 0.5..5, pin r 2, z -4..0.5.
"""
import os

import build123d as bd

MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
CEN = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def cyl(r, z0, z1, x=0.0, y=0.0):
    return bd.Cylinder(r, z1 - z0, align=CEN).moved(bd.Location((x, y, z0)))


def union(parts, clean=True):
    s = parts[0]
    for p in parts[1:]:
        s = s + p
    return s.clean() if clean else s


def _fuse_raw(shapes):
    """OCP Boolean fuse without UnifySameDomain: faces split by the arguments stay split (one solid)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    acc = shapes[0].wrapped
    for x in shapes[1:]:
        op = BRepAlgoAPI_Fuse(acc, x.wrapped)
        acc = op.Shape()
    e = TopExp_Explorer(acc, TopAbs_SOLID)
    sols = []
    while e.More():
        sols.append(e.Current())
        e.Next()
    assert len(sols) == 1, f"the fused frame has {len(sols)} solids"
    return bd.Solid(sols[0])


def labelled(shape, label):
    shape.label = label
    return shape


def export(kids, path, label):
    comp = bd.Compound(children=kids)
    comp.label = label
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


# ---- rig D ---------------------------------------------------------------------------------------------------

def door_rig(path, v="base"):
    g = 0.0 if v == "touch" else 0.3
    kn = [cyl(3.5, 0, 4), cyl(3.5, 6, 10), box(2, 3.5, -1.5, 1.5, 4, 6)] if v == "ledge" else [cyl(3.5, 0, 10)]
    parts = [box(-8, 125, -10, -8, 0, 45), box(-8, -4, -10, 5, 0, 45), box(-4, -2.5, -1, 1, 0, 10), *kn,
             box(120.5, 125, -8, 1.5, 0, 45), box(-4, 125, -8, 1.5, 40.5, 45), box(3.8, 125, -8, 1.5, 0, 9.7)]
    if v in ("bump", "repaired"):
        z0 = 30.0 if v == "bump" else 40.3
        parts += [box(60, 70, 1.5, 80, 40.5, 45), box(60, 70, 70, 75, z0, 40.5)]
    if v == "halfbore":                 # the knuckle as two half solids fused without unifying: two bore half faces
        rest = union([x for x in parts if x is not kn[0]])
        ring = (cyl(3.5, 0, 10) - cyl(2.0, -1, 11)).clean()
        frame = _fuse_raw([rest, ring & box(-4, 4, 0, 4, 0, 10), ring & box(-4, 4, -4, 0, 0, 10)])
    else:
        frame = union(parts)
    if v == "halfbore":
        pass
    elif v == "ledge":
        frame = (frame - cyl(2.0, -1, 4)) - cyl(2.0, 6, 11)
        frame = frame.clean()
    else:
        frame = (frame - cyl(2.0, -1, 11)).clean()
    rp = {"pin_over": 2.0 + 3e-6, "pin_big": 2.0 + 5e-5, "loose": 1.998}.get(v, 2.0)
    px = 1e-5 if v == "ecc" else 0.0
    z0 = 10.0 + g
    door = union([cyl(3.5, z0, 20), cyl(rp, 1, z0, x=px), box(3, 120, -1.5, 1.5, z0, 40)])
    screw = cyl(3.0, 0, 3).moved(bd.Location((60, -8, 25), (-90, 0, 0)))
    export([labelled(frame, "frame"), labelled(door, "door"), labelled(screw, "screw")], path, "door_rig")


DOOR = """
[project]
name = "swing10 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
door = {{ input = "a", select = "door" }}
frame = {{ input = "a", select = "frame" }}
screw = {{ input = "a", select = "screw" }}

[hinges.door_hinge]
moving = "door"
base = "frame"
axis_direction = [0, 0, 1]
axis_point_mm = {axis_point}
basis = "test hinge: the door pin in the frame bore"
{interfaces}
[datums.screw_axis]
kind = "axis"
point_mm = [60, 20, 25]
direction = [0, -1, 0]

[datums.screw_head]
kind = "point"
point_mm = [60, -5, 25]

[envelopes.driver]
kind = "cylinder"
diameter_mm = 4.0
length_mm = 20.0
basis = "test value"

[[state]]
id = "closed"
present = "*"
{extra_states}
[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "swing_door"
state = "closed"
kind = "swing"
hinge = "door_hinge"
from_deg = {from_deg}
to_deg = {to_deg}
min_clearance_mm = 0.2
obstacles = "*"
basis = "declared test values"
{extra_ops}
"""

PIN_IFACE = """
[[hinges.door_hinge.interface]]
name = "pin_in_bore"
kind = "cylinder"
moving_near_mm = [2, 0, 5]
base_near_mm = [-2, 0, 5]
"""

THRUST_IFACE = """
[[hinges.door_hinge.interface]]
name = "knuckle_thrust"
kind = "plane"
moving_near_mm = [0, 3, 10]
base_near_mm = [0, 3, 10]
"""

OPEN_STATE = """
[[state]]
id = "door_open"
from = "closed"
pose = {{ door = {{ hinge = "door_hinge", angle_deg = {angle} }} }}
checked_by = {{ door = "swing_door" }}
"""

REACH = """
[[procedure.operation]]
id = "reach_screw"
state = "{state}"
kind = "tool_approach"
tool = "driver"
axis = "screw_axis"
target = "screw_head"
from_mm = -60.0
to_mm = -0.3
min_clearance_mm = 0.1
obstacles = "*"
{required}
"""


def door_project(folder, name, step_path, *, interfaces=PIN_IFACE, axis_point="[0, 0, 0]", from_deg=0.0, to_deg=105.0,
                 extra_states="", extra_ops="", replace=None):
    p = os.path.join(folder, f"{name}.toml")
    text = DOOR.format(name=name, step=step_path, interfaces=interfaces, axis_point=axis_point, from_deg=from_deg,
                       to_deg=to_deg, extra_states=extra_states, extra_ops=extra_ops)
    for a, b in (replace or []):
        assert a in text, a
        text = text.replace(a, b)
    with open(p, "w") as fh:
        fh.write(text)
    return p


# ---- rig F ---------------------------------------------------------------------------------------------------

def fixed_pin_rig(path, v="base"):
    frame = union([box(-10, 90, -12, -10, -5, 45), box(-10, -6, -12, 5, -5, 45), cyl(4, 0, 10), cyl(4, 20.5, 30),
                   box(-6, -3, -1, 1, 0, 10), box(-6, -3, -1, 1, 20.5, 30), box(5, 90, -10, 1.5, -5, 0),
                   box(-6, 90, -10, 1.5, 40, 45), box(80.4, 90, -10, 1.5, -5, 45)])
    frame = (frame - cyl(1.5, -1, 31)).clean()
    pin = cyl(1.5, 0, 30)
    door = union([cyl(4, 10.5, 20), box(3, 8.5, -1.5, 1.5, 10.5, 20), box(8, 80, -1.5, 1.5, 0.5, 39.5)])
    ex = {"bore_ecc_tiny": 1e-5, "bore_ecc_fail": 5e-5}.get(v, 0.0)       # P10-E4 D1: the door bore off the pin axis
    door = (door - cyl(1.5, 10, 21, x=ex)).clean()
    kids = [labelled(frame, "frame"), labelled(pin, "hinge_pin"), labelled(door, "door")]
    if v == "cap":                      # a door cap over the frame knuckle's pin top, 0.1 mm above the pin
        kids[2] = labelled(union([door, box(-1, 8.5, -1.5, 1.5, 30.1, 31.5), cyl(2.5, 30.1, 31.5)]), "door")
    export(kids, path, "fixed_pin_rig")


FIXED = """
[project]
name = "swing10 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
door = {{ input = "a", select = "door" }}
frame_body = {{ input = "a", select = "frame" }}
hinge_pin = {{ input = "a", select = "hinge_pin" }}

[groups.frame]
members = ["frame_body", "hinge_pin"]
basis = "the pin is pressed into the frame knuckles"

[hinges.door_hinge]
moving = "door"
base = "frame"
axis_direction = [0, 0, 1]
axis_point_mm = [0, 0, 0]
basis = "test hinge: the door bore on the fixed pin"

[[hinges.door_hinge.interface]]
name = "bore_on_pin"
kind = "cylinder"
moving_near_mm = [-1.5, 0, 15]
base_near_mm = [-1.5, 0, 15]

[[state]]
id = "closed"
present = "*"

[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "swing_door"
state = "closed"
kind = "swing"
hinge = "door_hinge"
to_deg = {to_deg}
min_clearance_mm = 0.2
obstacles = "*"
basis = "declared test values"
"""


def fixed_pin_project(folder, name, step_path, *, to_deg=100.0, replace=None):
    p = os.path.join(folder, f"{name}.toml")
    text = FIXED.format(name=name, step=step_path, to_deg=to_deg)
    for a, b in (replace or []):
        assert a in text, a
        text = text.replace(a, b)
    with open(p, "w") as fh:
        fh.write(text)
    return p


# ---- rig W ---------------------------------------------------------------------------------------------------

def lever_rig(path, v="base"):
    plate = (box(-20, 20, -20, 20, -5, 0) - cyl(2.0, -6, 1)).clean()
    lever = union([cyl(4, 0.5, 5), box(0, 15, -2, 2, 0.5, 5), cyl(2.0, -4, 0.5)])
    export([labelled(plate, "plate"), labelled(lever, "lever")], path, "lever_rig")


LEVER = """
[project]
name = "swing10 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
lever = {{ input = "a", select = "lever" }}
plate = {{ input = "a", select = "plate" }}

[hinges.lever_hinge]
moving = "lever"
base = "plate"
axis_direction = [0, 0, 1]
axis_point_mm = [0, 0, 0]

[[hinges.lever_hinge.interface]]
name = "pin"
kind = "cylinder"
moving_near_mm = [2, 0, -2]
base_near_mm = [-2, 0, -2]

[[state]]
id = "here"
present = "*"

[[procedure]]
id = "turn"

[[procedure.operation]]
id = "turn_lever"
state = "here"
kind = "swing"
hinge = "lever_hinge"
from_deg = {from_deg}
to_deg = {to_deg}
min_clearance_mm = 0.2
obstacles = "*"
"""


def lever_project(folder, name, step_path, *, from_deg=0.0, to_deg=360.0):
    p = os.path.join(folder, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(LEVER.format(name=name, step=step_path, from_deg=from_deg, to_deg=to_deg))
    return p
