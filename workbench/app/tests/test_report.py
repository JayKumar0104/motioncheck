"""Engineering report: sections computed from geometry, and the page.

Sections on small synthetic solids (build123d boxes and cylinders): a motion pair, a static pair, a
hole, a rotated + translated scenario pose, errors. The page on a recorded synthetic result
and on one with sections, checked with tests/fixtures/rigs/self_grade.py plus direct checks.
    bin/py -m unittest tests.test_report
"""
import copy
import json
import math
import os
import re
import sys
import unittest
from types import SimpleNamespace

import build123d as bd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "fixtures", "rigs"))

from motioncheck import project_report as R  # noqa: E402
from motioncheck import sections as S  # noqa: E402
from motioncheck.project_types import (HolesContext, MotionContext, ResolvedTolerance,  # noqa: E402
                                       ToleranceDef)
from motioncheck.step_loader import Leaf  # noqa: E402
from self_grade import grade, parse, resolve  # noqa: E402

RESULT = os.path.join(ROOT, "workbench", "tests", "fixtures", "results", "usb_board.json")      # a synthetic plug, panel and board


def box(x0, x1, y0, y1, z0, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0))).wrapped


def leaf(name, shape, slot=1):
    return Leaf(path=name, label=name, ancestors=(), shape=shape, slot=slot, file="synthetic", node=name)


def area(loop):
    return abs(0.5 * sum(loop[i - 1][0] * loop[i][1] - loop[i][0] * loop[i - 1][1] for i in range(len(loop))))


def bounds(loop):
    us, vs = [q[0] for q in loop], [q[1] for q in loop]
    return min(us), min(vs), max(us), max(vs)


def motion_ctx(movers, obstacles, tols=(), start=0.0, kind="insertion"):
    return MotionContext(requirement_id="r", kind=kind, asm=SimpleNamespace(leaves=movers + obstacles), band=0.005,
                         tolerances=list(tols), budget=None, nominal_items=[],
                         rule=SimpleNamespace(direction=(0.0, 1.0, 0.0), start=start, travel=40.0),
                         movers=movers, obstacles=obstacles, min_clearance=0.25)


def static_ctx(A, B, tols=()):
    return MotionContext(requirement_id="s", kind="clearance", asm=SimpleNamespace(leaves=A + B), band=0.005,
                         tolerances=list(tols), budget=None, nominal_items=[], movers=A, obstacles=B, min_clearance=1.0)


def pair_item(m, o, status="PASS", where=None, margin=0.25, req=0.25):
    return {"key": f"@1:{m} | @1:{o}", "kind": "pair", "label": f"{m} / {o}", "parts": [f"@1:{m}", f"@1:{o}"],
            "status": status, "value_mm": None if margin is None else margin + req, "requirement_mm": req,
            "margin_mm": margin, "margin_proved_mm": margin, "margin_kind": "evaluated", "where": where, "correction": None}


# ---------------------------------------------------------------- sections

