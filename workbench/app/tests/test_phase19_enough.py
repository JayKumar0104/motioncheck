"""Phase 19 (critic, second look, B): who changes the model by the amount that is shown gets a PASS.

Not read, but done: a scene fails, the obstacle is moved by exactly the amount that the result names, in exactly that direction, and the check runs again. The
numbers that the amount is made of are known beforehand from the scene. One step less is not promised to fail, and nothing says so."""
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from motioncheck import enough  # noqa: E402

MOVE = '''
[[state]]
id = "all"
present = "*"

[[procedure]]
id = "p"
basis = "x"

[[procedure.operation]]
id = "go"
state = "all"
kind = "move"
moving = "m"
direction = [1.0, 0.0, 0.0]
from_mm = 0.0
to_mm = {way}
min_clearance_mm = {need}
band_mm = 0.005
obstacles = ["o"]
basis = "x"
'''
REST = '\n[[requirement]]\nid = "gap"\nkind = "clearance"\nparts = ["m"]\nagainst = ["o"]\nmin_clearance_mm = {need}\nband_mm = 0.005\nbasis = "x"\n'


def box(x0, y0, z0, x1, y1, z1):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def rod(x, y, z, r, h):
    """A rod along y."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 1, 0)), r, h).Shape()


def turned(shape, degrees):
    """About the axis along x through 0, 0, 0: faces across the motion are tilted, those along it stay."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), math.radians(degrees))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def moved(shape, v):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


