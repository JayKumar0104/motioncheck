"""Synthetic rigs for the phase-9 slide lane (tests/test_slide9.py). Own geometry only, built with build123d in a
temporary folder; never examples/phase9/ or lanes/review9/. All lengths mm; every floor, stroke and offset is a declared
test value.

Rig S ("sill", liner-like), guide plane Z 10 (n = +Z), slide -Y:
  pan    wall Y -8..-1, X -30..30, Z 0..30, with a notch X -12..12 down to the sill top Z 10; a floor Y -8..20, Z 0..2.
         The wall's outer face (Y -8) and inner face (Y -1) continue past the notch (the f109 pattern of STEP_A Q1).
  liner  body X -10..10, Y -8.3..2, Z 10..16 (bottom on the sill, overhanging 0.3 outward and 3 inward); a lip
         X -10..10, Y -9.3..-8.3, Z 9..16 outside the wall (0.3 mm gap); escape along -Y at t = 10.2 (floor 0.2).
Variants (keyword `v`):
  base, jam_wall (a rib on the notch side wall X 12 above the plane, X 9.8..12, Y -6..-5.5, Z 12..14: met for t only
  in an interior stretch), repaired (the rib cut back to X 10.5..12), jam_pad (an undeclared coplanar pad X -10..10,
  Y -12..-11, Z 9..10 on a bracket outside the wall: the liner's lip... see below), post (an extra solid X -3..3,
  Y -16..-15, Z 11..13 in the path: collision elsewhere), raised (sill 0.05 higher in X -2..2: start penetration),
  off (liner 0.001 higher), flush (liner sides at X +-12: sliding on the undeclared notch walls), chamfer_rib (STEP_A Q3),
  hover (P9-E1 4 c3: an undeclared liner face 5e-5 above the sill), relief (a 0.1 mm relief pocket in the sill top under
  the liner: P9-E1 4, FAIL).
"""
import os

import build123d as bd

MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def union(parts):
    s = parts[0]
    for p in parts[1:]:
        s = s + p
    return s.clean()


def labelled(shape, label):
    shape.label = label
    return shape


def prism_yz(points, x0, x1):
    """A prism of a YZ polygon extruded along X."""
    face = bd.Face(bd.Wire.make_polygon([bd.Vector(x0, y, z) for y, z in points], close=True))
    return bd.Solid.extrude(face, bd.Vector(x1 - x0, 0, 0))


def sill_rig(path, v="base", block=False):
    notch_x = 12.5 if v == "wide" else 12.0
    cut = [box(-notch_x, notch_x, -9, 0, 10, 31)]
    if v == "chamfer_rib":              # a groove X 9.9..10.0: the notch floor splits into the sill and a rib top
        cut.append(box(9.9, 10.0, -9, 0, 9, 10.5))
    if v == "relief":                   # a 0.1 mm relief pocket in the sill top under the liner
        cut.append(box(-6, 6, -6, -3, 9.9, 10.5))
    wall = box(-30, 30, -8, -1, 0, 30)
    for c in cut:
        wall = wall - c
    pan = [wall, box(-30, 30, -8, 20, 0, 2)]
    if v == "raised":
        pan.append(box(-2, 2, -8, -1, 10, 10.05))
    if v in ("jam_wall", "repaired"):  # a rib from the wall beside the notch, reaching over the path beyond the lip
        x0 = 9.0 if v == "jam_wall" else 10.5
        pan += [box(x0, 14, -9.75, -9.6, 12, 14), box(12, 14, -9.75, -8, 12, 14)]
    if v == "jam_pad":                  # an undeclared pad, top in the guide plane, on a bracket outside the wall
        pan += [box(-5, 5, -9.7, -9.5, 9, 10), box(-5, 5, -9.7, -8, 5, 9)]
    zl = {"off": 10.001, "sunk3": 10.0 - 3e-6, "sunk50": 10.0 - 5e-5}.get(v, 10.0)
    half = 12.0 if v == "flush" else 10.0
    body = box(-half, half, -8.3, 2, zl, 16)
    lip = box(-half, half, -9.3, -8.3, zl - 1.0, 16)
    liner_parts = [body] if v in ("jam_pad", "chamfer_rib") else [body, lip]
    if v == "chamfer_rib":              # bottom X -10..9.75, a 45 deg chamfer to (X 10.75, Z 11)
        liner_parts = [prism_xz([(-10, 10), (9.75, 10), (10.75, 11), (10.75, 16), (-10, 16)], -8.3, 2)]
    if v == "hover":                    # the liner bottom steps up 5e-5 over X 6..10 (an undeclared face over the guide)
        liner_parts = [box(-10, 6, -8.3, 2, 10, 16), box(6, 10, -8.3, 2, 10.00005, 16), lip]
    if v.startswith("group"):           # the liner as two solids: body and lip (a rigid group)
        kids = [labelled(union(pan), "pan"), labelled(body, "liner_body"), labelled(lip, "liner_lip")]
    else:
        kids = [labelled(union(pan), "pan"), labelled(union(liner_parts), "liner")]
    if v == "post":
        kids.append(labelled(box(-3, 3, -16, -15, 11, 13), "post"))
    if v == "group_post":               # met by the lip only (Z 9.2..9.8 lies below the body's bottom, Z 10)
        kids.append(labelled(box(-3, 3, -16, -15, 9.2, 9.8), "post"))
    if block:                           # a bystander solid far from the path (a dependent operation's subject)
        kids.append(labelled(box(40, 42, 0, 2, 0, 2), "block"))
    comp = bd.Compound(children=kids)
    comp.label = "sill_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


