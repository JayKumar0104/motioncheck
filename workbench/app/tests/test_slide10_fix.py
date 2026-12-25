"""Phase-10 erratum P10-E3 5: the phase-9 slide's exact intersection with a guide plane for a BASE part (the - side). A
cylinder lying tangent UNDER the guide plane touches it along its top generatrix (and a sphere at its top point); the
helpers must return that extreme, or the part can be classed G (exempt) from its edge touch points alone.

Own synthetic rig, built here in a temporary folder (declared test values, mm): guide plane Z 0 (n +Z), slide -Y by 20.
  sill (base): two pads X -10..-1 and X 1..10, Y -20..20, Z -3..0 (their tops are the declared guide faces), joined by a
        rod r 1 along X from X -1 to 1 at Y 0, Z -1 (axis), whose top generatrix (Y 0, Z 0) is tangent to the plane; the
        rod's seam is at its bottom (Z -2), so the tangent line is no edge; its end circles touch the plane at (+-1, 0,
        0), on the declared pads' edges.
  block (moving): X -5..5, Y 5..15, Z 0..4, its bottom the declared moving guide face; it slides over the rod's top line
        for t in [5, 15].
The block's bottom touches an undeclared base face (the rod) along a line: the slide must not PASS."""
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import slide  # noqa: E402
from motioncheck.project import load_project, run_project  # noqa: E402

_DIR = None
MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN).moved(bd.Location((x0, y0, z0)))


def rod_rig(path):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    rod = bd.Solid(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-1, 0, -1), gp_Dir(1, 0, 0), gp_Dir(0, 0, -1)), 1.0,
                                            2.0).Shape())
    sill = (box(-10, -1, -20, 20, -3, 0) + box(1, 10, -20, 20, -3, 0) + rod).clean()
    sill.label = "sill"
    block = box(-5, 5, 5, 15, 0, 4)
    block.label = "block"
    comp = bd.Compound(children=[sill, block])
    comp.label = "rod_rig"
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")


PROJECT = """
[project]
name = "slide10 rod under the guide plane"
units = "mm"

[inputs]
a = "{step}"

[parts]
block = {{ input = "a", select = "block" }}
sill = {{ input = "a", select = "sill" }}

[guides.block_on_sill]
moving = "block"
base = "sill"
basis = "test guide: the block bottom on the two pads, Z 0"

[[guides.block_on_sill.pair]]
name = "left_pad"
normal = [0, 0, 1]
moving_near_mm = [-3, 10, 0]
base_near_mm = [-3, 10, 0]

[[guides.block_on_sill.pair]]
name = "right_pad"
normal = [0, 0, 1]
moving_near_mm = [3, 10, 0]
base_near_mm = [3, 10, 0]

[[state]]
id = "here"
present = "*"

[[procedure]]
id = "slide_test"

[[procedure.operation]]
id = "slide_block"
state = "here"
kind = "slide"
guide = "block_on_sill"
direction = [0, -1, 0]
to_mm = 20.0
min_clearance_mm = 0.2
obstacles = "*"
"""


def setUpModule():
    global _DIR
    _DIR = tempfile.mkdtemp(prefix="mc-slide10fix-")


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)


class BaseRodUnderGuidePlane(unittest.TestCase):
    def test_helpers_take_the_side(self):
        """_cylinder_line / _sphere_point return the extreme along n of the part's side."""
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer

        def face(shape):
            return TopExp_Explorer(shape, TopAbs_FACE).Current()
        n = [0.0, 0.0, 1.0]
        above = face(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, -10, 2), gp_Dir(0, 1, 0)), 2.0, 20.0).Shape())
        below = face(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, -10, -2), gp_Dir(0, 1, 0)), 2.0, 20.0).Shape())
        self.assertNotIn(slide._Slide._cylinder_line(None, above, n, 0.0, "+"), (None, False))
        self.assertNotIn(slide._Slide._cylinder_line(None, below, n, 0.0, "-"), (None, False))
        self.assertIsNone(slide._Slide._cylinder_line(None, below, n, 0.0, "+"))
        sph = face(BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, -3), 3.0).Shape())
        p = slide._Slide._sphere_point(None, sph, n, 0.0, "-")
        self.assertIsInstance(p, list)
        self.assertAlmostEqual(p[2], 0.0, places=9)
        self.assertIsNone(slide._Slide._sphere_point(None, sph, n, 0.0, "+"))

    def test_slide_over_a_tangent_base_rod_is_not_pass(self):
        step = os.path.join(_DIR, "rod.step")
        rod_rig(step)
        p = os.path.join(_DIR, "rod.toml")
        with open(p, "w") as fh:
            fh.write(PROJECT.format(step=step))
        res = run_project(load_project(p), progress=lambda *_: None)
        q = res["procedures"][0]["operations"][0]["requirement"]
        r = q["result"]
        sys.stderr.write("\nslide10 rod regression: " + json.dumps(
            {"verdict": q["verdict"], "codes": sorted({x.get("code") for x in q["reasons"]}),
             "classes": [s.get("classes") for s in r.get("separated") or []]}) + "\n")
        self.assertEqual([pr["status"] for pr in r["guide"]["pairs"]], ["on_guide", "on_guide"])
        self.assertNotEqual(q["verdict"], "PASS", q["reasons"])
        self.assertTrue(set(x.get("code") for x in q["reasons"]) & {"undeclared_contact", "guide_boundary_contact"},
                        q["reasons"])


if __name__ == "__main__":
    unittest.main()
