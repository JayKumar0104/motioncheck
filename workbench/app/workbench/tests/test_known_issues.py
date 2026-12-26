"""The known issues of the first published version, each with a scene of flat boxes whose numbers follow by hand. The advice is followed: the changed design has to pass."""
from __future__ import annotations

import html
import json
import math
import re
import tempfile
import unittest
from pathlib import Path

from motioncheck import compare, enough, private, project, project_report, scope, statements
from workbench.server import evidence, ownership, plainpage
from workbench.tests.test_phase17_prove import box, write_step

GAP = '[[requirement]]\nid = "gap"\nkind = "clearance"\nparts = ["p"]\nagainst = [{0}]\nmin_clearance_mm = {1}\nbasis = "own"\n'
PLAY = '[[tolerance]]\nid = "play"\nkind = "placement"\nparts = ["{0}"]\n{1} = [-{2}, {2}]\nbasis = "own"\n'
MOVE = ('[[requirement]]\nid = "way"\nkind = "insertion"\nmoving = "p"\nobstacles = "*"\ndirection = {0}\nstart_mm = {1}\ntravel_mm = {2}\nmin_clearance_mm = {3}\nbasis = "own"\n')


def words(page):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page)).split())


class Scene(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.d, True)

    def result(self, parts, checks, name="p"):
        write_step(self.d / f"{name}.step", parts)
        some = "".join(f'{n} = {{ input = "a", select = "{n}" }}\n' for n in parts)
        (self.d / f"{name}.toml").write_text(f'[project]\nname = "{name}"\nunits = "mm"\n[inputs]\na = "{name}.step"\n[parts]\n{some}{checks}')
        return project.run_project(project.load_project(str(self.d / f"{name}.toml")), progress=lambda *a: None)

    def rows(self, r, k=0):
        """{row of the first page: its text} of one check, and the document."""
        doc = evidence.build_evidence(r, "/x.json", sha256="0" * 64, origin="run", proof={"checks": {}}, current=True)
        motions = {m["id"]: m for m in doc["motions"]}
        by = {}
        for f in doc["findings"]:
            if f["aspect"] != "procedure":
                by.setdefault(f["requirement_id"], {})["t" if f["aspect"] == "tolerance" else "m"] = f
        x = list(by.values())[k]
        page = plainpage._check("c", x["m"], x.get("t"), motions.get(x["m"].get("motion_id")), lambda s: s.split(":")[-1], {"current": True}, lambda f: f["verdict"])
        return {a: words(b) for a, b in re.findall(r"<tr><th>(.*?)</th><td>(.*?)</td></tr>", page, re.S)}, doc


class Tolerances(Scene):
    def test_the_amount_holds_the_tolerance(self):
        """0.4 apart, 0.5 asked, the part may stand 0.05 nearer: 0.1 are missing as drawn, 0.15 in the worst case. A PASS takes 0.15 and the band of 0.005, so 0.155 to 0.156. With 0.106, the amount of
        the drawing alone, 0.506 - 0.05 = 0.456 are left."""
        def at(gap):
            return self.result({"p": box(0, 0, 0, 40, 30, 5), "w": box(0, 0, 5 + gap, 40, 30, 5)}, GAP.format('"w"', 0.5) + PLAY.format("w", "z_mm", 0.05))
        r = at(0.4)
        e, = enough.of_requirement(r["requirements"][0]).values()
        self.assertTrue(0.155 <= e["amount_mm"] <= 0.157, e)
        self.assertAlmostEqual(e["contains"]["tolerance_mm"], 0.05, places=5)
        self.assertEqual([at(0.4 + x)["verdict"]["overall"] for x in (0.106, e["amount_mm"])], ["FAIL", "PASS"])
        rows, doc = self.rows(r)
        self.assertEqual(rows["Missing"], "0.150 mm")                                                      # the worse number at the head
        self.assertIn("0.350 mm", rows["Smallest gap"])
        self.assertIn("0.400 mm", rows["As drawn"])
        self.assertAlmostEqual(next(f for f in doc["findings"] if f["aspect"] == "nominal")["statements"][0]["value"], 0.4)      # (its own row stays the drawing's)

    def test_the_worst_case_has_its_name(self):
        """As drawn w has the least room (0.32 - 0.3); in the worst case it is v (0.36 - 0.1 - 0.3 = -0.04). The upper end of what is known is rounded up: -0.03996 is -0.0399, not -0.0400."""
        r = self.result({"p": box(0, 0, 0, 10, 10, 5), "v": box(10.36, 0, 0, 5, 10, 5), "w": box(0, 0, 5.32, 10, 10, 5)}, GAP.format('"v", "w"', 0.3) + PLAY.format("v", "x_mm", 0.1))
        said = project_report.format_project_text(r)
        self.assertIn("limiting: p / w: margin +0.0200 mm", said)
        self.assertIn("worst within tolerance, p / v: margin -0.0400 mm", said)
        self.assertEqual([project_report.fmt_up(x) for x in (-0.03996, 0.12341, 0.1234, -0.00001)], ["-0.0399", "0.1235", "0.1234", "0.0000"])


