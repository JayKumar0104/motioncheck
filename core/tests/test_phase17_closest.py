"""Phase 17 C39, C46: a distance is proven where the kernel only searches it (mccore/closest.py).

Found by the rehearsal of the audit: a cover of 100 x 40 mm whose top is one bicubic B-spline surface with a grip 1 mm high, under
a flat lid. The kernel's distance search samples such a face on a coarse grid and follows the best sample; it missed the
grip, and the core called the reading exact and passed a gap of 0.5 mm as 1.5 mm, and a lid that cuts 0.2 mm into the grip. A second pass found the same with plain rods:
only between flat faces and straight edges does the kernel solve closed forms.

The truth comes from the construction. A clamped uniform cubic surface with all poles at z = 0 but one, raised by H, has its
highest point there, 4/9 H above the rest (the basis is 1/6, 4/6, 1/6 at a knot, along u and along v), and is flat beyond
two knot spans. A curve turned about an axis or extruded keeps the distances of its plane.

Run with the qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
P = 2.5                                    # mm between two poles
GRIP = (13, 4)                             # the raised pole; it lies at (30, 7.5)
AT = (30.0, 7.5)


def setUpModule():
    os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
    from mccore import bootstrap
    bootstrap.install()


def cover(height=2.25, nx=42, ny=18, hole=None, moved=None):
    """A slab 100 x 40 x 5 mm, its top one free-form face with a grip 4/9 `height` high. hole: (x, y, radius) through it."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec

    def knots(n):
        k = n - 1
        at, many = Array1_double(1, k), Array1_int(1, k)
        for i in range(k):
            at.SetValue(i + 1, float(i))
            many.SetValue(i + 1, 4 if i in (0, k - 1) else 1)
        flat = [0.0] * 4 + [float(i) for i in range(1, k - 1)] + [float(k - 1)] * 4
        return at, many, [sum(flat[i + 1:i + 4]) / 3 for i in range(n + 1)]
    (ku, mu, gu), (kv, mv, gv) = knots(nx), knots(ny)
    poles = Array2_gp_Pnt(1, nx + 1, 1, ny + 1)
    for i in range(nx + 1):
        for j in range(ny + 1):
            poles.SetValue(i + 1, j + 1, gp_Pnt(P * gu[i], P * gv[j], height if (i, j) == GRIP else 0.0))
    top = BRepBuilderAPI_MakeFace(Geom_BSplineSurface(poles, ku, kv, mu, mv, 3, 3), 1e-7).Face()
    s = BRepPrimAPI_MakePrism(top, gp_Vec(0, 0, -5)).Shape()
    if hole:
        s = BRepAlgoAPI_Cut(s, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hole[0], hole[1], -9), gp_Dir(0, 0, 1)), hole[2],
                                                        30).Shape()).Shape()
    return BRepBuilderAPI_Transform(s, moved, True).Shape() if moved else s


def offset_cover():
    """The cover with a top 1 mm higher, made as an offset surface: flat at z = 1 beside the grip."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.Geom import Geom_OffsetSurface
    from OCP.gp import gp_Vec
    from mccore import closest
    free = next(f for f, ad in closest.Boundary(cover())._faces if "BSpline" in str(ad.GetType()))
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(Geom_OffsetSurface(BRep_Tool.Surface_s(free), 1.0), 1e-7).Face(),
                                 gp_Vec(0, 0, -5)).Shape()


def box(x, y, z, dx, dy, dz):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def cylinder(at, along, r, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), r, h).Shape()


def ring(r, tube, at=(0, 0, 0), along=(0, 0, 1)):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), r, tube).Shape()


def cut(a, *others):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    for b in others:
        a = BRepAlgoAPI_Cut(a, b).Shape()
    return a


def moved(s, t):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    return BRepBuilderAPI_Transform(s, t, True).Shape()


def lifted(s, z):
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(0, 0, z))
    return moved(s, t)


def ball(x, y, z, r):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeSphere(gp_Pnt(x, y, z), r).Shape()


def frustum(r0, r1, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
    return BRepPrimAPI_MakeCone(r0, r1, h).Shape()


def wave(turned, n=24, length=60.0, radius=20.0, height=1.8):
    """A profile z -> r with one bump of 2/3 `height` over `radius` (a uniform cubic curve, one pole raised), extruded along x or
    turned about z. The bump is at z = 6 `length` / (n - 2) .. as `bump_at` says."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
    from OCP.collections import Array1_double, Array1_gp_Pnt, Array1_int
    from OCP.Geom import Geom_BSplineCurve
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Vec
    k = n - 1
    at, many, poles = Array1_double(1, k), Array1_int(1, k), Array1_gp_Pnt(1, n + 1)
    for i in range(k):
        at.SetValue(i + 1, float(i))
        many.SetValue(i + 1, 4 if i in (0, k - 1) else 1)
    flat = [0.0] * 4 + [float(i) for i in range(1, k - 1)] + [float(k - 1)] * 4
    step, raised = length / (k - 1), n // 2 + 1
    for i in range(n + 1):
        poles.SetValue(i + 1, gp_Pnt(0, radius + (height if i == raised else 0.0), step * sum(flat[i + 1:i + 4]) / 3))
    bump_at = step * sum(flat[raised + 1:raised + 4]) / 3
    edges = [BRepBuilderAPI_MakeEdge(Geom_BSplineCurve(poles, at, many, 3)).Edge()]
    for a, b in (((0, radius, length), (0, 0, length)), ((0, 0, length), (0, 0, 0)), ((0, 0, 0), (0, radius, 0))):
        edges.append(BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*b)).Edge())
    w = BRepBuilderAPI_MakeWire()
    for e in edges:
        w.Add(e)
    f = BRepBuilderAPI_MakeFace(w.Wire(), True).Face()
    s = BRepPrimAPI_MakeRevol(f, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))) if turned else BRepPrimAPI_MakePrism(f, gp_Vec(80, 0, 0))
    return s.Shape(), bump_at, radius + 2.0 / 3.0 * height


def curve(points, degree=1):
    """A B-spline through poles that lie on straight lines: every `degree`-th point is a kink, and no edge of anything."""
    from OCP.collections import Array1_double, Array1_gp_Pnt, Array1_int
    from OCP.Geom import Geom_BSplineCurve
    from OCP.gp import gp_Pnt
    poles = [points[0]]
    for a, b in zip(points, points[1:]):
        poles += [tuple(x + (y - x) * k / degree for x, y in zip(a, b)) for k in range(1, degree + 1)]
    n = len(points)
    c, at, many = Array1_gp_Pnt(1, len(poles)), Array1_double(1, n), Array1_int(1, n)
    for i, q in enumerate(poles):
        c.SetValue(i + 1, gp_Pnt(*q))
    for i in range(n):
        at.SetValue(i + 1, float(i))
        many.SetValue(i + 1, degree + (i in (0, n - 1)))
    return Geom_BSplineCurve(c, at, many, degree)


def ruled(points, back, degree, along=None):
    """The region between a kinked curve and the straight lines over the points `back`: extruded by `along`, or turned about x."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Vec
    w, line = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(curve(points, degree)).Edge()), [points[-1], *back, points[0]]
    for a, b in zip(line, line[1:]):
        w.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*b)).Edge())
    f = BRepBuilderAPI_MakeFace(w.Wire(), True).Face()
    about = gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0))
    return (BRepPrimAPI_MakePrism(f, gp_Vec(*along)) if along else BRepPrimAPI_MakeRevol(f, about)).Shape()


def knob(radii, degree=1):
    """A turned part: radius radii[i] at x = 2 i, straight between, all of it one face with a sharp crest or groove at each; a
    bore of radius 1."""
    end = 2.0 * (len(radii) - 1)
    return ruled([(2.0 * i, r, 0.0) for i, r in enumerate(radii)], [(end, 1.0, 0.0), (0.0, 1.0, 0.0)], degree)


def tent(degree=1, height=2.0):
    """20 x 20 mm, one face on top with four creases that meet in a point `height` above its corners, in the middle."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt, gp_Vec
    n = 2 * degree + 1
    g, p = [-10 + 10 * i / degree for i in range(n)], Array2_gp_Pnt(1, n, 1, n)
    for i, x in enumerate(g):
        for j, y in enumerate(g):
            p.SetValue(i + 1, j + 1, gp_Pnt(x, y, height * (1 - abs(x) / 10) * (1 - abs(y) / 10)))
    at, many = Array1_double(1, 3), Array1_int(1, 3)
    for i in range(3):
        at.SetValue(i + 1, float(i))
        many.SetValue(i + 1, degree + (i != 1))
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(Geom_BSplineSurface(p, at, at, many, many, degree, degree), 1e-7).Face(),
                                 gp_Vec(0, 0, -5)).Shape()


def kernel(a, b):
    from mccore import motion
    return motion.boundary_distance(a, b)[0]


def turned_about(axis, angle, at=(0.0, 0.0, 0.0)):
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*at), gp_Dir(*axis)), angle)
    return t


def search(a, b, **way):
    from mccore import closest
    return closest.Search(closest.Boundary(a), closest.Boundary(b), **way)


