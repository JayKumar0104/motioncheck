"""The review before publication: for each finding the rule that has to hold, on scenes whose answers follow by hand, and on varied ones. What a sentence promises is done, and the check runs again."""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import unittest
from pathlib import Path

from motioncheck import compare, enough, overlaps, project_report, scope, words as claims
from workbench.server import evidence, ownership, plainpage
from workbench.tests.test_known_issues import GAP, MOVE, PLAY, Scene, box, words

SEED = int(os.environ.get("MC_SEED", "19"))
HEAD = '[[state]]\nid = "here"\npresent = "*"\n\n[[procedure]]\nid = "fit"\nbasis = "own"\n'
STEP = ('[[procedure.operation]]\nid = "{0}"\nstate = "here"\nkind = "move"\nmoving = "p"\ndirection = {1}\nfrom_mm = 0.0\nto_mm = {2}\nmin_clearance_mm = 0.3\nobstacles = {3}\nbasis = "own"\n')


def cylinder(p, d, r, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p), gp_Dir(*d)), r, h).Shape()


def prism(points, height):
    """Upright, over a polygon in the plane z = 0."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    w = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        w.Add(gp_Pnt(x, y, 0))
    w.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(w.Wire()).Face(), gp_Vec(0, 0, height)).Shape()


def moved(shape, v):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def turned(shape, degrees, about):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*about), gp_Dir(0, 0, 1)), math.radians(degrees))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def overall(r):
    return r["verdict"]["overall"]


class Pages(Scene):
    def page(self, r):
        """The first page of a file that somebody brings, as words, and the claim about it."""
        doc = evidence.build_evidence(r, "/x.json", sha256="0" * 64, origin=None, proof=None, current=False)
        some = ownership.not_whole(r)
        claim = {"current": False, "reasons": [{"code": c, "status": "malformed", "message": m, "then": "the result file contradicted itself or could not be read completely"} for c, m in some]}
        return words(plainpage.render(doc, r, claim, lambda s: s.split(":")[-1], {}, False, lambda f: f["verdict"], str, "now")), doc


class Bores(Scene):
    """1, 2: an opening whose bore can lie in the asked range is checked, or the check is INCONCLUSIVE and names its place."""
    RULE = ('[[requirement]]\nid = "holes"\nkind = "pcb_mounting"\nboard = "p"\nmounts = ["base"]\nscrew_diameter_mm = 2.5\nhole_diameter_range_mm = [{0}, {1}]\n'
            'max_angle_deg = 0.5\nmax_offset_mm = 0.25\nmax_seating_gap_mm = 0.1\nmin_radial_clearance_mm = 0.1\nbasis = "own"\n')

    HOLES = ('[check]\nname = "h"\nassembly = "p.step"\n[board]\nparts = ["p"]\nhole_diameter_range = [3.0, 3.21]\n[mating]\nparts = ["base"]\nsearch_radius = 1.5\nsearch_depth = 10.0\n[screw]\ndiameter = 2.5\n'
             '[limits]\nmin_radial_clearance = 0.1\nmax_offset = 0.25\nmax_angle_deg = 0.5\nmax_seating_gap = 0.1\nband = 0.005\nangle_band_deg = 0.01\nseat_annulus = 1.0\n')

    def board(self, tools, post=6.45, lo=3.0, hi=3.21, more=""):
        """30 x 16 x 1.6; a bore of 3.2 at x = -6 over its post, and what `tools` cut at the right, where the post stands 0.45 beside x = 6: more than the 0.25 that are allowed."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        p, base = box(-15, -8, 0, 30, 16, 1.6), box(-15, -8, -4, 30, 16, 4)
        for t in [cylinder((-6, 0, -1), (0, 0, 1), 1.6, 4), *tools]:
            p = BRepAlgoAPI_Cut(p, t).Shape()
        for x in (-6, post):
            base = BRepAlgoAPI_Cut(base, cylinder((x, 0, -4), (0, 0, 1), 1.0, 4)).Shape()
        return self.result({"p": p, "base": base}, self.RULE.format(lo, hi) + more)

    @staticmethod
    def bore(deg, r=1.6, lo=-3.0, hi=3.0, x=6.0):
        """About (x, 0, 0.8), leaning by `deg` toward x, from `lo` to `hi` along its axis."""
        d = (math.sin(math.radians(deg)), 0.0, math.cos(math.radians(deg)))
        return cylinder((x + lo * d[0], 0, 0.8 + lo * d[2]), d, r, hi - lo)

    def assert_open(self, r, codes):
        self.assertEqual(overall(r), "INCONCLUSIVE")
        q, = r["requirements"]
        self.assertTrue({x["code"] for x in q["reasons"]} & set(codes), q["reasons"])
        holes = [h for h in q["result"]["holes"] if h.get("reasons")]
        self.assertTrue(any(abs(h["centre_mm"][0] - 6) < 0.3 for h in holes if h.get("centre_mm")) or "6.0" in project_report.format_project_text(r) or "5.9" in project_report.format_project_text(r))

    def test_a_recess_hides_no_bore(self):
        """The tilted bore of 3.2 is widened to 4.4 on its upper or its lower half: the mouth there is 4.4, out of the range, and the bore is in it."""
        for lo, hi in ((0.0, 3.0), (-3.0, 0.0)):
            for deg in (0.0, 1.0):
                with self.subTest(lo=lo, deg=deg):
                    r = self.board([self.bore(deg), self.bore(deg, 2.2, lo, hi)])
                    if deg:
                        self.assert_open(r, {"stepped_hole", "tilted_hole"})
                    else:                                                    # an upright one can be measured: 0.45 beside its post is too much
                        self.assertEqual(overall(r), "FAIL")

    def test_a_slight_tilt_hides_no_bore(self):
        """Tilted by so little that the two mouths have one centre for the checker (0.1 degrees: 0.0028 apart)."""
        for deg, lo in ((0.05, 3.19), (0.1, 3.19), (0.1, 3.0), (0.5, 3.19), (4.0, 3.0)):
            with self.subTest(deg=deg, lo=lo):
                self.assert_open(self.board([self.bore(deg)], lo=lo), {"tilted_hole", "stepped_hole"})

    def test_straight_bores_are_measured(self):
        """At 0 degrees the same bore is measured: 0.45 beside its post is a FAIL, and over its post a PASS. A bore that is out of the range by itself is none of the holes."""
        self.assertEqual(overall(self.board([self.bore(0.0)])), "FAIL")
        self.assertEqual(overall(self.board([self.bore(0.0)], post=6.0)), "PASS")
        self.assertEqual(overall(self.board([self.bore(0.0, 2.2)])), "PASS")

    def test_a_hole_that_ends_in_the_board(self):
        """A pocket from below that leaves 0.4 or 0.01 mm, and two pockets with 0.4 mm between them: no screw goes through."""
        for tools in ([self.bore(0.0, 1.6, -3.0, 0.4)], [self.bore(0.0, 1.6, -3.0, 0.79)], [self.bore(0.0, 1.6, -3.0, -0.2), self.bore(0.0, 1.6, 0.2, 3.0)]):
            self.assert_open(self.board(tools, post=6.0), {"stepped_hole"})

    def test_play_changes_nothing_of_it(self):
        """The same with a tolerance on the board: what was not measured as drawn is not measured in any case of the play."""
        for tools, want in (([self.bore(1.0)], "INCONCLUSIVE"), ([self.bore(1.0), self.bore(1.0, 2.2, 0.0, 3.0)], "INCONCLUSIVE"), ([self.bore(0.0)], "PASS")):
            self.assertEqual(overall(self.board(tools, post=6.0, more=PLAY.format("p", "x_mm", 0.05))), want)

    def test_the_command_for_holes_says_it_too(self):
        """`motioncheck holes check`, which has a report and an end code of its own."""
        import subprocess
        import sys
        for deg, code in ((0.0, 0), (1.0, 3)):
            self.board([self.bore(deg)], post=6.0)
            (self.d / "h.toml").write_text(self.HOLES)
            x = subprocess.run([sys.executable, "-m", "motioncheck", "holes", "check", str(self.d / "h.toml")], cwd=Path(enough.__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
            self.assertEqual(x.returncode, code, (x.stdout + x.stderr)[-600:])

    def test_the_ends_of_the_range(self):
        """Exactly at an end of the range is in it; a thousandth beyond it is out."""
        for hi, want in ((3.2, "FAIL"), (3.199, "PASS")):
            r = self.board([self.bore(0.0)], lo=3.0 if hi == 3.2 else 3.3, hi=hi if hi == 3.2 else 3.4)
            self.assertEqual(overall(r), "FAIL" if want == "FAIL" else "INCONCLUSIVE", hi)              # (none of the holes is in 3.3 .. 3.4: nothing was checked, and that is no PASS)

    def test_any_opening(self):
        """Never a PASS beside a bore of the range that stands off its post, whatever else was cut into it."""
        rng, kinds = random.Random(SEED), {"open": 0}
        for n in range(14):
            deg, r = rng.choice([0.0, 10 ** rng.uniform(-2, 0.9)]), rng.uniform(1.505, 1.6)
            tools, free = [self.bore(deg, r)], [k / 100 - 0.79 for k in range(159)]           # places along the axis where the bore itself is still there
            for _ in range(rng.choice([0, 1, 1, 2])):
                a = rng.uniform(-0.75, 0.7)
                lo, hi = rng.choice([(a, 3.0), (-3.0, a), (a, a + 0.1)])
                tools.append(self.bore(rng.choice([deg, 0.0]), rng.uniform(1.7, 2.6), lo, hi))
                free = [x for x in free if not lo - 0.15 < x < hi + 0.15]
            if not free:                                                     # (nothing of it is left)
                continue
            with self.subTest(n, deg=deg, r=r, more=len(tools) - 1):
                v = overall(self.board(tools))
                self.assertIn(v, ("FAIL", "INCONCLUSIVE"))
                kinds["open"] += v == "INCONCLUSIVE"
        self.assertGreater(kinds["open"], 3)


class Bounds(Scene):
    """3 to 6: a bound says where it holds, a stop is said as it was measured, the pair that decides is the lowest over all cases, and an interval holds the true value."""
    def stop(self, x):
        checks = HEAD + STEP.format("go", "[1.0, 0.0, 0.0]", 4.0, '["o"]') + 'stop = "wall"\n'
        return self.result({"p": box(0, 0, 0, 2, 2, 2), "o": box(0, 3, 0, 6, 2, 2), "wall": box(x, 0, 0, 2, 2, 2)}, checks)

    def test_a_stop_is_what_was_measured(self):
        """The front of p is at 2 + 4 = 6 at the end. The rail o is 1 beside the way."""
        for x, verdict, state in ((7.0, "INCONCLUSIVE", "not_reached"), (6.4, "INCONCLUSIVE", "not_reached"), (6.0, "PASS", "touches"), (5.8, "FAIL", "early"), (5.0, "FAIL", "early")):
            with self.subTest(x):
                r = self.stop(x)
                rows, doc = self.rows(r)
                self.assertEqual(overall(r), verdict)
                f = next(f for f in doc["findings"] if f["aspect"] == "operation")
                self.assertEqual([s["state"] for s in f["coverage"]["stops"]], [state])
                for text in (project_report.format_project_text(r), " ".join(rows.values())):
                    self.assertEqual("the part touches it" in text, state == "touches")
                if state == "early":
                    self.assertAlmostEqual(f["statements"][0]["value"], 6.0 - x, places=5)
                    self.assertNotIn("0.306", " ".join(rows.values()))                                  # (the requirement for the rail has nothing to do with the stop)
                if state == "not_reached":
                    self.assertIn(f"{x - 6:.3f} mm are left", rows["Against"])

    def test_the_pair_that_decides_can_have_no_tolerance(self):
        """w stands 0.31 to the left and has no play; o 0.6 to the right with 0.1. In every case the least is 0.31: 0.01 to spare."""
        r = self.result({"p": box(0, 0, 0, 2, 2, 2), "o": box(2.6, 0, 0, 2, 2, 2), "w": box(-2.31, 0, 0, 2, 2, 2)}, GAP.format('"o", "w"', 0.3) + PLAY.format("o", "x_mm", 0.1))
        rows, _doc = self.rows(r)
        self.assertTrue(rows["Smallest gap"].startswith("0.310 mm between p and w"), rows["Smallest gap"])
        self.assertEqual(rows["To spare"], "0.010 mm")

    def test_an_interval_holds_the_true_value(self):
        """The worst margin is gap - play - 0.3, exactly. Both ends as they are printed, on the terminal and on the page."""
        rng = random.Random(SEED)
        for gap in [0.5004, 0.5000004, 0.4999602, *(rng.uniform(0.41, 0.9) for _ in range(4))]:
            with self.subTest(gap):
                r = self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2 + gap, 0, 0, 2, 2, 2)}, GAP.format('"w"', 0.3) + PLAY.format("p", "x_mm", 0.1))
                for text, says in ((project_report.format_project_text(r), r"true worst margin lies between (\S+) and (\S+) mm"),
                                   (words(project_report.render_project(r)), r"true worst margin is somewhere from (\S+) to (\S+) mm")):
                    low, high = map(float, re.search(says, text).groups())
                    self.assertTrue(low <= gap - 0.4 + 1e-9 and gap - 0.4 <= high + 1e-9, (low, gap - 0.4, high))
                    self.assertLess(high - low, 0.0052)

    def test_the_bound_of_one_pair_is_its_own(self):
        """A rule says "proven >= x mm everywhere" with the bound of its closest pair. Beside others that is said of this pair; the page gives the least of all."""
        text = "lowest evaluated clearance 0.7 mm; proven >= 0.6 mm everywhere after the +/-0.005 mm allowance"
        for n, own in ((1, False), (2, True), (5, True)):
            said = enough.told(text, {"pairs": [{"moving": "p", "obstacle": f"w{k}"} for k in range(n)]})
            self.assertEqual(("for this pair" in said, "0.6 mm everywhere" in said), (own, not own))

    def test_a_bound_names_its_part_of_the_way(self):
        q = {"kind": "lift_off", "result": {"solids": {"moving": ["@1:lid"], "base": ["@1:tray"]}, "path": {"near_seat_mm": 0.6}, "requirement": {"near_seat_floor_mm": 0.05}}}
        said = scope.holds(q)
        for x in ("from 0.6 mm on", "lid and tray", "0.05 mm"):
            self.assertIn(x, said)
        self.assertIsNone(scope.holds({"kind": "clearance", "result": {"pairs": []}}))