class Moves(Scene):
    def diagonal(self, more):
        """Two square corners pass each other at 45 degrees. The corner (0, 0) of p goes along x = y; the corner of w is (10 + c, 10): beside the line by c / sqrt 2."""
        u = math.sqrt(0.5)
        return self.result({"p": box(-5, 0, 0, 5, 5, 5), "w": box(10 + more, 5, 0, 5, 5, 5)}, MOVE.format(f"[{u}, {u}, 0.0]", 0.0, 30.0, 0.2))

    def test_a_pass_at_an_angle_has_no_amount(self):
        """c = 0.15: 0.15 / sqrt 2 = 0.106 are there, 0.2 asked. Toward +X it takes 0.2 * sqrt 2 - 0.15 = 0.133 and more; the closest position tried gave less. No number is named, and none is wrong."""
        r = self.diagonal(0.15)
        self.assertEqual(r["verdict"]["overall"], "FAIL")
        self.assertEqual(enough.of_requirement(r["requirements"][0]), {})
        rows, doc = self.rows(r)
        self.assertIn("no amount and no direction is given", rows["What would help"])
        self.assertNotRegex(rows["What would help"], r"at least \d|toward [+-][XYZ]")
        c, = next(f for f in doc["findings"] if f["aspect"] == "nominal")["changes"]
        self.assertEqual([c[k] for k in ("amount_mm", "checker_mm", "direction")], [None] * 3)
        self.assertNotRegex(project_report.format_project_text(r), r"toward \+X")

    def test_touching_while_sliding(self):
        """p slides along X over a bump that touches it from below. "Toward +X" is only met later. The bump lowered by 0.4 passes; moved by 0.4 along X it does not."""
        def at(dx, dz):
            return self.result({"p": box(0, 0, 0, 10, 10, 5), "w": box(20 + dx, 0, -5 - dz, 5, 10, 5)}, MOVE.format("[1.0, 0.0, 0.0]", 0.0, 40.0, 0.3))
        r = at(0, 0)
        self.assertNotRegex(self.rows(r)[0]["What would help"], r"toward [+-]X")
        self.assertEqual([x["verdict"]["overall"] for x in (r, at(0.4, 0), at(0, 0.4))], ["FAIL", "FAIL", "PASS"])

    def test_a_wall_at_the_end_keeps_its_direction(self):
        """p goes 10 along X and ends 0.1 before a wall, 0.3 asked: there +X is the way out, by 0.2 and what a proof takes. The amount is followed."""
        def at(gap):
            return self.result({"p": box(0, 0, 0, 10, 10, 5), "w": box(20 + gap, 0, 0, 5, 10, 5)}, MOVE.format("[1.0, 0.0, 0.0]", 0.0, 10.0, 0.3))
        r = at(0.1)
        e, = enough.of_requirement(r["requirements"][0]).values()
        self.assertEqual(e["direction"], "+X")
        self.assertGreaterEqual(e["amount_mm"], 0.205)
        self.assertEqual(at(0.1 + e["amount_mm"])["verdict"]["overall"], "PASS")