def blind():
    """The search with its finder switched off: it only looks at the middles of its pieces. What it proves then, it proves."""
    from unittest import mock
    from mccore import closest
    nearest = closest.Search._nearest
    return mock.patch.object(closest.Search, "_nearest", lambda self, pairs, start=None, steps=12: nearest(self, pairs, start, 0))


class Proven(unittest.TestCase):
    """The search itself, against distances known by construction."""

    def closest(self, a, b, truth, stroke=(0.0, 0.0), known=math.inf, tol=2e-5, **way):
        q = search(a, b, **way)
        self.assertIsNone(q.unknown)
        r = q.closest(*stroke, known)
        self.assertTrue(r["complete"], r)
        self.assertAlmostEqual(r["found_mm"], truth, delta=1e-7)
        self.assertLessEqual(r["proven_mm"], truth + 1e-9)
        self.assertGreater(r["proven_mm"], truth - tol)
        return r

    def test_the_grip_that_the_kernel_misses(self):
        c, lid = cover(), box(-5, -5, 1.5, 110, 50, 3)
        self.assertAlmostEqual(kernel(c, lid), 1.5, places=6)                                    # if it finds it one day: good
        r = self.closest(c, lid, 0.5)
        self.assertAlmostEqual(math.dist(r["point_a"], (*AT, 1.0)), 0.0, places=4)
        self.closest(cover(0.09), lid, 1.46)                                                      # 0.04 mm high
        self.closest(c, ball(*AT, 1.0 + 0.3 + 4.0, 4.0), 0.3)
        self.closest(c, box(0, 0, -9, 100, 40, 3.0), 1.0)                                         # below: only simple faces near

    def test_a_grip_in_any_place_and_attitude(self):
        for axis, angle in (((0, 0, 1), 0.7), ((1, 2, 3), 2.1), ((-3, 1, 0.2), 4.0)):
            t = turned_about(axis, angle, (17, -40, 5))
            with self.subTest(axis):
                self.closest(cover(moved=t), moved(box(-5, -5, 1.5, 110, 50, 3), t), 0.5)

    def test_what_is_cut_away_does_not_count(self):
        """A hole where the grip was: the surface behind the face goes on, the face does not."""
        c, lid = cover(hole=(*AT, 7.2)), box(-5, -5, 1.5, 110, 50, 3)              # (its corners reach 7.07 mm)
        self.closest(c, lid, 1.5)
        self.closest(c, ball(*AT, 0.0, 2.0), 5.2)                                    # in the hole, level with the face

    def test_profiles_extruded_and_turned(self):
        for turned in (False, True):
            s, at, top = wave(turned)
            with self.subTest(turned=turned):
                y = top + 0.25
                self.closest(s, box(-50, y, -5, 140, 6, 80), 0.25)                                    # a flat wall beside it
                self.closest(s, ball(5.0 if not turned else 0.0, top + 0.4 + 3.0, at, 3.0), 0.4)

    def test_on_the_way(self):
        """The closest place over a stroke, and where on it."""
        c = cover()
        bar = box(-30, 0, 1.4, 4, 40, 3)                                            # 4 mm wide, comes along x, 0.4 above the grip
        r = self.closest(bar, c, 0.4, (0.0, 150.0), u=(1.0, 0.0, 0.0))
        self.assertTrue(56.0 - 1e-3 <= r["s_mm"] <= 60.0 + 1e-3, r)
        r = self.closest(box(-5, -5, 1.5, 110, 50, 3), c, 0.5, (0.0, 10.0), u=(0.0, 0.0, 1.0))
        self.assertAlmostEqual(r["s_mm"], 0.0, places=6)
        r = self.closest(ball(0.0, AT[1], 1.0 + 0.35 + 2.0, 2.0), c, 0.35, (0.0, 100.0), u=(1.0, 0.0, 0.0))
        self.assertAlmostEqual(r["s_mm"], 30.0, places=3)

    def test_where_a_level_is_first_not_kept(self):
        c, up = cover(), (0.0, 0.0, 1.0)
        q = search(box(-5, -5, 11.5, 110, 50, 3), c, u=(0.0, 0.0, -1.0))                            # comes down, 10.5 above the grip
        lo, hi, (d, p, _) = q.first(0.0, 10.0, 0.8, lambda x: x < 0.8, 1e-6)
        self.assertTrue(9.7 - 1e-5 <= lo <= 9.7 + 1e-9 and lo <= hi <= lo + 1e-6 and 0.8 - 1e-5 < d < 0.8, (lo, hi, d))
        self.assertAlmostEqual(math.dist(p[:2], AT), 0.0, places=2)
        q = search(box(-5, -5, 1.5, 110, 50, 3), c, u=up)
        self.assertEqual(q.first(0.0, 10.0, 0.49, lambda x: x < 0.49, 1e-6), (10.0, None, None))
        self.assertEqual((q.keeps(0.0, 10.0, 0.49), q.keeps(0.0, 10.0, 0.51), q.keeps(0.02, 10.0, 0.51)), (True, False, True))

    def test_solids_that_meet(self):
        r = search(cover(), box(-5, -5, 0.8, 110, 50, 3)).closest(0, 0)
        self.assertLessEqual(r["found_mm"], 1e-7)
        self.assertEqual(r["proven_mm"], 0.0)

    def test_which_pairs_are_left_to_the_kernel(self):
        """Only those with flat faces and straight edges on both sides (S1)."""
        from mccore import closest
        self.assertIsNone(closest.pair(box(0, 0, 0, 1, 1, 1), cut(box(5, 0, 0, 9, 9, 9), box(6, 1, -1, 2, 2, 20))))
        for other in (cylinder((9, 9, 9), (1, 0, 0), 1, 3), cover(), ball(5, 5, 5, 1)):
            q = closest.pair(box(0, 0, 0, 1, 1, 1), other)
            self.assertGreater(closest.described(q)["faces"][1], 0)
        disc = cut(box(0, 0, 0, 9, 9, 3), cylinder((4, 4, -1), (0, 0, 1), 2, 9))
        self.assertEqual((closest.Boundary(disc).curved_faces, closest.Boundary(disc).curved_edges), (1, 0))     # its circles are the
        sheet = next(f for f, _ in closest.Boundary(disc)._faces if closest.Boundary(f).curved_edges)              # cylinder's; of a
        self.assertEqual((closest.Boundary(sheet).curved_faces, closest.Boundary(sheet).curved_edges), (0, 1))      # flat face alone

    def test_a_ring_beside_a_rod(self):
        """Lane reh, round numbers: a ring (radius 29, tube 2) and a rod of radius 6. The truth: from a point on the ring's centre line
        to its foot on the rod's axis, less 2 and 6. The kernel gave 3.138196770759263."""
        ax, ay = math.radians(70), math.radians(235)
        w = (math.sin(ax) * math.cos(ay), math.sin(ax) * math.sin(ay), math.cos(ax))
        low = min((math.sqrt(max(0.0, sum(d * d for d in v) - sum(d * x for d, x in zip(v, w)) ** 2)) for k in range(200_000)
                   for t in (2 * math.pi * k / 200_000,) for v in ((29 * math.cos(t) + 21, 29 * math.sin(t) + 37, -14.0),)))
        self.assertAlmostEqual(low - 8.0, 0.481856, places=6)
        a, rod = ring(29.0, 2.0), cylinder([p - 150 * x for p, x in zip((-21, -37, 14), w)], w, 6.0, 300.0)
        self.assertGreater(kernel(a, rod), low - 8.0 - 1e-6)
        self.closest(a, rod, low - 8.0)

    def test_two_balls(self):
        """The kernel is 9e-7 mm off at 370 mm."""
        a, b = ball(0, 0, 0, 101.6), ball(300.0, 400.0, 215.0, 76.2)
        d = math.hypot(300.0, 400.0, 215.0) - 101.6 - 76.2
        self.assertAlmostEqual(self.closest(a, b, d)["found_mm"], d, delta=1e-9)

    def test_a_face_that_cannot_be_bounded(self):
        """An offset surface: then nothing positive is claimed."""
        q = search(offset_cover(), box(0, 0, 9, 1, 1, 1), u=(0.0, 0.0, 1.0))
        r = q.closest(0, 0, 5.0)
        self.assertEqual((r["proven_mm"], r["complete"], q.keeps(0.0, 1.0, 0.1), q.first(0.0, 1.0, 0.1, lambda d: True, 0.1)),
                         (0.0, False, False, (0.0, None, None)))
        self.assertIn("surface", q.unknown)

    def test_edges_that_lie_off_their_faces(self):
        """A model whose edges may lie 0.004 mm off its faces: the proof is lower by that, whatever is asked."""
        from OCP.BRep import BRep_Builder
        from mccore import closest
        pin, plate = cylinder((0, 0, 1), (0, 0, 1), 3, 5), box(-9, -9, -2, 18, 18, 2)
        tight = search(pin, plate).closest(0, 0)
        BRep_Builder().UpdateEdge(closest.Boundary(pin)._edges[0], 0.004)
        q = search(pin, plate)
        self.assertAlmostEqual(q.loose, 0.004, places=9)
        r = q.closest(0, 0)
        self.assertEqual((r["found_mm"], r["complete"]), (tight["found_mm"], True))
        self.assertAlmostEqual(tight["proven_mm"] - r["proven_mm"], 0.004, places=7)
        self.assertEqual((q.keeps(0, 0, 0.9959), q.keeps(0, 0, 0.9961)), (True, False))
        levels = [0.1 + 0.0007 * k for k in range(1200)]                             # (level + 0.004) - 0.004 may be less than the level
        self.assertTrue(any((x + q.loose) - q.loose < x for x in levels) and all(q.keeps(0, 0, x) for x in levels[::7]))