class MotionSection(unittest.TestCase):
    """Mover 10 x 10 x 10 moving +Y past a wall 0.5 mm to its side."""

    @classmethod
    def setUpClass(cls):
        cls.m = leaf("mover", box(0, 10, -30, -20, 0, 10))
        cls.o = leaf("wall", box(10.5, 20, -5, 5, 0, 10))
        it = pair_item("mover", "wall", where={"xyz_mm": [10.5, 0.0, 5.0], "mover_xyz_mm": [10.0, 0.0, 5.0],
                                               "plane": "Y = 0.00", "at_stroke_mm": 25.0})
        cls.req = {"id": "push", "items": [it], "margin": {"item": it["key"], "margin_mm": 0.25}, "tolerance": None,
                   "result": {}}
        cls.secs = S.compute(cls.req, motion_ctx([cls.m], [cls.o], start=0.0))

    def test_one_limiting_section(self):
        self.assertEqual([s["role"] for s in self.secs], ["nominal_limiting"])
        s = self.secs[0]
        self.assertNotIn("error", s)
        self.assertEqual(s["id"], "push/nominal_limiting")
        self.assertEqual(s["item"], "@1:mover | @1:wall")

    def test_plane_axes(self):
        p = self.secs[0]["plane"]
        self.assertEqual(p["normal"], [0.0, 1.0, 0.0])
        self.assertEqual((p["u_axis"], p["v_axis"]), ([1.0, 0.0, 0.0], [0.0, 0.0, 1.0]))
        self.assertTrue(re.fullmatch(r"Y = -?\d+\.\d\d", p["label"]), p["label"])
        self.assertTrue(-5.0 <= p["origin_mm"][1] <= 5.0)

    def test_pose_points_gap(self):
        s = self.secs[0]
        self.assertEqual(s["pose"], {"stroke_mm": 25.0, "travel_mm": 25.0, "scenario": None})
        self.assertAlmostEqual(s["gap_mm"], 0.5, places=6)
        self.assertAlmostEqual(s["margin_mm"], 0.25, places=6)
        self.assertEqual(s["profile_mm"], 0.0)
        self.assertAlmostEqual(s["points"]["mover_uv"][0], 10.0, places=6)
        self.assertAlmostEqual(s["points"]["obstacle_uv"][0], 10.5, places=6)
        mu, ou = s["points"]["mover_uv"], s["points"]["obstacle_uv"]
        w = s["window_mm"]
        self.assertAlmostEqual(w[0], min(mu[0], ou[0]) - 10, places=3)
        self.assertAlmostEqual(w[3], max(mu[1], ou[1]) + 10, places=3)

    def test_loops(self):
        s = self.secs[0]
        self.assertEqual(len(s["mover"]["loops"]), 1)
        self.assertEqual(len(s["obstacle"]["loops"]), 1)
        self.assertAlmostEqual(area(s["mover"]["loops"][0]), 100.0, places=3)        # 10 x 10, inside the window
        lo = bounds(s["obstacle"]["loops"][0])
        self.assertAlmostEqual(lo[0], 10.5, places=4)
        self.assertLessEqual(lo[2], s["window_mm"][2] + 1e-9)                         # clipped to the window
        for lp in s["mover"]["loops"] + s["obstacle"]["loops"]:
            for u, v in lp:
                self.assertTrue(s["window_mm"][0] - 1e-9 <= u <= s["window_mm"][2] + 1e-9)
                self.assertTrue(s["window_mm"][1] - 1e-9 <= v <= s["window_mm"][3] + 1e-9)

    def test_failure_at_first_violating_pose(self):
        """A FAIL pair is drawn at the start of its first violation stretch (travel s_from - start)."""
        it = pair_item("mover", "wall", status="FAIL", margin=-0.5,
                       where={"xyz_mm": [10.5, 0.0, 5.0], "mover_xyz_mm": [10.0, 0.0, 5.0], "at_stroke_mm": 30.0})
        req = {"id": "push", "items": [it], "margin": {"item": it["key"], "margin_mm": -0.5}, "tolerance": None,
               "result": {"stroke": {"start_travel_mm": -5.0},
                          "pairs": [{"moving": "mover", "obstacle": "wall", "violations": [{"s_from": 18.0}, {"s_from": 21.0}]}]}}
        secs = S.compute(req, motion_ctx([self.m], [self.o], start=-5.0))
        self.assertEqual([s["role"] for s in secs], ["nominal_limiting", "nominal_failure"])
        self.assertEqual(secs[1]["pose"]["stroke_mm"], 23.0)
        self.assertEqual(secs[1]["pose"]["travel_mm"], 18.0)
        self.assertEqual(secs[0]["pose"]["stroke_mm"], 30.0)