class FirstPage(Scene):
    def test_a_tiny_gap_is_no_zero(self):
        rows, _ = self.rows(self.result({"p": box(0, 0, 0, 10, 10, 5), "w": box(0, 0, 5.0003, 10, 10, 5)}, GAP.format('"w"', 0.3)))
        self.assertRegex(rows["Smallest gap"], r"^0\.0003 mm")

    def test_every_part_and_the_limit(self):
        """Two parts are checked against w; the one 100 mm away is settled by its box. Both stand there, and so does the limit."""
        for x in (0.4, 100.0):
            with self.subTest(x):
                rows, _ = self.rows(self.result({"p": box(0, 0, 0, 10, 10, 5), "q": box(20, 0, 0, 10, 10, 5), "w": box(0, 0, 5 + x, 30, 10, 5)}, GAP.format('"w"', 0.3).replace('["p"]', '["p", "q"]')))
                self.assertTrue(rows["What is checked"].endswith(": p and q"), rows["What is checked"])
                self.assertIn("0.300 mm", rows["Required"])

    def test_a_declared_end_stop(self):
        q = {"record": {"occurrences": [{"role": "moving", "solids": ["@1:p"]}, {"role": "obstacles", "solids": ["@1:w"]}, {"role": "stop", "solids": ["@1:s"]}]}}
        s = scope.of(q, ["@1:p", "@1:w", "@1:s"])
        self.assertEqual((s["against"], s["left_out"], [x["solid"] for x in s["stops"]]), (["@1:w"], [], ["@1:s"]))
        self.assertEqual(scope.view(q)["stops"], s["stops"])
        self.assertIn("s: the declared end stop", scope.line(s))
        self.assertNotIn("stops", scope.view({"record": {"occurrences": q["record"]["occurrences"][:2]}}))

    def test_the_number_beside_an_end_stop(self):
        """1.978599 mm more than the 0.1668505 mm required is a gap of 2.1454495 mm: "at least 2.145", rounded down. A result that is not current proves no number."""
        stop = {"stops": [{"solid": "@1:stop", "says": scope.STOPS}]}
        f = {"verdict": "PASS", "kind": "move", "coverage": stop, "margin": {"requirement_mm": 0.1668505, "margin_mm": 1.9785998, "value_mm": 2.1459, "proved_mm": 1.978599}}
        self.assertIn("Proven for the whole way, the end stop apart: at least 2.145 mm.", plainpage._between(f, {"kind": "translation"}, {"current": True}))
        self.assertNotIn("roven", plainpage._between(f, {"kind": "translation"}, {"current": False}))

    def test_where_nothing_is_decided(self):
        self.assertEqual(plainpage._where_open((0, 0), lambda v: "at the start of the motion"), "at the start of the motion")
        self.assertEqual(plainpage._where_open((0, 5), lambda v: "at the start of the motion" if not v else "5.000 mm after the start of the motion"),
                         "from the start of the motion to 5.000 mm after the start of the motion")

    def test_no_advice_is_said(self):
        for name in ("jam.json", "field_logger.json"):
            r = json.loads((Path(__file__).parent / "fixtures" / "results" / name).read_text())
            doc = evidence.build_evidence(r, "/x.json", sha256="0" * 64, origin="run", proof={"checks": {}}, current=True)
            for f in doc["findings"]:
                if f["kind"] in plainpage.SILENT and f["verdict"] == "FAIL" and f["aspect"] != "tolerance":
                    page = plainpage._check("c", f, None, next((m for m in doc["motions"] if m["id"] == f.get("motion_id")), None), str, {"current": True}, lambda f: "x")
                    self.assertIn("No advice is worked out for a lift-off, a slide or a hinge", page)
                    return
        self.fail("no such recorded check")


class Files(Scene):
    def test_a_check_twice_or_missing(self):
        r = self.result({"p": box(0, 0, 0, 10, 10, 5), "w": box(0, 0, 6, 10, 10, 5)}, GAP.format('"w"', 0.3) + GAP.format('"w"', 0.2).replace('"gap"', '"other"'))
        self.assertEqual(ownership.not_whole(r), [])
        self.assertEqual([c for c, _m in ownership.not_whole({**r, "requirements": r["requirements"] + r["requirements"][:1]})], ["check_twice"])
        gone = ownership.not_whole({**r, "requirements": r["requirements"][:1]})
        self.assertEqual([c for c, _m in gone], ["check_missing"])
        self.assertIn("other", gone[0][1])

    def test_no_recorded_result_is_called_incomplete(self):
        n = 0
        for p in [*(Path(__file__).parent / "fixtures" / "results").glob("*.json"), *(Path(__file__).parents[1] / "examples").rglob("*.json")]:
            r = json.loads(p.read_text())
            if isinstance(r, dict) and r.get("kind") == "motioncheck.project_result" and all(isinstance(q, dict) and q.get("id") for q in r.get("requirements") or []):
                n += 1
                self.assertEqual(ownership.not_whole(r), [], p.name)
        self.assertGreater(n, 8)

    def test_a_command_can_be_typed(self):
        self.assertEqual(private.runs("run `motioncheck project pin /a b/p.toml` once"), "run `motioncheck project pin '/a b/p.toml'` once")
        for same in ("run `motioncheck project pin PROJECT.toml`", "run `motioncheck project pin '/a b/p.toml'`"):
            self.assertEqual(private.runs(same), same)


