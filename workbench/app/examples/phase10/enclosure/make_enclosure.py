"""Demonstration model: a synthetic electronics enclosure with a swing-out door on a
vertical three-knuckle hinge, generated with exact OCP primitives and Booleans and written as five-solid STEP assemblies.

The outputs are listed in examples/phase10/MANIFEST.sha256. The header timestamp is fixed, so a rerun on the qualified platform
writes the same bytes.

All dimensions are DECLARED TEST VALUES of a synthetic model (not hardware). Frame: mm; the enclosure's front face is the
plane y = 0, its opening faces -Y; Z is up. The hinge axis L is the line x = 125, y = -2, direction +Z; the positive angle
(right-hand rule about +Z) swings the door's free edge toward -Y (opening).

  enclosure  body: box X 0..120  Y 0..60  Z 0..100 minus the pocket X 3..117 Y -1..57 Z 3..97 (open front, 3 mm walls,
             back wall Y 57..60). Two hinge ears fused to the right wall: leaf X 117..125 Y 0..10 plus a knuckle
             (cylinder R 4 about L) at Z 5..29.5 and Z 70.5..95, each bored R 1.5 about L.
  hinge_pin  cylinder R 1.5 about L, Z 5..95 (pressed line-to-line in the enclosure's knuckle bores).
  door       plate X 0..120 Y -3.4..-0.4 Z 0..100 (reveal 0.4 to the front face y = 0) plus, at Z 30..70 only, a web
             X 119..125 Y -3.4..-0.4 and a knuckle (cylinder R 4 about L) bored R 1.5 about L (line-to-line on the pin;
             knuckle-end gaps 0.5 to the enclosure's knuckles). In Z 0..30 and 70..100 the plate ends at x = 120, 5 mm
             from L, so it clears the enclosure's knuckles (R 4) by 1.0 at every angle.
  standoff   cylinder R 3.5 along +Y about (x 100, z 50), Y 45..57 (on the back wall), blind bore R 1.5 Y 45..53.
  screw      head R 2.75 Y 42.6..45 (top face y = 42.6, facing the opening) plus shank R 1.5 Y 45..53 in the bore.

  Revisions change the enclosure only; the hinge interface faces (pin f1, door bore f9) are untouched:
  lug        an annular sector about L, rho 3..9, Z 10..25, fused to the lower knuckle:
             interior: TEST mutation, angles 215..245 deg (in the door's sweep: a misplaced opening stop; clear at 0
                       and 105 deg, colliding in between)
             repaired: angles 315..345 deg (beyond the service angle: the door would meet it at 119.358 deg)
  Angles are measured about L from +X toward +Y.

  enclosure_source.step    enclosure, hinge_pin, door, standoff, screw
  enclosure_interior.step  the same with the interior lug
  enclosure_repaired.step  the same with the repaired lug

The fused/cut solids are passed through ShapeUpgrade_UnifySameDomain. The script verifies each STEP it wrote with its
own XCAF reader (no MotionCheck code): five solids named as above; volumes and tight boxes equal the in-memory ones
(1e-6); every volume equals its analytic value (1e-9 relative).

Run:  bin/py examples/phase10/enclosure/make_enclosure.py [--out DIR]
Writes the STEPs and enclosure_steps.json (sha256, volumes, boxes) next to this script (or into DIR); never overwrites
an existing output (rerun with --out SCRATCH_DIR to regenerate and re-verify)."""
import hashlib
import json
import math
import os
import sys

import build123d as bd
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TIMESTAMP = "2026-01-01T00:00:00"
# ---- declared test values (mm, degrees) ----
BODY = (0, 0, 0, 120, 60, 100)
POCKET = (3, -1, 3, 117, 57, 97)
AXIS_XY = (125.0, -2.0)                 # hinge axis L: x 125, y -2, direction +Z
R_PIN = 1.5                             # pin = every bore (line-to-line)
R_KNUCKLE = 4.0
FRAME_KNUCKLES_Z = [(5.0, 29.5), (70.5, 95.0)]
DOOR_KNUCKLE_Z = (30.0, 70.0)
LEAF_XY = (117.0, 0.0, 125.0, 10.0)     # hinge ear leaf, at the frame knuckles' Z ranges
PIN_Z = (5.0, 95.0)
DOOR_PLATE = (0, -3.4, 0, 120, -0.4, 100)
DOOR_WEB = (119, -3.4, 30, 125, -0.4, 70)
SCREW_XZ = (100.0, 50.0)                # screw/standoff axis: x 100, z 50, along +Y
STANDOFF_R, STANDOFF_Y = 3.5, (45.0, 57.0)
STANDOFF_BORE_Y = (45.0, 53.0)
HEAD_R, HEAD_Y = 2.75, (42.6, 45.0)
SHANK_R, SHANK_Y = 1.5, (45.0, 53.0)
LUG = {"rho": (3.0, 9.0), "z": (10.0, 25.0), "interior_deg": (215.0, 245.0), "repaired_deg": (315.0, 345.0)}
STEPS = {"source": "enclosure_source.step", "interior": "enclosure_interior.step",
         "repaired": "enclosure_repaired.step"}