def prism_xz(points, y0, y1):
    face = bd.Face(bd.Wire.make_polygon([bd.Vector(x, y0, z) for x, z in points], close=True))
    return bd.Solid.extrude(face, bd.Vector(0, y1 - y0, 0))


SILL = """
[project]
name = "slide9 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
liner = {{ input = "a", select = "liner" }}
pan = {{ input = "a", select = "pan" }}
{extra_parts}
[guides.liner_on_sill]
moving = "liner"
base = "pan"
basis = "test guide: the liner bottom on the sill, Z 10"

[[guides.liner_on_sill.pair]]
name = "bottom_on_sill"
normal = [0, 0, 1]
moving_near_mm = [0, -4, 10]
base_near_mm = [0, -4, 10]
{extra_pairs}
[[state]]
id = "open"
present = "*"
{extra_states}
[[procedure]]
id = "service"
basis = "test procedure"

[[procedure.operation]]
id = "slide_liner"
state = "open"
kind = "slide"
guide = "liner_on_sill"
direction = {direction}
to_mm = {to_mm}
min_clearance_mm = 0.2
obstacles = "*"
basis = "declared test values"
{extra_ops}
"""


def sill_project(folder, name, step_path, *, direction="[0, -1, 0]", to_mm=12.0, extra_parts="", extra_pairs="",
                 extra_states="", extra_ops="", replace=None):
    p = os.path.join(folder, f"{name}.toml")
    text = SILL.format(name=name, step=step_path, direction=direction, to_mm=to_mm, extra_parts=extra_parts,
                       extra_pairs=extra_pairs, extra_states=extra_states, extra_ops=extra_ops)
    for a, b in (replace or []):
        assert a in text, a
        text = text.replace(a, b)
    with open(p, "w") as fh:
        fh.write(text)
    return p


# ---- Rig L (two planes: a tray in an L-rail, sharp corner) and rig C (three planes: a channel) ---------------------
# rail floor Z -3..0 (top Z 0, n +Z), wall X -5..0 (face X 0, n +X), Y -10..60; tray X 0..10, Y 0..10, Z 0..5 flush in
# the corner; slide +Y by 20 (start Y 0..10, end Y 20..30: the stretch Y 10..20 is met only mid-stroke).
# Variants: base; rib (a wall rib X 0..0.5, Y 14.5..15, Z 2..3 into the path: interior FAIL); rib_high (the rib moved
# above the tray, Z 6..7: the repaired revision); channel (a second wall X 10..15, face X 10, n -X: three planes);
# lid (the channel closed by a lid on the tray top, Z 5..7, n -Z: four planes).

def rail_rig(path, v="base"):
    rail = [box(-5, 20, -10, 60, -3, 0), box(-5, 0, -10, 60, 0, 8)]
    if v in ("channel", "lid"):
        rail.append(box(10, 15, -10, 60, 0, 8))
    if v == "lid":
        rail.append(box(-5, 15, -10, 60, 5, 7))
    if v == "rib":
        rail.append(box(-1, 0.5, 14.5, 15, 2, 3))
    if v == "rib_high":
        rail.append(box(-1, 0.5, 14.5, 15, 6, 7))
    kids = [labelled(union(rail), "rail"), labelled(box(0, 10, 0, 10, 0, 5), "tray")]
    comp = bd.Compound(children=kids)
    comp.label = "rail_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