class StaticAndHole(unittest.TestCase):
    def test_static_plane_least_aligned_axis(self):
        A, B = leaf("a", box(0, 10, 0, 10, 0, 10)), leaf("b", box(11, 20, 12, 20, 0, 10))
        it = pair_item("a", "b", where={"xyz_mm": [11.0, 12.0, 5.0], "mover_xyz_mm": [10.0, 10.0, 5.0]},
                       margin=math.sqrt(5) - 1.0, req=1.0)
        req = {"id": "s", "items": [it], "margin": {"item": it["key"]}, "tolerance": None, "result": {}}
        s = S.compute(req, static_ctx([A], [B]))[0]
        self.assertNotIn("error", s)
        self.assertEqual(s["plane"]["normal"], [0.0, 0.0, 1.0])            # vector (1, 2, 0): Z is least aligned
        self.assertEqual((s["plane"]["u_axis"], s["plane"]["v_axis"]), ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]))
        self.assertAlmostEqual(s["gap_mm"], math.sqrt(5), places=6)
        self.assertEqual(s["points"]["mover_uv"], [10.0, 10.0])
        self.assertEqual(s["points"]["obstacle_uv"], [11.0, 12.0])
        self.assertEqual(s["pose"]["stroke_mm"], None)
        self.assertAlmostEqual(area(s["mover"]["loops"][0]), 100.0, places=3)

    def test_hole_section(self):
        board = bd.Box(20, 20, 1.6, align=(bd.Align.MIN,) * 3).moved(bd.Location((0, 0, 9)))
        board = board - bd.Cylinder(1.6, 5).moved(bd.Location((5, 5, 9)))
        screw = bd.Cylinder(1.5, 9, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(bd.Location((5, 5, 3)))
        B, P = leaf("board", board.wrapped), leaf("screw", screw.wrapped)
        it = {"key": "hole:H1", "kind": "hole", "label": "H1", "parts": ["@1:board", "@1:screw"], "status": "PASS",
              "value_mm": 0.1, "requirement_mm": 0.05, "margin_mm": 0.05, "margin_proved_mm": 0.05,
              "where": {"xyz_mm": [5.0, 5.0, 9.0], "plane": "Z = 9.00"}}
        req = {"id": "mounts", "items": [it], "margin": {"item": "hole:H1", "margin_mm": 0.05}, "tolerance": None,
               "result": {"holes": [{"name": "H1", "board_hole": {"axis": [0, 0, 1], "thickness_mm": 1.6},
                                     "partner": {"axis_point_at_seat_xyz": [5.0, 5.0, 9.0]}}]}}
        ctx = HolesContext(requirement_id="mounts", asm=SimpleNamespace(leaves=[B, P]), rule=None, board=[B],
                           mounts=[P], nominal_result=req["result"], nominal_items=[it], tolerances=[], band=0.005)
        s = S.compute(req, ctx)[0]
        self.assertNotIn("error", s)
        self.assertEqual(s["plane"]["label"], "Z = 9.00")
        self.assertEqual(s["points"], {"mover_uv": [5.0, 5.0], "obstacle_uv": [5.0, 5.0]})
        self.assertEqual(s["window_mm"], [-5.0, -5.0, 15.0, 15.0])
        self.assertEqual(len(s["obstacle"]["loops"]), 2)                    # board outline (clipped) + the hole
        self.assertEqual(len(s["mover"]["loops"]), 1)                       # the screw
        self.assertEqual((s["gap_mm"], s["requirement_mm"], s["margin_mm"]), (0.1, 0.05, 0.05))
        circle = s["mover"]["loops"][0]
        radii = [math.dist(q, (5.0, 5.0)) for q in circle]
        self.assertLess(max(abs(r - 1.5) for r in radii), 1e-4)            # vertices on the circle
        chord = max(math.dist(circle[i - 1], circle[i]) for i in range(len(circle)))
        self.assertLessEqual(1.5 - math.sqrt(1.5 ** 2 - (chord / 2) ** 2), 0.01 + 1e-6)   # chordal error
        self.assertAlmostEqual(area(circle), math.pi * 1.5 ** 2, delta=0.06)
        outer = max(s["obstacle"]["loops"], key=area)
        self.assertEqual(tuple(round(x, 4) for x in bounds(outer)), (0.0, 0.0, 15.0, 15.0))


class ScenarioPose(unittest.TestCase):
    """Rotations first, about the datum fixed in the nominal frame, then translations (SPEC 2.2)."""

    def setUp(self):
        self.A = leaf("a", box(0, 10, 0, 10, 0, 10))
        self.B = leaf("b", box(20, 24, 4, 6, 0, 10))
        rot = ToleranceDef(id="skew", kind="rotation", parts=["b"], datum_point=(20.0, 5.0, 0.0),
                           datum_axis=(0.0, 0.0, 2.0), angle_deg=(-90.0, 90.0), basis="demo")
        pos = ToleranceDef(id="pos", kind="placement", parts=["b"], box=((-6, 6), (0, 0), (0, 0)), basis="demo")
        prof = ToleranceDef(id="prof", kind="profile", parts=["b"], t=0.1, basis="demo")
        self.tols = [ResolvedTolerance(defn=d, leaf_ids={id(self.B)}) for d in (rot, pos, prof)]

    def test_rotated_then_translated(self):
        sc = {"skew": {"angle_deg": 90.0}, "pos": {"x_mm": -5.5, "y_mm": 0.0, "z_mm": 0.0}, "prof": {"offset_mm": 0.1}}
        it = pair_item("a", "b", where={"xyz_mm": [20.0, 5.0, 5.0], "mover_xyz_mm": [10.0, 5.0, 5.0]}, margin=9.0, req=1.0)
        req = {"id": "s", "items": [it], "margin": {"item": it["key"]}, "result": {},
               "tolerance": {"verdict": "PASS", "worst_evaluated": {"margin_mm": 2.4, "item": it["key"], "scenario": sc,
                                                                    "at_stroke_mm": None}}}
        secs = S.compute(req, static_ctx([self.A], [self.B], self.tols))
        s = next(x for x in secs if x["role"] == "tolerance_worst")
        self.assertNotIn("error", s)
        # B rotated 90 deg about (20, 5): x 19..21, y 5..9; then x - 5.5: x 13.5..15.5 -> gap 3.5
        # (translating first and rotating about the fixed datum would give x 19..21, gap 9)
        self.assertAlmostEqual(s["gap_mm"], 3.5, places=6)
        self.assertAlmostEqual(s["profile_mm"], 0.1)
        self.assertAlmostEqual(s["margin_mm"], 3.5 - 0.1 - 1.0, places=6)
        self.assertEqual(s["pose"]["scenario"], sc)
        self.assertEqual(s["plane"]["normal"], [0.0, 1.0, 0.0])          # vector along X: Y and Z tie, Y first
        self.assertTrue(5.0 - 1e-6 <= s["points_xyz_mm"]["obstacle"][1] <= 9.0 + 1e-6)
        lo = bounds(s["obstacle"]["loops"][0])
        self.assertAlmostEqual(lo[0], 13.5, places=4)
        self.assertAlmostEqual(lo[2], 15.5, places=4)

    def test_mover_rotates_in_drawn_pose_then_strokes(self):
        rt = ResolvedTolerance(defn=self.tols[0].defn, leaf_ids={id(self.A)})
        ctx = motion_ctx([self.A], [self.B], [rt], start=-10.0)
        t = S.pose_trsf(self.A, {"skew": {"angle_deg": 90.0}}, ctx, travel=3.0, direction=(0.0, 1.0, 0.0))
        p = S._apply(t, (24.0, 5.0, 0.0))                                 # rotated to (20, 9, 0), then +3 Y
        self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(p, (20.0, 12.0, 0.0))), p)

    def test_errors_never_raise(self):
        it = pair_item("a", "nope", where={"xyz_mm": [0, 0, 0], "mover_xyz_mm": [0, 0, 0]})
        req = {"id": "s", "items": [it], "margin": {"item": it["key"]}, "tolerance": None}
        secs = S.compute(req, static_ctx([self.A], [self.B]))
        self.assertEqual(len(secs), 1)
        self.assertIn("error", secs[0])
        self.assertEqual(secs[0]["mover"]["loops"], [])
        self.assertEqual(S.compute(req, None)[0]["obstacle"]["loops"], [])
        self.assertIn("error", S.compute(None, None)[0])


