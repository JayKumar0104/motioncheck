"""Phase 19 (claims P2): a PASS of this module said "proved" of distances that the geometry kernel had only looked for.

Between curved parts BRepExtrema searches the closest place and can miss it. The truths here are closed forms, worked out before the module ran:

ring and rod    A ring of radius 29 with a tube of 2 about the z axis, and a rod of radius 6 along w = (sin 70 cos 235, sin 70 sin 235, cos 70)
                through (-21, -37, 14), so long that its ends do not matter. Their distance is min over t of |(29 cos t, 29 sin t, 0) - p) x w|,
                less 2 and 6: one variable, 0.481856 mm. The kernel says 3.138197 mm.
cover and lid   The top of the cover is one uniform bicubic B-spline face, flat at z = 0 but for one control point at 2.25: there it is
                2.25 (2/3)^2 = 1 mm high. A flat lid 1.5 mm up is 0.5 mm away (the kernel: 1.5), one 0.8 mm up cuts 0.2 mm into the grip
                (the kernel: 0.8 mm apart).
tilted ring     Radii 100 and 40, tilted by 22 degrees: 100 sin 22 + 40 = 77.460659 mm high. The kernel's box ends at 74.734.
ball in a pipe  A ball of 3 mm in a bore of 5 mm, 1.2 mm off its axis: 5 - 3 - 1.2 = 0.8 mm. Along the bore this stays so."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ, proof  # noqa: E402
from mcecad.checks import base, static  # noqa: E402
from mcecad.checks.sweep import sweep  # noqa: E402

W = np.array([math.sin(math.radians(70)) * math.cos(math.radians(235)), math.sin(math.radians(70)) * math.sin(math.radians(235)), math.cos(math.radians(70))])
P = np.array([-21.0, -37.0, 14.0])


def _least():
    def f(t):
        return float(np.linalg.norm(np.cross(np.array([29 * math.cos(t), 29 * math.sin(t), 0.0]) - P, W)))
    k = min(range(3600), key=lambda i: f(math.radians(i / 10)))
    lo, hi = math.radians(k / 10 - 0.1), math.radians(k / 10 + 0.1)
    for _ in range(100):
        a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        lo, hi = (lo, b) if f(a) < f(b) else (a, hi)
    return f(lo) - 8


TRUE = _least()


def ring_and_rod():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
    return BRepPrimAPI_MakeTorus(29.0, 2.0).Shape(), occ.cylinder(tuple(P - 150 * W), tuple(W), 6.0, 300.0)


def cover():
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt, gp_Vec

    def knots(n):
        at, many = Array1_double(1, n - 1), Array1_int(1, n - 1)
        for i in range(n - 1):
            at.SetValue(i + 1, float(i))
            many.SetValue(i + 1, 4 if i in (0, n - 2) else 1)
        flat = [0.0] * 4 + [float(i) for i in range(1, n - 2)] + [float(n - 2)] * 4
        return at, many, [sum(flat[i + 1:i + 4]) / 3 for i in range(n + 1)]
    (ku, mu, gu), (kv, mv, gv) = knots(42), knots(18)
    p = Array2_gp_Pnt(1, 43, 1, 19)
    for i in range(43):
        for j in range(19):
            p.SetValue(i + 1, j + 1, gp_Pnt(2.5 * gu[i], 2.5 * gv[j], 2.25 if (i, j) == (13, 4) else 0.0))
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(Geom_BSplineSurface(p, ku, kv, mu, mv, 3, 3), 1e-7).Face(), gp_Vec(0, 0, -5)).Shape()


def lid(z):
    return occ.box((-5, -5, z), (105, 45, z + 3))


class Around(base.Ctx):
    """One part on a board that lies in the assembly's own frame, and what stands around it."""

    def __init__(self, part, obstacles, tol=None, evidence="exact"):
        self.T, self.normal, self.u_reg, self.band, self.tol = np.eye(4), (0.0, 0.0, 1.0), 0.0, 0.005, tol or {}
        self.some = [N(shape=s, path=n, name=n, bbox=occ.bbox(s), role="enclosure", kind="solid") for n, s in obstacles.items()]
        body = N(shape=part, evidence=evidence, source="a model", abox=occ.bbox(part), bbox=occ.bbox(part))
        self.components = {"J1": N(ref="J1", evidence=evidence, basis="a model", bodies=[body], notes=[], info_class="measured",
                                   proves=evidence in ("exact", "envelope"))}
        self.board = N(thickness=1.6)
        self.seen, self.allowed = base.Seen(), []                      # (as Ctx.__init__, which this one takes the place of)

    def obstacles(self, roles, state=None):
        return self.some

    def bodies(self, ref):
        return [(b, b.shape) for b in self.components[ref].bodies]

    def finding(self, req):
        f, = static.component_clearance(self, {"min_mm": req}, static.component_pairs(self, req + 3.0), "components").findings
        return f


