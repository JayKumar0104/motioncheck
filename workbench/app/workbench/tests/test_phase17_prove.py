"""Phase 17: which PASS is current, when the checker's kernel missed the closest place or a tolerance was left out (server/prove.py,
server/referee.py).

Found by the rehearsal of the audit before round rc2. (F1) A lid cuts 0.2 mm into the grip of a cover whose top is one free-form
face, and a ring lies 0.48 mm beside a rod: both were a current PASS with a certified margin, and Measure said "exact": on
balls, cones, rings and free-form faces the kernel searches the closest place, and missed it. (F2) A project that fails within
its declared tolerance was a current PASS after one run with "nominal only". (F3) A lift-off's certified margin was stated for
the whole stroke; its parts touch at the start. (F4) "0,25 mm" was saved as 25 mm. A second pass: the kernel only looks for the
closest place between plain rods, too (S1); a FAIL was called none although two flat faces are too close (S2), or a part
lies in a disc (S3); ordinary lids could not be proven (S4). So the whole check runs a second time, with a referee.

The scenes are built here from numbers; the truths follow from them (test_phase17_closest.py of motioncheck-core says how).
Real runs of the pinned checker; nothing in it is simulated."""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))


def cover(hole=None):
    """100 x 40 x 5 mm; the top is one bicubic B-spline face, flat at z = 0 but for a grip 1 mm high at (30, 7.5)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt, gp_Vec

    def knots(n):
        k = n - 1
        at, many = Array1_double(1, k), Array1_int(1, k)
        for i in range(k):
            at.SetValue(i + 1, float(i))
            many.SetValue(i + 1, 4 if i in (0, k - 1) else 1)
        flat = [0.0] * 4 + [float(i) for i in range(1, k - 1)] + [float(k - 1)] * 4
        return at, many, [sum(flat[i + 1:i + 4]) / 3 for i in range(n + 1)]
    (ku, mu, gu), (kv, mv, gv) = knots(42), knots(18)
    p = Array2_gp_Pnt(1, 43, 1, 19)
    for i in range(43):
        for j in range(19):
            p.SetValue(i + 1, j + 1, gp_Pnt(2.5 * gu[i], 2.5 * gv[j], 2.25 if (i, j) == (13, 4) else 0.0))
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(Geom_BSplineSurface(p, ku, kv, mu, mv, 3, 3), 1e-7).Face(),
                                 gp_Vec(0, 0, -5)).Shape()


def box(x, y, z, dx, dy, dz):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def ball(x, y, z, r):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeSphere(gp_Pnt(x, y, z), r).Shape()


def rod(x, y, z, r, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def bar(at, along, r, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), r, h).Shape()


def rounded(x, y, z, dx, dy, dz, r):
    """A box with every edge rounded: a quarter of a cylinder along each, a piece of a ball in each corner."""
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    s, as_edge = box(x, y, z, dx, dy, dz), getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
    m, e = BRepFilletAPI_MakeFillet(s), TopExp_Explorer(s, TopAbs_EDGE)
    while e.More():
        m.Add(r, as_edge(e.Current()))
        e.Next()
    return m.Shape()


def joined(a, *more):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    for b in more:
        a = BRepAlgoAPI_Fuse(a, b).Shape()
    return a


def without(a, *more):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    for b in more:
        a = BRepAlgoAPI_Cut(a, b).Shape()
    return a


def knob(radii):
    """A turned part, one face with a sharp crest or groove every 2 mm (radius radii[i] at x = 2 i), and a bore of radius 1."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.collections import Array1_double, Array1_gp_Pnt, Array1_int
    from OCP.Geom import Geom_BSplineCurve
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    n = len(radii)
    c, at, many = Array1_gp_Pnt(1, n), Array1_double(1, n), Array1_int(1, n)
    for i, r in enumerate(radii):
        c.SetValue(i + 1, gp_Pnt(2.0 * i, r, 0))
        at.SetValue(i + 1, float(i))
        many.SetValue(i + 1, 1 + (i in (0, n - 1)))
    end = 2.0 * (n - 1)
    w, line = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(Geom_BSplineCurve(c, at, many, 1)).Edge()), [
        (end, radii[-1]), (end, 1.0), (0.0, 1.0), (0.0, radii[0])]
    for a, b in zip(line, line[1:]):
        w.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a, 0), gp_Pnt(*b, 0)).Edge())
    return BRepPrimAPI_MakeRevol(BRepBuilderAPI_MakeFace(w.Wire()).Face(), gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0))).Shape()


def ring_and_rod():
    """Radius 29, tube 2, and a rod of radius 6: 0.481856 mm apart (the kernel says 3.138197)."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeTorus
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    a, b = math.radians(70), math.radians(235)
    w = (math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a))
    return {"ring": BRepPrimAPI_MakeTorus(29.0, 2.0).Shape(), "rod": BRepPrimAPI_MakeCylinder(gp_Ax2(
        gp_Pnt(*(p - 150 * x for p, x in zip((-21, -37, 14), w))), gp_Dir(*w)), 6.0, 300.0).Shape()}


def offset_cover():
    """The cover with a top 1 mm higher, made as an offset surface: flat at z = 1 beside the grip."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.Geom import Geom_OffsetSurface
    from OCP.gp import gp_Vec
    from workbench.server import closest
    free = next(f for f, ad in closest.Boundary(cover())._faces if "BSpline" in str(ad.GetType()))
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(Geom_OffsetSurface(BRep_Tool.Surface_s(free), 1.0), 1e-7).Face(),
                                 gp_Vec(0, 0, -5)).Shape()


def overlapping_holes():
    """A plate 100 x 40 x 5 with two rectangular holes that overlap, drawn as two borders of its faces."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec

    def wire(*points):
        p = BRepBuilderAPI_MakePolygon()
        for x, y in points:
            p.Add(gp_Pnt(x, y, 0))
        p.Close()
        return p.Wire()
    f = BRepBuilderAPI_MakeFace(wire((0, 0), (100, 0), (100, 40), (0, 40)), True)
    f.Add(wire((20, 10), (20, 30), (50, 30), (50, 10)))
    f.Add(wire((40, 5), (40, 25), (70, 25), (70, 5)))
    return BRepPrimAPI_MakePrism(f.Face(), gp_Vec(0, 0, -5)).Shape()


def crossed():
    """A prism of 5 mm under z = 0 over an outline that crosses itself in (30, 20)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    p = BRepBuilderAPI_MakePolygon()
    for x, y in ((0, 0), (60, 40), (60, 0), (0, 40)):
        p.Add(gp_Pnt(x, y, 0))
    p.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(p.Wire(), True).Face(), gp_Vec(0, 0, -5)).Shape()