class Plain(Proven):
    """Lane reh, second pass, S1 and S5: rods, pins, rings and balls. All truths by hand; the bound also with a blind search."""

    def fits(self):
        """(name, a, b, truth, stroke, way)"""
        still, up = (0.0, 0.0), dict(u=(0.0, 0.0, 1.0))
        pin = cylinder((0, 0, 0), (0, 0, 1), 6, 20)
        for gap in (0.01, 0.05, 0.5):
            block = cut(box(-15, -15, 0, 30, 30, 20), cylinder((0, 0, -1), (0, 0, 1), 6 + gap, 30))
            yield f"a pin in its bore, {gap} mm", pin, block, gap, still, {}
            yield f"pushed through it, {gap} mm", pin, block, gap, (0.0, 20.0), up
            yield f"turned in it, {gap} mm", moved(pin, turned_about((0, 0, 1), 1.8)), block, gap, still, {}
            t = 0.02 * gap
            yield (f"tilted in it, {gap} mm", cylinder((0, 0, 0), (math.sin(t), 0, math.cos(t)), 6, 20), block,
                   6 + gap - (20 * math.sin(t) + 6 * math.cos(t)), still, {})
        rod, v = cylinder((0, 0, -1800), (0, 0, 1), 8, 3600), (0.00012, -0.0011, 1.0)
        yield ("two rods, almost parallel", rod, cylinder([a - 1550 * b / math.hypot(*v) for a, b in zip((19.01, 1.7, 300), v)], v, 10, 3100),
               abs(v[1] * 19.01 - v[0] * 1.7) / math.hypot(*v[:2]) - 18, still, {})
        yield "two rods, parallel", rod, cylinder((19, 0, -1000), (0, 0, 1), 10, 2000), 1.0, still, {}
        yield "a rod over a plate", cylinder((-50, 0, 11), (1, 0, 0), 10, 100), box(-60, -60, -5, 120, 120, 5), 1.0, still, {}
        socket = cut(box(-20, -20, -20, 40, 40, 20), ball(0, 0, 0, 10))
        yield "a ball in its socket", ball(0, 0, 0, 9.98), socket, 0.02, still, {}
        yield "turned in it", moved(ball(0, 0, 0, 9.98), turned_about((1, 0.3, 0.2), 1.0)), socket, 0.02, still, {}
        yield "two rings", ring(20, 3), ring(20, 3, (0, 0, 7)), 1.0, still, {}
        yield "a rod in a ring", cylinder((0, 0, -30), (0, 0, 1), 16.9, 60), ring(20, 3), 0.1, (0.0, 9.0), up
        yield "a rod in a ring almost without a hole", cylinder((0, 0, -2), (0, 0, 1), 0.02, 4), ring(1.0, 0.95), 0.03, still, {}
        cone, seat = frustum(8, 5, 20), cut(box(-15, -15, 0, 30, 30, 20), frustum(8.1, 5.1, 20))
        yield "a cone in its seat", cone, seat, 0.1 * 20 / math.hypot(20, 3), still, {}
        yield "turned in it", moved(cone, turned_about((0, 0, 1), 0.8)), seat, 0.1 * 20 / math.hypot(20, 3), still, {}
        flat = cut(cylinder((0, 0, 0), (0, 0, 1), 6, 20), box(3.6, -9, -1, 9, 18, 30))                    # a shaft with a flat
        hole = cut(box(-15, -15, 0, 30, 30, 20), cut(cylinder((0, 0, -1), (0, 0, 1), 6.02, 30), box(3.62, -9, -2, 9, 18, 40)))
        yield "a shaft with a flat", flat, hole, 0.02, still, {}
        yield "pushed", flat, hole, 0.02, (0.0, 12.0), up
        slot = cut(box(-20, -15, 0, 60, 30, 9), cylinder((0, 0, -1), (0, 0, 1), 5.03, 20), cylinder((20, 0, -1), (0, 0, 1), 5.03, 20),
                   box(0, -5.03, -1, 20, 10.06, 20))
        yield "a pin along a slot", cylinder((0, 0, 0), (0, 0, 1), 5, 9), slot, 0.03, (0.0, 20.0), dict(u=(1.0, 0.0, 0.0))

    def test_fits(self):
        for name, a, b, truth, stroke, way in self.fits():
            with self.subTest(name):
                self.closest(a, b, truth, stroke, **way)

    def test_fits_without_luck(self):
        """The lower bound is a proof, whatever the search happens to find."""
        for name, a, b, truth, stroke, way in self.fits():
            with self.subTest(name), blind():
                r = search(a, b, **way).closest(*stroke, limit=20_000)
                self.assertLessEqual(r["proven_mm"], truth + 1e-9)
                self.assertGreaterEqual(r["found_mm"], truth - 1e-9)
                self.assertTrue(search(a, b, **way).keeps(*stroke, 0.9 * truth))

    def test_surfaces_that_cross(self):
        """A distance of 0 has no direction: what crosses is never ruled out for the direction of a line."""
        block = cut(box(-15, -15, 0, 30, 30, 20), cylinder((0, 0, -1), (0, 0, 1), 6.05, 30))
        for name, a, b in (("a pin tilted too far", cylinder((0, 0, 0), (0.01, 0, 1), 6, 20), block),
                           ("a pin through a wall", cylinder((0, 0, -5), (0, 0, 1), 3, 30), box(-9, -9, 0, 18, 18, 2)),
                           ("the same, turned", moved(cylinder((0, 0, -5), (0, 0, 1), 3, 30), turned_about((1, 2, 3), 1.0)),
                            moved(box(-9, -9, 0, 18, 18, 2), turned_about((1, 2, 3), 1.0))),
                           ("balls", ball(0, 0, 0, 5), ball(7, 1, 0, 3)), ("a ring through a plate", ring(20, 3), box(-30, -1, -30, 60, 2, 60)),
                           ("a cone in a seat too small", frustum(8, 5, 20), cut(box(-15, -15, 0, 30, 30, 20), frustum(8.0, 4.9, 20)))):
            for how in ("seeing", "blind"):
                with self.subTest(name, how=how), (blind() if how == "blind" else contextlib.nullcontext()):
                    self.assertEqual(search(a, b).closest(0, 0, limit=20_000)["proven_mm"], 0.0)
                    self.assertFalse(search(a, b).keeps(0, 0, 0.001, limit=20_000))


def prism(outline, height, *holes):
    """The solid over an outline and holes in it, taken as they are drawn: (x, y) each, upwards from z = 0 or down."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec

    def wire(points):
        p = BRepBuilderAPI_MakePolygon()
        for x, y in points:
            p.Add(gp_Pnt(x, y, 0))
        p.Close()
        return p.Wire()
    f = BRepBuilderAPI_MakeFace(wire(outline), True)
    for h in holes:
        f.Add(wire(h))
    return BRepPrimAPI_MakePrism(f.Face(), gp_Vec(0, 0, height)).Shape()


def pocket(floor, deep, tip=False):
    """A slab 40 x 40 from z = `floor` to 0 with a pocket 10 x 10 down to z = `deep`, there with a flat floor or as a pyramid with
    its tip; sewn of its faces as they are given."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeSolid,
                                    BRepBuilderAPI_Sewing)
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    def wire(*points):
        p = BRepBuilderAPI_MakePolygon()
        for q in points:
            p.Add(gp_Pnt(*q))
        p.Close()
        return p.Wire()
    big, small = [(0, 0), (40, 0), (40, 40), (0, 40)], [(15, 15), (25, 15), (25, 25), (15, 25)]
    top = BRepBuilderAPI_MakeFace(wire(*((*q, 0) for q in big)), True)
    top.Add(wire(*((*q, 0) for q in reversed(small))))
    flat = ((big, floor),) if tip else ((big, floor), (small, deep))
    faces = [top.Face(), *(BRepBuilderAPI_MakeFace(wire(*((*q, z) for q in ring)), True).Face() for ring, z in flat)]
    for ring, z in flat:
        faces += [BRepBuilderAPI_MakeFace(wire((*a, 0), (*b, 0), (*b, z), (*a, z)), True).Face() for a, b in zip(ring, ring[1:] + ring[:1])]
    if tip:
        faces += [BRepBuilderAPI_MakeFace(wire((*a, 0), (*b, 0), (20, 20, deep)), True).Face() for a, b in zip(small, small[1:] + small[:1])]
    sew = BRepBuilderAPI_Sewing(1e-6)
    for f in faces:
        sew.Add(f)
    sew.Perform()
    e = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)
    return BRepBuilderAPI_MakeSolid(getattr(TopoDS, "Shell_s", None) and TopoDS.Shell_s(e.Current()) or TopoDS.Shell(e.Current())).Solid()