class Distances(unittest.TestCase):
    def test_the_closest_place(self):
        ring, rod = ring_and_rod()
        self.assertAlmostEqual(TRUE, 0.481856338, places=8)
        self.assertGreater(occ.distance(ring, rod, prove=False).value, 3.0)                      # the kernel misses it: else this shows nothing
        for a, b, true in ((ring, rod, TRUE), (rod, ring, TRUE), (lid(1.5), cover(), 0.5), (lid(0.8), cover(), 0.0), (lid(4.0), cover(), 3.0)):
            d = occ.distance(a, b)
            self.assertAlmostEqual(d.value, true, places=6)
            self.assertTrue(true - 2e-5 <= d.least <= true + 1e-9, (true, d))
            self.assertAlmostEqual(math.dist(d.p1, d.p2), d.value, places=6)
        a, b = occ.box((0, 0, 0), (1, 1, 1)), occ.box((3, 4, 0), (5, 5, 1))                      # flat: the closed form, sqrt(2^2 + 3^2)
        self.assertAlmostEqual(occ.distance(a, b).least, math.sqrt(13), places=12)

    def test_one_inside_the_other(self):
        ball = occ.moved(occ.cylinder((0, 0, 0), (0, 0, 1), 1.0, 2.0), occ.mat_translate((10, 10, 10)))
        block = occ.box((0, 0, 0), (30, 30, 30))
        d = occ.distance(ball, block)
        self.assertEqual((d.value, d.least), (0.0, 0.0))

    def test_a_box_holds_its_ring(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        k = math.hypot(1, 0.4)
        ring = occ.moved(BRepPrimAPI_MakeTorus(100.0, 40.0).Shape(), occ.mat_rot_axis((1 / k, 0.4 / k, 0), 22))
        top = 100 * math.sin(math.radians(22)) + 40
        self.assertTrue(top <= occ.bbox(ring)[5] <= top + 1e-4, (top, occ.bbox(ring)))

    def test_without_the_search_nothing_is_proven(self):
        old, proof._found = proof._found, (None, None)
        self.addCleanup(setattr, proof, "_found", old)
        d = occ.distance(*ring_and_rod())
        self.assertIsNone(d.least)
        self.assertIn("closest.py", d.why)


class Outcomes(unittest.TestCase):
    def test_a_part_beside_a_curved_one(self):
        """The first three were a PASS, with a proved bound of 3.138, 1.5 and 0.8 mm."""
        ring, rod = ring_and_rod()
        for part, other, req, verdict, true in ((rod, ring, 1.0, "FAIL", TRUE), (lid(1.5), cover(), 1.0, "FAIL", 0.5), (lid(0.8), cover(), 0.5, "FAIL", 0.0),
                                                (rod, ring, 0.4, "PASS", TRUE), (lid(1.5), cover(), 0.4, "PASS", 0.5), (rod, ring, TRUE, "INCONCLUSIVE", TRUE)):
            f = Around(part, {"other": other}).finding(req)
            self.assertEqual(f.verdict, verdict, (req, true, f.reasons))
            self.assertLessEqual(f.tolerance["proved_bound_mm"], true)

    def test_what_cannot_be_proven_is_no_pass(self):
        old, proof._found = proof._found, (None, None)
        self.addCleanup(setattr, proof, "_found", old)
        f = Around(ring_and_rod()[1], {"ring": ring_and_rod()[0]}).finding(1.0)
        self.assertEqual((f.verdict, [r["code"] for r in f.reasons]), ("INCONCLUSIVE", ["not_proven"]))
        self.assertIsNone(f.tolerance["proved_bound_mm"])

    def test_another_pair_is_the_worst_after_a_shift(self):
        """Walls 0.30 mm beside the part in y and 0.31 mm in x, and a board that may lie 0.2 mm off in x alone: in the worst place 0.11 mm are left,
        and 0.2 are asked for. Only the pair that is closest at rest was looked at again: PASS."""
        part, y, x = occ.box((0, 0, 0), (2, 2, 1)), occ.box((-5, 2.30, 0), (7, 4, 1)), occ.box((2.31, -5, 0), (4, 2.2, 1))
        tol = {"board_position_mm": [0.2, 0.0, 0.0]}
        self.assertEqual(Around(part, {"y": y, "x": x}, tol).finding(0.2).verdict, "FAIL")
        self.assertEqual(Around(part, {"y": y, "x": x}, tol, "envelope").finding(0.2).verdict, "INCONCLUSIVE")       # an envelope shows no violation
        f = Around(part, {"y": y}, tol).finding(0.2)                                                                   # alone it does keep 0.3 mm
        self.assertEqual(f.verdict, "PASS", f.reasons)
        self.assertLessEqual(f.tolerance["proved_bound_mm"], 0.30)

    def test_a_courtyard_proves_nothing(self):
        f = Around(occ.box((0, 0, 0), (1, 1, 1)), {"wall": occ.box((5, 0, 0), (6, 1, 1))}, evidence="courtyard").finding(3.0)
        self.assertEqual((f.verdict, f.tolerance["proved_bound_mm"]), ("INCONCLUSIVE", None))


class Strokes(unittest.TestCase):
    def go(self, mover, other, u, s1, req):
        return sweep([("m", mover, "exact")], [N(shape=other, path="o", name="o", bbox=occ.bbox(other))], u, 0.0, s1, req).pairs[0]

    def test_a_rod_along_itself(self):
        """The rod moves along its own axis: the distance to the ring stays TRUE."""
        ring, rod = ring_and_rod()
        p = self.go(rod, ring, tuple(W), 10.0, 1.0)
        self.assertFalse(p.certified)
        self.assertAlmostEqual(p.witness["distance"], TRUE, places=5)
        p = self.go(rod, ring, tuple(W), 10.0, 0.4)
        self.assertTrue(p.certified)
        self.assertTrue(0.405 <= p.lower <= TRUE + 1e-9, p.lower)

    def test_a_lid_over_the_grip(self):
        """The lid slides 20 mm along x, 1.5 mm over the cover: 0.5 mm over the grip at every station."""
        for z, req, sure in ((1.5, 1.0, False), (1.5, 0.4, True), (0.8, 0.5, False)):
            p = self.go(occ.moved(lid(z), occ.mat_translate((-10, 0, 0))), cover(), (1, 0, 0), 20.0, req)
            self.assertEqual(p.certified, sure, (z, req, p))
            if not sure:
                self.assertAlmostEqual(p.witness["distance"], max(z - 1.0, 0.0), places=5)

    def test_a_ball_in_a_pipe(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
        from OCP.gp import gp_Pnt
        pipe = occ.cut(occ.cylinder((0, 0, 0), (0, 0, 1), 8.0, 60.0), occ.cylinder((0, 0, -1), (0, 0, 1), 5.0, 62.0))
        ball = BRepPrimAPI_MakeSphere(gp_Pnt(1.2, 0, 10), 3.0).Shape()
        p = self.go(ball, pipe, (0, 0, 1), 40.0, 0.7)
        self.assertTrue(p.certified, p)
        self.assertTrue(0.705 <= p.lower <= 0.8 + 1e-9, p.lower)
        self.assertFalse(self.go(ball, pipe, (0, 0, 1), 40.0, 0.9).certified)


if __name__ == "__main__":
    unittest.main()