def through_itself(z=0.0):
    """A square bar of 4 mm in six legs, as the kernel sweeps it: the last leg runs through the first one (with z = 5 it clears it). Its
    faces are sound where they are looked at; the crossing is far from there."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_RightCorner
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.gp import gp_Pnt

    def wire(points, close=False):
        m = BRepBuilderAPI_MakePolygon()
        for p in points:
            m.Add(gp_Pnt(*p))
        if close:
            m.Close()
        return m.Wire()
    k = BRepOffsetAPI_MakePipeShell(wire([(0, 0, 0), (400, 0, 0), (400, 20, 0), (400, 20, 20), (37, 20, 20), (37, 20, z), (37, -200, z)]))
    k.SetTransitionMode(BRepBuilderAPI_RightCorner)
    k.Add(wire([(0, -2, -2), (0, 2, -2), (0, 2, 2), (0, -2, 2)], close=True), False, False)
    k.Build()
    k.MakeSolid()
    return k.Shape()


def write_step(path, parts):
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString as Text
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(Text("x"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    asm = shapes.NewShape()
    TDataStd_Name.Set_s(asm, Text("asm"))
    for name, shape in parts.items():
        part = shapes.AddShape(shape, False)
        TDataStd_Name.Set_s(part, Text(name))
        shapes.AddComponent(asm, part, TopLoc_Location())
    shapes.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    assert w.Transfer(doc, STEPControl_AsIs)
    w.Write(str(path))


GAP = '''
[[requirement]]
id = "gap"
kind = "clearance"
parts = ["{a}"]
against = ["{b}"]
min_clearance_mm = {floor}
band_mm = 0.005
basis = "by construction"
'''
MOVE = '''
[[state]]
id = "assembled"
present = "*"

[[procedure]]
id = "p"
basis = "by construction"

[[procedure.operation]]
id = "go"
state = "assembled"
kind = "move"
moving = "{a}"
direction = [0, 0, 1]
from_mm = 0.0
to_mm = 5.0
min_clearance_mm = {floor}
band_mm = 0.005
obstacles = "*"
basis = "by construction"
'''


STATE = '''
[[state]]
id = "assembled"
present = "*"

[[procedure]]
id = "p"
basis = "by construction"
'''
LIFT = '''
[seats.rest]
moving = "lid"
base = "base"
normal = [0, 0, 1]
basis = "by construction"

[[seats.rest.pair]]
name = "top"
moving_near_mm = [5, 5, 10]
base_near_mm = [5, 5, 10]
''' + STATE + '''
[[procedure.operation]]
id = "lift"
state = "assembled"
kind = "lift_off"
seat = "rest"
to_mm = 8.0
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.05
obstacles = "*"
basis = "by construction"
'''
SLIDE = '''
[guides.rail]
moving = "lid"
base = "base"
basis = "by construction"

[[guides.rail.pair]]
name = "floor"
normal = [0, 0, 1]
moving_near_mm = [20, 8, 5]
base_near_mm = [20, 8, 5]
''' + STATE + '''
[[procedure.operation]]
id = "draw"
state = "assembled"
kind = "slide"
guide = "rail"
direction = [1, 0, 0]
to_mm = 20.0
min_clearance_mm = 0.2
obstacles = "*"
basis = "by construction"
'''
INSERT = STATE + '''
[[procedure.operation]]
id = "insert"
state = "assembled"
kind = "move"
moving = "plug"
direction = [0, 0, -1]
from_mm = -15.0
to_mm = 0.0
min_clearance_mm = 0.2
stop = "base"
obstacles = "*"
basis = "by construction"
'''
REACH = '''
[datums.line]
kind = "axis"
part = "screw"
feature = "cylinder"
radius_mm = 2.75
near_mm = [30.0, 30.0, 3.0]
direction = [0, 0, -1]

[datums.head]
kind = "plane"
part = "screw"
feature = "plane"
normal = [0, 0, 1]
near_mm = [30.0, 30.0, 5.0]

[envelopes.driver]
kind = "cylinder"
diameter_mm = 6.0
length_mm = 60.0
basis = "by construction"
''' + STATE + '''
[[procedure.operation]]
id = "reach"
state = "assembled"
kind = "tool_approach"
tool = "driver"
axis = "line"
target = "head"
from_mm = -40.0
to_mm = -0.5
min_clearance_mm = 0.2
obstacles = "*"
basis = "by construction"
'''


class Runs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from workbench.server import jobs
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17v-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.runner, cls.n = jobs.JobRunner(runs_root=cls.d / "runs"), 0

    def project(self, parts, checks, name="p"):
        type(self).n += 1
        w = self.d / f"{name}{self.n}"
        (w / "results").mkdir(parents=True)
        write_step(w / "a.step", parts)
        p = w / f"{name}.toml"
        p.write_text(f'[project]\nname = "{name}"\nunits = "mm"\n\n[inputs]\na = "a.step"\n\n[parts]\n' + "".join(
            f'{k} = {{ input = "a", select = "{k}" }}\n' for k in parts) + checks)
        return p

    def run_it(self, project, **more):
        """(job, claim, evidence document) of one check."""
        from workbench.server import evidence, ownership
        from workbench.server.watch import UNTOLD
        type(self).n += 1
        out = project.parent / "results" / f"r{self.n}.json"
        while True:
            j = self.runner.submit({"kind": "project_check", "project": str(project), "out": str(out), **more})
            while j.state in ("queued", "running"):
                time.sleep(0.05)
            if UNTOLD not in (j.error_reason or ""):
                break
        t = json.loads(out.read_text())["tool"]
        c = ownership.claim(str(out), project=str(project),
                            runtime={"version": t["version"], "kernel": t["kernel"], "python": sys.executable})
        doc = evidence.load_evidence_bytes(str(out), out.read_bytes(), origin=c["origin"], proof=c["proof"])
        return j, c, doc

    def certified(self, doc):
        """Every certified value a document shows."""
        out = [f["margin"]["proved_mm"] for f in doc["findings"] if (f.get("margin") or {}).get("proved_mm") is not None]
        out += [i["margin_proved_mm"] for f in doc["findings"] for i in f.get("items") or [] if i.get("margin_proved_mm") is not None]
        return out + [iv for m in doc["motions"] for iv in m["tracks"]["certified"] if iv["kind"] == "proved_clear"] + [
            m["curve"]["bound_mm"] for m in doc["motions"] if (m.get("curve") or {}).get("bound_mm") is not None]

    # ---- F1, S1
    def test_a_pass_that_is_wrong_is_not_current(self):
        v = (0.00012, -0.0011, 1.0)
        rods = {"rod": rod(0, 0, -1800, 8, 3600), "bar": bar([a - 1550 * b / math.hypot(*v) for a, b in zip((19.01, 1.7, 300), v)], v, 10, 3100)}
        for name, parts, floor, a, b, most in (                                        # by how much the kernel misses at most
            ("gap", {"cover": cover(), "lid": box(-5, -5, 1.5, 110, 50, 3)}, 1.0, "lid", "cover", 1.0),
            ("hit", {"cover": cover(), "lid": box(-5, -5, 0.8, 110, 50, 3)}, 0.3, "lid", "cover", 1.0),
            ("ring", ring_and_rod(), 3.0, "ring", "rod", 3.138197 - 0.481856),
            ("rods", rods, 1.1, "rod", "bar", 1.119183 - 1.082243),
        ):
            with self.subTest(name):
                checks = GAP.format(a=a, b=b, floor=floor) + (MOVE.format(a=a, floor=floor) if name in ("gap", "hit") else "")
                j, c, doc = self.run_it(self.project(parts, checks, name))
                self.assertEqual(j.verdict, "PASS")                      # the pinned checker: the day it finds this, good
                self.assertEqual((c["status"], c["current"]), ("stale", False), c["reasons"])
                why = [r["message"] for r in c["reasons"] if r["code"] == "not_proven"]
                self.assertEqual(len(why), 2 if name in ("gap", "hit") else 1, c["reasons"])
                self.assertTrue(all("measured again and proven, it is a FAIL" in x for x in why), why)
                worst = c["proof"]["again"]["worst"]
                self.assertAlmostEqual(worst[0] - worst[1], most, delta=2e-6, msg=worst)
                self.assertEqual(self.certified(doc), [])
                withheld = [f["margin"]["proved_withheld"] for f in doc["findings"] if (f.get("margin") or {}).get("proved_withheld")]
                self.assertTrue(withheld and all("what the checker's kernel found was not right (" in x for x in withheld), withheld)

    def test_a_pass_of_which_a_value_is_wrong(self):
        """2.5 mm by the kernel, 1.5 mm in truth, 1 mm wanted: the PASS is proven, and its numbers are upper bounds."""
        p = self.project({"cover": cover(), "lid": box(-5, -5, 2.5, 110, 50, 3)},
                         GAP.format(a="lid", b="cover", floor=1.0) + MOVE.format(a="lid", floor=1.0))
        j, c, doc = self.run_it(p)
        self.assertEqual((j.verdict, c["status"], c["reasons"]), ("PASS", "current", []))
        self.assertEqual((c["proof"]["unproven"], c["proof"]["refuted"]), ([], []))
        self.assertEqual(c["proof"]["searched"], {"gap": ["@1:cover", "@1:lid"], "p/go": ["@1:cover", "@1:lid"]})
        self.assertEqual(self.certified(doc), [])                       # the checker's own bound still rests on what the kernel found
        gap = next(f for f in doc["findings"] if f["requirement_id"] == "gap")["margin"]
        self.assertEqual((gap["value_mm"], gap["upper_bound"], gap["searched"]), (2.5, True, True))
        for m in doc["motions"]:
            self.assertTrue(all(e["searched"] for e in m["events"] if e.get("distance_mm") is not None) and m["limiting"]["searched"])
        from workbench.server import report
        rt = {k: c["runtime"]["now"][k] for k in ("version", "kernel", "python")}
        page = Path(report.build(str(p), runtime=rt)["path"]).read_text()
        self.assertIn("≤ 2.500", page)
        self.assertIn("≤ +1.500", page)
        self.assertTrue(all("proven in the second run" in f["margin"]["proved_withheld"] for f in doc["findings"] if f.get(
            "margin", {}).get("proved_withheld")))

    def test_a_fail_is_current(self):
        """But not beside a PASS that is wrong: a result is current as a whole."""
        parts, gap = {"cover": cover(), "lid": box(-5, -5, 0.5, 110, 50, 3)}, GAP.format(a="lid", b="cover", floor=1.0)
        j, c, _ = self.run_it(self.project(parts, gap))
        self.assertEqual((j.verdict, c["status"]), ("FAIL", "current"), c["reasons"])
        parts = {**parts, "lid": box(-5, -5, 1.5, 110, 50, 3), "near": box(-5, -5, 5, 110, 50, 3)}
        j, c, _ = self.run_it(self.project(parts, gap + GAP.format(a="lid", b="near", floor=1.0).replace('"gap"', '"above"')))
        self.assertEqual((j.verdict, c["status"], [r["code"] for r in c["reasons"]]), ("FAIL", "stale", ["not_proven"]))
        self.assertIn("the PASS of gap is not proven", c["reasons"][0]["message"])

    def test_a_pair_that_was_left_out(self):
        """review rc3, W1: two cubes whose boxes stay more than the checker's reach apart are left out, and the gap of the boxes is written with 4
        decimals: 1.34566 mm became a certified 1.3457. Nothing that the finding, the motion or the page shows near the gap, or near
        the margin, is above the truth (in a text the rounding of 1.1285 less 0.12344 comes on top); and it is little below.

        How little (Phase 19): two losses add up in a text. The proven bound itself lies up to 0.00021 below the truth, and a text rounds it down in its own decimals, which
        takes off less than one step of them. The gap 1.12845 with 0.12344 required has the true margin 1.00501; 1.00491 of it is proven; "at least 1.004 mm" is shown, 0.00101
        below the truth, and 1.005 would be more than what is proven. So nothing that is shown is above the PROVEN value either, not only not above the truth."""
        from workbench.server import report

        def numbers(x):
            """(number, how much too low it may be) of a value (what the bound loses) or a text (that, and one step of its own decimals: 1.24566 may read 1.245, never 1.246)."""
            for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
                yield from numbers(v)
            if isinstance(x, (int, float)) and not isinstance(x, bool):
                yield x, 2.1e-4
            elif isinstance(x, str):
                for t in re.findall(r"(?<![\w.])\d+\.\d+", x):
                    yield float(t), 2.1e-4 + 10.0 ** -len(t.split(".")[1])
        for gap, floor in ((1.34566, 0.1), (1.34564, 0.1), (1.3457, 0.1), (1.12845, 0.12344), (1.12847, 0.12344), (123.45678, 0.1)):
            with self.subTest(gap=gap, floor=floor):
                p = self.project({"car": box(0, 0, 0, 1, 1, 1), "stop": box(1 + gap, 0, 0, 1, 1, 1)}, STATE + f'''
[[procedure.operation]]
id = "go"
state = "assembled"
kind = "move"
moving = "car"
direction = [1, 0, 0]
from_mm = -1.0
to_mm = 0.0
min_clearance_mm = {floor}
obstacles = "*"
basis = "by construction"
''', "out")
                j, c, doc = self.run_it(p)
                self.assertEqual((j.verdict, c["status"], c["reasons"]), ("PASS", "current", []))
                (m,), (f,) = doc["motions"], [f for f in doc["findings"] if f.get("motion_id")]
                self.assertEqual((m["curve"]["reason"]["code"], m["certificate"]), ("all_pairs_pruned", {"complete": True, "why": []}))
                rt = {k: c["runtime"]["now"][k] for k in ("version", "kernel", "python")}
                page = re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", Path(report.build(str(p), runtime=rt)["path"]).read_text()))
                for true, proven, shown in ((gap, m["pairs"][0]["bound_mm"], [m["pairs"][0]["bound_mm"], m["curve"]["reason"]["message"], page]),
                                            (gap - floor, f["margin"]["proved_mm"], [f["margin"]["proved_mm"], f["margin"]["margin_mm"], f["lines"], page])):
                    self.assertTrue(true - 2.1e-4 - 1e-9 <= proven <= true + 1e-9, (true, proven))
                    for part in shown:
                        near = [(x, step) for x, step in numbers([part]) if abs(x - true) < 2e-3]
                        self.assertTrue(near or part is page, part)
                        self.assertTrue(all(true - step - 1e-9 <= x <= true + 1e-9 for x, step in near), (true, near, str(part)[:200]))
                        self.assertTrue(all(x <= proven + 1e-9 for x, _step in near), (true, proven, near, str(part)[:200]))
                self.assertIn(f"{f['margin']['proved_mm']}", page)

    def test_what_is_right_is_shown_as_ever(self):
        """Where the kernel is right the second run confirms every distance, and its values stand: also certified ones."""
        for name, parts, again in (("round", {"post": rod(0, 0, 0, 3, 9), "lid": box(4, -5, 0, 5, 10, 9)}, True),
                                   ("flat", {"post": box(-3, -5, 0, 6, 10, 9), "lid": box(4, -5, 0, 5, 10, 9)}, False)):
            with self.subTest(name):
                j, c, doc = self.run_it(self.project(parts, GAP.format(a="lid", b="post", floor=0.5) + MOVE.format(a="lid", floor=0.5)))
                self.assertEqual((j.verdict, c["status"], c["reasons"]), ("PASS", "current", []))
                got = c["proof"]
                self.assertEqual((got["searched"], got["unproven"], got["refuted"], got["again"]["another_answer"]), ({}, [], [], 0))
                self.assertEqual((got["again"]["measured_again"] > 0, got["again"]["distances"] > 0), (again, True))
                log = Path(j.outputs["log"]).read_text()
                self.assertIn("The same check runs once more", log)
                self.assertRegex(log, r"second run: \d+ of \d+ distances were measured again, 0 answers of the kernel were "
                                      r"others, 0 could not be proven or replaced; verdicts that differ: 0")
                self.assertTrue(self.certified(doc))
                self.assertFalse(any((f.get("margin") or {}).get("upper_bound") for f in doc["findings"]))

    def test_when_nobody_can_say(self):
        """The process that proves it dies: not known is not proven."""
        from workbench.server import channel
        p = self.project({"cover": cover(), "lid": box(-5, -5, 2.5, 110, 50, 3)}, GAP.format(a="lid", b="cover", floor=1.0))
        with mock.patch.object(channel, "prove", side_effect=RuntimeError("the process that looked at it ended with -11")):
            _, c, doc = self.run_it(p)
        self.assertEqual(c["status"], "stale")
        self.assertIn("ended with -11", " ".join(r["message"] for r in c["reasons"]))
        self.assertEqual(self.certified(doc), [])

    def test_a_record_of_an_earlier_workbench(self):
        """It says what was searched and proven by other rules: that is not this proof."""
        from workbench.server import ownership
        old = {"searched": {"@1:cover": [6, 0]}, "unproven": [], "refuted": []}
        self.assertIn("was not measured again", ownership._unproven(old, "r.json")[0])
        self.assertEqual(ownership._unproven({**old, "searched": {}, "again": {}}, "r.json"), [])

    # ---- each kind of check, with rounded parts
    def proven(self, parts, checks):
        """A result that is a current PASS, every distance between its curved parts measured again."""
        p = self.project(parts, checks)
        j, c, doc = self.run_it(p)
        self.assertEqual((j.verdict, c["status"], c["reasons"]), ("PASS", "current", []), j.error_reason)
        self.assertGreater(c["proof"]["again"]["measured_again"], 0)
        self.assertEqual((c["proof"]["unproven"], c["proof"]["refuted"], c["proof"]["again"]["not_finished"]), ([], [], 0))
        return json.loads(Path(c["path"]).read_text())

    def on_other_parts(self, doc, parts):
        """{item: why it is not proven} of the same record, had it been made for a file with these parts instead."""
        from workbench.server import channel
        type(self).n += 1
        f = self.d / f"other{self.n}.step"
        write_step(f, parts)
        got = channel.prove(json.dumps(dict(doc, inputs=[dict(doc["inputs"][0], file=str(f), sha256=hashlib.sha256(
            f.read_bytes()).hexdigest())])).encode())
        self.assertEqual(got["refuted"], [])
        return dict(got["unproven"])

    def test_a_lift_off(self):
        """From the seat, past a peg with a round head. The corners of the lid touch the plane of the seat in points."""
        lid = without(rounded(0, 0, 10, 40, 30, 3, 1), rod(20, 15, 0, 4, 40), rod(10, 15, 9, 3, 2))    # a hole, and a pocket 1 mm deep
        base, peg, other = box(0, 0, 0, 40, 30, 10), joined(rod(20, 15, 9, 3, 5), ball(20, 15, 14, 3)), ball(60, 15, 12, 5)
        doc = self.proven({"lid": lid, "base": joined(base, peg), "other": other}, LIFT)
        for name, more, said in (("a bulge on the peg, 3.9 mm where the hole has 4", ball(20, 15, 14, 3.9), "0.1"),
                                 ("a bump under the pocket, 0.03 mm below it", ball(10, 15, 9.97, 1), "0.03"),
                                 ("a hook over the edge of the lid", ball(41.5, 15, 16, 1.4), "")):
            with self.subTest(name):
                hook = [box(39, 14, 0, 3.5, 2, 16)] if "hook" in name else []
                why = self.on_other_parts(doc, {"lid": lid, "base": joined(base, peg, more, *hook), "other": other})
                self.assertIn("it is a FAIL", why["p/lift"])
                self.assertIn(said, why["p/lift"])
        why = self.on_other_parts(doc, {"lid": lid, "base": joined(base, peg), "other": ball(44.1, 15, 16, 4)})
        self.assertIn("it is a FAIL", why["p/lift"])

    def test_ordinary_lids(self):
        """S4: a rounded lid of the size of its housing, one with a lip, one on a ledge: all of them lift off."""
        shell = without(box(0, 0, 0, 40, 30, 10), box(3, 3, 3, 34, 24, 30))
        plate = without(rounded(0, 0, 10, 40, 30, 3, 0.8), rod(20, 15, 0, 2, 40))
        lip = without(box(3.3, 3.3, 8, 33.4, 23.4, 2.1), box(5, 5, 7, 30, 20, 4))
        ledge = joined(shell, without(box(0, 0, 10, 40, 30, 4), box(1, 1, 9, 38, 28, 9)))
        for name, lid, base in (("as large as the housing", plate, shell), ("with a lip", joined(plate, lip), shell),
                                ("on a ledge", rounded(1.4, 1.4, 10, 37.2, 27.2, 3, 0.8), ledge)):
            with self.subTest(name):
                self.proven({"lid": lid, "base": base}, LIFT.replace("[5, 5, 10]", "[2.5, 15, 10]"))

    def test_guides_and_hinges(self):
        """The shipped door: contact on a cylinder and two planes, 100 degrees. A drawer on its rail, with screw holes and a round knob."""
        j, c, doc = self.run_it(self.shipped("phase10/enclosure", "enclosure"))
        self.assertEqual((j.verdict, c["status"], c["reasons"]), ("PASS", "current", []))
        self.assertGreater(c["proof"]["again"]["measured_again"], 1000)
        self.assertEqual(c["proof"]["again"]["another_answer"], 0)
        self.assertTrue(self.certified(doc))
        base = without(joined(box(0, 0, 0, 60, 30, 5), box(0, 0, 5, 60, 4, 9), box(0, 26, 5, 60, 4, 9)), rod(30, 15, -1, 2, 9), rod(50, 15, -1, 2, 9))
        drawer = joined(without(box(2, 4.5, 5, 50, 21, 8), rod(12, 15, 0, 1.5, 30)), ball(53, 15, 9, 3))
        doc = self.proven({"lid": drawer, "base": base, "other": rod(58, 15, 20, 5, 9)}, SLIDE)
        why = self.on_other_parts(doc, {"lid": drawer, "base": base, "other": rod(58, 15, 12.1, 5, 9)})                # 0.1 mm over the knob
        self.assertIn("it is a FAIL", why["p/draw"])

    def test_up_to_a_stop(self):
        """A rounded plug is lowered onto its seat, beside a ball."""
        plug, other = rounded(10, 10, 10, 10, 10, 10, 1), ball(25, 15, 24, 4.5)
        base = without(box(0, 0, 0, 40, 30, 10), ball(32, 15, 11, 4))
        doc = self.proven({"plug": plug, "base": base, "other": other}, INSERT)
        why = self.on_other_parts(doc, {"plug": joined(plug, ball(15, 15, 11, 1.1)), "base": base, "other": other})
        self.assertIn("it is a FAIL", why["p/insert"])                                                          # a bulge below its face
        why = self.on_other_parts(doc, {"plug": plug, "base": base, "other": ball(25, 15, 24, 4.9)})
        self.assertIn("it is a FAIL", why["p/insert"])

    def test_a_tool(self):
        parts = {"screw": rod(30, 30, 0, 2.75, 5), "other": ball(39.5, 30, 20, 6)}                              # 0.5 mm beside the driver
        doc = self.proven(parts, REACH)
        why = self.on_other_parts(doc, dict(parts, other=ball(39.1, 30, 20, 6)))
        self.assertIn("it is a FAIL", why["p/reach"])

    def shipped(self, folder, name):
        type(self).n += 1
        w = self.d / f"shipped{self.n}"
        shutil.copytree(APP / "examples" / folder, w)
        (w / "results").mkdir(exist_ok=True)
        return w / f"{name}.toml"

    def test_with_tolerances(self):
        """1.5 mm above the grip of the cover, 1 mm wanted. The lid may come 0.3 mm closer, or 0.6 (which the checker passes)."""
        parts, play = {"cover": cover(), "lid": box(-5, -5, 2.5, 110, 50, 3)}, (
            '\n[[tolerance]]\nid = "play"\nkind = "placement"\nparts = ["lid"]\nz_mm = {}\nbasis = "by construction"\n')
        doc = self.proven(parts, GAP.format(a="lid", b="cover", floor=1.0) + MOVE.format(a="lid", floor=1.0) + play.format(0.3))
        self.assertEqual({r["overall"] for r in doc["requirements"]}, {"PASS"})
        j, c, _ = self.run_it(self.project(parts, GAP.format(a="lid", b="cover", floor=1.0) + play.format(0.6)))
        self.assertEqual((j.verdict, c["status"]), ("PASS", "stale"))
        self.assertIn("the PASS of gap is not proven: measured again and proven, it is a FAIL", c["reasons"][0]["message"])

    # ---- the kernel's other two ways to be wrong
    def test_a_ring_that_is_larger_than_its_box(self):
        """The kernel's box of a tilted ring ends 2.7 mm below its top: a plate that cuts 1.4 mm into it is "clear by its box"."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
        from workbench.server import geometry, measure
        t, a = gp_Trsf(), math.radians(22)
        t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0.4, 0)), a)
        ring, top = BRepBuilderAPI_Transform(BRepPrimAPI_MakeTorus(100.0, 40.0).Shape(), t, True).Shape(), 100 * math.sin(a) + 40
        p = self.project({"plate": box(-200, -200, top - 1.376, 400, 400, 10), "ring": ring}, GAP.format(a="plate", b="ring", floor=0.3) + (
            MOVE.format(a="plate", floor=0.3)))
        j, c, doc = self.run_it(p)
        self.assertEqual((j.verdict, c["status"], len(c["reasons"])), ("PASS", "stale", 2), c["reasons"])
        self.assertIn("it is a FAIL", c["reasons"][0]["message"])
        self.assertEqual(self.certified(doc), [])
        m = geometry.load_model([str(p.parent / "a.step")])["model_id"]
        motion = {"kind": "translation", "translation": {"direction": [0.0, 0.0, 1.0]}, "parameter": {"unit": "mm"}}
        r = measure.probe(m, motion, ["@1:plate"], ["@1:ring"], [0.0, 1.876])                              # not left out by its box
        self.assertAlmostEqual(r["samples"][0]["distance_mm"], 0.0, places=9)
        self.assertAlmostEqual(r["samples"][1]["distance_mm"], 0.5, places=6)

    def test_a_part_is_known_by_its_box(self):
        """Lane reh, third look: the kernel's tight box of a ring ends 0.000001 mm before the ring. Made larger by that, it rounds to
        another fourth decimal now and then, and a digest over it made a check with the same distances "another"."""
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
        from workbench.server import closest, referee
        rnd = random.Random(5)
        for _ in range(3000):
            r, tube, t = round(rnd.uniform(8, 20), 1), round(rnd.uniform(1, 3), 1), gp_Trsf()
            t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*(rnd.gauss(0, 1) for _ in range(3)))), math.radians(5 * rnd.randrange(72)))
            ring, b = BRepBuilderAPI_Transform(BRepPrimAPI_MakeTorus(r, tube).Shape(), t, True).Shape(), Bnd_Box()
            BRepBndLib.AddOptimal_s(ring, b, False, False)
            lo, hi, reach = b.CornerMin(), b.CornerMax(), closest.Boundary(ring).reach
            wide = [(hi.X() - lo.X(), reach((1, 0, 0)) + reach((-1, 0, 0))), (hi.Y() - lo.Y(), reach((0, 1, 0)) + reach((0, -1, 0))),
                    (hi.Z() - lo.Z(), reach((0, 0, 1)) + reach((0, 0, -1)))]
            if any(round(x, 4) != round(max(x, y), 4) for x, y in wide):
                break
        else:
            self.skipTest("classified: the kernel's box is exact now")
        self.assertLess(max(y - x for x, y in wide), 1e-5)
        referee.hold(ring, b)
        self.assertEqual((b.CornerMin().X(), b.CornerMax().X(), b.CornerMax().Z()), (lo.X(), hi.X(), hi.Z()))
        block = BRepBuilderAPI_Transform(box(-30, -30, -tube - 7, 60, 60, 5), t, True).Shape()
        j, c, doc = self.run_it(self.project({"ring": ring, "block": block}, GAP.format(a="ring", b="block", floor=1.0)))
        self.assertEqual((j.verdict, c["status"], c["reasons"], c["proof"]["searched"]), ("PASS", "current", [], {}))
        self.assertGreater(c["proof"]["again"]["measured_again"], 0)
        margin = doc["findings"][0]["margin"]
        self.assertTrue(0.99 < margin["proved_mm"] <= 1.0 and "searched" not in margin, margin)

    def test_what_the_second_run_cannot_decide(self):
        """Lane reh, third look: a face that is an offset surface, of which nothing can be proven, was "measured again and proven", and
        the kernel had "not found the closest place". A FAIL that cannot be decided again stays, and says so."""
        from workbench.server import report
        why = "a surface of the kind OffsetSurface"
        for floor, verdict in ((0.5, "PASS"), (3.0, "FAIL")):
            with self.subTest(floor=floor):
                p = self.project({"plate": offset_cover(), "lid": box(-5, -5, 2.0, 110, 50, 3)}, GAP.format(a="lid", b="plate", floor=floor))
                j, c, doc = self.run_it(p)
                self.assertEqual((j.verdict, c["status"]), (verdict, "stale" if verdict == "PASS" else "current"), c["reasons"])
                self.assertIn(why, c["proof"]["undecided"]["gap"])
                n = c["proof"]["again"]
                self.assertEqual((n["another_answer"], n["no_answer"] > 0, n["verdicts"]), (0, True, 1))
                m = doc["findings"][0]["margin"]
                self.assertTrue(m["searched"] and "could not decide this check" in m["searched_note"] and why in m["searched_note"], m)
                text = json.dumps([c["reasons"], doc])
                self.assertNotIn("measured again and proven", text)
                self.assertNotIn("was not right", text)
                if verdict == "PASS":
                    self.assertIn("could not decide it", c["reasons"][0]["message"])
                else:
                    rt = {k: c["runtime"]["now"][k] for k in ("version", "kernel", "python")}
                    page = Path(report.build(str(p), runtime=rt)["path"]).read_text()
                    self.assertIn("Measured values that are upper bounds", page)
                    self.assertIn(why, page)

    def test_a_solid_that_is_not_valid(self):
        """Two holes that overlap, as two borders of one face: what of the plate is there depends on who counts. Neither a PASS nor a
        FAIL about it is current, once something was measured on it. (With a floor of 0.5 mm nothing is: boxes that far apart are
        right whatever is cut away.) Lane pre, fourth pass: nor about a prism over an outline that crosses itself, of which each face
        is sound; nor for a move, where the checker measures groups of faces and not the solid."""
        lid = box(-5, -5, 2.0, 110, 50, 3)
        plate = overlapping_holes()
        for name, other, why in (("overlap", plate, "the borders of a face overlap or cross"),
                                 ("overlap, with a round hole", without(plate, rod(85, 20, -9, 4, 20)), "the borders of a face overlap or cross"),
                                 ("crossed", crossed(), "its faces run through each other")):
            for checks, floor in ((GAP, 0.5), (GAP, 1.5), (GAP, 3.0), (MOVE, 1.5), (MOVE, 3.0)):
                with self.subTest(name, check="static" if checks is GAP else "move", floor=floor):
                    p = self.project({"plate": other, "lid": lid}, checks.format(a="lid", b="plate", floor=floor))
                    j, c, doc = self.run_it(p)
                    if floor == 0.5:
                        self.assertEqual((j.verdict, c["status"], c["proof"]["broken"]), ("PASS", "current", None), c["reasons"])
                        continue
                    self.assertEqual((c["status"], c["reasons"][0]["code"]), ("stale", "not_proven"), (j.verdict, c["reasons"]))
                    self.assertRegex(c["reasons"][0]["message"], rf"^a solid that was measured is not valid as the importer hands it over: plate \({why}.*\)\. .* be it a "
                                                                 r"PASS or a FAIL")
                    self.assertEqual(self.certified(doc), [])

    def test_inside_of_a_part_that_runs_through_itself(self):
        """Lane pre, fourth pass: the kernel calls the whole last leg of such a bar "outside", so a cube in the middle of it was a PASS,
        and current: at rest, and on a move along the inside of the leg."""
        cube = box(36.8, -40.2, -0.2, 0.4, 0.4, 0.4)
        for what, bar_, checks in (("at rest", through_itself(), GAP), ("on a move", through_itself(), MOVE.replace("[0, 0, 1]", "[0, -1, 0]"))):
            with self.subTest(what):
                j, c, _ = self.run_it(self.project({"plate": bar_, "lid": cube}, checks.format(a="lid", b="plate", floor=0.5)))
                self.assertEqual((j.verdict, c["status"]), ("PASS", "stale"), c["reasons"])
                self.assertEqual(c["reasons"][0]["code"], "not_proven")
        parts = {"plate": through_itself(5.0), "lid": box(36.8, -40.2, 4.8, 0.4, 0.4, 0.4)}                          # the control: legs that clear
        j, c, _ = self.run_it(self.project(parts, GAP.format(a="lid", b="plate", floor=0.5)))
        self.assertEqual((j.verdict, c["status"], c["reasons"]), ("FAIL", "current", []))

    def test_a_broken_solid_that_nobody_measures(self):
        """It is in the file and in no check: that is not this result's business."""
        parts = {"a": box(0, 0, 0, 5, 5, 5), "b": box(0, 0, 7, 5, 5, 5), "plate": overlapping_holes()}
        j, c, _ = self.run_it(self.project(parts, GAP.format(a="a", b="b", floor=1.5)))
        self.assertEqual((j.verdict, c["status"], c["proof"]["broken"]), ("PASS", "current", None), c["reasons"])

    def test_a_fail_that_is_none(self):
        """A corner 1.79 mm from a turned part, which the kernel takes for a point inside of it (test_phase17_closest.py)."""
        parts = {"lid": box(4, 6, 6, 1, 0.8, 0.8), "knob": knob([7, 5, 4, 7, 4, 7, 7])}
        j, c, _ = self.run_it(self.project(parts, GAP.format(a="lid", b="knob", floor=1.2) + MOVE.format(a="lid", floor=1.2)))
        self.assertEqual((j.verdict, c["status"], {r["code"] for r in c["reasons"]}), ("FAIL", "stale", {"not_proven"}), c["reasons"])
        self.assertIn("the FAIL of gap is none: measured again and proven, it is a PASS", c["reasons"][0]["message"])
        j, c, _ = self.run_it(self.project(parts, GAP.format(a="lid", b="knob", floor=2.0)))                       # and one that is
        self.assertEqual((j.verdict, c["status"], c["reasons"]), ("FAIL", "current", []))

    def test_a_fail_that_is_one(self):
        """S2: a block with rounded top edges stands 0.1 mm above a slab, two flat faces, 0.3 mm wanted. S3: a cube in the middle of a
        disc with a channel inside, turned by a 3-4-5 rotation. Both were called none."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
        t = gp_Trsf()
        t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(-0.48, -0.64, 0.6)), 0.9)
        disc = without(rod(0, 0, -5, 20, 10), without(rod(0, 0, -1, 15, 2), rod(0, 0, -2, 11, 4)))
        disc, cube = (BRepBuilderAPI_Transform(x, t, True).Shape() for x in (disc, box(-0.25, -0.25, -0.25, 0.5, 0.5, 0.5)))
        block = joined(box(5, 5, 0.1, 20, 20, 4), rounded(5, 5, 2.1, 20, 20, 8, 2))
        for name, parts in (("over a slab", {"lid": block, "base": box(0, 0, -5, 40, 40, 5)}), ("in a disc", {"lid": cube, "base": disc})):
            with self.subTest(name):
                j, c, _ = self.run_it(self.project(parts, GAP.format(a="lid", b="base", floor=0.3) + MOVE.format(a="lid", floor=0.3)))
                self.assertEqual((j.verdict, c["status"], c["reasons"], c["proof"]["refuted"]), ("FAIL", "current", [], []))

    # ---- the work has an end, and a cancel is not ignored
    def test_too_much_to_look_at(self):
        """What is not measured again is not proven; and what differs between the runs is named."""
        import subprocess
        doc = self.proven({"post": rod(0, 0, 0, 3, 9), "lid": box(4, -5, 0, 5, 10, 9)}, GAP.format(a="lid", b="post", floor=0.5))
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from workbench.server import prove, referee; referee.WORK = 0\n"
                "import os; out = os.dup(1); os.dup2(2, 1); got = prove.check(json.load(sys.stdin)); os.write(out, json.dumps(got).encode())")
        r = subprocess.run([sys.executable, "-B", "-c", code, str(APP)], input=json.dumps(doc), capture_output=True, text=True)
        got = json.loads(r.stdout)
        self.assertEqual((got["refuted"], got["again"]["cannot_bound"]), ([], "there was too much to measure again"), r.stderr[-400:])
        self.assertIn("could not decide it", dict(got["unproven"])["gap"])
        self.assertIn("(there was too much to measure again)", dict(got["unproven"])["gap"])
        self.assertEqual(got["searched"], {"gap": ["@1:lid", "@1:post"]})

    def test_files_that_are_not_the_ones(self):
        from workbench.server import channel
        doc = self.proven({"post": rod(0, 0, 0, 3, 9), "lid": box(4, -5, 0, 5, 10, 9)}, GAP.format(a="lid", b="post", floor=0.5))
        for what, other in (("input files", dict(doc, inputs=[dict(doc["inputs"][0], sha256="0" * 64)])),
                            ("project file", dict(doc, project=dict(doc["project"], sha256="0" * 64)))):
            with self.assertRaisesRegex(RuntimeError, f"the {what} is not what was checked"):
                channel.prove(json.dumps(other).encode())

    def test_a_cancel_while_it_is_proven(self):
        import subprocess
        from workbench.server import channel
        begun = []

        def slow(data, python=None, started=None):
            child = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True)
            begun.append(child)
            started(child)
            child.wait()
            raise RuntimeError(f"the process that looked at it ended with {child.returncode}")
        p = self.project({"cover": cover(), "lid": box(-5, -5, 2.5, 110, 50, 3)}, GAP.format(a="lid", b="cover", floor=1.0))
        out = p.parent / "results" / "x.json"
        with mock.patch.object(channel, "prove", slow):
            j = self.runner.submit({"kind": "project_check", "project": str(p), "out": str(out)})
            while not begun and j.state in ("queued", "running"):
                time.sleep(0.05)
            t0 = time.time()
            self.assertTrue(self.runner.cancel(j.id)["cancel"]["accepted"])
            while j.state in ("queued", "running"):
                time.sleep(0.05)
        self.assertLess(time.time() - t0, 60)
        self.assertEqual((j.state, j.verdict, out.exists()), ("cancelled", None, False))

    # ---- F2
    def test_nominal_only_is_not_the_verification_of_a_project_with_a_tolerance(self):
        from workbench.server import report
        p = self.project({"sled": box(0, 0, 3.4, 8, 6, 3), "slab": box(-5, -5, 0, 30, 30, 3)}, GAP.format(a="sled", b="slab", floor=0.3) + (
            '\n[[tolerance]]\nid = "play"\nkind = "placement"\nparts = ["sled"]\nz_mm = 0.2\nbasis = "by construction"\n'))
        full, c, _ = self.run_it(p)
        self.assertEqual((full.verdict, c["status"]), ("FAIL", "current"), c["reasons"])
        rt = {k: c["runtime"]["now"][k] for k in ("version", "kernel", "python")}
        first = c["path"]
        quick, c, _ = self.run_it(p, no_tolerance=True)
        self.assertEqual((quick.verdict, c["status"], [r["code"] for r in c["reasons"]]), ("PASS", "stale", ["tolerance_skipped"]))
        self.assertIn("gap", c["reasons"][0]["message"])
        self.assertEqual(report.build(str(p), runtime=rt)["claim"]["result"], first)               # the page takes the full run
        # and a project that declares none is checked as fully by either
        p = self.project({"sled": box(0, 0, 3.4, 8, 6, 3), "slab": box(-5, -5, 0, 30, 30, 3)}, GAP.format(a="sled", b="slab", floor=0.3))
        quick, c, _ = self.run_it(p, no_tolerance=True)
        self.assertEqual((quick.verdict, c["status"]), ("PASS", "current"), c["reasons"])

    # ---- F13
    def test_a_project_that_the_checker_refuses(self):
        p = self.project({"sled": box(0, 0, 3.4, 8, 6, 3), "slab": box(-5, -5, 0, 30, 30, 3)}, GAP.format(a="sled", b="slab", floor=0.3) + (
            '\n[[tolerance]]\nid = "play"\nkind = "no such kind"\nparts = ["sled"]\nz_mm = 0.2\n'))
        out = p.parent / "results" / "x.json"
        j = self.runner.submit({"kind": "project_check", "project": str(p), "out": str(out)})
        while j.state in ("queued", "running"):
            time.sleep(0.05)
        self.assertEqual(j.verdict, "ERROR")
        self.assertIn("kind must be one of", j.error_reason)


class Shown(unittest.TestCase):
    """F3, and F8 to F10 on a page: the shipped quick example."""

    def test_where_a_lift_offs_margin_holds(self):
        from workbench.server import evidence
        f = APP / "workbench" / "examples" / "quickstart" / "result.json"
        doc = evidence.load_evidence_bytes(str(f), f.read_bytes(), origin="run", proof={"searched": {}, "unproven": []})
        lift = next(x for x in doc["findings"] if x["requirement_id"] == "demo/lift_lid")
        self.assertEqual(lift["margin"]["proved_mm"], 0.299999)                         # (0.3 as recorded, with 6 decimals)
        self.assertRegex(lift["margin"]["proved_where"], r"^from 0\.5 mm on; before that .* 0\.05 mm")
        card = next(x for x in doc["findings"] if x["requirement_id"] == "demo/insert_card")
        self.assertNotIn("proved_where", card["margin"])
        self.assertEqual((lift["floor_mm"], card["floor_mm"]), (0.2, 0.2))
        # the same record, had one of its parts such a face; or were nobody able to say
        every = {x["requirement_id"]: ["@1:card"] for x in doc["findings"]}
        for proof, said in (({"searched": every, "unproven": []}, "what the checker's kernel found was not right (card)"),
                            ({"error": "it crashed"}, "it crashed")):
            d = evidence.load_evidence_bytes(str(f), f.read_bytes(), origin="run", proof=proof)
            for x in d["findings"]:
                if x.get("margin"):
                    self.assertIsNone(x["margin"].get("proved_mm"))
                    if x["margin"].get("proved_withheld"):
                        self.assertIn(said, x["margin"]["proved_withheld"])

    def test_the_same_bytes_as_the_core(self):
        """closest.py is one file in two products."""
        here = (APP / "workbench" / "server" / "closest.py").read_bytes()
        core = APP.parents[1] / "core" / "mccore" / "closest.py"
        if not core.exists():
            self.skipTest("classified: the core's sources are not beside this app (a release)")
        self.assertEqual(hashlib.sha256(core.read_bytes()).hexdigest(), hashlib.sha256(here).hexdigest())

    def test_both_belong_to_the_checker(self):
        from workbench.server import checker
        self.assertLessEqual({f"workbench/server/{k}.py" for k in ("prove", "referee", "closest")}, set(checker.files()))


class Measured(unittest.TestCase):
    """Measure and the sampled probe find what the kernel's search misses."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import geometry
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17x-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        write_step(cls.d / "a.step", {"cover": cover(), "lid": box(-5, -5, 1.5, 110, 50, 3), "bar": box(-30, 0, 1.4, 4, 40, 3)})
        cls.model = geometry.load_model([str(cls.d / "a.step")])["model_id"]

    def test_a_distance(self):
        from workbench.server import measure, poses
        a, b = {"solid": "@1:lid"}, {"solid": "@1:cover"}
        m = measure.distance(self.model, a, b)
        self.assertAlmostEqual(m["distance_mm"], 0.5, places=6)
        self.assertEqual((m["exact"], "at_least_mm" in m), (True, False))
        m = measure.distance(self.model, a, b, {"@1:lid": poses.translation_vector([0, 0, -0.7])})
        self.assertEqual((m["distance_mm"], m["contact"]), (0.0, "interpenetrating"), m)
        turned = poses.rotation([30, 7.5, 0], [0, 0, 1], 90)                                    # both, about the grip: nothing changes
        m = measure.distance(self.model, a, b, {"@1:lid": turned, "@1:cover": turned})
        self.assertAlmostEqual(m["distance_mm"], 0.5, places=6)

    def test_a_solid_that_is_not_valid(self):
        """Lane reh, fourth look: of a broken lid Measure said that the proof was not finished, or "Exact B-rep distance"."""
        from workbench.server import geometry, measure
        write_step(self.d / "broken.step", {"plate": overlapping_holes(), "lid": box(-5, -5, 2.0, 110, 50, 3), "low": box(-5, -5, -1, 110, 50, 3)})
        model = geometry.load_model([str(self.d / "broken.step")])["model_id"]
        for other in ("lid", "low"):                                                                      # beside it, and through it
            for a, b in (({"solid": f"@1:{other}"}, {"solid": "@1:plate"}), ({"solid": "@1:plate", "face_index": 1}, {"solid": f"@1:{other}"})):
                with self.subTest(other, face="face_index" in a):
                    m = measure.distance(model, a, b)
                    self.assertFalse(m["exact"])
                    self.assertRegex(m["note"], r"^plate is not a valid solid as the importer hands it over \(the borders of a face overlap")

    def test_inside_of_a_part_that_runs_through_itself(self):
        """Lane pre, fourth pass: the kernel calls the last leg of such a bar "outside". Measure said "0.8 mm, exact" for a cube in it."""
        from workbench.server import geometry, measure
        parts = {"bar": through_itself(), "in_it": box(36.8, -40.2, -0.2, 0.4, 0.4, 0.4), "beside": box(40.5, -40.2, -0.2, 0.4, 0.4, 0.4)}
        write_step(self.d / "bar.step", parts)
        model = geometry.load_model([str(self.d / "bar.step")])["model_id"]
        for other, mm in (("in_it", 0.0), ("beside", 1.5)):
            for a, b in (("bar", other), (other, "bar")):
                with self.subTest(a=a, b=b):
                    m = measure.distance(model, {"solid": f"@1:{a}"}, {"solid": f"@1:{b}"})
                    self.assertAlmostEqual(m["distance_mm"], mm, 6)
                    self.assertTrue(m["exact"], m)
                    if not mm:                                                 # (the kernel's common volume of the two is 0)
                        self.assertEqual((m["contact"], m["inner_solution"]), ("interpenetrating", True), m["note"])
                        self.assertNotIn("touch", m["note"])

    def test_a_proof_that_ends_early_is_not_exact(self):
        from workbench.server import closest, measure
        whole = closest.Search.closest

        for proven, text in ((0.41, "0.41"), (0.41000067, "0.41"), (0.1234567, "0.123456")):          # rounded down, never up
            def short(self, *a, _p=proven, **k):
                return dict(whole(self, *a, **k), complete=False, proven_mm=_p)
            with mock.patch.object(closest.Search, "closest", short):
                m = measure.distance(self.model, {"solid": "@1:lid"}, {"solid": "@1:cover"})
            self.assertEqual((m["exact"], m["at_least_mm"]), (False, proven))
            self.assertIn(f"no two are closer than {text} mm", m["note"])

    def test_inside_and_beside(self):
        """The kernel says 0 for a box 1.79 mm beside a knob; one in its wall is inside; one in its bore is not."""
        from workbench.server import geometry, measure, poses
        write_step(self.d / "k.step", {"knob": knob([7, 5, 4, 7, 4, 7, 7]), "lid": box(4, 6, 6, 1, 0.8, 0.8)})
        k = geometry.load_model([str(self.d / "k.step")])["model_id"]
        for down, truth, contact in ((0.0, math.sqrt(1 + (6 * math.sqrt(2) - 7) ** 2), None), (4.5, 0.0, "interpenetrating"),
                                     (6.4, 1 - 0.4 * math.sqrt(2), None)):
            m = measure.distance(k, {"solid": "@1:lid"}, {"solid": "@1:knob"}, {"@1:lid": poses.translation_vector([0, -down, -down])})
            self.assertAlmostEqual(m["distance_mm"], truth, places=6, msg=down)
            self.assertEqual((m.get("contact"), m["exact"]), (contact, True), m)

    def test_samples_along_a_motion(self):
        from workbench.server import measure
        motion = {"kind": "translation", "translation": {"direction": [1.0, 0.0, 0.0]}, "parameter": {"unit": "mm"}}
        r = measure.probe(self.model, motion, ["@1:bar"], ["@1:cover"], [0.0, 58.0, 90.0])
        self.assertAlmostEqual(r["samples"][1]["distance_mm"], 0.4, places=6)                            # over the grip
        self.assertAlmostEqual(r["samples"][2]["distance_mm"], 1.4, places=4)
        self.assertIsNone(r["truncated"])