def placements(many, grid=15, seed=4):
    """Rigid motions as a designer types them: offsets in tens of mm, angles in steps of `grid` degrees about x, y and z. Equal
    coordinates come out of them with equal rounding, too."""
    from OCP.gp import gp_Trsf, gp_Vec
    rnd = random.Random(seed)
    for _ in range(many):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*(10.0 * rnd.randrange(-10, 11) for _ in range(3))))
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            t.Multiply(turned_about(axis, math.radians(grid * rnd.randrange(360 // grid))))
        yield t


def turned(profile):
    """The solid that a closed line of points (distance from the axis, height) sweeps about z."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    p = BRepBuilderAPI_MakePolygon()
    for r, z in profile:
        p.Add(gp_Pnt(r, 0, z))
    p.Close()
    return BRepPrimAPI_MakeRevol(BRepBuilderAPI_MakeFace(p.Wire()).Face(), gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))).Shape()


class Corners(unittest.TestCase):
    """Lane reh, third pass: a corner is a piece whose control points are all the same, and once the solid is moved they differ in the
    last digit. That difference was taken for a slope, and where it was the same in every row for an exact one. The line to the
    other solid is not perpendicular to it, so the corner was dropped: a pin 5 mm over a plate was proven to be 17.7 mm away, and a
    tilted block over a plate with one hole 17.3 instead of 1. Unturned all was right, and in random attitudes nearly all."""

    def scenes(self):
        """(name, a, b, truth, stroke, the direction in which a moves)"""
        plate = cut(box(-40, -30, -6, 80, 60, 6), cylinder((-30, -20, -9), (0, 0, 1), 3, 20))
        for x, y, gap in ((25, 40, 1.0), (60, 35, 2.0), (10, 80, 3.0)):
            block = moved(moved(box(-10, -8, -5, 20, 16, 10), turned_about((1, 0, 0), math.radians(x))),
                          turned_about((0, 1, 0), math.radians(y)))
            low = min(z for a in (-10, 10) for b in (-8, 8) for c in (-5, 5) for z in [
                -a * math.sin(math.radians(y)) + (b * math.sin(math.radians(x)) + c * math.cos(math.radians(x))) *
                math.cos(math.radians(y))])
            yield f"a block tilted by {x} and {y} degrees", lifted(block, gap - low), plate, gap, 0.0
        yield "a pointed pin", lifted(turned([(0, 0), (4, 20), (0, 20)]), 5), box(-20, -20, -5, 40, 40, 5), 5.0, 0.0
        yield "pushed away", lifted(turned([(0, 0), (4, 20), (0, 20)]), 5), box(-20, -20, -5, 40, 40, 5), 5.0, 3.0
        yield ("two points", turned([(0, -4), (3, -9), (0, -9)]), lifted(turned([(0, 0), (3, 7), (0, 7)]), 0.0), 4.0, 0.0)
        yield ("under a peg", turned([(0, -27.602882), (14, -27.602882), (5, -14.602882), (4, -11.602882), (4, -7.602882), (0, -7.602882)]),
               turned([(0, 0), (0.233, 1.044), (0.183, 2.072), (0, 2.686)]), 7.602882, 0.0)
        yield ("pushed at it", turned([(0, -6.328802), (0.402, -5.941802), (0.133, -5.941802), (0, -5.687802)]),
               turned([(0, 0), (7, 0), (7, 16), (0, 21)]), 5.687802 - 3.5, 3.5)

    def test_a_corner_is_never_dropped(self):
        for name, a, b, truth, stroke in self.scenes():
            for i, t in enumerate(placements(24)):
                from OCP.gp import gp_Vec
                from OCP.TopLoc import TopLoc_Location
                z = gp_Vec(0, 0, 1).Transformed(t)
                way = dict(u=(z.X(), z.Y(), z.Z())) if stroke else {}
                x, y = (moved(s, t) if i % 2 else s.Moved(TopLoc_Location(t)) for s in (a, b))
                with self.subTest(name, placement=i):
                    from mccore import closest
                    q = closest.Search(closest.boundary(x), closest.boundary(y), **way)
                    r = q.closest(0.0, stroke)
                    self.assertTrue(r["complete"], r)
                    self.assertAlmostEqual(r["found_mm"], truth, delta=1e-7)
                    self.assertLessEqual(r["proven_mm"], truth + 1e-9)
                    self.assertFalse(q.keeps(0.0, stroke, truth * 1.01))
                    with blind():
                        r = closest.Search(closest.boundary(x), closest.boundary(y), **way).closest(0.0, stroke, limit=20_000)
                        self.assertTrue(0.99 * truth < r["proven_mm"] <= truth + 1e-9, (r, truth))

    def test_which_ways_a_piece_goes(self):
        """A corner none, an edge one, a face two: only those are asked."""
        from mccore import closest
        for t in placements(3):
            b = closest.boundary(moved(turned([(0, 0), (4, 20), (0, 20)]), t)).build()
            seen = {(int(d), tuple(bool(x) for x in w)) for g in b.groups for d, w in zip(g.dim, g.ways)}
            self.assertEqual(seen, {(0, (False, False)), (1, (True, False)), (2, (True, True))})

    def test_directions_across_an_axis(self):
        """What is added up like the sides of a right angle has to be one: also for a point on the axis, where only rounding is left
        of the direction to it."""
        import numpy as np
        from mccore import closest
        g = np.random.default_rng(5)
        along = g.normal(size=(4000, 3))
        along /= np.linalg.norm(along, axis=1)[:, None]
        v = along * g.uniform(-300, 300, (4000, 1)) + g.normal(size=(4000, 3)) * 10.0 ** g.uniform(-17, 1, (4000, 1))
        w = closest._across(v, along)
        self.assertLess(np.abs(np.linalg.norm(w, axis=1) - 1).max(), 1e-14)
        self.assertLess(np.abs(np.einsum("nd,nd->n", w, along)).max(), 1e-14)
        far = np.linalg.norm(np.cross(v, along), axis=1) > 1e-6
        self.assertGreater((np.einsum("nd,nd->n", w, v) / np.maximum(np.linalg.norm(np.cross(v, along), axis=1), 1e-300))[far].min(), 0.999)
        ball = closest._across(v, np.zeros((4000, 3)))                                             # no axis: the direction itself
        self.assertLess(np.abs(np.einsum("nd,nd->n", ball, v) - np.linalg.norm(v, axis=1)).max(), 1e-10)

    def test_axes_that_are_almost_one(self):
        """Two parts on one axis, the one tilted by 1e-9 to 1e-7, or beside it by as much: what that makes far out is counted."""
        from mccore import closest
        rod, tube = cylinder((0, 0, 0), (0, 0, 1), 6, 400), cut(cylinder((0, 0, 0), (0, 0, 1), 9, 400), cylinder((0, 0, -1), (0, 0, 1), 6.01, 420))
        for tilt in (0.0, 3e-10, 5e-9, 6e-8, 2e-6):
            a, truth = moved(rod, turned_about((1, 0, 0), tilt)), 0.01 - 400 * tilt
            with self.subTest(tilt=tilt):
                r = search(a, tube).closest(0, 0)
                self.assertTrue(truth - 2e-5 < r["proven_mm"] <= truth + 1.5e-9 and r["complete"], (r, truth))
                with blind():
                    self.assertLessEqual(search(a, tube).closest(0, 0, limit=20_000)["proven_mm"], truth + 1.5e-9)
        self.assertIsNotNone(closest)

    def test_what_of_a_face_is_cut_away(self):
        """Counted from the borders in the parameters of the face: right beside a border, too, and on rays through a corner."""
        import numpy as np
        from mccore import closest
        s = cut(box(0, 0, 0, 60, 40, 5), cylinder((15, 12, -1), (0, 0, 1), 6, 9), box(30, 5, -1, 20, 8, 9), cylinder((45, 28, -1), (0, 0, 1), 9, 9))
        top = next(f for f, ad in closest.Boundary(s)._faces if "Plane" in str(ad.GetType()) and ad.Plane().Axis().Direction().Z() ** 2 > 0.5)
        trim = closest._Trim(top)
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        at = BRepAdaptor_Surface(top, True).Plane().Position()
        o, x, y = (np.array((p.X(), p.Y(), p.Z())) for p in (at.Location(), at.XDirection(), at.YDirection()))

        def there(p):                                                                                # in the plane of the drawing
            q = [o + a * x + b * y for a, b in p]
            return np.array([0 < a < 60 and 0 < b < 40 and math.hypot(a - 15, b - 12) > 6 and math.hypot(a - 45, b - 28) > 9 and
                             not (30 < a < 50 and 5 < b < 13) for a, b, _ in q])
        g = np.random.default_rng(3)
        p = [g.uniform((-5, -5), (65, 45), (3000, 2))]
        for r, c in ((6, (15, 12)), (9, (45, 28))):                                                   # 1e-9 mm beside a round border
            w = g.uniform(0, 2 * math.pi, 300)
            p.append(np.array(c) + np.stack((np.cos(w), np.sin(w)), axis=1) * (r + np.where(g.random(300) < 0.5, 1e-9, -1e-9))[:, None])
        for turn in closest._Trim.WAYS:                                                               # rays that meet a corner
            for c in ((0, 0), (60, 0), (60, 40), (0, 40), (30, 5), (50, 5), (50, 13), (30, 13), (21, 12), (54, 28)):
                p.append(np.array(c, float) - g.uniform(0.1, 30, 5)[:, None] * turn[0])
        p = np.concatenate(p)
        flat = np.stack(((np.column_stack((p, np.full(len(p), o[2]))) - o) @ x, (np.column_stack((p, np.full(len(p), o[2]))) - o) @ y), axis=1)
        said = trim.side(flat)
        self.assertEqual(said.tolist(), there(flat).astype(int).tolist())                              # (no -1: one of six rays is enough off)


class Creased(unittest.TestCase):
    """A crease inside a face (a knot where a B-spline is only continuous) is no edge, and the closest place on it is perpendicular to
    neither side. The lead's own reading of the search: such places were found, as it happened, but not proven."""

    def scenes(self):
        for d in (1, 2, 3):
            yield f"over the tip of a tent, degree {d}", tent(d), box(-3, -3, 2.5, 6, 6, 2), 0.5
            yield f"a ball over it, degree {d}", tent(d), ball(0, 0, 5.5, 3), 0.5
            yield (f"beside a folded wall, degree {d}", ruled([(-10.0, 0.0, 0.0), (0.0, 2.0, 0.0), (10.0, 0.0, 0.0)], [(0.0, -9.0, 0.0)], d,
                                                              (0, 0, 20)), box(-1, 2.5, 9, 2, 2, 2), 0.5)
            yield f"beside the crest of a knob, degree {d}", knob([4, 6, 4], d), box(1, 6.5, -1, 2, 2, 2), 0.5
            yield f"between two crests, degree {d}", knob([7, 5, 4, 7, 4, 7, 7], d), box(4, 6, 6, 1, 0.8, 0.8), CREST

    def test_the_closest_place_is_on_a_crease(self):
        for name, a, b, truth in self.scenes():
            with self.subTest(name):
                Proven.closest(self, a, b, truth)
                self.assertGreaterEqual(kernel(a, b) if "two crests" not in name else truth, truth - 1e-9)

    def test_the_end_of_a_spline_is_no_crease(self):
        """The box of a face in its parameters is wider than the face by a rounding, and its last knot is there as often as that of a
        crease. A crease was made of it, on the border, where nothing can be told to be on the face or off it: two parts of a real
        board 2.33 mm apart were searched for two minutes, and the closest place was not found. (Lead.)"""
        from mccore import closest
        wall = [(-10.0, 0.0, 0.0), (0.0, -2.0, 0.0), (10.0, 0.0, 0.0)]
        for degree in (1, 2, 3):
            for name, solid, truth in (("extruded", ruled(wall, [(0.0, -9.0, 0.0)], degree, (0, 0, 20)), math.hypot(1.6, 1.7)),
                                       ("over a corner of a tent", None, 0.0)):
                if solid is None:                                            # the corner of the one spline face, over that of a box
                    solid, other, truth = tent(degree), box(11.6, 11.7, 1, 5, 5, 4), math.sqrt(1.6 ** 2 + 1.7 ** 2 + 1.0 ** 2)
                else:
                    other = box(11.6, 1.7, -5, 5, 5, 30)
                with self.subTest(name, degree=degree):
                    q = search(other, solid)
                    r = q.closest(0, 0)
                    self.assertTrue(r["complete"] and q.spent < 5000, (r, q.spent))
                    self.assertAlmostEqual(r["found_mm"], truth, delta=1e-7)
                    self.assertLessEqual(r["proven_mm"], truth + 1e-9)
                    b = closest.Boundary(solid).build()
                    creases = sum(int((g.dim == 2).sum() - ((g.dim == 2) & g.ways.all(axis=1)).sum()) for g in b.groups)
                    # the wall has one inside; the tent two that cross in the middle, above and below (four half ones and the point
                    # where they meet), and one in each of its four sides
                    self.assertEqual(creases, 1 if name == "extruded" else 14)

    def test_a_bound_needs_no_luck(self):
        """The lower bound is a proof, whatever the search happens to find."""
        lid = box(-5, -5, 1.5, 110, 50, 3)
        for name, a, b, truth in [*self.scenes(), ("a grip", cover(), lid, 0.5), ("a low grip", cover(0.09), lid, 1.46),
                                  ("two balls", ball(0, 0, 0, 100), ball(0, 0, 200, 77.8), 22.2)]:
            with self.subTest(name), blind():
                r = search(a, b).closest(0, 0, truth + 1.0, limit=60_000)
                self.assertLessEqual(r["proven_mm"], truth + 1e-9)
                self.assertGreater(r["proven_mm"], truth - 1e-2)


CREST = math.sqrt(1 + (6 * math.sqrt(2) - 7) ** 2)          # from (5, 6, 6) to the crest of radius 7 at x = 6
KNOB = [7, 5, 4, 7, 4, 7, 7]


def replay_of(folder, result):
    from mccore import replay
    out = Path(folder) / "replayed.json"
    out.write_text(json.dumps(result))
    return replay.replay(str(out))["exit"]


def core_distance(a, b):
    """(distance, point, point) as the core reads it."""
    from mccore import closest, motion
    q = closest.pair(a, b)
    return motion.kernel_distance(a, b) if q is None else motion.searched_distance(q, a, b)[:3]


class Sides(unittest.TestCase):
    """Is a point inside a solid? On free-form faces the kernel's answer is wrong now and then, and it says 0 for the distance."""

    def test_a_corner_that_the_kernel_takes_for_one_inside(self):
        a, b = knob(KNOB), box(4, 6, 6, 1, 0.8, 0.8)
        self.assertIn(kernel(a, b), (0.0, kernel(b, a)))                                          # 0: if it is right one day, good
        self.assertAlmostEqual(core_distance(a, b)[0], CREST, places=6)
        self.assertAlmostEqual(core_distance(b, a)[0], CREST, places=6)
        for x, y, z in ((-32, 49, 1), (-23, 33, -2), (-7, 44, -17)):                               # far outside of its box
            c = box(x - 5, y, z if z > 0 else z - 5, 5, 5, 5)
            self.assertGreater(core_distance(knob([7, 6, 5, 5, 7, 7, 7]), c)[0], 20.0)

    def test_what_lies_inside(self):
        for a in (knob(KNOB), knob(KNOB, 3)):
            d, p, q = core_distance(a, box(5, 1.5, 1.5, 1, 0.7, 0.7))                              # in the wall, between the bore and radius 4
            self.assertEqual((d, p), (0.0, q))
            self.assertTrue(5 <= p[0] <= 6 and 1.5 <= p[1] <= 2.2 and 1.5 <= p[2] <= 2.2, p)
            self.assertAlmostEqual(core_distance(a, box(5, -0.3, -0.3, 1, 0.6, 0.6))[0], 1 - 0.3 * math.sqrt(2), places=6)     # in the bore
        c = cover()
        self.assertEqual(core_distance(c, box(29.9, 7.4, 0.5, 0.2, 0.2, 0.2))[0], 0.0)             # inside the grip
        self.assertGreater(core_distance(c, box(29.9, 7.4, 1.2, 0.2, 0.2, 0.2))[0], 0.1)

    def test_many_points_at_once(self):
        """The count for many points says what the rays say one by one, on every kind of face."""
        import numpy as np
        from mccore import closest
        g = np.random.default_rng(8)
        slab = cut(box(-15, -15, 0, 30, 30, 20), cylinder((0, 0, -1), (0, 0, 1), 6, 30))
        for i, s in enumerate((slab, box(0, 0, 0, 9, 5, 2), frustum(8, 0, 20), ball(1, 2, 3, 7), ring(9, 3), cover(), knob(KNOB, 3), tent(2))):
            for t in placements(2, seed=i):
                b = closest.boundary(moved(s, t))
                lo, hi = b.build().box()
                points = g.uniform(lo - 1, hi + 1, (60, 3))
                many = [{0: False, 1: True}.get(n) for n in closest.counts(b, points)]
                one = [closest.encloses(b, p) for p in points]
                with self.subTest(form=i):
                    self.assertEqual([m for m, o in zip(many, one) if o is not None], [o for o in one if o is not None])
                    self.assertLess(many.count(None), 3)
                    self.assertTrue({True, False} <= set(many))

    def test_every_ray_says_the_same(self):
        import numpy as np
        from mccore import closest
        for s, inside, outside in ((knob(KNOB), [(3, 0, 2.5), (6, 3, 2), (11.9, -2, 0.5)],
                                    [(4, 6, 6), (5, 0, 0), (4, 4.6, 0), (-1, 2, 2)]),
                                   (cover(), [(30, 7.5, 0.9), (50, 20, -2.5), (0.1, 0.1, -4.9)],
                                    [(30, 7.5, 1.1), (50, 20, 0.1), (30, 9.5, 0.9)]),
                                   (cover(hole=(50, 20, 6)), [(50, 27, -2)], [(50, 20, -2), (50, 25.9, -4)]),
                                   (tent(3), [(0, 0, 1.9), (5, 5, 0.4)], [(0, 0, 2.1), (5, 5, 0.6)]),
                                   (ball(1, 2, 3, 4), [(1, 2, 6.9), (3, 4, 5)], [(1, 2, 7.1), (4, 5, 6)]),
                                   (channelled(), [(0, 0, 0), (0, 3, 4), (19, 0, 4.9)], [(13, 0, 0), (0, 13, 0.9), (0, 0, 6)]),
                                   (ring(20, 3), [(20, 0, 0), (0, -22.9, 0)], [(0, 0, 0), (0, 0, 2.9), (16.9, 0, 0)])):
            b = closest.Boundary(s).build()
            for points, want in ((inside, 1), (outside, 0)):
                for p in points:
                    got = [closest._exits(b, np.array(p, float), np.array(e)) for e in closest.RAYS]
                    self.assertLessEqual(set(got), {want, None}, (p, got))
                    self.assertGreaterEqual(got.count(want), 5, (p, got))

    def test_a_ray_in_the_plane_of_a_circle(self):
        """S3: a disc with a channel round it at half its height, turned by a 3-4-5 rotation, and a cube in the middle of its material. The
        ray ran in the plane of the channel's edges, and rounding decided which of them it crossed."""
        from mccore import closest
        for axis, angle in (((-0.48, -0.64, 0.6), math.radians(k)) for k in (0, 30, 45, 60, 90, 120, 180)):
            t = turned_about(axis, angle)
            disc, cube = moved(channelled(), t), moved(box(-0.25, -0.25, -0.25, 0.5, 0.5, 0.5), t)
            with self.subTest(angle):
                p = closest.within(closest.Boundary(cube), closest.Boundary(disc))
                self.assertTrue(p, p)
                self.assertEqual(core_distance(cube, disc)[0], 0.0)
        for e in ((1, 0, 0), (0.6, 0.8, 0), (0, -1, 0)):                                      # in that plane on purpose: 1 or no answer
            self.assertIn(closest._exits(closest.Boundary(channelled()).build(), np_array((0.1, 0.2, 1.0)), np_array(e)), (1, None))

    def test_which_corner_is_asked(self):
        """S4: a lid of the size of its housing. All corners of its foot lie on the seat, where no ray can tell a side; others do."""
        from mccore import closest
        shell = cut(box(0, 0, 0, 40, 30, 20), box(2, 2, 2, 36, 26, 30))
        lid = cut(box(0, 0, 20, 40, 30, 3), cylinder((20, 15, 19), (0, 0, 1), 3, 9))
        b = closest.Boundary(lid)
        self.assertEqual(len(b.corners()), 1)
        self.assertGreater(max(p[2] for p in b.corners()[0]), 22.9)
        self.assertIs(closest.within(b, closest.Boundary(shell)), False)
        self.assertTrue(closest.within(closest.Boundary(cylinder((5, 1, 10), (0, 0, 1), 0.3, 1)), closest.Boundary(shell)))

    def test_when_nobody_can_say(self):
        from unittest import mock
        from mccore import closest, motion
        wall = box(5, 1.5, 1.5, 1, 0.7, 0.7)
        a, b, c = (closest.Boundary(x) for x in (knob(KNOB), box(4, 6, 6, 1, 0.8, 0.8), wall))
        with mock.patch.object(closest, "_exits", side_effect=[None] * 6 + [1, 0]):                 # two rays, two answers
            self.assertIsNone(closest.encloses(a, (5.0, 2.0, 2.0)))
        self.assertEqual((closest.within(a, b), closest.within(b, a, (0, 0, 20))), (False, False))
        for p in (closest.within(b, a, (0, -4.5, -4.5)), closest.within(a, b, (0, 4.5, 4.5))):      # the box moved into the wall
            self.assertTrue(p is not None and 4 <= p[0] <= 5, p)
        self.assertIs(closest.within(a, closest.Boundary(closest.skin(box(4, 1, 1, 1, 1, 1)))), False)
        with mock.patch.object(closest, "_exits", return_value=None):
            self.assertIsNone(closest.within(a, c))
            with self.assertRaises(motion.NoReading):
                core_distance(knob(KNOB), wall)

    def test_a_false_zero(self):
        """S1: the kernel now and then reads 0 for a pin in a tube, with a point that is on neither. The core does not ask it."""
        from unittest import mock
        from mccore import motion
        tube = cut(cylinder((0, 0, 0), (0, 0, 1), 12, 30), cylinder((0, 0, -1), (0, 0, 1), 8, 40))
        pin = cylinder((0.00002, 0, 10), (0.0001, 0, 1), 6, 9)
        with mock.patch.object(motion, "boundary_distance", side_effect=AssertionError("the kernel was asked")):
            d = core_distance(tube, pin)[0]
        self.assertAlmostEqual(d, 8 - (0.00002 + 9 * math.sin(math.atan(0.0001)) + 6 * math.cos(math.atan(0.0001))), places=8)


def np_array(x):
    import numpy as np
    return np.array(x, float) / math.hypot(*x)


def channelled():
    """A disc of radius 20, 10 high, with a channel 2 high from radius 11 to 15 at half its height."""
    return cut(cylinder((0, 0, -5), (0, 0, 1), 20, 10), cut(cylinder((0, 0, -1), (0, 0, 1), 15, 2), cylinder((0, 0, -2), (0, 0, 1), 11, 4)))


class Checked(unittest.TestCase):
    """The checks, from a STEP file to the decision and back through replay."""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-c39-"))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)

    def run_it(self, lid_z, floor, name="scene", lid=None, moves=True, other=None):
        from test_phase17_contents import write_tree
        from mccore import engine, schema
        step = self.d / f"{name}.step"
        write_tree(self.d, step.name, {"cover": other if other is not None else cover(), "lid": lid if lid is not None else box(-5, -5, lid_z, 110, 50, 3)})
        L = ['schema = "motioncheck.core/1"', "[project]", f'name = "{name}"', 'units = "mm"', "[inputs.x]", f'file = "{step.name}"',
             f'sha256 = "{hashlib.sha256(step.read_bytes()).hexdigest()}"']
        for k in ("cover", "lid"):
            L += [f"[parts.{k}]", 'input = "x"', f'select = "{k}"', 'confirmed_by = "by construction"']
        L += ["[[clearance]]", 'id = "still"', 'parts = ["lid"]', 'against = ["cover"]', f"min_clearance_mm = {floor}",
              "band_mm = 0.005", 'basis = "by construction"']
        for i, u in (("slide", [1.0, 0.0, 0.0]), ("lift", [0.0, 0.0, 1.0])) if moves else ():
            L += ["[[move]]", f'id = "{i}"', 'moving = "lid"', 'obstacles = ["cover"]', f"direction = {json.dumps(u)}", "from_mm = 0.0",
                  "to_mm = 8.0", f"min_clearance_mm = {floor}", "band_mm = 0.005", 'basis = "by construction"']
        p = step.with_suffix(".toml")
        p.write_text("\n".join(L) + "\n")
        r = engine.evaluate(schema.parse(str(p)))
        return {c["id"]: c for c in r["checks"]}, r, p

    def test_a_gap_that_was_passed(self):
        """0.5 mm where 1 mm is asked for: 0.1.2 before this fix passed it as 1.5 mm, proven."""
        c, r, p = self.run_it(1.5, 1.0, "gap")
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "FAIL", "slide": "FAIL", "lift": "FAIL"})
        for k, v in c.items():
            self.assertAlmostEqual(v["measured_mm"], 0.5, delta=1e-6, msg=k)
            self.assertTrue(v["lower_bound_mm"] is None or v["lower_bound_mm"] <= 0.5 + 1e-9, k)
        self.assertEqual(c["still"]["events"]["distance_threshold"]["distance_mm"], c["still"]["measured_mm"])
        self.assertEqual(c["still"]["pairs"][0]["curved"]["faces"], [0, 6])

    def test_two_points_refute_a_proof(self):
        """If the search is wrong itself (here it leaves out every corner, as it did by rounding: C49), the kernel names the corner.
        Then nothing is proven; and what it names can still show a violation."""
        from unittest import mock
        from mccore import closest, replay
        may, asked = closest._may_be_closest, []

        def no_corners(pairs, u, apart=False):
            asked.append(len(pairs))
            return may(pairs, u, apart) & (pairs.gx.dim[pairs.ix] > 0) & (pairs.gy.dim[pairs.iy] > 0)
        block, plate = next((a, b) for name, a, b, truth, stroke in Corners.scenes(self) if truth == 2.0)
        for floor, right, wrong in ((1.5, "PASS", "UNDECIDED"), (3.0, "FAIL", "FAIL")):
            with self.subTest(floor=floor):
                c, _, _ = self.run_it(0, floor, "corner", block, True, plate)
                self.assertEqual({k: v["decision"] for k, v in c.items()}, dict.fromkeys(("still", "slide", "lift"), right))
                with mock.patch.object(closest, "_may_be_closest", no_corners):
                    self.assertGreater(search(block, plate).closest(0, 0)["proven_mm"], 3.5)              # that is how wrong it is
                    c, r, _ = self.run_it(0, floor, "corner", block, True, plate)
                    self.assertEqual({k: v["decision"] for k, v in c.items()}, dict.fromkeys(("still", "slide", "lift"), wrong))
                    for k, v in c.items():
                        self.assertAlmostEqual(v["measured_mm"], 2.0, delta=1e-6, msg=k)
                        self.assertFalse(v["lower_bound_mm"], k)
                    self.assertIn(closest.CLASH, json.dumps(c["still"]))
                    out = self.d / "corner.json"
                    out.write_text(json.dumps(r))
                    self.assertEqual(replay.replay(str(out))["exit"], 0)
        self.assertTrue(asked)

    def test_a_lid_that_cuts_in(self):
        c, _, _ = self.run_it(0.8, 0.3, "hit")
        self.assertEqual({v["decision"] for v in c.values()}, {"FAIL"})
        self.assertEqual(c["still"]["reasons"][0]["code"], "interference")
        self.assertEqual(c["still"]["lower_bound_mm"], 0.0)

    def test_a_real_clearance_still_passes(self):
        """PASS stays possible, with a bound that is true; and replay finds the same."""
        c, r, p = self.run_it(2.05, 1.0, "clear")
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "PASS", "slide": "PASS", "lift": "PASS"}, r["checks"])
        for k, v in c.items():                                   # (over a stroke the checker's own bound counts, too)
            self.assertTrue((1.05 - 2e-5 if k == "still" else 1.00601) < v["lower_bound_mm"] <= 1.05 + 1e-9, (k, v["lower_bound_mm"]))
        self.assertIn("the core's own search", c["still"]["lower_bound_basis"])
        for k in ("slide", "lift"):
            row, = r["checker"]["exact"][k]["curved"]
            self.assertTrue(row["complete"] and 1.05 - 2e-5 < row["proven_mm"] <= 1.05, row)
        from mccore import replay
        out = self.d / "clear.json"
        out.write_text(json.dumps(r))
        again = replay.replay(str(out))
        self.assertEqual(again["exit"], 0, again)
        for row in r["checker"]["exact"]["lift"]["curved"]:
            row["proven_mm"] = 1.2
        out.write_text(json.dumps(r))
        self.assertNotEqual(replay.replay(str(out))["exit"], 0)

    def test_inside_of_a_part_that_runs_through_itself(self):
        """Lane pre, fourth pass: a square bar of many legs, the last one through the first. The crossing is far from where the faces are
        asked, so nothing calls it broken; and the kernel calls all of the last leg "outside": a probe in its middle was a PASS. The
        count says that it is inside. Neither is taken alone."""
        from unittest import mock
        from mccore import closest, engine, schema
        f = ROOT / "tests" / "fixtures" / "bar_through_itself.step"
        step = self.d / f.name
        step.write_bytes(f.read_bytes())
        p = step.with_suffix(".toml")
        p.write_text(f"""schema = "motioncheck.core/1"
[project]
name = "bar"
units = "mm"
[inputs.x]
file = "{step.name}"
sha256 = "{hashlib.sha256(step.read_bytes()).hexdigest()}"
[parts.probe]
input = "x"
select = "probe"
confirmed_by = "by construction"
[parts.bar]
input = "x"
select = "part"
confirmed_by = "by construction"
[[clearance]]
id = "still"
parts = ["probe"]
against = ["bar"]
min_clearance_mm = 0.5
band_mm = 0.005
basis = "by construction"
""")
        still, = engine.evaluate(schema.parse(str(p)))["checks"]
        self.assertEqual((still["decision"], still["lower_bound_mm"]), ("UNDECIDED", None))
        with mock.patch.object(closest, "counts", lambda b, points: [0] * len(points)):                  # as if only the kernel were asked
            still, = engine.evaluate(schema.parse(str(p)))["checks"]
            self.assertEqual(still["decision"], "PASS")

    def test_a_proof_that_was_never_made(self):
        """Lane reh, fourth look: a record that says that the measured distance was proven, written by the core's own rules, so that
        every public value follows from it. Plain replay had made the proof again and compared the distance only."""
        from mccore import engine
        c, r, p = self.run_it(1.5, 0.4, "forged", moves=False)
        self.assertEqual((c["still"]["decision"], replay_of(self.d, r)), ("PASS", 0))
        pair, = r["checker"]["exact"]["still"]
        edits = [("curved", dict(cannot_bound="an offset surface")), ("curved", dict(complete=False)), ("curved", dict(faces=[0, 0])),
                 ("curved", dict(proven_mm=0.49)), (None, dict(point_a=[1.0, 2.0, 3.0])), (None, dict(note="new"))]
        for where, what in edits:
            with self.subTest(what):
                f = json.loads(json.dumps(r))
                row = f["checker"]["exact"]["still"][pair]
                (row[where] if where else row).update(what)
                self.assertNotEqual(replay_of(self.d, f), 0)
        true = engine.exact_static

        def unproven(*a):                                   # as if nothing could be proven of this pair
            out = true(*a)
            for rows in out.values():
                for row in rows.values():
                    row["curved"].update(proven_mm=0.0, complete=False, cannot_bound="the second solid: a surface of another kind")
            return out
        from unittest import mock
        with mock.patch.object(engine, "exact_static", unproven):
            self.assertNotEqual(replay_of(self.d, r), 0)
        self.assertEqual(replay_of(self.d, r), 0)

    def test_a_ring_that_is_larger_than_its_box(self):
        """The kernel's box of a tilted ring (radii 100 and 40) ends 2.7 mm below its top. The checker rules a pair out by its boxes:
        a plate 1.35 mm above the box was "proven clear", 1.4 mm deep in the ring."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        from mccore import motion
        turn = turned_about((1, 0.4, 0), math.radians(22))
        ring = BRepBuilderAPI_Transform(BRepPrimAPI_MakeTorus(100.0, 40.0).Shape(), turn, True).Shape()
        top = 100.0 * math.sin(math.radians(22)) + 40.0
        low = top - 1.376
        c, r, _ = self.run_it(0, 0.3, "ring", lid=box(-200, -200, low, 400, 400, 10), other=ring)
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "FAIL", "slide": "FAIL", "lift": "FAIL"})
        c, r, _ = self.run_it(0, 0.3, "ring_clear", lid=box(-200, -200, top + 0.5, 400, 400, 10), other=ring)
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "PASS", "slide": "PASS", "lift": "PASS"})
        for k, v in c.items():
            self.assertTrue(0.306 < v["lower_bound_mm"] <= 0.5 + 1e-9, (k, v["lower_bound_mm"]))
        self.assertIs(motion.lies_in([(0.0, 0.0, 0.0)], ring), False)                                                   # the hole

    def test_a_solid_that_cannot_be_bounded(self):
        """0.3 mm above an offset surface: too close is a FAIL, enough is no PASS."""
        lid = box(70, 20, 1.3, 5, 5, 3)
        c, r, _ = self.run_it(0, 1.0, "offset", lid=lid, other=offset_cover())
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "FAIL", "slide": "FAIL", "lift": "FAIL"})
        self.assertAlmostEqual(c["still"]["measured_mm"], 0.3, places=6)
        c, r, _ = self.run_it(0, 0.1, "offset_clear", lid=lid, other=offset_cover())
        self.assertEqual({v["decision"] for v in c.values()}, {"UNDECIDED"})
        self.assertIn("cannot be bounded", json.dumps([v["reasons"] for v in c.values()]))

    def test_a_solid_that_is_not_valid(self):
        """Neither a clearance nor a violation is known of a solid when what of it is there depends on who counts: it is refused. A plate
        with two holes that overlap, drawn as two borders of its faces (lane reh, third look: neither product said a word about such
        a solid); a prism over an outline that crosses itself; a slab with a pocket deeper than itself (lane pre, fourth pass: a part inside
        of the crossed lobe was a PASS; and of a pyramid only the tip sticks out: that shows beside this corner, and nowhere in the
        middle of a face). A STEP file hands each of them over so that the kernel's own check calls it valid."""
        from mccore import closest
        from mccore.errors import InputRefused
        square = [(0, 0), (100, 0), (100, 40), (0, 40)]
        plate = prism(square, -5, [(20, 10), (20, 30), (50, 30), (50, 10)], [(40, 5), (40, 25), (70, 25), (70, 5)])
        self.assertEqual(closest.Boundary(plate).build().fault, closest.INVALID)
        self.assertIsNone(closest.Boundary(cover()).build().fault)
        self.assertIsNone(closest.Boundary(closest.skin(plate)).build().fault)                # faces alone: no solid that could be one
        for name, other, why in (("flat", plate, closest.OVERLAP),
                                 ("round", cut(plate, cylinder((85, 20, -9), (0, 0, 1), 4, 20)), closest.OVERLAP),
                                 ("crossed", prism([(0, 0), (60, 40), (60, 0), (0, 40)], -5), closest.TANGLED),
                                 ("a pocket through the floor", pocket(-5, -8), closest.TANGLED),
                                 ("the tip of a pocket through the floor", pocket(-5, -5.1, tip=True), closest.TANGLED)):
            for floor in (1.0, 3.0):                                       # it is 2 mm away, or where the holes are, more
                with self.subTest(name, floor=floor), self.assertRaises(InputRefused) as e:
                    self.run_it(2.0, floor, "broken", other=other)
                self.assertEqual((e.exception.code, e.exception.exit), ("invalid_solid", 2))
                self.assertIn(f"the solid of part 'cover' is not valid as the importer hands it over ({why})", e.exception.message)
        for sound in (pocket(-5, -3), pocket(-5, -4.98, tip=True)):
            c, _, _ = self.run_it(2.0, 1.0, "sound", other=sound)
            self.assertEqual({v["decision"] for v in c.values()}, {"PASS"})

    def test_a_face_through_its_own_axis(self):
        """Lane pre, fourth pass: the side of a crowned roller is the inner part of a ring that crosses itself. Written with two circles
        and no seam the importer takes both parts, 100 mm high instead of 8, and the kernel calls the body valid."""
        from mccore import closest
        from OCP.Geom import Geom_BezierCurve, Geom_ConicalSurface, Geom_SurfaceOfRevolution, Geom_ToroidalSurface
        from OCP.GeomAdaptor import GeomAdaptor_Surface
        from OCP.collections import Array1_gp_Pnt
        from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt
        at, full = gp_Ax3(gp_Ax2(gp_Pnt(3, -7, 11), gp_Dir(1, 2, 2))), 2 * math.pi

        def turned_line(*radii):
            p = Array1_gp_Pnt(1, len(radii))
            for i, r in enumerate(radii):
                p.SetValue(i + 1, gp_Pnt(r, 0, 3.0 * i))
            return Geom_SurfaceOfRevolution(Geom_BezierCurve(p), gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)))
        half = math.acos(-45 / 50)                                               # where that ring meets its axis
        for name, surface, lo, hi, crosses in (
                ("the roller as it is meant", Geom_ToroidalSurface(at, 45, 50), math.pi - 0.08, math.pi + 0.08, False),
                ("as it was made", Geom_ToroidalSurface(at, 45, 50), math.pi + 0.08, 3 * math.pi - 0.08, True),
                ("its outer part, up to the axis", Geom_ToroidalSurface(at, 45, 50), -half, half, False),
                ("a ring", Geom_ToroidalSurface(at, 50, 45), 0.0, full, False), ("a ring without a hole", Geom_ToroidalSurface(at, 5, 5), 0.0, full, False),
                ("a cone", Geom_ConicalSurface(at, 0.4, 3.0), -3.0 / math.sin(0.4), 9.0, False),
                ("an hourglass", Geom_ConicalSurface(at, 0.4, 3.0), -9.0, 9.0, True),
                ("a turned line to the axis", turned_line(4.0, 0.0), 0.0, 1.0, False), ("through it", turned_line(4.0, -1.0), 0.0, 1.0, True),
                ("a turned curve beside it", turned_line(4.0, -1.0, 4.0), 0.0, 1.0, False),
                ("through it twice", turned_line(4.0, -5.0, 4.0), 0.0, 1.0, True)):
            with self.subTest(name):
                self.assertEqual(closest._crosses_itself(GeomAdaptor_Surface(surface), (0.0, full, lo, hi)), crosses)

    def test_a_proper_solid_is_never_called_broken(self):
        """At every point it is there once or not at all: whatever its form, wherever it stands."""
        from mccore import closest
        slit = cut(box(0, 0, 0, 20, 20, 20), box(5, 5, -1, 1e-5, 30, 30))                       # narrower than where it is asked
        forms = [box(0, 0, 0, 30, 0.01, 20), ball(0, 0, 0, 5), ring(20, 3), ring(1.0, 0.95), frustum(8, 0, 20), frustum(8, 5, 20), cover(),
                 cover(hole=(*AT, 7.2)), tent(3), knob(KNOB, 2), wave(True)[0], wave(False)[0], slit, pocket(-5, -4.99),
                 cut(box(-15, -15, -15, 30, 30, 30), ball(0, 0, 0, 9)), cut(ball(0, 0, 0, 9), box(-20, -20, -20, 40, 40, 20)),
                 cut(cylinder((0, 0, 0), (0, 0, 1), 9, 20), cylinder((5, 0, -1), (0, 0, 1), 4, 30), cylinder((0, 0, 10), (1, 0, 0), 2, 30))]
        for i, s in enumerate(forms):
            for t in [None, *placements(2, seed=i)]:
                with self.subTest(form=i, turned=t is not None):
                    b = closest.Boundary(moved(s, t) if t else s).build()
                    self.assertEqual((b.fault, b.unknown), (None, None))

    def test_a_corner_that_the_checker_takes_for_one_inside(self):
        """1.79 mm from a turned part, 1.485 mm where it slides over a crest, and the checker says that one lies inside the other. Its word
        about curved parts is no evidence."""
        c, r, _ = self.run_it(0, 1.2, "knob", lid=box(4, 6, 6, 1, 0.8, 0.8), other=knob(KNOB))
        self.assertEqual({v["decision"] for v in c.values()}, {"PASS"}, {k: v["reasons"] for k, v in c.items()})
        self.assertAlmostEqual(c["still"]["measured_mm"], CREST, places=5)
        c, r, _ = self.run_it(0, 1.6, "knob_near", lid=box(4, 6, 6, 1, 0.8, 0.8), other=knob(KNOB))
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"still": "PASS", "slide": "FAIL", "lift": "PASS"})
        c, r, _ = self.run_it(0, 1.5, "knob_far", lid=box(-37, 49, 1, 5, 5, 5), other=knob([7, 6, 5, 5, 7, 7, 7]))
        self.assertEqual({v["decision"] for v in c.values()}, {"PASS"}, {k: v["reasons"] for k, v in c.items()})
        self.assertGreater(c["still"]["measured_mm"], 40.0)

    def test_two_rods(self):
        """S1: 1.0822 mm between two rods, read by the kernel as 1.1192: a floor of 1.1 mm was passed."""
        v = (0.00012, -0.0011, 1.0)
        rod, bar = cylinder((0, 0, -1800), (0, 0, 1), 8, 3600), cylinder([a - 1550 * b / math.hypot(*v) for a, b in
                                                                          zip((19.01, 1.7, 300), v)], v, 10, 3100)
        c, r, _ = self.run_it(0, 1.1, "rods", lid=bar, other=rod, moves=False)
        self.assertEqual((c["still"]["decision"], round(c["still"]["measured_mm"], 6)), ("FAIL", 1.082243))
        c, r, _ = self.run_it(0, 1.07, "rods_clear", lid=bar, other=rod, moves=False)
        self.assertEqual(c["still"]["decision"], "PASS")
        self.assertTrue(1.08224 < c["still"]["lower_bound_mm"] <= 1.0822432, c["still"]["lower_bound_mm"])

    def test_a_pin_in_its_bore(self):
        """S5: fits stay decided, at rest and pushed along the bore: 0.05 mm where 0.03 is asked for, and where 0.06 is."""
        pin, block = cylinder((0, 0, 0), (0, 0, 1), 6, 20), cut(box(-15, -15, 0, 30, 30, 20), cylinder((0, 0, -1), (0, 0, 1), 6.05, 30))
        for floor, want in ((0.03, "PASS"), (0.06, "FAIL")):
            c, r, _ = self.run_it(0, floor, f"pin{want}", lid=pin, other=block)
            self.assertEqual({k: c[k]["decision"] for k in ("still", "lift")}, {"still": want, "lift": want}, floor)
            self.assertAlmostEqual(c["lift"]["measured_mm"], 0.05, places=6)
            self.assertEqual(c["slide"]["decision"], "FAIL")                                                             # into its side
            entry = c["slide"]["first_event"]["pose"]                                    # the FAIL line is 0.006 below the floor
            self.assertAlmostEqual(entry["s_mm"], 0.026 if floor < 0.05 else 0.0, delta=1e-5)
            self.assertLessEqual(entry["bracket_mm"][1] - entry["bracket_mm"][0], 1e-5)

    def test_within_the_band(self):
        """1.003 mm: above the floor, below what a PASS needs (1.00601)."""
        c, _, _ = self.run_it(2.003, 1.0, "band")
        self.assertEqual({v["decision"] for v in c.values()}, {"UNDECIDED"})

    def test_what_is_not_proven_is_undecided(self):
        """When the search ends before a real clearance is proven: UNDECIDED, and it says why."""
        from unittest import mock
        from mccore import closest
        real = closest.Search._search

        def short(self, a, b, goal, fixed, limit, enough=None):
            low, best, place = real(self, a, b, goal, fixed, limit, enough)
            return min(low, 0.97), best, place
        with mock.patch.object(closest.Search, "_search", short):
            c, _, _ = self.run_it(2.05, 1.0, "little")
        self.assertEqual({v["decision"] for v in c.values()}, {"UNDECIDED"})
        for k, v in c.items():
            self.assertIn("curved", {x["code"] for x in v["reasons"]}, k)
            self.assertIn("proven to stay only 0.9", json.dumps(v["reasons"]), k)
            self.assertAlmostEqual(v["lower_bound_mm"] or 0.97, 0.97, places=6)
        self.assertEqual({u["why"] for k in ("slide", "lift") for u in c[k]["unresolved_intervals"]}, {"curved"})


if __name__ == "__main__":
    unittest.main()