class Rows(Scene):
    def test_each_margin_with_its_place(self):
        """Before: v 0.25 and w 0.55, 0.3 asked: -0.05 at v. After: v 0.80 and w 0.32: +0.02 at w. No line gives both to one of them."""
        def at(v, w, n):
            return self.result({"p": box(0, 0, 0, 10, 10, 5), "v": box(10 + v, 0, 0, 5, 10, 5), "w": box(0, 0, 5 + w, 10, 10, 5)}, GAP.format('"v", "w"', 0.3), n)
        said = compare.format_comparison_text(compare.compare(at(0.25, 0.55, "a"), at(0.80, 0.32, "b")))
        self.assertEqual(said.count("margin -0.0500 mm at p / v -> +0.0200 mm at p / w"), 2)
        self.assertNotIn("-0.0500 -> +0.0200", said)

    def test_the_row_of_a_seat(self):
        """Beyond the seat 1.0 mm were measured where 0.3 are asked: +0.7. The row held 3.0 and 0.1, which are of the seat."""
        it = {"kind": "seat_pair", "value_mm": 3.0, "requirement_mm": 0.1, "margin_mm": 0.7, "local_margin_mm": 2.9, "clear_segment_margin_mm": 0.7, "floor_mm": 0.3}
        self.assertEqual(statements.seat_row(it), (1.0, 0.3))
        for same in ({**it, "margin_mm": 2.9}, {**it, "kind": "pair"}, {**it, "floor_mm": None}, {}):
            self.assertIsNone(statements.seat_row(same))


class Holes(Scene):
    def scene(self, deg):
        """A board of 1.6 with four holes of 3.2, one of them tilted, over four posts."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        cyl = lambda p, d, r, h: BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p), gp_Dir(*d)), r, h).Shape()  # noqa: E731
        a, board, base = math.radians(deg), box(-5, -5, 5, 70, 50, 1.6), box(-6, -6, -2, 72, 52, 2)
        for x, y, t in ((0, 0, 0), (60, 0, 0), (60, 40, 0), (0, 40, a)):
            d = (math.sin(t), 0, math.cos(t))
            board = BRepAlgoAPI_Cut(board, cyl((x - 11.8 * math.tan(t), y, -6), d, 1.6, 24)).Shape()
            base = BRepAlgoAPI_Fuse(base, BRepAlgoAPI_Cut(cyl((x, y, -2), (0, 0, 1), 3, 7), cyl((x, y, 0), (0, 0, 1), 1.05, 20)).Shape()).Shape()
        return {"board": board, "base": base}

    CHECK = ('[[requirement]]\nid = "holes"\nkind = "pcb_mounting"\nboard = "board"\nmounts = ["base"]\nexpected_holes = 4\nscrew_diameter_mm = 2.5\nhole_diameter_range_mm = [2.5, 3.6]\n'
             'max_angle_deg = 2.0\nmax_offset_mm = 0.25\nmax_seating_gap_mm = 0.1\nmin_radial_clearance_mm = 0.1\nbasis = "own"\n')

    def test_a_tilted_hole_is_one_hole(self):
        for deg in (0.0, 0.4, 5.0):
            with self.subTest(deg):
                r = self.result(self.scene(deg), self.CHECK)
                q = r["requirements"][0]
                holes = q["result"]["holes"]
                self.assertEqual((len(holes), r["verdict"]["overall"]), (4, "INCONCLUSIVE" if deg else "PASS"))
                if deg:
                    self.assertEqual([x["code"] for x in q["reasons"]], ["tilted_hole"])
                    one, = [h for h in holes if h["reasons"]]
                    self.assertAlmostEqual(one["tilt_deg"], deg, places=4)
                    self.assertAlmostEqual(one["size_mm"], 3.2, places=5)
                    for said in (project_report.format_project_text(r), " ".join(self.rows(r)[0].values())):
                        self.assertIn("not at right angles", said)


if __name__ == "__main__":
    unittest.main()