class Plain(unittest.TestCase):
    """Two solids with nothing curved: the kernel's distance stands, and its word that one lies inside the other is counted."""

    def ask(self, a, b):
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from workbench.server import closest, referee
        k = BRepExtrema_DistShapeShape(a, b)
        return k, referee.plain(k, closest.boundary(a), closest.boundary(b))

    def test_a_part_that_runs_through_itself(self):
        cube = box(36.8, -40.2, -0.2, 0.4, 0.4, 0.4)
        for a, b in ((through_itself(), cube), (cube, through_itself())):
            k, mine = self.ask(a, b)
            self.assertGreater(k.Value(), 1.0)                                                            # what the kernel says
            self.assertEqual((mine[0], mine[3]), (0.0, True))
        k, mine = self.ask(through_itself(), box(40.5, -40.2, -0.2, 0.4, 0.4, 0.4))
        self.assertEqual((round(k.Value(), 6), mine), (1.5, None))

    def test_solids_that_are_sound(self):
        """Beside each other, touching, overlapping (corners inside or not), one in the other, in a pocket, in a closed void; turned
        and far away; also groups of faces, which hold nothing: the kernel's answer stands."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
        from workbench.server import closest
        block = box(0, 0, 0, 20, 20, 20)
        cup, hollow = without(block, box(5, 5, 5, 10, 10, 30)), without(block, box(5, 5, 5, 10, 10, 10))
        rnd = random.Random(171)
        cases = {"beside": (block, box(21, 3, 3, 4, 4, 4), 1.0), "touching": (block, box(20, 3, 3, 4, 4, 4), 0.0),
                 "a corner in it": (block, box(18, 18, 18, 9, 9, 9), 0.0), "across": (box(-9, 8, 8, 40, 4, 4), box(8, -9, 8, 4, 40, 4), 0.0),
                 "in it": (block, box(8, 8, 8, 4, 4, 4), 0.0), "in it, close": (block, box(8, 8, 15.9, 4, 4, 4), 0.0),
                 "in a cup": (cup, box(7, 7, 7, 4, 4, 4), 2.0), "in a void": (hollow, box(7, 7, 7, 4, 4, 4), 2.0),
                 "faces only": (closest.skin(block), box(8, 8, 8, 4, 4, 4), 8.0)}
        for name, (a, b, mm) in cases.items():
            for turn in (0, 30, 77.7):
                t, r = gp_Trsf(), gp_Trsf()
                r.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(rnd.random(), rnd.random(), 1)), math.radians(turn))
                t.SetTranslation(gp_Vec(turn * 9, -turn, 3))
                x, y = (BRepBuilderAPI_Transform(s, t.Multiplied(r), True).Shape() for s in (a, b))
                for p, q in ((x, y), (y, x)):
                    with self.subTest(name, turn=turn):
                        k, mine = self.ask(p, q)
                        self.assertIsNone(mine)
                        self.assertAlmostEqual(k.Value(), mm, 6)

    def test_what_the_kernel_does_not_ask(self):
        """A solid of which each corner is less than 0.001 mm deep in another, or one inside a part of several solids: they share
        points all the same."""
        block = box(0, 0, 0, 20, 20, 20)
        k, mine = self.ask(block, box(0.0005, 0.0005, 0.0005, 19.999, 19.999, 19.999))
        self.assertAlmostEqual(k.Value(), 0.0005, 7)
        self.assertEqual((mine[0], mine[3]), (0.0, True))
        k, mine = self.ask(joined(block, box(40, 0, 0, 5, 5, 5)), box(8, 8, 8, 4, 4, 4))
        self.assertAlmostEqual(k.Value(), 8.0, 6)
        self.assertEqual((mine[0], mine[3]), (0.0, True))


class Refuted(unittest.TestCase):
    """If the search is wrong itself (here it leaves out every corner, as it did by rounding: C49), the kernel names the corner: two
    real points that are closer than what was proven. Then nothing is proven."""

    @classmethod
    def setUpClass(cls):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
        from workbench.server import closest
        cls.closest, s = closest, box(-10, -8, -5, 20, 16, 10)
        for axis, angle in (((1, 0, 0), 60), ((0, 1, 0), 35)):
            t = gp_Trsf()
            t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*axis)), math.radians(angle))
            s = BRepBuilderAPI_Transform(s, t, True).Shape()
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(0, 0, 2.0 - min(p[2] for p in closest.corners(s, 8)[0])))
        cls.block, cls.plate = BRepBuilderAPI_Transform(s, t, True).Shape(), without(box(-40, -30, -6, 80, 60, 6), rod(-30, -20, -9, 3, 20))
        may = closest._may_be_closest
        cls.no_corners = mock.patch.object(closest, "_may_be_closest", lambda pairs, u, apart=False: may(pairs, u, apart) & (
            pairs.gx.dim[pairs.ix] > 0) & (pairs.gy.dim[pairs.iy] > 0))

    def test_measure(self):
        from workbench.server import measure
        x, y = (self.closest.Boundary(s) for s in (self.block, self.plate))
        self.assertEqual(measure.closest_distance(self.block, self.plate, x, y)[5], None)
        with self.no_corners:
            self.assertGreater(self.closest.Search(x, y).closest(0, 0)["proven_mm"], 3.5)
            d, *_, least = measure.closest_distance(self.block, self.plate, x, y)
            self.assertAlmostEqual(d, 2.0, places=6)
            self.assertEqual(least, 0.0)

    def test_the_second_run(self):
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from workbench.server import referee
        x, y, k = *(self.closest.Boundary(s) for s in (self.block, self.plate)), BRepExtrema_DistShapeShape(self.block, self.plate)
        self.addCleanup(setattr, referee, "said", referee.said)
        referee.said = referee.Said()
        with mock.patch.object(self.closest.Search, "keeps", lambda *a: False):                    # the kernel's word is not taken
            d, *_ = referee.judged(k, x, y, k.Value())
            self.assertAlmostEqual(d, 2.0, places=6)
            self.assertIsNone(referee.said.unknown)
            with self.no_corners:
                self.assertEqual(referee.judged(k, x, y, k.Value()), (None, None, None, False))
                self.assertEqual(referee.said.unknown, self.closest.CLASH)


class Typed(unittest.TestCase):
    def test_a_comma_is_never_guessed(self):
        from workbench.server import units
        for text in ("0,25 mm", "0,5", "1,234.5", "12,5 deg", "1,250 mm"):
            for f in (units.length_mm, units.angle_deg, lambda t: units.convert("number", t)):
                with self.assertRaisesRegex(units.UnitError, "decimal point"):
                    f(text)
        self.assertEqual(units.length_mm("0.25 mm")[0], 0.25)


if __name__ == "__main__":
    unittest.main()