NAMES = ["enclosure", "hinge_pin", "door", "standoff", "screw"]


def _segment(R, a, b):
    """integral of sqrt(R^2 - v^2) dv from a to b (|a|, |b| <= R)"""
    F = lambda v: 0.5 * (v * math.sqrt(R * R - v * v) + R * R * math.asin(v / R))  # noqa: E731
    return F(b) - F(a)


def analytic_volumes():
    pi = math.pi
    body = 120 * 60 * 100 - 114 * 57 * 94
    # one hinge ear's XY section: leaf X 120..125 Y 0..10 (X 117..120 lies in the wall) + knuckle disc - their overlap
    # (u = x - 125 in [-4, 0], v = y + 2 in [2, 4]) - the bore disc
    ear = 50 + 16 * pi - _segment(4, 2, 4) - 2.25 * pi
    enclosure = body + 2 * 24.5 * ear
    lug = (30 / 360) * pi * (9 ** 2 - 4 ** 2) * 15      # the sector outside the knuckle (rho 4..9)
    # door at Z 30..70: web X 120..125 (X 119..120 lies in the plate) + knuckle disc - overlap (v = y + 2 in
    # [-1.4, 1.6], u in [-sqrt(16 - v^2), 0]) - bore
    door = 120 * 3 * 100 + 40 * (15 + 16 * pi - _segment(4, -1.4, 1.6) - 2.25 * pi)
    return {"enclosure": {"source": enclosure, "interior": enclosure + lug, "repaired": enclosure + lug},
            "hinge_pin": pi * 2.25 * 90, "door": door,
            "standoff": pi * 3.5 ** 2 * 12 - pi * 2.25 * 8, "screw": pi * 2.75 ** 2 * 2.4 + pi * 2.25 * 8}


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def box(b):
    return BRepPrimAPI_MakeBox(gp_Pnt(*b[:3]), gp_Pnt(*b[3:])).Shape()


def cyl_z(x, y, r, z0, z1, xdir=(1, 0, 0), angle_deg=None):
    ax = gp_Ax2(gp_Pnt(x, y, z0), gp_Dir(0, 0, 1), gp_Dir(*xdir))
    if angle_deg is None:
        return BRepPrimAPI_MakeCylinder(ax, r, z1 - z0).Shape()
    return BRepPrimAPI_MakeCylinder(ax, r, z1 - z0, math.radians(angle_deg)).Shape()


def cyl_y(x, z, r, y0, y1):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y0, z), gp_Dir(0, 1, 0), gp_Dir(1, 0, 0)), r, y1 - y0).Shape()


def boolean(op, a, b):
    o = op(a, b)
    o.Build()
    assert o.IsDone(), op.__name__
    return o.Shape()


def unify(s):
    us = ShapeUpgrade_UnifySameDomain(s, True, True, True)
    us.Build()
    e, sols = TopExp_Explorer(us.Shape(), TopAbs_SOLID), []
    while e.More():
        sols.append(TopoDS.Solid(e.Current()))
        e.Next()
    assert len(sols) == 1, len(sols)
    return sols[0]


def volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return abs(p.Mass())