RAIL = """
[project]
name = "slide9 {name}"
units = "mm"

[inputs]
a = "{step}"

[parts]
tray = {{ input = "a", select = "tray" }}
rail = {{ input = "a", select = "rail" }}

[guides.tray_in_rail]
moving = "tray"
base = "rail"
basis = "test guide: tray bottom on the rail floor, tray side against the rail wall"

[[guides.tray_in_rail.pair]]
name = "floor"
normal = [0, 0, 1]
moving_near_mm = [5, 5, 0]
base_near_mm = [5, 5, 0]

[[guides.tray_in_rail.pair]]
name = "wall"
normal = [1, 0, 0]
moving_near_mm = [0, 5, 2.5]
base_near_mm = [0, 5, 2.5]
{extra_pairs}
[[state]]
id = "open"
present = "*"

[[procedure]]
id = "service"

[[procedure.operation]]
id = "slide_tray"
state = "open"
kind = "slide"
guide = "tray_in_rail"
direction = [0, 1, 0]
to_mm = {to_mm}
min_clearance_mm = 0.2
obstacles = "*"
basis = "declared test values"
"""

CHANNEL_PAIR = """
[[guides.tray_in_rail.pair]]
name = "wall_b"
normal = [-1, 0, 0]
moving_near_mm = [10, 5, 2.5]
base_near_mm = [10, 5, 2.5]
"""

LID_PAIR = CHANNEL_PAIR + """
[[guides.tray_in_rail.pair]]
name = "lid"
normal = [0, 0, -1]
moving_near_mm = [5, 5, 5]
base_near_mm = [5, 5, 5]
"""


def rail_project(folder, name, step_path, *, extra_pairs="", to_mm=20.0):
    p = os.path.join(folder, f"{name}.toml")
    with open(p, "w") as fh:
        fh.write(RAIL.format(name=name, step=step_path, extra_pairs=extra_pairs, to_mm=to_mm))
    return p


GROUP_PARTS = ("liner = { input = \"a\", select = \"liner\" }\npan = { input = \"a\", select = \"pan\" }",
               "liner_body = { input = \"a\", select = \"liner_body\" }\n"
               "liner_lip = { input = \"a\", select = \"liner_lip\" }\n"
               "pan = { input = \"a\", select = \"pan\" }\n\n"
               "[groups.liner]\nmembers = [\"liner_body\", \"liner_lip\"]\nbasis = \"test group\"")


def rod_rig(path):
    """A block resting on a cylindrical rod (line contact): a non-planar guide face (guide_unsupported)."""
    rod = bd.Cylinder(1.0, 40.0, rotation=(90, 0, 0)).moved(bd.Location((0, 0, 3)))
    kids = [labelled(union([box(-20, 20, -20, 20, 0, 2), rod]), "pan"), labelled(box(-5, 5, -5, 5, 4, 6), "liner")]
    comp = bd.Compound(children=kids)
    comp.label = "rod_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


def stress_rig(path, bosses=100, fillet=0.5):
    """Rig S with many base faces (a grid of cylindrical bosses on the floor) and filleted sill edges (cylinders tangent
    to the guide plane along the sill's edges: P9-E1 3)."""
    wall = box(-30, 30, -8, -1, 0, 30) - box(-12, 12, -9, 0, 10, 31)
    if fillet:
        edges = [e for e in wall.edges() if abs(e.center().Z - 10) < 1e-9 and abs(e.center().X) < 1e-6
                 and abs(abs(e.center().Y + 4.5) - 3.5) < 1e-6]
        wall = bd.fillet(edges, fillet)
    pan = [wall, box(-30, 30, -8, 20, 0, 2)]
    n = int(round(bosses ** 0.5))
    for i in range(n):
        for j in range(n):
            x, y = -25 + 50 * i / max(1, n - 1), 1 + 17 * j / max(1, n - 1)
            pan.append(bd.Cylinder(0.4, 1.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
                bd.Location((x, y, 2))))
    liner = union([box(-10, 10, -8.3, 2, 10, 16), box(-10, 10, -9.3, -8.3, 9.0, 16)])
    comp = bd.Compound(children=[labelled(union(pan), "pan"), labelled(liner, "liner")])
    comp.label = "stress_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
