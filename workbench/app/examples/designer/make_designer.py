"""MotionCheck designer example geometry (examples/designer/README.md). Declared test geometry: every value is a demo
value, not a product dimension.

A sensor module is lowered straight down through an opening in a bridge into its bay. A cable clip on the edge of the
opening sticks into the module's path. Both ends of the stroke are clear; only the middle of the stroke collides.

  designer_revA.step  `housing`     floor X -25..25, Y -15..15, Z 0..2; side walls X -25..-21 and 21..25, Z 2..26;
                                    bridge Z 26..28 with an opening X -12..12, Y -5..5
                      `cable_clip`  X -3..3, Y 3.5..5, Z 26..28: on the opening's +Y edge, 1.5 mm into the opening
                      `module`      X -11..11, Y -4..4, Z 3..13: drawn installed, 1 mm above the floor
  designer_revB.step  the same, with the clip trimmed to Y 4.5..5 (0.5 mm into the opening): 0.5 mm from the module

Run: bin/py examples/designer/make_designer.py [--out DIR]   (never overwrites)
"""
import os
import sys

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))
CLIP_Y0 = {"designer_revA.step": 3.5, "designer_revB.step": 4.5}


def box(x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def solid(shape, label):
    s = shape if isinstance(shape, bd.Solid) else bd.Solid(shape.solids()[0].wrapped)
    s.label = label
    return s


def main(argv):
    out = os.path.abspath(argv[argv.index("--out") + 1]) if "--out" in argv else HERE
    paths = {name: os.path.join(out, name) for name in CLIP_Y0}
    for p in paths.values():
        if os.path.exists(p):
            sys.exit(f"{p} exists: rerun with --out SCRATCH_DIR")
    bridge = box(-25, -15, 26, 25, 15, 28) - box(-12, -5, 25, 12, 5, 29)
    housing = box(-25, -15, 0, 25, 15, 2) + box(-25, -15, 2, -21, 15, 26) + box(21, -15, 2, 25, 15, 26) + bridge
    for name, path in paths.items():
        root = bd.Compound(children=[solid(housing, "housing"),
                                     solid(box(-3, CLIP_Y0[name], 26, 3, 5, 28), "cable_clip"),
                                     solid(box(-11, -4, 3, 11, 4, 13), "module")])
        root.label = name.removesuffix(".step")
        assert bd.export_step(root, path, timestamp="2026-01-01T00:00:00"), path
        print("wrote", path)


if __name__ == "__main__":
    main(sys.argv)