def tight_box(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def lug(angles):
    a0, a1 = angles
    xdir = (math.cos(math.radians(a0)), math.sin(math.radians(a0)), 0.0)
    (r0, r1), (z0, z1) = LUG["rho"], LUG["z"]
    outer = cyl_z(*AXIS_XY, r1, z0, z1, xdir=xdir, angle_deg=a1 - a0)
    inner = cyl_z(*AXIS_XY, r0, z0 - 1, z1 + 1)
    return boolean(BRepAlgoAPI_Cut, outer, inner)


def build_enclosure(kind):
    s = boolean(BRepAlgoAPI_Cut, box(BODY), box(POCKET))
    x0, y0, x1, y1 = LEAF_XY
    for z0, z1 in FRAME_KNUCKLES_Z:
        s = boolean(BRepAlgoAPI_Fuse, s, box((x0, y0, z0, x1, y1, z1)))
        s = boolean(BRepAlgoAPI_Fuse, s, cyl_z(*AXIS_XY, R_KNUCKLE, z0, z1))
    if kind in ("interior", "repaired"):
        s = boolean(BRepAlgoAPI_Fuse, s, lug(LUG[kind + "_deg"]))
    s = boolean(BRepAlgoAPI_Cut, s, cyl_z(*AXIS_XY, R_PIN, PIN_Z[0] - 1, PIN_Z[1] + 1))
    return unify(s)


def build_door():
    s = boolean(BRepAlgoAPI_Fuse, box(DOOR_PLATE), box(DOOR_WEB))
    s = boolean(BRepAlgoAPI_Fuse, s, cyl_z(*AXIS_XY, R_KNUCKLE, *DOOR_KNUCKLE_Z))
    s = boolean(BRepAlgoAPI_Cut, s, cyl_z(*AXIS_XY, R_PIN, DOOR_KNUCKLE_Z[0] - 1, DOOR_KNUCKLE_Z[1] + 1))
    return unify(s)


def build_standoff():
    s = cyl_y(*SCREW_XZ, STANDOFF_R, *STANDOFF_Y)
    s = boolean(BRepAlgoAPI_Cut, s, cyl_y(*SCREW_XZ, SHANK_R, STANDOFF_BORE_Y[0] - 1, STANDOFF_BORE_Y[1]))
    return unify(s)


def build_screw():
    s = boolean(BRepAlgoAPI_Fuse, cyl_y(*SCREW_XZ, HEAD_R, *HEAD_Y), cyl_y(*SCREW_XZ, SHANK_R, *SHANK_Y))
    return unify(s)


def build(kind):
    return {"enclosure": build_enclosure(kind), "hinge_pin": unify(cyl_z(*AXIS_XY, R_PIN, *PIN_Z)),
            "door": build_door(), "standoff": build_standoff(), "screw": build_screw()}


def main(argv):
    from em import read_step_solids  # a reader of its own (em.py beside this file), no MotionCheck code
    out_dir = HERE
    if "--out" in argv:
        out_dir = os.path.abspath(argv[argv.index("--out") + 1])
        os.makedirs(out_dir, exist_ok=True)
    for f in list(STEPS.values()) + ["enclosure_steps.json"]:
        if os.path.exists(os.path.join(out_dir, f)):
            sys.exit(f"{os.path.join(out_dir, f)} exists (frozen fixture?): rerun with --out SCRATCH_DIR")
    ana = analytic_volumes()
    rec = {"kind": "synthetic TEST model (declared dimensions), not hardware",
           "dimensions_mm": {"body": BODY, "pocket": POCKET, "axis_xy": AXIS_XY, "axis_direction": [0, 0, 1],
                             "r_pin": R_PIN, "r_knuckle": R_KNUCKLE, "frame_knuckles_z": FRAME_KNUCKLES_Z,
                             "door_knuckle_z": DOOR_KNUCKLE_Z, "leaf_xy": LEAF_XY, "pin_z": PIN_Z,
                             "door_plate": DOOR_PLATE, "door_web": DOOR_WEB, "screw_xz": SCREW_XZ,
                             "standoff_r": STANDOFF_R, "standoff_y": STANDOFF_Y, "standoff_bore_y": STANDOFF_BORE_Y,
                             "head_r": HEAD_R, "head_y": HEAD_Y, "shank_r": SHANK_R, "shank_y": SHANK_Y, "lug": LUG},
           "steps": {}}
    for kind, name in STEPS.items():
        solids = build(kind)
        for k, s in solids.items():
            want = ana[k][kind] if isinstance(ana[k], dict) else ana[k]
            assert abs(volume(s) - want) <= 1e-9 * want, (kind, k, volume(s), want)
        children = []
        for k in NAMES:
            c = bd.Solid(solids[k])
            c.label = k
            children.append(c)
        asm = bd.Compound(children=children)
        asm.label = f"enclosure_{kind}"
        out = os.path.join(out_dir, name)
        assert bd.export_step(asm, out, timestamp=TIMESTAMP)
        back = read_step_solids(out)
        assert [n for n, _ in back] == NAMES, [n for n, _ in back]
        S = dict(back)
        entry = {"sha256": sha(out), "solids": {}}
        for k in NAMES:
            ref = solids[k]
            assert abs(volume(S[k]) - volume(ref)) <= 1e-6 * volume(ref), (kind, k)
            assert max(abs(x - y) for x, y in zip(tight_box(S[k]), tight_box(ref))) <= 1e-6, (kind, k)
            entry["solids"][k] = {"volume_mm3": volume(S[k]), "box_mm": list(tight_box(S[k]))}
        rec["steps"][name] = entry
        print(name, entry["sha256"], {k: round(v["volume_mm3"], 6) for k, v in entry["solids"].items()})
    rec["analytic_volumes_mm3"] = ana
    with open(os.path.join(out_dir, "enclosure_steps.json"), "w") as fh:
        json.dump(rec, fh, indent=1)
        fh.write("\n")


if __name__ == "__main__":
    main(sys.argv)
