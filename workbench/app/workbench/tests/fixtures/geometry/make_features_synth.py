"""Synthetic ground-truth fixture for MotionCheck feature recognition.

Written BEFORE the recognizer (workbench/server/features.py). Every feature below is placed by construction and listed
in the key (features_synth.key.json) from the construction parameters only: the key never reads the recognizer.
Declared test geometry, mm, Z up. Every value is a demo value, not a product dimension.

Solids (STEP labels) and their features:

  plate_holes   block X 0..80, Y 0..40, Z 0..10
                h_through    d 4.0 through at (8, 8), along Z
                h_blind_flat d 5.0 at (20, 8), Z 10 -> 4 (depth 6), flat bottom
                h_blind_cone d 4.0 at (32, 8), Z 10 -> 5 (depth 5 to the shoulder), 118 deg drill point below
                h_cbore      d 3.4 through at (44, 8), counterbore d 6.5 x 3.5 deep from the top (Z 10 -> 6.5)
                h_csk        d 3.4 through at (56, 8), 90 deg countersink, mouth d 6.8 at the top
                h_split      d 6.0 through at (70, 8), its bore exported as TWO half-cylinder faces (raw OCP cuts,
                             no face unification)
                slot         width 4 (two half-cylinders R 2 at (10, 25) and (22, 25)) + flats, through
                pocket       X 30..50, Y 18..34, Z 6..10 with R 3 rounded vertical corners (4 concave quarter
                             cylinders: fillets, NOT holes)
                notch        R 3 half-cylinder cut at the X = 80 edge, centre (80, 20), through (NOT a round hole)
                boss         convex cylinder d 8 at (65, 28), Z 10..16 (NOT a hole)
  hinge_base    block X 0..30, Y 50..60, Z 0..10 + knuckles R 4 about L (y 60, z 5, along X) at X 0..8 and 22..30,
                the middle relieved (R 4.5 about L, X 8..22); bore d 4.0 on L through both knuckles (two holes)
  hinge_leaf    knuckle R 4 about L at X 8.5..21.5 + leaf X 8.5..21.5, Y 62..80, Z 3..7; bore d 4.2 on L
                (radial running clearance 0.1 on the pin)
  hinge_pin     cylinder R 2 on L, X 0..30 (line-to-line in the base bores, 0.1 radial clearance in the leaf)
  rail          floor X 100..130, Y 0..60, Z 0..4 + walls X 100..105 and 125..130, Z 4..12
  carriage      X 105.1..124.9, Y 10..30, Z 4..9: on the rail floor (contact), 0.1 mm from each wall
  tray          X 150..220, Y 0..50, Z 0..3
  standoff_1..4 cylinder d 5 x 8 (Z 3..11) bored d 2.5 through, at (158, 8), (212, 8), (158, 42), (212, 42)
  pcb           X 153..217, Y 3..47, Z 11..12.6 (1.6 thick); d 3.2 mounting holes over the four standoffs and two
                d 1.0 holes at (185, 20), (190, 20) (no mount)
  pcb_screw_1..4  pan head d 5.5, Z 12.6..14.6 (bearing on the pcb top), shank d 3.0, Z 6.6..12.6 (length 6 under
                the head), coaxial with the standoffs
  post          X 240..260, Y 0..20, Z 0..15; blind hole d 2.5 at (250, 10), Z 15 -> 7 (depth 8), flat bottom
  cover         X 235..265, Y -5..25, Z 15..18 (on the post); passage d 3.4 + 90 deg countersink, mouth d 6.4 at Z 18
  csk_screw     countersunk head (90 deg, d 6.0 at its top Z 17.8, d 3.0 at Z 16.3) + shank d 3.0 down to Z 7.8:
                overall length 10, head on the countersink cone
  dowel_block   X 300..320, Y 0..20, Z 0..10; blind hole d 3.0 at (310, 10), Z 10 -> 4, flat bottom
  dowel         pin d 3.0, Z 4..14 in that hole (pressed line-to-line, end face on the hole bottom)
  far_a         X 330..340, Y 0..10, Z 0..5, through hole d 4 at (335, 5) along Z
  far_b         X 330..340, Y 0..10, Z 25..30, through hole d 4 on the same axis: coaxial with far_a, 20 mm away

Run:  bin/py workbench/tests/fixtures/geometry/make_features_synth.py [--out DIR]   (never overwrites; default: fixtures/ next to this)
Writes features_synth.step and features_synth.key.json, then reads the STEP back with the checker's loader and checks
the solid names and the face structure the key depends on (the split bore has two cylinder faces, etc.).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys

import build123d as bd
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

HERE = os.path.dirname(os.path.abspath(__file__))
TIMESTAMP = "2026-01-01T00:00:00"
STANDOFFS = [(158.0, 8.0), (212.0, 8.0), (158.0, 42.0), (212.0, 42.0)]
L_Y, L_Z = 60.0, 5.0          # hinge axis L: y 60, z 5, along X


def box(x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def zcyl(x, y, z0, z1, r):
    return bd.Cylinder(r, z1 - z0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((x, y, z0)))


def zcone(x, y, z0, z1, r0, r1):
    """Cone from radius r0 at z0 to radius r1 at z1 (z1 > z0)."""
    return bd.Cone(r0, r1, z1 - z0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((x, y, z0)))


def xcyl(x0, x1, r):
    """Cylinder about the hinge axis L (y 60, z 5), along +X from x0 to x1."""
    return bd.Cylinder(r, x1 - x0, rotation=(0, 90, 0),
                       align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(bd.Location((x0, L_Y, L_Z)))


def one_solid(shape):
    sols = shape.solids()
    assert len(sols) == 1, f"expected one solid, got {len(sols)}"
    return sols[0]


def labelled(shape, label):
    s = shape if isinstance(shape, bd.Solid) else one_solid(shape)
    s = bd.Solid(s.wrapped)
    s.label = label
    return s


def split_bore(solid, x, y, z0, z1, r):
    """Cut a round through bore as two half-cylinder sectors with raw OCP Booleans (no UnifySameDomain), so the bore
    is exported as two partial cylindrical faces, as some CAD systems write every bore."""
    shape = solid.wrapped
    for start in (0.0, math.pi):
        ax = gp_Ax2(gp_Pnt(x, y, z0), gp_Dir(0, 0, 1), gp_Dir(math.cos(start), math.sin(start), 0))
        tool = BRepPrimAPI_MakeCylinder(ax, r, z1 - z0, math.pi).Shape()
        op = BRepAlgoAPI_Cut(shape, tool)
        assert op.IsDone()
        shape = op.Shape()
    return bd.Solid(bd.Compound(shape).solids()[0].wrapped)


def drill_cone_depth(r, included_deg=118.0):
    return r / math.tan(math.radians(included_deg / 2.0))


def build():
    parts = {}
    # ---------------------------------------------------------------- plate_holes
    p = box(0, 0, 0, 80, 40, 10)
    p = p - zcyl(8, 8, -1, 11, 2.0)                                   # h_through
    p = p - zcyl(20, 8, 4, 11, 2.5)                                   # h_blind_flat
    tip = drill_cone_depth(2.0)
    p = p - zcyl(32, 8, 5, 11, 2.0) - zcone(32, 8, 5 - tip, 5, 0.0, 2.0)   # h_blind_cone (true apex)
    p = p - zcyl(44, 8, -1, 11, 1.7) - zcyl(44, 8, 6.5, 11, 3.25)     # h_cbore
    p = p - zcyl(56, 8, -1, 11, 1.7) - zcone(56, 8, 8.3, 10.0, 1.7, 3.4) - zcyl(56, 8, 10.0, 11, 3.4)  # h_csk
    p = p - zcyl(10, 25, -1, 11, 2.0) - zcyl(22, 25, -1, 11, 2.0) - box(10, 23, -1, 22, 27, 11)        # slot
    pocket = bd.extrude(bd.RectangleRounded(20, 16, 3).moved(bd.Location((40, 26, 6))), amount=5)
    p = p - pocket                                                     # pocket with R 3 concave corners
    p = p - zcyl(80, 20, -1, 11, 3.0)                                  # notch at the X = 80 edge
    p = p + zcyl(65, 28, 10, 16, 4.0)                                  # boss (convex)
    p = split_bore(one_solid(p), 70, 8, -1, 11, 3.0)                   # h_split (raw OCP, two faces)
    parts["plate_holes"] = p
    # ---------------------------------------------------------------- hinge
    hb = box(0, 50, 0, 30, 60, 10) + xcyl(0, 8, 4.0) + xcyl(22, 30, 4.0)
    hb = hb - xcyl(8, 22, 4.5)
    hb = hb - xcyl(-1, 31, 2.0)
    parts["hinge_base"] = hb
    hl = xcyl(8.5, 21.5, 4.0) + box(8.5, 62, 3, 21.5, 80, 7)
    hl = hl - xcyl(8, 22, 2.1)
    parts["hinge_leaf"] = hl
    parts["hinge_pin"] = xcyl(0, 30, 2.0)
    # ---------------------------------------------------------------- slide
    parts["rail"] = box(100, 0, 0, 130, 60, 4) + box(100, 0, 4, 105, 60, 12) + box(125, 0, 4, 130, 60, 12)
    parts["carriage"] = box(105.1, 10, 4, 124.9, 30, 9)
    # ---------------------------------------------------------------- pcb on standoffs
    parts["tray"] = box(150, 0, 0, 220, 50, 3)
    pcb = box(153, 3, 11, 217, 47, 12.6)
    for i, (x, y) in enumerate(STANDOFFS, 1):
        parts[f"standoff_{i}"] = zcyl(x, y, 3, 11, 2.5) - zcyl(x, y, 2, 12, 1.25)
        pcb = pcb - zcyl(x, y, 10, 13, 1.6)
        parts[f"pcb_screw_{i}"] = zcyl(x, y, 12.6, 14.6, 2.75) + zcyl(x, y, 6.6, 12.6, 1.5)
    pcb = pcb - zcyl(185, 20, 10, 13, 0.5) - zcyl(190, 20, 10, 13, 0.5)
    parts["pcb"] = pcb
    # ---------------------------------------------------------------- countersunk cover on a post
    parts["post"] = box(240, 0, 0, 260, 20, 15) - zcyl(250, 10, 7, 16, 1.25)
    cov = box(235, -5, 15, 265, 25, 18)
    cov = cov - zcyl(250, 10, 14, 19, 1.7) - zcone(250, 10, 16.5, 18.0, 1.7, 3.2) - zcyl(250, 10, 18.0, 19, 3.2)
    parts["cover"] = cov
    parts["csk_screw"] = zcone(250, 10, 16.3, 17.8, 1.5, 3.0) + zcyl(250, 10, 7.8, 16.3, 1.5)
    # ---------------------------------------------------------------- negative controls
    parts["dowel_block"] = box(300, 0, 0, 320, 20, 10) - zcyl(310, 10, 4, 11, 1.5)
    parts["dowel"] = zcyl(310, 10, 4, 14, 1.5)
    parts["far_a"] = box(330, 0, 0, 340, 10, 5) - zcyl(335, 5, -1, 6, 2.0)
    parts["far_b"] = box(330, 0, 25, 340, 10, 30) - zcyl(335, 5, 24, 31, 2.0)
    return {k: labelled(v, k) for k, v in parts.items()}


# =============================================================================================
# the key: from the construction parameters above only
# =============================================================================================

def hole(solid, name, point, direction, d, kind, depth, bottom, cbore=None, csk=None, split=False):
    return {"solid": solid, "name": name, "axis_point_mm": list(point), "axis_direction": list(direction),
            "diameter_mm": d, "kind": kind, "depth_mm": depth, "bottom": bottom, "counterbore": cbore,
            "countersink": csk, "split": split}


def key():
    Z = [0, 0, -1]                     # drilled from the top
    X = [1, 0, 0]
    holes = [
        hole("plate_holes", "h_through", (8, 8, 10), Z, 4.0, "through", 10.0, "open"),
        hole("plate_holes", "h_blind_flat", (20, 8, 10), Z, 5.0, "blind", 6.0, "flat"),
        hole("plate_holes", "h_blind_cone", (32, 8, 10), Z, 4.0, "blind", 5.0, "cone"),
        hole("plate_holes", "h_cbore", (44, 8, 10), Z, 3.4, "through", 10.0, "open",
             cbore={"diameter_mm": 6.5, "depth_mm": 3.5}),
        hole("plate_holes", "h_csk", (56, 8, 10), Z, 3.4, "through", 10.0, "open",
             csk={"mouth_diameter_mm": 6.8, "angle_deg": 90.0}),
        hole("plate_holes", "h_split", (70, 8, 10), Z, 6.0, "through", 10.0, "open", split=True),
        hole("hinge_base", "knuckle_bore_lo", (0, L_Y, L_Z), X, 4.0, "through", 8.0, "open"),
        hole("hinge_base", "knuckle_bore_hi", (22, L_Y, L_Z), X, 4.0, "through", 8.0, "open"),
        hole("hinge_leaf", "knuckle_bore", (8.5, L_Y, L_Z), X, 4.2, "through", 13.0, "open"),
        hole("post", "blind_pilot", (250, 10, 15), Z, 2.5, "blind", 8.0, "flat"),
        hole("cover", "csk_passage", (250, 10, 18), Z, 3.4, "through", 3.0, "open",
             csk={"mouth_diameter_mm": 6.4, "angle_deg": 90.0}),
        hole("dowel_block", "dowel_bore", (310, 10, 10), Z, 3.0, "blind", 6.0, "flat"),
        hole("far_a", "far_a_bore", (335, 5, 5), Z, 4.0, "through", 5.0, "open"),
        hole("far_b", "far_b_bore", (335, 5, 30), Z, 4.0, "through", 5.0, "open"),
        hole("pcb", "via_1", (185, 20, 12.6), Z, 1.0, "through", 1.6, "open"),
        hole("pcb", "via_2", (190, 20, 12.6), Z, 1.0, "through", 1.6, "open"),
    ]
    for i, (x, y) in enumerate(STANDOFFS, 1):
        holes.append(hole(f"standoff_{i}", "bore", (x, y, 11), Z, 2.5, "through", 8.0, "open"))
        holes.append(hole("pcb", f"mount_{i}", (x, y, 12.6), Z, 3.2, "through", 1.6, "open"))
    # attributes whose orientation is a convention for plain through holes: the key states the axis line; the
    # scorer compares the entry side only where it is determined (blind, counterbore, countersink, screw side)
    slots = [{"solid": "plate_holes", "name": "slot", "centres_mm": [[10, 25], [22, 25]], "width_mm": 4.0}]
    not_holes = [
        {"solid": "plate_holes", "what": "pocket corner fillets R 3 (4 concave quarter cylinders)",
         "axes_xy": [[33, 21], [47, 21], [33, 31], [47, 31]], "radius_mm": 3.0},
        {"solid": "plate_holes", "what": "edge notch R 3 (concave half cylinder)", "axes_xy": [[80, 20]],
         "radius_mm": 3.0},
        {"solid": "plate_holes", "what": "boss d 8 (convex)", "axes_xy": [[65, 28]], "radius_mm": 4.0},
        {"solid": "plate_holes", "what": "slot ends R 2 (half cylinders): a slot, not round holes",
         "axes_xy": [[10, 25], [22, 25]], "radius_mm": 2.0},
    ]
    screws = [{"solid": f"pcb_screw_{i}", "axis_point_mm": [x, y, 14.6], "axis_direction": Z,
               "shank_diameter_mm": 3.0, "head_diameter_mm": 5.5, "head": "flat_bearing", "length_mm": 6.0,
               "head_top_mm": [x, y, 14.6]} for i, (x, y) in enumerate(STANDOFFS, 1)]
    screws.append({"solid": "csk_screw", "axis_point_mm": [250, 10, 17.8], "axis_direction": Z,
                   "shank_diameter_mm": 3.0, "head_diameter_mm": 6.0, "head": "countersunk", "length_mm": 10.0,
                   "head_top_mm": [250, 10, 17.8]})
    not_screws = ["hinge_pin", "dowel", "standoff_1", "standoff_2", "standoff_3", "standoff_4"]
    groups = [{"axis_point_mm": [x, y, 0], "axis_direction": Z, "holes": [["pcb", f"mount_{i}"],
                                                                          [f"standoff_{i}", "bore"]],
               "screw": f"pcb_screw_{i}"} for i, (x, y) in enumerate(STANDOFFS, 1)]
    groups.append({"axis_point_mm": [250, 10, 0], "axis_direction": Z,
                   "holes": [["cover", "csk_passage"], ["post", "blind_pilot"]], "screw": "csk_screw"})
    groups.append({"axis_point_mm": [0, L_Y, L_Z], "axis_direction": X,
                   "holes": [["hinge_base", "knuckle_bore_lo"], ["hinge_leaf", "knuckle_bore"],
                             ["hinge_base", "knuckle_bore_hi"]], "screw": None})
    not_groups = [{"what": "far_a / far_b: coaxial holes 20 mm apart", "solids": ["far_a", "far_b"]},
                  {"what": "dowel_block alone: one hole, the dowel is not a screw", "solids": ["dowel_block"]}]
    pcbs = [{"board": "pcb", "holes": [f"mount_{i}" for i in range(1, 5)],
             "mounts": sorted([f"standoff_{i}" for i in range(1, 5)] + [f"pcb_screw_{i}" for i in range(1, 5)]),
             "normal": [0, 0, 1]}]
    not_pcbs = ["cover (3 mm plate, one hole)", "tray (no holes)"]
    hinges = [
        {"solids": ["hinge_leaf", "hinge_pin"], "axis_point_mm": [0, L_Y, L_Z], "axis_direction": X,
         "radius_mm": 2.0, "radial_gap_mm": 0.1, "expect": "candidate (running clearance)"},
        {"solids": ["hinge_base", "hinge_pin"], "axis_point_mm": [0, L_Y, L_Z], "axis_direction": X,
         "radius_mm": 2.0, "radial_gap_mm": 0.0, "expect": "ambiguous (line-to-line: press fit or bearing)"},
        {"solids": ["dowel", "dowel_block"], "axis_point_mm": [310, 10, 0], "axis_direction": [0, 0, 1],
         "radius_mm": 1.5, "radial_gap_mm": 0.0, "expect": "ambiguous (pressed dowel: motion intent unknown)"},
    ]
    not_hinges = ["screw shanks in their holes (pcb_screw_*, csk_screw)"]
    slides = [{"solids": ["carriage", "rail"], "direction": [0, 1, 0],
               "planes": [{"normal": [0, 0, 1], "offset_mm": 4.0, "gap_mm": 0.0},
                          {"normal": [1, 0, 0], "gap_mm": 0.1}, {"normal": [-1, 0, 0], "gap_mm": 0.1}]}]
    not_slides = ["pcb / standoffs and cover / post (fastened by screws)", "hinge_leaf / hinge_base (pinned)",
                  "standoffs on the tray (one plane, one side)"]
    contacts = [{"solids": ["carriage", "rail"], "normal_of_first": [0, 0, -1], "plane_z": 4.0,
                 "area_mm2": 19.8 * 20.0},
                {"solids": ["cover", "post"], "normal_of_first": [0, 0, -1], "plane_z": 15.0,
                 "area_mm2": 20 * 20 - math.pi * 1.7 ** 2},
                {"solids": ["dowel", "dowel_block"], "normal_of_first": [0, 0, -1], "plane_z": 4.0,
                 "area_mm2": math.pi * 1.5 ** 2}]
    for i in range(1, 5):
        contacts.append({"solids": ["pcb", f"standoff_{i}"], "normal_of_first": [0, 0, -1], "plane_z": 11.0,
                         "area_mm2": math.pi * (2.5 ** 2 - 1.6 ** 2)})
        contacts.append({"solids": [f"standoff_{i}", "tray"], "normal_of_first": [0, 0, -1], "plane_z": 3.0,
                         "area_mm2": math.pi * (2.5 ** 2 - 1.25 ** 2)})
        contacts.append({"solids": [f"pcb_screw_{i}", "pcb"], "normal_of_first": [0, 0, -1], "plane_z": 12.6,
                         "area_mm2": math.pi * (2.75 ** 2 - 1.6 ** 2)})
    return {"kind": "features.key", "version": 1, "fixture": "features_synth.step",
            "method": "construction parameters of make_synth.py (written before the recognizer); no recognizer code",
            "complete_for": ["holes", "slots", "screws", "hole_groups", "pcb_patterns", "hinges", "slides",
                             "contacts"],
            "holes": holes, "slots": slots, "not_holes": not_holes, "screws": screws, "not_screws": not_screws,
            "hole_groups": groups, "not_groups": not_groups, "pcb_patterns": pcbs, "not_pcbs": not_pcbs,
            "hinges": hinges, "not_hinges": not_hinges, "slides": slides, "not_slides": not_slides,
            "contacts": contacts}


def verify(path, parts):
    """Read the STEP back with the checker's loader; check names, solid count and the face structure the key needs."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from motioncheck.step_loader import load_steps
    from workbench.server.geometry import _faces
    asm = load_steps([path])
    labels = sorted(lf.path for lf in asm.leaves)
    assert labels == sorted(parts), labels
    by = {lf.path: lf for lf in asm.leaves}
    cyl6 = 0
    for f in _faces(by["plate_holes"].shape):
        s = BRepAdaptor_Surface(f)
        if s.GetType() == GeomAbs_Cylinder and abs(s.Cylinder().Radius() - 3.0) < 1e-9:
            ax = s.Cylinder().Axis().Location()
            if abs(ax.X() - 70) < 1e-9 and abs(ax.Y() - 8) < 1e-9:
                cyl6 += 1
    assert cyl6 == 2, f"split bore: expected two R 3 cylinder faces at (70, 8), found {cyl6}"
    return len(asm.leaves)


def main(argv):
    out = os.path.abspath(argv[argv.index("--out") + 1]) if "--out" in argv else os.path.join(HERE, "fixtures")
    os.makedirs(out, exist_ok=True)
    step = os.path.join(out, "features_synth.step")
    keyp = os.path.join(out, "features_synth.key.json")
    for p in (step, keyp):
        if os.path.exists(p):
            sys.exit(f"{p} exists: rerun with --out SCRATCH_DIR")
    parts = build()
    root = bd.Compound(children=[parts[k] for k in parts])
    root.label = "features_synth"
    assert bd.export_step(root, step, timestamp=TIMESTAMP), step
    n = verify(step, parts)
    k = key()
    with open(step, "rb") as fh:
        k["fixture_sha256"] = hashlib.sha256(fh.read()).hexdigest()
    with open(keyp, "w") as fh:
        json.dump(k, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"wrote {step} ({n} solids) and {keyp}")


if __name__ == "__main__":
    main(sys.argv)