class ChainAndClip(unittest.TestCase):
    def test_chain_joins_reversed_pieces(self):
        polys = [[(0, 0), (1, 0)], [(1, 1), (1, 0)], [(1, 1), (0, 1)], [(0, 0), (0, 1)]]
        loops, open_n = S.chain(polys)
        self.assertEqual((len(loops), open_n), (1, 0))
        self.assertEqual(len(loops[0]), 4)

    def test_clip(self):
        out = S.clip_polygon([(-5, -5), (5, -5), (5, 5), (-5, 5)], [0, 0, 10, 10])
        self.assertAlmostEqual(area(out), 25.0)


# ---------------------------------------------------------------- the page

def blocks(page):
    out = {}
    for n in parse(page).walk():
        if "data-mc-block" in n.attrs:
            out.setdefault(n.ancestor_attr("data-mc-requirement"), []).append(n.attrs["data-mc-block"])
    return out


def load():
    with open(RESULT) as fh:
        return json.load(fh)


def assert_offline(tc, page):
    tc.assertTrue(page.startswith("<!DOCTYPE html>"))
    tc.assertNotIn("<script", page.lower())
    tc.assertIsNone(re.search(r"https?://|url\(|@import|(src|href)\s*=", page.lower()))


class ProjectPage(unittest.TestCase):
    """The page of a project result: every figure on it is a field of the JSON, printed by one rule, and nothing is fetched."""

    @classmethod
    def setUpClass(cls):
        cls.res = load()
        cls.page = R.render_project(cls.res)

    def test_self_grade_clean(self):
        self.assertEqual(grade(self.res, self.page), [])
        assert_offline(self, self.page)

    def test_blocks(self):
        b = blocks(self.page)
        self.assertEqual({k: v[:2] for k, v in b.items() if k}, {r["id"]: ["verdicts", "limiting"] for r in self.res["requirements"]})

    def test_fields_match_json(self):
        import html as H
        spans = re.findall(r'<span data-mc-field="([^"]+)" data-mc-value="([^"]*)">([^<]*)</span>', self.page)
        self.assertGreater(len(spans), 60)
        for path, raw, _text in spans:
            self.assertEqual(json.loads(H.unescape(raw)), resolve(self.res, H.unescape(path)), path)

    def test_text(self):
        self.assertIn("usb (usb_mating): nominal PASS", R.format_project_text(self.res, brief=True))