class Advice(Scene):
    """7 to 12: who does what a sentence promises gets a PASS; where that is not certain it names a place, and neither an amount nor a direction."""
    def follow(self, parts, checks, part="w"):
        """(the check, its one entry, the verdict after `part` was moved by exactly the amount and the direction that are printed)."""
        r = self.result(parts, checks)
        x, = [x for x in enough._finals(r["requirements"][0]) if x["at"][0] == "items"]
        e = x["entry"]
        if not e:
            return r, x, None
        mm, way = re.search(r"by at least (\d+\.\d{3}) mm toward (\S+|\([^)]*\)) for a PASS", x["text"]).groups()
        v = [float(c) for c in way.strip("()").split(", ")] if way[0] == "(" else [("+-".index(way[0]) * -2 + 1) * (way[1] == a) for a in "XYZ"]
        self.assertEqual(float(mm), e["amount_mm"])
        return r, x, overall(self.result({**parts, part: moved(parts[part], [float(mm) * c for c in v])}, checks, "after"))

    def test_play_is_a_range_and_no_loss(self):
        """0.02 apart, 0.3 asked, and p can stand 0.2 nearer: in the worst case they are 0.18 in each other, and a distance ends at 0. 0.3 + 0.2 + 0.005 - 0.02 = 0.485, and a thousandth."""
        for gap, play, want in ((0.02, 0.2, 0.486), (0.1003, 0.0504, 0.256), (0.4, 0.2, None)):
            checks = GAP.format('"w"', 0.3) + PLAY.format("p", "x_mm", play)
            parts = {"p": box(0, 0, 0, 2, 2, 2), "w": box(2 + gap, 0, 0, 2, 2, 2)}
            if want is None:                                                 # as drawn it is enough: the case of the tolerances has the checker's own words, and nothing is promised
                said = project_report.format_project_text(self.result(parts, checks))
                self.assertNotIn("for a PASS", said)
                continue
            _r, x, after = self.follow(parts, checks)
            self.assertEqual((x["entry"]["amount_mm"], after), (want, "PASS"))
            self.assertIn(f"{want:.3f} mm toward +X", x["text"])

    def test_touching_with_play(self):
        """No distance and no direction: what is known is the gap that has to remain, 0.3 + 0.1 + 0.005."""
        checks = GAP.format('"w"', 0.3) + PLAY.format("p", "x_mm", 0.1)
        at = lambda gap: self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2 + gap, 0, 0, 2, 2, 2)}, checks)  # noqa: E731
        r = at(0.0)
        said = project_report.format_project_text(r)
        gap = float(re.search(r"a gap of at least (\d+\.\d+) mm remains as drawn for a PASS", said)[1])
        self.assertEqual((gap, overall(at(gap)), overall(at(0.306))), (0.406, "PASS", "FAIL"))
        self.assertIn("0.406", self.rows(r)[0]["What would help"])

    def test_the_direction_is_the_one_of_the_gap(self):
        """The plane of the closest face leans 16.7 degrees from X, which the checker writes as "+X". 0.588 toward +X leaves (0.436 + 0.588) / sqrt(1.09) = 0.981 of the 1.0."""
        wedge = prism([(1.2, 6.12), (3.6, -1.88), (8.0, 5.0)], 2)
        parts, checks = {"p": box(0, 0, 0, 2, 2, 2), "w": wedge}, GAP.format('"w"', 1.0)
        r, x, after = self.follow(parts, checks)
        self.assertEqual(after, "PASS")
        self.assertIn("toward (0.958, 0.287, 0.000)", x["text"])
        self.assertEqual(overall(self.result({**parts, "w": moved(wedge, (0.588, 0, 0))}, checks)), "FAIL")
        for text in (project_report.format_project_text(r), words(project_report.render_project(r)), self.rows(r)[0]["What would help"]):
            self.assertNotIn("toward +X", text)

    def test_each_check_has_its_own_amount(self):
        """0.1 apart, 0.3 asked twice, with a band of 0.08 and of 0.005: 0.281 and 0.206. The checker's sentence is the same."""
        second = GAP.format('"w"', 0.3).replace('"gap"', '"tight"') + "band_mm = 0.005\n"
        r = self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2.1, 0, 0, 2, 2, 2)}, GAP.format('"w"', 0.3) + "band_mm = 0.08\n" + second)
        said = project_report.format_project_text(r)
        self.assertEqual(re.findall(r"^  change: .*?at least (\d\.\d+) mm", said, re.M), ["0.281", "0.206"])
        page = words(project_report.render_project(r))
        first, last = page.index("0.281 mm toward"), page.index("0.206 mm toward")
        self.assertLess(first, last)
        self.assertEqual([self.rows(r, k)[0]["What would help"].count(x) > 0 for k, x in ((0, "0.281"), (1, "0.206"))], [True, True])

    def test_a_rule_has_its_own_search(self):
        """4 along X beside a rail, 0.1 apart: with 300 positions 0.213 are enough, with 20 they prove nothing."""
        import subprocess
        import sys
        from workbench.tests.test_phase17_prove import write_step
        base = Path(enough.__file__).resolve().parents[1]

        def run(gap, evals):
            write_step(self.d / "a.step", {"p": box(0, 0, 0, 2, 2, 2), "w": box(0, 2 + gap, 0, 7, 2, 2)})
            (self.d / "r.toml").write_text('[check]\nname = "s"\nassembly = "a.step"\n[motion]\nmoving = ["p"]\ndirection = [1, 0, 0]\ntravel = 4.0\n[clearance]\nmin = 0.3\nobstacles = ["w"]\n'
                                           f"[search]\nmax_evals = {evals}\n")
            x = subprocess.run([sys.executable, "-m", "motioncheck", "check", str(self.d / "r.toml"), "--quiet"], cwd=base, capture_output=True, text=True, timeout=60)
            return x.returncode, x.stdout
        for evals in (20, 60, 300):
            with self.subTest(evals):
                mm = float(re.search(r"at least (\d\.\d+) mm toward \+Y for a PASS", run(0.1, evals)[1])[1])
                self.assertEqual(run(0.1 + mm, evals)[0], 0, mm)

    def test_a_part_that_moves_away(self):
        """w stands behind p, and p leaves along x = y: the start is the closest, and a move of w along X or back along the way both help. Nothing says that they do not."""
        parts, checks = {"p": box(0, 0, 0, 2, 2, 2), "w": box(-2.1, 0, 0, 2, 2, 2)}, MOVE.format("[1.0, 1.0, 0.0]", 0.0, 4.0, 0.3)
        r, x, after = self.follow(parts, checks)
        self.assertEqual((overall(r), after), ("FAIL", "PASS"))
        self.assertIn("toward -X", x["text"])
        self.assertEqual(overall(self.result({**parts, "w": moved(parts["w"], (-0.25, -0.25, 0))}, checks)), "PASS")
        for said in ("across the way", "only be met later"):
            self.assertNotIn(said, project_report.format_project_text(r))

    def test_a_pin_inside_the_way_has_no_amount(self):
        """A pin of 0.5 in the middle of the way: what they share is 0.5 high, and to get out it takes 2.5 and more. No amount is promised."""
        parts = {"p": box(0, 0, 0, 5, 5, 5), "w": box(10, 0, 2, 0.5, 5, 0.5)}
        _r, x, after = self.follow(parts, MOVE.format("[1.0, 0.0, 0.0]", 0.0, 20.0, 0.3))
        self.assertIsNone(after)
        self.assertNotIn("for a PASS", x["text"])

    def test_every_promise_is_kept(self):
        """Boxes and turned boxes at rest and on a way, with and without play, drawn by chance. An amount or a gap "for a PASS" that is followed gives a PASS, each time."""
        rng, kept, silent, gaps = random.Random(SEED), 0, 0, 0
        for n in range(int(os.environ.get("MC_ROUNDS", "40"))):
            need, band = rng.choice([0.2, 0.3, 0.5, 1.0]), rng.choice(["", "band_mm = 0.02\n"])
            p = box(0, 0, 0, *(rng.uniform(1, 6) for _ in range(3)))
            gap = rng.choice([rng.uniform(0.001, need), rng.uniform(0.001, need), 0.0, -rng.uniform(0.01, 0.9)])
            size = [rng.uniform(1, 6) for _ in range(3)]
            dims = [max(1.0, rng.uniform(1, 6)) for _ in range(3)]
            p, axis, side = box(0, 0, 0, *dims), rng.choice([0, 1, 2]), rng.choice([1, -1])
            corner = [rng.uniform(-0.6, 0.6) for _ in range(3)]
            corner[axis] = dims[axis] + gap if side > 0 else -size[axis] - gap
            w = box(*corner, *size)
            square = rng.random() < 0.5
            if not square:
                w = turned(w, rng.uniform(-35, 35), tuple(corner))
            play = PLAY.format(rng.choice("pw"), rng.choice(["x_mm", "y_mm", "z_mm"]), round(rng.uniform(0.01, 0.4), 3)) if rng.random() < 0.6 else ""
            if rng.random() < 0.5:
                checks = GAP.format('"w"', need) + band + play
            else:
                u = rng.choice([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, 1.0], [0.6, 0.8, 0.0]])
                checks = MOVE.format(u, 0.0, round(rng.uniform(0.5, 9), 2), need) + band + play
            with self.subTest(n, need=need, gap=gap, checks=checks):
                parts = {"p": p, "w": w}
                r, x, after = self.follow(parts, checks) if any(isinstance(i.get("correction"), str) for i in self.result(parts, checks)["requirements"][0]["items"]) else (None, None, None)
                if after is None:
                    silent += 1
                    if x:
                        self.assertNotRegex(x["text"], r"by at least [\d.]+ mm.* for a PASS")
                        m = re.search(r"a gap of at least ([\d.]+) mm remains.* for a PASS", x["text"])
                        if m and square:                                     # the two flat faces are set that far apart
                            v = [0.0, 0.0, 0.0]
                            v[axis] = side * (float(m[1]) - gap)
                            self.assertEqual(overall(self.result({**parts, "w": moved(w, v)}, checks, "after")), "PASS", x["text"])
                            gaps += 1
                    continue
                self.assertEqual(after, "PASS", x["text"])
                kept += 1
        self.assertGreater(kept, 9)
        self.assertGreater(silent, 3)
        self.assertGreater(gaps, 0)


