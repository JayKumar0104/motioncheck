"""Review 0.1.4 rc2, C1: a solid that leaves the declared +/-2000 mm gives no PASS, whatever box the kernel names for it.

The kernel's box of a tilted ring is up to 2 % too small, and a ring that reached 2001.96 mm was a PASS. Expected values are closed forms,
written down before the code. With the unit axis n of a body, s_i = sqrt(1 - n_i^2), along the axis i from its centre:
ring R s_i + r; rod h |n_i| + r s_i; cone: the larger of its two rims +-h n_i + r_k s_i; ball r; ellipsoid with half axes h_k along the unit
vectors a_k: sqrt(sum (h_k a_k,i)^2). Cushion: a box with one Bezier patch of degree 2 x 2 as its top, whose middle pole stands H above its
borders: the patch reaches H b(1/2)^2 = H/4, b = 2t(1 - t), and its poles reach H.

Run with the qualified interpreter (development mode, as tests/test_core.py)."""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_phase18_replay as R  # noqa: E402

AXES = (0, 1, 2)
TILT = (1.0, 0.4, 0.0), 22.0                                      # the turn of the review: 22 degrees about (1, 0.4, 0)


def turned(v, axis, degrees):
    """Rodrigues, without the kernel."""
    size = math.sqrt(sum(x * x for x in axis))
    k, a = [x / size for x in axis], math.radians(degrees)
    along, x = sum(p * q for p, q in zip(k, v)), (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    return [v[i] * math.cos(a) + x[i] * math.sin(a) + k[i] * along * (1 - math.cos(a)) for i in AXES]


def cushion(half, height, pole):
    """A box -half..half in x and y, -height..0 in z, whose top is the patch with its middle pole at `pole`."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.BRepLib import BRepLib
    from OCP.collections import Array2_gp_Pnt
    from OCP.Geom import Geom_BezierSurface
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    import build123d as bd
    poles = Array2_gp_Pnt(1, 3, 1, 3)
    for i in range(3):
        for j in range(3):
            poles.SetValue(i + 1, j + 1, gp_Pnt((i - 1) * half, (j - 1) * half, pole if i == j == 1 else 0.0))
    faces = [BRepBuilderAPI_MakeFace(Geom_BezierSurface(poles), 1e-7).Face()]
    c = [(-half, -half), (half, -half), (half, half), (-half, half)]
    rings = [[(*p, -height) for p in c]] + [[(*c[k], -height), (*c[(k + 1) % 4], -height), (*c[(k + 1) % 4], 0.0), (*c[k], 0.0)] for k in range(4)]
    for ring in rings:
        w = BRepBuilderAPI_MakePolygon()
        for p in ring:
            w.Add(gp_Pnt(*p))
        w.Close()
        faces.append(BRepBuilderAPI_MakeFace(w.Wire()).Face())
    sew = BRepBuilderAPI_Sewing(1e-6)
    for f in faces:
        sew.Add(f)
    sew.Perform()
    shell = getattr(TopoDS, "Shell_s", None) or TopoDS.Shell
    solid = BRepBuilderAPI_MakeSolid(shell(TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL).Current())).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    return bd.Solid(solid)


def bodies():
    """{name: (solid about the origin, its axis is z, how far it reaches when it is turned by f(v): [+x, +y, +z], [-x, -y, -z])}"""
    import build123d as bd

    def same(f):
        return lambda turn: (f(turn), f(turn))

    def side(turn):
        n = turn((0, 0, 1))
        return n, [math.sqrt(max(0.0, 1 - x * x)) for x in n]

    def cone(turn):
        n, s = side(turn)
        ends = [[z * n[i] + r * s[i] for z, r in ((-50.0, 60.0), (50.0, 10.0))] for i in AXES], [[-z * n[i] + r * s[i] for z, r in ((-50.0, 60.0), (50.0, 10.0))] for i in AXES]
        return tuple([max(x) for x in e] for e in ends)

    def ellipsoid(turn):
        a = [turn(e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        return [math.sqrt(sum((h * a[k][i]) ** 2 for k, h in enumerate((90.0, 60.0, 30.0)))) for i in AXES]
    ball = bd.Solid.make_sphere(1.0)
    return {
        "ring": (bd.Solid.make_torus(100, 40), same(lambda t: [100 * s + 40 for s in side(t)[1]])),
        "rod": (bd.Solid.make_cylinder(30, 200).translate((0, 0, -100)), same(lambda t: [100 * abs(x) + 30 * s for x, s in zip(*side(t))])),
        "cone": (bd.Solid.make_cone(60, 10, 100).translate((0, 0, -50)), cone),
        "ball": (bd.Solid.make_sphere(50.0), same(lambda t: [50.0] * 3)),
        "ellipsoid": (bd.Solid(ball.transform_geometry(bd.Matrix([[90, 0, 0, 0], [0, 60, 0, 0], [0, 0, 30, 0]])).wrapped), same(ellipsoid))}


def moved(s, turn, at):
    import build123d as bd
    return bd.Solid(s.rotate(bd.Axis((0, 0, 0), turn[0]), turn[1]).translate(at).wrapped)


class Extent20(unittest.TestCase):
    """The box alone, against the closed forms: never less, and close where it matters."""

    @classmethod
    def setUpClass(cls):
        R.install()

    def check(self, shape, want, name, close=True):
        from mccore import closest, extent
        first, why = extent.box(shape)
        self.assertIsNone(why, name)
        second, _ = extent.closer(shape, first)
        most = 2e-6 + closest.boundary(shape).loose                          # (and as much as the model's edges may lie off its faces)
        for got, most in ((first, most if close else math.inf), (second, most)):
            for i in AXES:
                for have, true in ((got[1][i], want[1][i]), (-got[0][i], -want[0][i])):
                    self.assertGreaterEqual(have, true, (name, i))
                    self.assertLessEqual(have, true + most, (name, i))
        return first, second

    def test_closed_forms_at_random_turns(self):
        from motioncheck.step_loader import bbox, limits
        rnd, short, all_ = random.Random(20), {}, bodies()
        for k in range(40):
            turn = TILT if k == 0 else ([rnd.gauss(0, 1) for _ in AXES], rnd.uniform(0, 180)) if k < 30 else ([1.0 * (i == k % 3) for i in AXES], rnd.choice([0, 30, 45, 90]))
            at = [rnd.uniform(-1800, 1800) for _ in AXES]
            for name, (s, reach) in all_.items():
                up, down = reach(lambda v, t=turn: turned(v, *t))
                want = [[a - d for a, d in zip(at, down)], [a + u for a, u in zip(at, up)]]
                shape = moved(s, turn, at).wrapped
                self.check(shape, want, (name, turn), close=name != "ellipsoid")
                x = limits(bbox(shape))
                short[name] = max(short.get(name, 0.0), *(x[i] - want[0][i] for i in AXES), *(want[1][i] - x[i + 3] for i in AXES))
        self.assertGreater(short["ring"], 1.5)                                       # the kernel's box, the reason for all this
        for name in ("rod", "cone", "ball"):
            self.assertLess(short[name], 1e-6)

    def test_parts_of_a_ball_and_a_ring(self):
        """Cut bodies: the farthest place of the whole surface counts only when it is still there."""
        import build123d as bd
        cap = bd.Solid.make_sphere(50.0).intersect(bd.Solid.make_box(100, 100, 100).translate((-50, -50, 30)))
        cap = cap if isinstance(cap, bd.Solid) else cap.solids()[0]
        r = math.sqrt(50.0 ** 2 - 30.0 ** 2)
        self.check(cap.wrapped, [[-r, -r, 30.0], [r, r, 50.0]], "cap")
        far = moved(cap, ((1.0, 0.0, 0.0), 90.0), (0.0, 0.0, 0.0))                             # z goes to -y
        self.check(far.wrapped, [[-r, -50.0, -r], [r, -30.0, r]], "cap, turned")
        half = bd.Solid.make_torus(100, 40).intersect(bd.Solid.make_box(200, 400, 100).translate((0, -200, -50)))
        half = half if isinstance(half, bd.Solid) else half.solids()[0]
        self.check(half.wrapped, [[0.0, -140.0, -40.0], [140.0, 140.0, 40.0]], "half a ring")

    def test_poles_are_no_measure(self):
        """The cushion ends at a quarter of its middle pole: the first box may end at the pole, the second one not."""
        first, second = self.check(cushion(30.0, 5.0, 40.0).wrapped, [[-30.0, -30.0, -5.0], [30.0, 30.0, 10.0]], "cushion", close=False)
        self.assertGreater(first[1][2], 39.9)
        self.assertLess(second[1][2], 10.000001)

    def test_a_turned_profile(self):
        """A bowl: a parabola z = x^2 / 40, 0 <= x <= 20, turned about z (a Bezier curve with the poles (0, 0), (10, 0), (20, 10)), and a lid."""
        import build123d as bd
        with bd.BuildPart() as p:
            with bd.BuildSketch(bd.Plane.XZ):
                with bd.BuildLine():
                    bd.Bezier((0, 0), (10, 0), (20, 10))
                    bd.Polyline((20, 10), (0, 10), (0, 0))
                bd.make_face()
            bd.revolve(axis=bd.Axis.Z)
        s = bd.Solid(p.part.solids()[0].wrapped)
        self.check(s.wrapped, [[-20.0, -20.0, 0.0], [20.0, 20.0, 10.0]], "bowl")
        n = turned((0, 0, 1), *TILT)
        # along e: on the rim h e.n + r s; inside, where the slope of the profile fits: x = -20 (e.n)/s ... the greatest of x s + x^2 / 40 e.n over 0..20
        up, down = [], []
        for i in AXES:
            for sign, out in ((1, up), (-1, down)):
                h, s_ = sign * n[i], math.sqrt(1 - n[i] ** 2)
                level = min(max(-20 * s_ / h, 0.0), 20.0) if h < 0 else 20.0
                out.append(max(level * s_ + level ** 2 / 40 * h, 20 * s_ + 10 * h, 0.0))
        t = moved(s, TILT, (0.0, 0.0, 0.0))
        self.check(t.wrapped, [[-x for x in down], up], "bowl, tilted", close=False)

    def test_the_kernels_box_of_flat_solids(self):
        """The checker rules pairs out by the kernel's boxes, and the core lets that stand for flat faces and straight edges only. There the box is that of the
        corners, padded: the farthest corner of a turned block, wedge or star by the formula of the turn."""
        import build123d as bd
        from motioncheck.step_loader import bbox, limits
        rnd = random.Random(8)
        star = [(r * math.cos(k * math.pi / 5), r * math.sin(k * math.pi / 5)) for k, r in enumerate((30.0, 11.0) * 5)]
        shapes = {"block": (bd.Solid.make_box(40, 25, 3), [(x, y, z) for x in (0, 40) for y in (0, 25) for z in (0, 3)]),
                  "wedge": (bd.Solid.make_wedge(20, 10, 30, 5, 5, 10, 12), [(0, 0, 0), (20, 0, 0), (0, 0, 30), (20, 0, 30), (5, 10, 5), (10, 10, 5), (5, 10, 12), (10, 10, 12)]),
                  "star": (bd.extrude(bd.make_face(bd.Polyline([*star, star[0]])), 7).solids()[0], [(x, y, z) for x, y in star for z in (0, 7)])}
        for _ in range(60):
            turn, at = ([rnd.gauss(0, 1) for _ in AXES], rnd.uniform(0, 180)), [rnd.uniform(-1800, 1800) for _ in AXES]
            for name, (s, corners) in shapes.items():
                far = [[a + x for a, x in zip(at, turned(p, *turn))] for p in corners]
                want = [min(p[i] for p in far) for i in AXES] + [max(p[i] for p in far) for i in AXES]
                shape = moved(s, turn, at).wrapped
                for i, (have, true) in enumerate(zip(limits(bbox(shape)), want)):
                    out = (have - true) * (1 if i > 2 else -1)
                    self.assertTrue(0 < out < 2.1e-7, (name, i, out))
                self.check(shape, (want[:3], want[3:]), name)

    def test_no_bound_is_said(self):
        """A face of a kind that nobody can bound: no box, and the reason. (A part like that has no proof of its distances either.)"""
        from mccore import closest, engine, extent

        def refuse(self, f, ad, tol):
            raise closest.Unknown("a surface of the kind OtherSurface")
        s = bodies()["ball"][0]
        keep, old = extent._Parts._face, closest.Boundary.build
        extent._known.clear()
        try:
            extent._Parts._face, closest.Boundary.build = refuse, lambda self: N(groups=None)
            self.assertEqual(extent.box(s.wrapped), (None, "a surface of the kind OtherSurface"))
            inv = engine.inventory(N(leaves=[N(slot=1, path="x", shape=s.wrapped)]))
            self.assertEqual((inv[0]["bbox"], inv[0]["no_bbox"]), (None, "a surface of the kind OtherSurface"))
            why = engine.domain_check(N(checks=[], groups=[]), {}, inv)
            self.assertEqual(len(why), 1)
            self.assertIn("x: nobody can say how far it reaches (a surface of the kind OtherSurface)", why[0])
        finally:
            extent._Parts._face, closest.Boundary.build = keep, old
            extent._known.clear()

    def test_an_offset_face(self):
        """An offset of a free-form face lies no farther from it than the offset: 3 mm above the cushion's top, H/4 + 3 at most."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.BRep import BRep_Tool
        from OCP.Geom import Geom_OffsetSurface
        from mccore import closest, extent
        top = next(f for f in closest._each(cushion(30.0, 5.0, 40.0).wrapped, __import__("OCP.TopAbs", fromlist=["x"]).TopAbs_FACE)
                   if "Bezier" in BRep_Tool.Surface_s(f).DynamicType().Name() or "BSpline" in BRep_Tool.Surface_s(f).DynamicType().Name())
        f = BRepBuilderAPI_MakeFace(Geom_OffsetSurface(BRep_Tool.Surface_s(top), 3.0), 1e-7).Face()
        got, why = extent.box(f)
        self.assertIsNone(why)
        self.assertGreaterEqual(got[1][2], 13.0 - 1e-9)
        self.assertLessEqual(got[1][2], 43.0 + 1e-6)

    def test_no_volume_no_thickness(self):
        """The thickness is an estimate from volume and area. Where the kernel gives none, the box says nothing: a thin plate that stands askew
        has a thick one."""
        from mccore import engine
        import OCP.BRepGProp as G
        keep = G.BRepGProp

        class Fails:
            @staticmethod
            def VolumeProperties_s(*_a):
                raise RuntimeError
        try:
            G.BRepGProp = Fails
            inv = engine.inventory(N(leaves=[N(slot=1, path="x", shape=R.box().wrapped)]))
        finally:
            G.BRepGProp = keep
        self.assertIsNone(inv[0]["thickness_mm"])
        self.assertTrue(any("thinner than" in x for x in engine.domain_check(N(checks=[], groups=[]), {}, inv)))


class Domain20(unittest.TestCase):
    """The decision, from a STEP file through `check`: just inside and just outside, wherever a solid can stand."""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p20-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.build = R.install()

    def scene(self, solids, parts, checks, ignore=(), groups=""):
        from mccore import engine, schema
        k = len(list(self.d.glob("*.step")))
        sha = R.step(self.d / f"s{k}.step", solids)
        p = self.d / f"s{k}.toml"
        p.write_text(f'schema = "motioncheck.core/1"\n[project]\nname = "p"\nunits = "mm"\n[inputs.a]\nfile = "s{k}.step"\nsha256 = "{sha}"\n' + "".join(
            f'[parts.{a}]\ninput = "a"\nselect = "{a}"\nconfirmed_by = "test"\n' for a in parts) + groups + "[ignore]\n" * bool(ignore) + "".join(
                f'"{n}" = "a test"\n' for n in ignore) + checks)
        r = engine.evaluate(schema.parse(str(p)), build=self.build)
        return r, p

    @staticmethod
    def gap(a, b):
        return f'[[clearance]]\nid = "gap"\nparts = ["{a}"]\nagainst = ["{b}"]\nmin_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n'

    def body(self, name, at, label, turn=TILT):
        s, reach = bodies()[name]
        s = moved(s, turn, at)
        s.label = label
        return s, reach(lambda v: turned(v, *turn))

    def test_the_three_rings_of_the_review(self):
        """Centre 1921.5, radii 100 and 40, turned by 22 degrees about (1, 0.4, 0): the top is 1921.5 + 77.460659 + travel."""
        from mccore import replay
        for travel, inside in ((1, True), (3, False), (6, False)):
            ring, (up, _) = self.body("ring", (0, 0, 1921.5), "a")
            top = 1921.5 + up[2] + travel
            self.assertAlmostEqual(top, 1998.960659341601 + travel, places=9)
            fin = R.box(150, 0, 1921.5, label="b")
            r, _ = self.scene([ring, fin], "ab", R.move("go", "a", [0, 0, 1], 0, travel, "b", F=0.5))
            c, = r["checks"]
            self.assertEqual((r["domain"]["inside"], c["decision"]), (inside, "PASS" if inside else "UNDECIDED"), travel)
            if not inside:
                self.assertEqual([x["code"] for x in c["reasons"]], ["outside_validated_domain"])
                self.assertIn(f"go: a at s = {travel} mm lies beyond +/-2000.0 mm (a corner reaches {top:.6f}"[:-3], r["domain"]["reasons"][0])
            f = self.d / f"ring{travel}.json"
            f.write_text(json.dumps(r))
            self.assertEqual(replay.replay(str(f), self.build)["exit"], 0)

    def test_every_body_just_inside_and_just_outside(self):
        """Its greatest coordinate at 2000 -+ 0.001: at rest, ignored, at the start of a stroke, at its end, and in a group."""
        rnd = random.Random(5)
        for n, name in enumerate(bodies()):
            for off, inside in ((-0.001, True), (0.001, False)):
                i, sign = rnd.randrange(3), rnd.choice((1, -1))
                s, (up, down) = self.body(name, (0, 0, 0), "a", TILT if n % 2 else ([rnd.gauss(0, 1) for _ in AXES], 57.0))
                far = up[i] if sign > 0 else down[i]
                unit = [float(sign * (k == i)) for k in AXES]

                def at(distance, solid=s, u=unit):                                      # the body with its farthest place at this distance
                    import build123d as bd
                    t = bd.Solid(solid.translate([(distance - far) * x for x in u]).wrapped)
                    t.label = solid.label
                    return t
                mate = [1500.0 * x for x in unit]
                b, end = R.box(*mate, label="b"), 2000.0 + off
                say = "PASS" if inside else "UNDECIDED"
                aside = [0.0, 0.0, 0.0]
                aside[(i + 1) % 3] = 400.0
                c = R.box(*[x + y for x, y in zip(mate, aside)], label="c")
                go = lambda mover, lo, hi, x="b", u=unit: R.move("go", mover, u, lo, hi, x, F=0.5)  # noqa: E731
                cases = {
                    "at rest": ([at(end), b], "ab", self.gap("a", "b"), (), ""),
                    "ignored": ([at(end), b, c], "bc", self.gap("b", "c"), ("a",), ""),
                    "at the end": ([at(end - 3.0), b], "ab", go("a", 0, 3), (), ""),
                    "at the start": ([at(end - 3.0), b], "ab", go("a", -3, 0, u=[-x for x in unit]), (), ""),
                    "in a group": ([at(end - 3.0), b, c], "abc", go("two", 0, 3), (), '[groups.two]\nmembers = ["c", "a"]\nconfirmed_by = "test"\n')}
                for where, scene in cases.items() if n < 2 else list(cases.items())[n % 3:n % 3 + 2]:
                    r, _ = self.scene(*scene[:3], ignore=scene[3], groups=scene[4])
                    self.assertEqual((r["domain"]["inside"], r["checks"][0]["decision"]), (inside, say), (name, where, off, r["domain"]["reasons"][:2]))
                    if not inside:
                        self.assertTrue(any("beyond +/-2000.0 mm" in x and x.startswith(("a", "go: a")) for x in r["domain"]["reasons"]), r["domain"]["reasons"])

    def test_a_loose_first_box_costs_no_pass(self):
        """The cushion ends 0.001 mm inside of the limit, and its poles 30 mm beyond it, at rest and at the end of a stroke."""
        import build123d as bd
        for off, inside in ((-0.001, True), (0.001, False)):
            for travel in (0.0, 5.0):
                s = bd.Solid(cushion(30.0, 5.0, 40.0).translate((0, 0, 2000.0 + off - 10.0 - travel)).wrapped)
                s.label = "a"
                b = R.box(40, 0, 1990, label="b")
                r, _ = self.scene([s, b], "ab", R.move("go", "a", [0, 0, 1], 0, travel, "b", F=0.5) if travel else self.gap("a", "b"))
                self.assertEqual((r["domain"]["inside"], r["checks"][0]["decision"]), (inside, "PASS" if inside else "UNDECIDED"), (off, travel, r["domain"]))

    def test_a_violation_stands(self):
        """Outside of the domain an overlap is still a FAIL."""
        ring, _ = self.body("ring", (0, 0, 1950.0), "a")
        r, _ = self.scene([ring, R.box(100 * turned((1, 0, 0), *TILT)[0], 100 * turned((1, 0, 0), *TILT)[1], 1950.0 + 100 * turned((1, 0, 0), *TILT)[2], label="b")], "ab", self.gap("a", "b"))
        self.assertEqual((r["domain"]["inside"], r["checks"][0]["decision"]), (False, "FAIL"))

    def test_the_inventory_shows_the_same_box(self):
        ring, (up, down) = self.body("ring", (0, 0, 1921.5), "a")
        R.step(self.d / "inv.step", [ring, R.box(label="b")])
        out = self.d / "inv.json"
        self.assertEqual(R.Records18.cli("inventory", self.d / "inv.step", "--json", out).returncode, 0)
        a = next(s for s in json.loads(out.read_text())["solids"] if s["path"] == "a")
        for i in AXES:
            c = 1921.5 * (i == 2)
            self.assertTrue(c + up[i] <= a["bbox"][1][i] <= c + up[i] + 1e-6 and c - down[i] - 1e-6 <= a["bbox"][0][i] <= c - down[i], (i, a["bbox"]))


if __name__ == "__main__":
    unittest.main()