class SectionFigures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = load()
        MotionSection.setUpClass()
        for q in cls.res["requirements"][1:]:
            q["sections"] = []                                # only the sections made here
        req = cls.res["requirements"][0]
        req["sections"] = MotionSection.secs + [dict(MotionSection.secs[0], id="usb/x", error="RuntimeError: test",
                                                     mover={"part": "m", "loops": []}, obstacle={"part": "o", "loops": []},
                                                     points=None, window_mm=None)]
        cls.page = R.render_project(cls.res)

    def test_grade_and_figures(self):
        self.assertEqual(grade(self.res, self.page), [])
        figs = re.findall(r'<figure class="blk" data-mc-block="section" data-mc-section="([^"]+)">(.*?)</figure>', self.page, re.S)
        self.assertEqual([f[0] for f in figs], ["push/nominal_limiting", "usb/x"])
        body = figs[0][1]
        s = MotionSection.secs[0]
        self.assertEqual(body.count('data-mc-part="mover"'), len(s["mover"]["loops"]))
        self.assertEqual(body.count('data-mc-part="obstacle"'), len(s["obstacle"]["loops"]))
        cx = re.search(r'<circle data-mc-point="mover"[^>]*cx="([^"]+)" cy="([^"]+)"', body)
        self.assertEqual((float(cx.group(1)), float(cx.group(2))), (s["points"]["mover_uv"][0], -s["points"]["mover_uv"][1]))
        vb = [float(x) for x in re.search(r'viewBox="([^"]+)"', body).group(1).split()]
        w = s["window_mm"]
        self.assertEqual(vb, [w[0], -w[3], w[2] - w[0], w[3] - w[1]])
        self.assertIn('data-mc-field="requirements[usb].sections[0].plane.label"', body)
        self.assertIn('data-mc-field="requirements[usb].sections[0].pose.stroke_mm"', body)
        self.assertNotIn("<polygon", figs[1][1])
        self.assertIn("RuntimeError: test", figs[1][1])

    def test_fmt(self):
        self.assertEqual(R.fmt_field("requirements[x].tolerance.worst_evaluated.margin_mm", 0.275), "+0.275")
        self.assertEqual(R.fmt_field("requirements[x].sections[0].gap_mm", 0.4419), "0.442")
        self.assertEqual(R.fmt_field("requirements[x].verdict", "INCONCLUSIVE"), "INCONCLUSIVE")
        self.assertEqual(R.fmt_field("comparison.requirements[0].margin.nominal.delta", 0.09), "+0.090")


class EndToEnd(unittest.TestCase):
    """project.py calls sections.compute(); the synthetic USB + PCB project gets sections and a clean page."""

    def test_project_sections(self):
        import tempfile
        sys.path.insert(0, os.path.join(ROOT, "tests", "usb_fixtures"))
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        from make_usb_case import make_case
        import test_project as TP
        from motioncheck.project import load_project, run_project
        with tempfile.TemporaryDirectory() as d:
            make_case(d)
            p = os.path.join(d, "p.toml")
            with open(p, "w") as fh:
                fh.write(TP.BASE.format(pcb=TP.PCB, rec_wall_min=0.5))
            res = run_project(load_project(p), progress=lambda m: None, no_tolerance=True)
        roles = {r["id"]: [s["role"] for s in r["sections"]] for r in res["requirements"]}
        self.assertIn("nominal_limiting", roles["mounts"])
        for r in res["requirements"]:
            for s in r["sections"]:
                self.assertNotIn("error", s, s["id"])
                self.assertLess(s["seconds"], 2.0)
                self.assertTrue(s["mover"]["loops"] or s["obstacle"]["loops"], s["id"])
        page = R.render_project(json.loads(json.dumps(res)))
        self.assertEqual(grade(json.loads(json.dumps(res)), page), [])


if __name__ == "__main__":
    unittest.main()