class Applied(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d, cls.n = Path(tempfile.mkdtemp(prefix="mc-enough-")).resolve(), 0
        cls.addClassCleanup(shutil.rmtree, cls.d, True)

    def check(self, m, o, rule):
        from motioncheck.project import load_project, run_project
        from workbench.tests.test_phase17_prove import write_step
        type(self).n += 1
        d = self.d / str(self.n)
        d.mkdir()
        write_step(d / "a.step", {"m": m, "o": o})
        (d / "p.toml").write_text('[project]\nname = "p"\nunits = "mm"\n[inputs]\na = "a.step"\n[parts]\nm = { input = "a", select = "m" }\no = { input = "a", select = "o" }\n' + rule)
        r = json.loads(json.dumps(run_project(load_project(str(d / "p.toml")), progress=lambda *_: None)))
        self.result = r
        q = r["requirements"][0] if r["requirements"] else r["procedures"][0]["operations"][0]["requirement"]
        return r["verdict"]["overall"], q

    def assert_adds_up(self, e):
        """The numbers that the sentence prints are the amount, to the last digit, and none of them is nothing."""
        said = e["text"].split(" for a PASS: ")[1].split(". ")[0]
        some = [float(x) for x in re.findall(r"(\d+\.\d{3}) mm", said)]
        self.assertEqual((round(sum(some), 3), 0.0 in some), (e["amount_mm"], False), e["text"])

    def applied(self, m, o, rule, made_of, only_if=None):
        """The entry of the failing check, after the obstacle was moved by it and the check passed."""
        verdict, q = self.check(m, o, rule)
        self.assertEqual(verdict, "FAIL")
        (e,) = enough.of_requirement(q).values()
        c = e["contains"]
        self.assertAlmostEqual(sum(v for v in c.values() if v is not None), e["amount_mm"], places=6)
        self.assertEqual(round(e["amount_mm"] * 1000, 6) % 1, 0, "in thousandths, rounded up")
        for k, v in made_of.items():
            self.assertAlmostEqual(c[k], v, delta=1.5e-4, msg=(k, c))
        self.assertTrue(c["proof_mm"] > 0)
        self.assertEqual(e["only_if"], (f"{only_if}, and " if only_if else "") + "no other face of o is too close to m as well")
        self.assertIn(f"at least {e['amount_mm']:.3f} mm toward ", e["text"])
        self.assert_adds_up(e)
        verdict, q = self.check(m, moved(o, [e["amount_mm"] * x for x in e["direction_vector"]]), rule)
        self.assertEqual(verdict, "PASS", (e, q["reasons"]))
        return e

    def test_the_cartridge(self):
        """examples/cartridge: the shield can's top is 0.3 above the tip of the boss, 0.3 are required, and it slides 8 mm past it. The minimum is 0.600, with the
        band 0.605: neither passes. The connector lies 0.2 below the tip: 0.1 are missing."""
        boss = box(34, 7, 10.3, 36, 10, 14)
        can, connector, rule = box(18, 6.5, 8, 24, 10.5, 10.6), box(28, 6.5, 8, 32, 10.5, 10.1), MOVE.format(way=50.0, need=0.3)
        e = self.applied(can, boss, rule, {"overlap_mm": 0.3, "required_mm": 0.3, "band_mm": 0.005})                 # (no condition on the face: the boxes around the two say how deep they are)
        self.assertEqual((e["amount_mm"], e["direction"], e["contains"]["missing_mm"]), (0.630, "+Z", None))
        for less in (0.600, 0.605, 0.606):
            self.assertEqual(self.check(can, moved(boss, (0, 0, less)), rule)[0], "INCONCLUSIVE", less)
        e = self.applied(connector, boss, rule, {"missing_mm": 0.1, "band_mm": 0.005})
        self.assertEqual((e["contains"]["overlap_mm"], e["contains"]["required_mm"], e["direction"]), (None, None, "+Z"))

    def test_at_rest(self):
        """0.2 between two walls and 0.5 required: 0.3 are missing. Nothing moves, so the band is all that comes on top, and a thousandth for rounding."""
        e = self.applied(box(0, 0, 0, 5, 5, 5), box(5.2, 0, 0, 8, 5, 5), REST.format(need=0.5), {"missing_mm": 0.3, "band_mm": 0.005})
        self.assertEqual((e["amount_mm"], e["direction"]), (0.306, "+X"))
        self.assertIn("0.300 mm missing, 0.006 mm so that it can be proven. This is enough if no other face of o is too close to m as well. Or m is made smaller there by the same 0.306 mm", e["text"])

    def test_a_slot(self):
        """examples/quickstart: a card between two rails of ONE part, 0.1 from each, and 0.2 are required. A result holds the closest place of a pair and no second one, so the amount is for
        the one rail that it names. That rail alone moved by it: the other one is still 0.1 away, FAIL. Both: PASS. The sentence names this condition."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        card, rule = box(-8, 13.1, 3, 8, 14.9, 12), MOVE.format(way=30.0, need=0.2)

        def rails(low, high):
            return BRepAlgoAPI_Fuse(BRepAlgoAPI_Fuse(box(10, 10, 0, 20, 18, 2), box(10, 12, 2, 20, low, 8)).Shape(), box(10, high, 2, 20, 16, 8)).Shape()
        verdict, q = self.check(card, rails(13, 15), rule)
        self.assertEqual(verdict, "FAIL")
        (e,) = enough.of_requirement(q).values()
        self.assertEqual((e["direction"][1], round(e["contains"]["missing_mm"], 4)), ("Y", 0.1))
        self.assertIn("This is enough if no other face of o is too close to m as well.", e["text"])
        mm = e["amount_mm"]
        one = rails(13 - mm, 15) if e["direction"] == "-Y" else rails(13, 15 + mm)
        self.assertEqual(self.check(card, one, rule)[0], "FAIL")
        self.assertEqual(self.check(card, rails(13 - mm, 15 + mm), rule)[0], "PASS")

    def test_a_comparison_names_the_same_amount(self):
        """A gap of 0.2 becomes 0.3, and 0.5 are required: 0.2 are still missing, 0.206 are enough (the checker says 0.201, which reaches the minimum). The text of the comparison
        names what is enough and nothing else, the page both, and a gap that is right now asks for nothing."""
        from motioncheck.compare import compare, format_comparison_text
        from motioncheck.project_report import render_comparison
        found = {}
        for gap in (0.2, 0.3, 0.6):
            verdict, _q = self.check(box(0, 0, 0, 5, 5, 5), box(5 + gap, 0, 0, 8, 5, 5), REST.format(need=0.5))
            found[gap] = self.result
            self.assertEqual(verdict, "PASS" if gap == 0.6 else "FAIL")
        c = compare(found[0.2], found[0.3])
        text, page = format_comparison_text(c), render_comparison(c)
        self.assertEqual(c["summary"]["not_compared"], [])
        self.assertIn("at least 0.206 mm toward +X for a PASS: 0.200 mm missing, 0.006 mm", text)
        self.assertNotIn("0.201", text)
        self.assertIn("at least 0.206 mm toward +X for a PASS", page)
        self.assertEqual(page.count("0.201"), page.count("This reaches the minimum alone"))
        self.assertGreater(page.count("0.201"), 0)
        self.assertNotIn("for a PASS", format_comparison_text(compare(found[0.2], found[0.6])))

    def test_tilted_at_rest(self):
        """The same turned by 20 degrees about x: the way between the walls leans, and the sentence gives its direction in numbers."""
        a, b = turned(box(0, 0, 0, 5, 5, 5), 20), turned(box(0, 5.2, 0, 5, 9, 5), 20)
        e = self.applied(a, b, REST.format(need=0.5), {"missing_mm": 0.3})
        for got, want in zip(e["direction_vector"], (0, math.cos(math.radians(20)), math.sin(math.radians(20)))):
            self.assertAlmostEqual(got, want, places=4)                         # (the result writes its points with four decimals)
        self.assertIn("(0.000, 0.940, 0.342)", e["text"])

    def test_tilted_across_the_motion(self):
        """Faces that lean by 25 degrees, 0.2 apart, 0.5 required. The amount is for the way that the gap runs, (0, -sin 25, cos 25), and the sentence gives it in numbers: 0.305 and the proof.
        (It said "+Z" before, with 0.305 / cos 25.)"""
        a, b = turned(box(0, 0, 0, 6, 10, 5), 25), turned(box(20, 2, 5.2, 24, 8, 9), 25)
        e = self.applied(a, b, MOVE.format(way=40.0, need=0.5), {"missing_mm": 0.3})
        self.assertIn("toward (0.000, -0.423, 0.906) for a PASS", e["text"])

    def test_curved(self):
        """A rod of 3 mm radius rolls nothing, it is pushed under a wall: 0.15 between them, 0.4 required. And two rods at rest."""
        self.applied(rod(0, 0, 0, 3, 10), box(20, 2, 3.15, 23, 8, 6), MOVE.format(way=45.0, need=0.4), {"missing_mm": 0.25})
        self.applied(rod(0, 0, 0, 3, 10), rod(3, 0, 5, 2.7, 10), REST.format(need=0.4), {"missing_mm": 0.4 - (math.hypot(3, 5) - 5.7)})

    def test_along_the_motion(self):
        """The part stops 0.1 before a wall, 0.4 required: the wall gives way along the motion. The way to it is no slide, so little comes on top."""
        e = self.applied(box(0, 0, 0, 5, 5, 5), box(25.1, 0, 0, 28, 5, 5), MOVE.format(way=20.0, need=0.4), {"missing_mm": 0.3})
        self.assertEqual(e["direction"], "+X")
        self.assertTrue(e["text"].endswith("or the motion ends earlier"), e["text"])
        self.assertLess(e["contains"]["proof_mm"], 0.01)

    def test_overlap_of_a_tilted_face(self):
        """The record of an overlap has its size, not how the face stands. With a leaning face the amount need not be enough: so none is said "for a PASS"."""
        a, b = turned(box(0, 0, 0, 6, 10, 5), 25), turned(box(20, 2, 4.8, 24, 8, 9), 25)
        verdict, q = self.check(a, b, MOVE.format(way=40.0, need=0.3))
        self.assertEqual(verdict, "FAIL")
        self.assertEqual(enough.of_requirement(q), {})                            # (the boxes around the two are deeper in each other than what was measured)
        (x,) = enough._finals(q)
        self.assertNotIn("for a PASS", x["text"])


class Rule(unittest.TestCase):
    """The engine's rule for one pair, on many random scenes and without a project."""

    def test_random_slides(self):
        from motioncheck.engine import PairSearch, Settings
        rng, exact = random.Random(int(os.environ.get("MC_SEED", "19"))), 0

        def run(top, under, w, o, way, need, band):
            return PairSearch(("m", box(0, 0, 0, w, 10, top)), ("o", box(way * .55, 2, under, way * .55 + o, 8, under + 5)), (1.0, 0, 0), 0.0, way, need,
                              Settings(min_clearance=need, band=band)).run()
        for _ in range(16):
            way, need, band = rng.choice([5, 20, 50, 90, 200]), rng.choice([.05, .3, .5, 1.0, 2.0]), rng.choice([.005, .01])
            w, o, short = rng.uniform(1, way * .4), rng.uniform(.5, way * .3), rng.uniform(.02, need) if rng.random() < .5 else need + rng.uniform(.01, 2)
            under = 10.0 + need - short
            first = run(10.0, under, w, o, way, need, band)
            mm = enough.amount(short, need, band, sorted((round(x.s, 6), round(x.d, 6)) for x in first.samples), 0.0, way)
            self.assertEqual(run(10.0, under + mm, w, o, way, need, band).status, "PASS", (way, need, band, w, o, short, mm))
            exact += run(10.0, under + mm - 0.001, w, o, way, need, band).status != "PASS"
        self.assertGreaterEqual(exact, 12)                                        # not only enough: nearly always the least that is

    def test_the_numbers_of_the_sentence_add_up(self):
        rng = random.Random(3)
        for _ in range(3000):
            missing, tilt = rng.uniform(0.0001, 2), rng.choice([None, rng.uniform(0.0001, 0.2)])
            mm = math.ceil((missing + 0.005 + (tilt or 0) + rng.choice([2e-6, 0.03])) * 1000) / 1000
            Applied.assert_adds_up(self, enough._entry("o", "m", "+Z", None, mm, {"missing_mm": round(missing, 6), "tilt_mm": tilt and round(tilt, 6), "band_mm": 0.005}, None))

    def test_what_is_not_known(self):
        for pair in ({}, {"status": "FAIL"}, {"status": "FAIL", "requirement_mm": 0.3, "profile": [[0, 0.0]], "dimension": {"change_mm": None, "direction": None}},
                     {"status": "FAIL", "requirement_mm": 0.3, "profile": [], "dimension": {"change_mm": 0.6, "overlap_mm": 0.3, "direction": "+Z"}},
                     {"status": "FAIL", "requirement_mm": 0.3, "profile": [[0, 0.0], [1, 0.0]], "dimension": {"change_mm": 0.3, "overlap_mm": 0.0, "direction": "+Z"}},
                     {"status": "FAIL", "requirement_mm": 0.3, "profile": [[0, 0.1], [1, 0.1]], "dimension": {"change_mm": 0.2, "overlap_mm": -0.1, "direction": "+Z"}}):
            self.assertIsNone(enough.of_motion(pair, 0.005, 0.0, 1.0), pair)
        self.assertIsNone(enough.at_rest({"status": "FAIL", "correction": "m and o overlap: separate them by the overlap plus 0.3 mm"}, 0.005))
        self.assertIsNone(enough.amount(60.0, 0.3, 0.005))                       # nothing sensible that large

    def test_a_hinge_gives_none(self):
        r = json.loads((ROOT / "workbench/examples/enclosure/enclosure/enclosure_interior.json").read_text())
        self.assertEqual(enough.of_requirement(r["procedures"][0]["operations"][0]["requirement"]), {})


class Told(unittest.TestCase):
    """Wherever a correction is read, its amount is one that is enough, or it says that it is not: the terminal in both lengths, the page of a project and of a rule,
    the comparison. (The window and the exported report said so; the terminal and the comparison printed the checker's amount alone wherever the
    other is not known, and `motioncheck check` always.)"""
    BARE = "move the wall surface near (1.00, 2.00, 3.00) at least 0.200 mm toward +X (away from m), or m the other way"
    PLUG = "the overmold is too wide at +Y: open that face by 0.123 mm toward +Y"
    CASE = "move the rib surface near (4.00, 5.00, 6.00) at least 0.077 mm toward -Z (opens the gap at the worst case), or tighten lid by 0.077 mm in total"
    HOLE = "enlarge the H1 board hole from d 3.20 to at least 3.411 mm, or use a screw of at most d 2.789 mm"

    def project(self):
        def req(rid, kind, said, tolerance=None, items=True):
            it = {"key": f"a | {rid}", "label": f"a / {rid}", "parts": ["@1:a", f"@1:{rid}"], "status": "FAIL", "value_mm": 0.1, "requirement_mm": 0.3, "margin_mm": -0.2, "margin_kind": "evaluated",
                  "where": {"mover_xyz_mm": [0.9, 2.0, 3.0], "xyz_mm": [1.0, 2.0, 3.0]}, "correction": said}
            return {"id": rid, "kind": kind, "verdict": "FAIL", "items": [it] if items else [], "margin": {"item": it["key"], "margin_mm": -0.2, "requirement_mm": 0.3}, "reasons": [],
                    "result": {"requirement": {}}, "tolerance": tolerance, "summary": {"headline": f"{rid}: FAIL", "lines": [f"{rid}: FAIL", f"change: {said}"]}}
        tol = {"verdict": "FAIL", "items": [{"key": "a | rib", "status": "FAIL", "worst_margin_mm": -0.077, "where": {"mover_xyz_mm": [4.0, 5.0, 6.2], "xyz_mm": [4.0, 5.0, 6.0]}, "correction": self.CASE}],
               "worst_evaluated": {"margin_mm": -0.077, "item": "a | rib", "correction": self.CASE, "scenario": {}, "where": {"mover_xyz_mm": [4.0, 5.0, 6.2], "xyz_mm": [4.0, 5.0, 6.0]}}}
        rs = [req("wall", "clearance", self.BARE), req("plug", "connector_mating", self.PLUG), req("holes", "pcb_mounting", self.HOLE), req("rib", "clearance", None, tol, False)]
        rs[3]["summary"]["lines"] = ["rib: FAIL", f"change: {self.CASE}"]
        return {"kind": "motioncheck.project_result", "schema": 1, "project": {"name": "p", "file": "p.toml"}, "verdict": {"overall": "FAIL", "nominal": "FAIL", "tolerance": "FAIL"}, "requirements": rs,
                "parts": [], "inputs": [], "procedures": [], "summary": {"headline": "p: FAIL", "lines": ["p: FAIL", *(x for r in rs for x in r["summary"]["lines"])]}}

    def assert_limits(self, text, sentences):
        for said in sentences:
            self.assertIn(said, text)
            for k in [m.end() for m in re.finditer(re.escape(said), text)]:
                self.assertTrue(text[k:].startswith(enough.ALONE), text[k - 60:k + 120])
        self.assertEqual(text.count(enough.ALONE), sum(text.count(said) for said in sentences))
        self.assertNotIn(self.HOLE + enough.ALONE, text)

    def test_a_project_and_a_comparison(self):
        from motioncheck import compare, project_report
        r = self.project()
        for brief in (True, False):
            self.assert_limits(project_report.format_project_text(r, brief=brief), (self.BARE, self.PLUG, self.CASE))
        before = json.loads(json.dumps(r))
        for q in before["requirements"]:
            q["verdict"] = "PASS"
            for it in q["items"]:
                it.update(status="PASS", margin_mm=0.1, value_mm=0.4, correction=None)
            q["margin"]["margin_mm"] = 0.1
        cmp = compare.compare(before, r)
        text = compare.format_comparison_text(cmp)
        for said in (self.BARE, self.PLUG):
            self.assertIn(said + enough.ALONE, text)
            self.assertNotRegex(text, re.escape(said) + r"(?! \(this reaches)")
        self.assertNotIn(self.HOLE + enough.ALONE, text)
        page = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", project_report.render_project(r)))
        for said in (self.BARE, self.PLUG, self.CASE):
            self.assertIn(said + enough.ALONE, page)
        self.assertIn("reaches the minimum alone. What a PASS takes stands with the requirement", page)

    def test_a_single_rule(self):
        """A block of 4 goes 3 mm along X, past a wall that is 0.1 mm beside its way; 0.3 are asked for. The amount that the terminal names, carried out, is a PASS."""
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from motioncheck import cli, report
        from workbench.tests.test_phase17_prove import box, write_step
        with tempfile.TemporaryDirectory(prefix="mc-told-") as d:
            def run(gap):
                write_step(Path(d) / "a.step", {"block": box(0, 0, 0, 4, 4, 4), "wall": box(-5, 4 + gap, -5, 20, 2, 20)})
                (Path(d) / "r.toml").write_text('[check]\nname = "slide"\nassembly = "a.step"\n[motion]\nmoving = ["block"]\ndirection = [1, 0, 0]\ntravel = 3.0\n[clearance]\nmin = 0.3\nobstacles = ["wall"]\n')
                said = []
                for more in ((), ("--brief",)):
                    out = io.StringIO()
                    with redirect_stdout(out), redirect_stderr(io.StringIO()):
                        code = cli.main(["check", str(Path(d) / "r.toml"), "--quiet", *more, "--out", str(Path(d) / "r.json")])
                    said.append(out.getvalue())
                return code, said, json.loads((Path(d) / "r.json").read_text())
            code, said, r = run(0.1)
            self.assertEqual(code, 1)
            amounts = {re.search(r"change: .*has to give way by at least (\d+\.\d+) mm toward \+Y for a PASS", x)[1] for x in said}
            self.assertEqual(len(amounts), 1, said)
            mm = float(amounts.pop())
            self.assertNotIn(r["summary"]["dimension"]["text"], "".join(said))
            self.assertGreater(mm, 0.205)
            self.assertEqual([run(g)[0] for g in (0.1 + mm, 0.3)], [0, 3], mm)               # 0.3: the amount that stood there before
            page = report.render_html(report.normalize(r))
            self.assertIn(f"by at least {mm:.3f} mm", page)
            r["pairs"][0]["profile"] = []                                                   # the record does not hold what it takes
            bare = r["summary"]["dimension"]["text"]
            self.assertIn(bare + enough.ALONE, enough.told(f"change: {bare}", r))


if __name__ == "__main__":
    unittest.main()
