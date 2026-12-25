"""C4 numerical-consistency fixtures for motioncheck-core (generated, never edited; expected answers are written
BEFORE any core run by write_expected() and sealed).

usage: <qualified python> make_gauges.py OUT_DIR     (refuses an existing OUT_DIR)

Families (all lengths mm; floor F, band 0.005, guard 0.001 => PASS needs >= F+0.006, FAIL needs < F-0.006):
  boxes_rc6     the rc6 panel layout: 2x3x3 box pairs, gap g in {0.493,0.495,0.505,0.508} at 10 locations (A at
                (x, y), B at x+2+g), F = 0.5                                     -> FAIL, UNDECIDED, UNDECIDED, PASS
  boxes_far     the same four gaps translated to 8 far locations (|c| <= 1500) -> same decisions everywhere
  boxes_rot     the same four gaps, the pair rotated 15, 37 and 90 degrees about Z and about the axis (1,1,1)
  cylinders     parallel cylinders r = 1.5, axis Z, centre distance 3 + g, at 4 locations
  outside       the four gaps at x = 2500 (outside the declared +/-2000 mm domain) -> FAIL stays FAIL; no PASS
  containment   a 1 mm cube strictly inside a 4 mm cube                               -> FAIL (containment)
  tiny          a 2 mm cube moved 0 -> 50 along +X past a 0.02 mm plate: crossing    -> FAIL (interference);
                plate 0.7 beside the path -> PASS; 0.6 beside -> UNDECIDED (F = 0.6)
  pins          pin r = 0.06 moved 0 -> 147 along +X past a fixed pin r = 0.06 at x = 69.347, F = 0.08:
                zero lateral offset -> FAIL (mid-stroke, endpoints clear); offset 0.24 (gap 0.12) -> PASS
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

GAPS = {"493": 0.493, "495": 0.495, "505": 0.505, "508": 0.508}
EXPECT = {"493": "FAIL", "495": "UNDECIDED", "505": "UNDECIDED", "508": "PASS"}
RC6_X = [0, 3, 11, 23, 40, 77, 151, 307, 613, 997]   # 10 locations (x); y steps of 9 mm per pair
FAR = [(1500, 0, 0), (-1500, 0, 0), (0, 1500, 0), (0, -1500, 0), (0, 0, 1500), (0, 0, -1500),
       (1061.6, -1061.6, 500.25), (-999.999, 777.777, -1333.333)]


def write_expected(out):
    exp = {"schema": "motioncheck.core.c4-expected/1", "rule": "PASS iff L >= F+0.006; FAIL iff d < F-0.006 or "
           "interference/containment; else UNDECIDED; outside the domain no PASS", "files": {}}
    def fam(name, ids):
        exp["files"][name] = ids
    fam("boxes_rc6", {f"r{i}_{k}": EXPECT[k] for i in range(10) for k in GAPS})
    fam("boxes_far", {f"f{i}_{k}": EXPECT[k] for i in range(len(FAR)) for k in GAPS})
    fam("boxes_rot", {f"t{i}_{k}": EXPECT[k] for i in range(4) for k in GAPS})
    fam("cylinders", {f"c{i}_{k}": EXPECT[k] for i in range(4) for k in GAPS})
    fam("outside", {f"o0_{k}": ("FAIL" if k == "493" else "UNDECIDED") for k in GAPS})
    fam("containment", {"inside": "FAIL"})
    fam("tiny", {"cross": "FAIL", "beside_07": "PASS", "beside_06": "UNDECIDED"})
    fam("pins", {"pin_hit": "FAIL", "pin_offset": "PASS"})
    (out / "EXPECTED.json").write_text(json.dumps(exp, indent=1, sort_keys=True) + "\n")
    return exp


def main(argv):
    out = Path(argv[1]).resolve()
    if out.exists():
        sys.exit(f"{out} exists")
    out.mkdir(parents=True)
    write_expected(out)
    import build123d as bd

    def box(x0, y0, z0, dx, dy, dz):
        return bd.Box(dx, dy, dz, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))

    def labelled(s, name):
        s = s if isinstance(s, bd.Solid) else bd.Solid(s.solids()[0].wrapped)
        s.label = name
        return s

    def export(name, solids):
        root = bd.Compound(children=solids)
        root.label = name
        p = out / f"{name}.step"
        assert bd.export_step(root, str(p), timestamp="2026-12-20T00:00:00"), p
        return p

    files = {}
    # boxes_rc6: A at (x, y, 0), B at (x + 2 + g, y, 0)
    S = []
    for i, x in enumerate(RC6_X):
        for j, (k, g) in enumerate(GAPS.items()):
            y = 9.0 * (4 * i + j)
            S += [labelled(box(x, y, 0, 2, 3, 3), f"r{i}_{k}a"), labelled(box(x + 2 + g, y, 0, 2, 3, 3), f"r{i}_{k}b")]
    files["boxes_rc6"] = export("boxes_rc6", S)
    S = []
    for i, (x, y, z) in enumerate(FAR):
        for j, (k, g) in enumerate(GAPS.items()):
            yy = y + 9.0 * j
            S += [labelled(box(x, yy, z, 2, 3, 3), f"f{i}_{k}a"), labelled(box(x + 2 + g, yy, z, 2, 3, 3), f"f{i}_{k}b")]
    files["boxes_far"] = export("boxes_far", S)
    S = []
    rots = [(bd.Axis.Z, 15.0), (bd.Axis.Z, 37.0), (bd.Axis.Z, 90.0),
            (bd.Axis(bd.Vector(0, 0, 0), bd.Vector(1, 1, 1)), 23.0)]
    for i, (ax, ang) in enumerate(rots):
        for j, (k, g) in enumerate(GAPS.items()):
            off = bd.Vector(50.0 * i, 12.0 * j, 0)
            a = box(0, 0, 0, 2, 3, 3).rotate(ax, ang).moved(bd.Location(off))
            b = box(2 + g, 0, 0, 2, 3, 3).rotate(ax, ang).moved(bd.Location(off))
            S += [labelled(a, f"t{i}_{k}a"), labelled(b, f"t{i}_{k}b")]
    files["boxes_rot"] = export("boxes_rot", S)
    S = []
    for i, (x, y) in enumerate([(0, 0), (700.5, -300.25), (-1400, 1400), (123.456, 789.012)]):
        for j, (k, g) in enumerate(GAPS.items()):
            yy = y + 6.0 * j
            ca = bd.Cylinder(1.5, 4.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
                bd.Location((x, yy, 0)))
            cb = bd.Cylinder(1.5, 4.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
                bd.Location((x + 3.0 + g, yy, 0)))
            S += [labelled(ca, f"c{i}_{k}a"), labelled(cb, f"c{i}_{k}b")]
    files["cylinders"] = export("cylinders", S)
    S = []
    for j, (k, g) in enumerate(GAPS.items()):
        S += [labelled(box(2500, 9.0 * j, 0, 2, 3, 3), f"o0_{k}a"), labelled(box(2502 + g, 9.0 * j, 0, 2, 3, 3), f"o0_{k}b")]
    files["outside"] = export("outside", S)
    files["containment"] = export("containment", [labelled(box(0, 0, 0, 4, 4, 4), "outer"),
                                                  labelled(box(1.5, 1.5, 1.5, 1, 1, 1), "inner")])
    # tiny: three separate files so each move has a complete obstacle set
    files["tiny_cross"] = export("tiny_cross", [labelled(box(0, 0, 0, 2, 2, 2), "mover"),
                                                labelled(box(25, -1, -1, 0.02, 4, 4), "plate")])
    files["tiny_beside_07"] = export("tiny_beside_07", [labelled(box(0, 0, 0, 2, 2, 2), "mover"),
                                                        labelled(box(25, 2.7, -1, 0.02, 4, 4), "plate")])
    files["tiny_beside_06"] = export("tiny_beside_06", [labelled(box(0, 0, 0, 2, 2, 2), "mover"),
                                                        labelled(box(25, 2.6, -1, 0.02, 4, 4), "plate")])
    for name, off in (("pin_hit", 0.0), ("pin_offset", 0.24)):
        mov = bd.Cylinder(0.06, 6.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        fix = bd.Cylinder(0.06, 6.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
            bd.Location((69.347, off, 0)))
        files[name] = export(name, [labelled(mov, "pin"), labelled(fix, "post")])
    man = {k: {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for k, p in files.items()}
    (out / "FIXTURES.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v["sha256"][:12] for k, v in man.items()}, indent=1))


if __name__ == "__main__":
    main(sys.argv)
