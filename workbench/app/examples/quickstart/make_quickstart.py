"""MotionCheck quick example geometry (docs/INSTALL.md). Declared test geometry; every value is a demo value.

  quickstart.step  `base`  floor X -30..30, Y -20..20, Z 0..2; pads A (X -20..-10) and B (X 10..20), Y -6..6, Z 2..10;
                           two card guide rails X -10..10, Z 2..8 at Y 12..13 and Y 15..16 (a 2.0 mm slot, Y 13..15)
                   `lid`   plate X -22..22, Y -8..8, Z 10..12, resting on both pads
                   `card`  X -8..8, Y 13.1..14.9 (1.8 mm thick), Z 3..12: in the slot, 0.1 mm from each rail
Run: bin/py examples/quickstart/make_quickstart.py [--out DIR]   (never overwrites)
"""
import os
import sys

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))


def box(x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def solid(shape, label):
    s = shape if isinstance(shape, bd.Solid) else bd.Solid(shape.solids()[0].wrapped)
    s.label = label
    return s


def main(argv):
    out = os.path.abspath(argv[argv.index("--out") + 1]) if "--out" in argv else HERE
    path = os.path.join(out, "quickstart.step")
    if os.path.exists(path):
        sys.exit(f"{path} exists: rerun with --out SCRATCH_DIR")
    base = (box(-30, -20, 0, 30, 20, 2) + box(-20, -6, 2, -10, 6, 10) + box(10, -6, 2, 20, 6, 10)
            + box(-10, 12, 2, 10, 13, 8) + box(-10, 15, 2, 10, 16, 8))
    root = bd.Compound(children=[solid(base, "base"), solid(box(-22, -8, 10, 22, 8, 12), "lid"),
                                 solid(box(-8, 13.1, 3, 8, 14.9, 12), "card")])
    root.label = "quickstart"
    assert bd.export_step(root, path, timestamp="2026-01-01T00:00:00"), path
    print("wrote", path)


if __name__ == "__main__":
    main(sys.argv)