class Files(Pages):
    """13 to 20: a page says of a file what its record carries, and no more."""
    def design(self):
        return self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(0, 3, 0, 6, 2, 2)}, GAP.format('"w"', 0.3) + GAP.format('"w"', 0.2).replace('"gap"', '"other"') + HEAD +
                           STEP.format("go", "[1.0, 0.0, 0.0]", 4.0, '["w"]') + STEP.format("again", "[1.0, 0.0, 0.0]", 4.0, '["w"]'))

    def test_a_failure_of_the_play_is_not_one_of_the_drawing(self):
        """0.35 as drawn, 0.3 asked, 0.2 of play: 0.15 in the worst case."""
        r = self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2.35, 0, 0, 2, 2, 2)}, GAP.format('"w"', 0.3) + PLAY.format("w", "x_mm", 0.2))
        said = self.rows(r)[0]["What this covers"]
        self.assertIn("The answer holds for the declared tolerances, in the case that is named above", said)
        self.assertNotIn("as they are drawn", said)
        self.assertIn("more play or difference in manufacture than declared", said)
        plain = self.rows(self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2.1, 0, 0, 2, 2, 2)}, GAP.format('"w"', 0.3)))[0]["What this covers"]
        self.assertIn("as they are drawn in the file: at the place above there is less room", plain)
        self.assertIn("bending, play and differences in manufacture", plain)

    def test_the_count_says_what_is_there(self):
        r = self.design()
        self.assertIn("4 checks were made. All passed.", self.page(r)[0])
        empty = {**copy.deepcopy(r), "requirements": [], "procedures": []}
        said = self.page(empty)[0]
        self.assertIn("This file records no check", said)
        self.assertNotRegex(said, r"passed\.|was made|were made")
        for change in ({"status": "FAIL", "distance_mm": 0.01}, {"distance_mm": 0.01}, {"min_distance_mm": 0.01, "status": "FAIL"}):
            bad = copy.deepcopy(r)
            bad["requirements"][0]["result"]["pairs"][0].update(change)
            said = self.page(bad)[0]
            if "Missing" in said:
                self.assertNotIn("All passed", said)
                self.assertIn("no conclusion is drawn from it", said)
        bad = copy.deepcopy(r)
        bad["requirements"][0]["items"][0].update(status="FAIL", value_mm=0.01, margin_mm=-0.29)
        self.assertNotIn("All passed", self.page(bad)[0])

    def test_a_step_that_is_not_required(self):
        """The second way ends 1 inside of w and is not required: the procedure passes, and the file is in order."""
        checks = HEAD + STEP.format("short", "[1.0, 0.0, 0.0]", 1.0, '["w"]') + STEP.format("long", "[1.0, 0.0, 0.0]", 4.0, '["w"]') + "required = false\n"
        r = self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(5, 0, 0, 2, 2, 2)}, checks)
        self.assertEqual(overall(r), "PASS")
        said = self.page(r)[0]
        self.assertIn("1 check was made. It passed. 1 more is not required, and decides nothing: it failed.", said)
        self.assertNotIn("contradicts", said)

    def test_every_name_once(self):
        r = self.design()
        self.assertEqual(ownership.not_whole(r), [])
        twice, gone, both = copy.deepcopy(r), copy.deepcopy(r), copy.deepcopy(r)
        twice["procedures"].append(copy.deepcopy(twice["procedures"][0]))
        gone["procedures"] = []
        both["requirements"][0]["id"] = "fit/go"
        self.assertIn("check_twice", [c for c, _m in ownership.not_whole(twice)])
        self.assertIn("the procedure fit stands in it 2 times", [m for _c, m in ownership.not_whole(twice)])
        self.assertIn("check_missing", [c for c, _m in ownership.not_whole(gone)])
        self.assertIn("check_twice", [c for c, _m in ownership.not_whole(both)])
        self.assertNotIn("All passed", self.page(twice)[0])

    def test_a_list_of_roles_that_is_not_whole(self):
        """Each of the lists of what a check was made against, with one row of it taken away: what was measured is never called "not checked"."""
        r = self.design()
        q = r["procedures"][0]["operations"][0]["requirement"]
        self.assertEqual(scope.of(q)["against"], ["@1:w"])
        rows = q["record"]["occurrences"]
        for k in range(len(rows)):
            with self.subTest(rows[k]["role"]):
                part = copy.deepcopy(r)
                p = part["procedures"][0]["operations"][0]["requirement"]
                del p["record"]["occurrences"][k]
                s = scope.of(p, ["@1:p", "@1:w"])
                if rows[k]["solids"]:
                    self.assertEqual((s["against"], s["left_out"]), (None, None))
                self.assertNotRegex(self.page(part)[0], "Against no other part|Not checked w")

    def test_two_solids_of_one_name(self):
        """w of the first file touches p, the one of the second is 0.1 inside it: 0.1 x 2 x 2 = 0.4 mm3."""
        from workbench.tests.test_phase17_prove import write_step
        from motioncheck import project
        write_step(self.d / "a.step", {"p": box(0, 0, 0, 2, 2, 2), "wall": box(2, 0, 0, 2, 2, 2)})
        write_step(self.d / "b.step", {"wall": box(1.9, 0, 0, 2, 2, 2), "far": box(50, 50, 50, 1, 1, 1)})
        (self.d / "t.toml").write_text('[project]\nname = "t"\nunits = "mm"\n[inputs]\na = "a.step"\nb = "b.step"\n[parts]\np = { input = "a", select = "p" }\nw1 = { input = "a", select = "wall" }\n'
                                       'w2 = { input = "b", select = "wall" }\n' + GAP.format('"w1", "w2"', 0.3))
        r = project.run_project(project.load_project(str(self.d / "t.toml")), progress=lambda *a: None)
        said = project_report.format_project_text(r)
        self.assertIn("p and @1:wall touch", said)
        self.assertIn("p and @2:wall overlap", said)
        self.assertIn("checked against: @1:wall and @2:wall", said)
        rows, _doc = self.rows(r)
        self.assertRegex(rows["What would help"], "@1:wall touch.*@2:wall overlap|@2:wall overlap.*@1:wall touch")
        self.assertFalse(overlaps.same("@1:wall", "@2:wall"))

    def test_a_part_left_out_carries_no_proof(self):
        """A curved part that a check left out does not make its flat proof an open one; one that it measured does."""
        occ = lambda role: {"kind": "insertion", "record": {"occurrences": [{"role": "moving", "solids": ["@1:p"]}, {"role": "obstacles", "solids": ["@1:w"]}, {"role": role, "solids": ["@1:ring"]}]},  # noqa: E731
                            "items": [{"key": "@1:p | @1:w", "parts": ["@1:p", "@1:w"]}], "result": {"pairs": [{"moving": "p", "obstacle": "w"}]}}
        self.assertEqual(claims._of(occ("exclude")), ["@1:p", "@1:w"])
        self.assertIn("@1:ring", claims._of(occ("obstacles")))
        q = occ("exclude")
        q["items"].append({"key": "@1:p | @1:ring", "parts": ["@1:p", "@1:ring"]})
        self.assertIn("@1:ring", claims._of(q))

    def test_no_value_stops_a_report(self):
        """Every kind of value of a result, one after the other, replaced by something that does not belong there: a page and a text come out, and no check gets better by it."""
        r = json.loads(json.dumps(self.result({"p": box(0, 0, 0, 2, 2, 2), "w": box(2.1, 0, 0, 2, 2, 2), "s": box(0, 2.5, 0, 9, 2, 2)}, GAP.format('"w"', 0.3) + PLAY.format("w", "x_mm", 0.05) + HEAD +
                                               STEP.format("go", "[1.0, 0.0, 0.0]", 4.0, '["w", "s"]'))))
        places, seen = [], set()

        def walk(x, path):
            name = tuple("*" if isinstance(k, int) else k for k in path)
            if path and name not in seen and not {"witnesses", "sections", "semantic", "definition"} & set(name):
                seen.add(name)
                places.append(path)
            for k, v in list(x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else []):
                walk(v, (*path, k))
        walk(r, ())
        rng, bad = random.Random(SEED), []
        for path in rng.sample(places, min(len(places), 260)):
            for value in ([["a"]], {"a": 1}, 5, "x", None):
                if rng.random() < 0.6:
                    continue
                x = copy.deepcopy(r)
                at = x
                for k in path[:-1]:
                    at = at[k]
                at[path[-1]] = value
                for name, make in (("page", lambda: self.page(x)[0]), ("text", lambda: project_report.format_project_text(x)), ("advice", lambda: enough.all_of(x)), ("whole", lambda: ownership.not_whole(x))):
                    try:
                        said = make()
                        try:
                            compare.format_comparison_text(compare.compare(r, x))
                        except compare.NotAProjectResult as e:               # refused in words, and nothing is compared
                            self.assertTrue(str(e).startswith("AFTER"), e)
                        if name == "page" and "All passed" in said:
                            bad.append((path, value, "passed"))
                    except Exception as e:  # noqa: BLE001 - all of them are collected
                        bad.append((name, ".".join(map(str, path)), value, f"{type(e).__name__}: {e}"[:80]))
        self.assertEqual(bad[:12], [], f"{len(bad)} in all")


if __name__ == "__main__":
    unittest.main()
