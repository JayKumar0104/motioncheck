"""Synthetic service rig for the procedure engine (tests/test_procedure.py).

Frame (mm), one STEP, every part a top-level occurrence:
  base     box X[-10,10] Y[-10,10] Z[0,20], a through bore of diameter 6 on the Z axis at (0, 0);
           ridge=D narrows the bore to diameter D over Z[9, 11] (a collar fused into the base)
  screw    head plate X[-4,4] Y[-4,4] Z[20,22]; its underside (Z = 20, outward normal -Z) is the target
  cover    plate X[-8,8] Y[-8,8] Z[-3,-1] under the bore (optional)
  bracket  box X[12,16] Y[-2,2] Z[0,5]
  post     box X[12,14] Y[-2,2] Z[-4,-0.5] (optional): blocks the cover sliding +X after 4 mm
  tubes    two parallel tubes of bore radius 3 whose axes are 0.4 mm apart (optional; ambiguous-axis datum)
"""
import os
import sys

import build123d as bd

MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def cyl(r, z0, z1, x=0.0, y=0.0):
    return bd.Cylinder(r, z1 - z0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((x, y, z0)))


def base(ridge=None):
    b = box(-10, 10, -10, 10, 0, 20)
    if ridge is None:
        return b - cyl(3.0, 0, 20)
    return b - cyl(3.0, 0, 9) - cyl(ridge / 2.0, 9, 11) - cyl(3.0, 11, 20)


def labelled(shape, label):
    shape.label = label
    return shape


def make_rig(path, *, ridge=None, cover=True, post=False, tubes=False):
    kids = [labelled(base(ridge), "base"), labelled(box(-4, 4, -4, 4, 20, 22), "screw"),
            labelled(box(12, 16, -2, 2, 0, 5), "bracket")]
    if cover:
        kids.append(labelled(box(-8, 8, -8, 8, -3, -1), "cover"))
    if post:
        kids.append(labelled(box(12, 14, -2, 2, -4, -0.5), "post"))
    if tubes:
        for i, x in enumerate((30.0, 30.4)):
            kids.append(labelled(cyl(4.0, 0, 10, x=x) - cyl(3.0, 0, 10, x=x), f"tube{i + 1}"))
    comp = bd.Compound(children=kids)
    comp.label = "rig"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
    return path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "rig.step")
    make_rig(out)
    make_rig(out.replace(".step", "_ridge.step"), ridge=4.6, cover=False)
    make_rig(out.replace(".step", "_post.step"), post=True)
    print("written", out)
