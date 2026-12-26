"""Audit of rc3, findings 3 to 6, in the Workbench and its command line: what a distance of 0 says, brackets and plotted bounds, and the command under a report.
(Finding 1: modules/baseline/ecad/tests/test_pairs.py. Finding 2: tests/test_phase19_words.py.) Expected answers from the shapes, written before the repair."""
import html
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))
from motioncheck import bounds, overlaps  # noqa: E402
from workbench.server import evidence, ownership, plainpage, report  # noqa: E402

HEAD = '[project]\nname = "F"\nunits = "mm"\n[inputs]\na = "a.step"\n[parts]\npart = { input = "a", select = "part" }\nwall = { input = "a", select = "wall" }\n'
REST = '[[requirement]]\nid = "room"\nkind = "clearance"\nparts = ["part"]\nagainst = ["wall"]\nmin_clearance_mm = 0.5\nbasis = "x"\n'
MOVE = ('[[state]]\nid = "all"\npresent = "*"\n[[procedure]]\nid = "p"\nbasis = "x"\n[[procedure.operation]]\nid = "go"\nstate = "all"\nkind = "move"\nmoving = "part"\ndirection = [1.0, 0.0, 0.0]\n'
        'from_mm = 0.0\nto_mm = {}\nmin_clearance_mm = 0.5\nband_mm = 0.005\nobstacles = ["wall"]\nbasis = "x"\n')


class Scenes(unittest.TestCase):
    """Two cubes of 2 mm, and what the checker's own run records of them."""

    def setUp(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-audit-")))
        self.addCleanup(shutil.rmtree, self.d, True)

    def result(self, wall, what=REST, part=(2, 2, 2)):
        from motioncheck import project
        from workbench.tests.test_phase17_prove import box, write_step
        write_step(self.d / "a.step", {"part": box(0, 0, 0, *part), "wall": wall if not isinstance(wall, float) else box(2 + wall, 0, 0, 2, 2, 2)})
        (self.d / "p.toml").write_text(HEAD + what)
        return project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None)

    def evidence(self, r):
        return evidence.build_evidence(r, "x", sha256="0" * 64, origin="run", proof={"checks": {}}, current=True)

    def words(self, r):
        """What every surface says of it: terminal, first page, table of the record, findings."""
        from motioncheck import project_report
        doc = self.evidence(r)
        f = doc["findings"][-1]
        rows = plainpage._check("room", f, None, next(iter(doc["motions"]), None), lambda x: x.split(":")[-1], {}, lambda f: f["verdict"])
        return f, "\n".join([project_report.format_project_text(r), project_report.format_project_text(r, True), html.unescape(re.sub(r"<[^>]*>", " ", rows)), html.unescape(re.sub("<[^>]*>", " ", report._zero(plainpage.deciding(f)))),
                             *(str(c["text"]) for c in f.get("changes") or []), str((f.get("change") or {}).get("text")), *(f.get("lines") or [])])


class Zeros(Scenes):
    """The checker calls up to 0.0001 mm contact and writes 0 for it. 4e-7 and 5e-5 apart: no overlap, 0.5 is missing. 1 mm into each other: 4 mm3 are shared, an overlap."""

    def test_two_cubes(self):
        for gap, over in ((4e-7, False), (5e-5, False), (0.0, False), (-1.0, True)):
            with self.subTest(gap=gap):
                f, said = self.words(self.result(float(gap)))
                self.assertEqual((f["verdict"], f["margin"]["value_mm"], f["margin"]["overlap"], f["items"][0]["overlap"]), ("FAIL", 0.0, over, over))
                if over:
                    self.assertIn("overlap", said)
                    self.assertIn("more than 0.500 mm", said)
                    self.assertIn("how far is not recorded", said)
                else:
                    self.assertIn("touch, or are at most 0.0001 mm apart", said)
                    self.assertNotIn("overlap", said)
                    self.assertNotIn("more than 0.500", said)
                    self.assertIn("0.500 mm", said)
                    self.assertIn("separate them, so that a gap of at least 0.506 mm remains for a PASS", said)
        self.assertEqual(self.evidence(self.result(0.506))["findings"][0]["verdict"], "PASS")                  # and it is one

    def test_one_inside_the_other(self):
        from workbench.tests.test_phase17_prove import box
        f, said = self.words(self.result(box(0.5, 0.5, 0.5, 1, 1, 1)))
        self.assertIs(f["margin"]["overlap"], True)
        self.assertNotIn("0.0001", said)

    def test_a_motion(self):
        """The part goes 3 mm to the wall: it touches at the end. With 5.5 mm it goes in: an overlap; the two touch at 3 and overlap from there on."""
        for way, over in ((3.0, False), (5.5, True)):
            doc = self.evidence(self.result(3.0, MOVE.format(way)))
            m, f = doc["motions"][0], next(f for f in doc["findings"] if f.get("aspect") != "procedure")
            self.assertIs(f["margin"]["overlap"], over)
            self.assertIs(m["limiting"]["overlap"], over)
            self.assertIs(m["worst"]["overlap"], over)
            for t in m["tracks"]["sampled"]:
                self.assertIs(t["overlap"], t["value"] > 3.0001, t)
        self.assertTrue(any(x["kind"] == "interference" and x["volume_mm3"] > 1 for x in m["tracks"]["certified"]))

    def test_what_the_record_does_not_say(self):
        for record, value, want in (({"pairs": [{"a": "@1:p", "b": "@1:w", "distance_mm": 0.0, "overlap_mm3": None, "contained": False}]}, 0.0, None),
                                    ({"pairs": [{"a": "@1:p", "b": "@1:w", "distance_mm": 0.0, "overlap_mm3": 0.0005}]}, 0.0, None),       # some volume, below the checker's own tolerance
                                    ({"pairs": [{"a": "@1:p", "b": "@1:w", "distance_mm": 0.0, "contained": True}]}, 0.0, True),
                                    ({"pairs": [{"a": "@1:p", "b": "@1:x", "overlap_mm3": 5.0}]}, 0.0, None),                               # another pair
                                    ({"pairs": [{"moving": "p", "obstacle": "w", "contact_intervals": [{"kind": "interference", "overlap_max": 2.0}]}]}, 0.0, True),
                                    ({}, 0.2, False), ({}, 0.0, None), ({}, None, None)):
            self.assertIs(overlaps.of(record, ["@1:p", "@1:w"], value), want, record)
        g = {"value_mm": 0.0, "margin_mm": -0.5, "overlap": None, "requirement_mm": 0.5}
        self.assertEqual(plainpage.zero(g), "touch, overlap, or are at most 0.0001 mm apart")
        self.assertIn("if the parts overlap, which the check does not say, its depth as well", plainpage.left_over(plainpage.deciding({"margin": g, "verdict": "FAIL"}))[1])
        self.assertIn("by 2.500 mm", report._zero(plainpage.deciding({"margin": {**g, "overlap": True, "overlap_mm": 2.5}, "verdict": "FAIL"})))

    def test_a_swing_and_a_slide_say_it_too(self):
        """The door enters the enclosure (177 mm3 shared from 19.42 degrees on), the tray its rail (20 mm3, from 28.0 mm on). Their records name it by `code`; every surface says the same of
        the same place. Of the tray without its side the record names no common volume: nobody knows."""
        for name, over in (("workbench/examples/enclosure/enclosure/enclosure_interior.json", True), ("workbench/tests/fixtures/results/jam.json", True),
                           ("workbench/tests/fixtures/results/side_omitted.json", None)):
            with self.subTest(name):
                doc = self.evidence(json.loads((APP / name).read_text()))
                f = next(f for f in doc["findings"] if f["kind"] in ("swing", "slide") and f["verdict"] == "FAIL")
                m, s = next(m for m in doc["motions"] if m["id"] == f["motion_id"]), f["statements"][0]
                self.assertEqual((s["value"], s["overlap"], f["margin"]["overlap"], m["limiting"]["overlap"]), (0.0, over, over, over))
                self.assertEqual((s["begins"], s["difference_at_least"]), (over is True,) * 2)

    def test_nobody_concludes_it_from_the_zero(self):
        """No text of the server or of the pages says overlap or touching beside a comparison with 0: they ask overlaps.py."""
        for f in (APP / "workbench" / "server" / "plainpage.py", APP / "workbench" / "server" / "report.py", APP / "workbench" / "server" / "evidence.py"):
            for n, line in enumerate(f.read_text().splitlines(), 1):
                if re.search(r"<= ?0\b|== ?0\b", line) and not line.lstrip().startswith("#"):
                    self.assertIsNone(re.search(r"\"[^\"]*(?:overlap|touch)[^\"]* [^\"]*\"", line.split("#")[0]), (f.name, n, line.strip()))


class Outward(unittest.TestCase):
    def test_the_true_place_lies_in_it(self):
        rnd = random.Random(20)
        for _ in range(4000):
            true, width = rnd.uniform(-50, 50), rnd.choice((0.0, 1e-7, 0.0005, 0.01))
            lo, hi = round(true - width, 6), round(true + width, 6)
            for digits in (6, 4, 3):
                a, b = overlaps.outward(lo, hi, digits)
                self.assertTrue(a <= true <= b, (true, lo, hi, a, b))
                self.assertLessEqual(b - a, hi - lo + 1e-6 + 2.1 * 10 ** -digits)
        self.assertEqual(overlaps.outward(0.207350, 0.208984), (0.207349, 0.208985))                         # the audit's: the crossing is at 0.2073496
        self.assertTrue(0.207349 <= 0.2073496 <= 0.208985)


class Lines(Scenes):
    """The chart of the bare command line. A block goes along X past a wall that is g beside its way at first: the gap is sqrt(g2 + max(0, x)2), known everywhere."""

    def drawn(self, page, stroke=4.0, W=760, H=300):
        """[(station, bound)] of every line that claims a bound, back from the pixels of the page."""
        ticks = [(float(y), float(v)) for y, v in re.findall(r'<text class="tick" x="50" y="([\d.]+)" text-anchor="end">([\d.e+-]+)</text>', page)]
        (y0, v0), (y1, v1) = ticks[0], ticks[-1]
        for points in re.findall(r'points="([^"]*)" class="proved"', page):
            yield [((float(p.split(",")[0]) - 56) / (W - 140) * stroke, v0 + (float(p.split(",")[1]) + 4 - y0) / (y1 - y0) * (v1 - v0)) for p in points.split()]

    def test_no_point_above_the_truth(self):
        from motioncheck import check, report as raw, rules
        from workbench.tests.test_phase17_prove import box, write_step
        for g in (0.7023496, 0.2, 0.0513337):
            write_step(self.d / "s.step", {"block": box(0, 0, 0, 2, 2, 2), "wall": box(-6, 2 + g, 0, 6, 1, 2)})                      # it ends where the block begins, and the block goes away from it
            (self.d / "r.toml").write_text('[check]\nname = "slide"\nassembly = "s.step"\n[motion]\nmoving = ["block"]\ndirection = [1, 0, 0]\ntravel = 4.0\n[clearance]\nmin = 0.05\nobstacles = ["wall"]\n')
            r = check.run_rule(rules.load_rule(str(self.d / "r.toml")), progress=lambda *a: None)
            v = raw.normalize(r)
            page = raw.render_html(v)
            lines = list(self.drawn(page))
            self.assertEqual(len(lines), 1)
            for line in (lines[0], raw.lower_bound_envelope(v["pairs"][0]["profile"], v["cap"])):
                self.assertGreater(max(y for _x, y in line), 0.5 * g)
                for (a, fa), (b, fb) in zip(line, line[1:]):
                    for k in range(21):
                        x = a + (b - a) * k / 20
                        self.assertLessEqual(fa + (fb - fa) * k / 20, math.hypot(g, max(0.0, x)) + 1e-9, (g, x))
            v["open"] = True                                                                                   # curved parts: no line, and no word of one
            self.assertEqual(list(self.drawn(raw.render_html(v))), [])
            self.assertNotIn("proven lower bound", raw.render_html(v))

    def test_two_samples_that_prove_nothing_between_them(self):
        """0.2 at both ends, 0.8 apart: in the middle nothing is proven. The old line said 0.1 half way."""
        from motioncheck.report import lower_bound_envelope
        line = lower_bound_envelope([(0.0, 0.2), (0.8, 0.2)], 1.3)
        at = lambda x: next(fa + (fb - fa) * (x - a) / (b - a) for (a, fa), (b, fb) in zip(line, line[1:]) if a <= x <= b and b > a)  # noqa: E731
        self.assertEqual(at(0.4), 0.0)
        self.assertLessEqual(at(0.1), 0.1)

    def test_pixels(self):
        rnd = random.Random(3)
        for _ in range(300):
            w, h, stroke, top = 620.0, rnd.uniform(100, 240), rnd.uniform(0.5, 40), rnd.uniform(0.2, 5)
            to_x, to_y = (lambda s: 56 + w * s / stroke), (lambda d: 26 + h * (1 - d / top))
            prof = [(0.0, rnd.uniform(0, top)), (stroke, rnd.uniform(0, top))]
            line = bounds.certified_line(prof, 9.0)
            back = [((float(p.split(",")[0]) - 56) / w * stroke, top * (1 - (float(p.split(",")[1]) - 26) / h)) for p in bounds.pixels(line, to_x, to_y, h / top / (w / stroke)).split()]
            for (a, fa), (b, fb) in zip(back, back[1:]):
                for k in range(9):
                    x = a + (b - a) * k / 8
                    true = max(prof[0][1] - abs(x), prof[1][1] - abs(stroke - x), 0.0)
                    self.assertLessEqual(fa + (fb - fa) * k / 8, true + 1e-9)


def dig(o, path):
    """The row that a statement names: "result.holes[1]", "result.pairs[0].closest"."""
    for name, k in re.findall(r"([A-Za-z_]+)|\[(\d+)\]", path):
        o = o[name] if name else o[int(k)]
    return o


def numbers(x, out=None):
    """Every number that stands in a row, and in what it contains."""
    out = [] if out is None else out
    for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else [x]:
        if isinstance(v, (dict, list)):
            numbers(v, out)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(v)
    return out


SEAT = ('[parts]\nblock = { input = "a", select = "block" }\ntray = { input = "a", select = "tray" }\nother = { input = "a", select = "other" }\n[seats.s]\nmoving = "block"\nbase = "tray"\nnormal = [0, 0, 1]\nbasis = "x"\n'
        '[[seats.s.pair]]\nname = "a"\nmoving_near_mm = [0, 0, 0]\nbase_near_mm = [0, 0, 0]\n[[state]]\nid = "all"\npresent = "*"\n[[procedure]]\nid = "p"\nbasis = "x"\n[[procedure.operation]]\nid = "lift"\nstate = "all"\n'
        'kind = "lift_off"\nseat = "s"\nto_mm = %s\nmin_clearance_mm = %s\nnear_seat_mm = 1.0\nnear_seat_floor_mm = 0.05\nobstacles = "*"\nbasis = "x"\n')
BOARD = ('[parts]\npcb = { input = "a", select = "pcb" }\ncase = { input = "a", select = "case" }\n[[requirement]]\nid = "m"\nkind = "pcb_mounting"\nboard = "pcb"\nmounts = ["case"]\nhole_diameter_range_mm = [3.0, 3.4]\n'
         'expected_holes = 2\nscrew_diameter_mm = 2.5\nmin_radial_clearance_mm = 0.1\nmax_offset_mm = 0.25\nmax_angle_deg = 0.5\nmax_seating_gap_mm = 0.1\nbasis = "x"\n')
TOP = '[project]\nname = "F"\nunits = "mm"\n[inputs]\na = "a.step"\n'


class Statements(Scenes):
    """B1 and B2 of the browser review of rc3: a value of one row stood beside the place, or the limit, of another. The scenes and their values are the reviewer's, worked out by hand."""

    def scene(self, what, **parts):
        from motioncheck import project
        from workbench.tests.test_phase17_prove import write_step
        write_step(self.d / "a.step", {k: getattr(v, "wrapped", v) for k, v in parts.items()})
        (self.d / "p.toml").write_text(TOP + what)
        self.last = project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None)
        doc = self.evidence(self.last)
        f = next(f for f in doc["findings"] if f.get("aspect") != "procedure")
        m = next(iter(doc["motions"]), None)
        page = html.unescape(re.sub(r"<[^>]*>", " ", plainpage._check("c", f, None, m, lambda x: x.split(":")[-1], {}, lambda f: f["verdict"]).replace("</tr>", "\n")))
        return f["statements"], {k.strip(): " ".join(v.split()) for k, _, v in (re.sub(r"^\s*(.*?)  ", r"\1\0", x).partition("\0") for x in page.splitlines())}, m

    def lift(self, to, floor, other):
        from workbench.tests.test_phase17_prove import box
        return self.scene(SEAT % (to, floor), tray=box(-40, -30, -5, 80, 60, 5), block=box(-10, -10, 0, 20, 20, 12), other=other)

    def board(self, dx, dz):
        """Two holes of 3.2 mm over two holes of 2.0 mm; a screw of 2.5 mm has 0.35 mm of room."""
        from build123d import Align, Box, Cylinder, Pos
        low = (Align.CENTER, Align.CENTER, Align.MIN)
        pcb, case = Pos(dx, 0, dz) * Box(40, 20, 1.6, align=low), Pos(0, 0, -5) * Box(50, 30, 1, align=low)
        for x in (-15, 15):
            pcb -= Pos(x + dx, 0, dz - 1) * Cylinder(1.6, 5, align=low)
            case += Pos(x, 0, -4.5) * Cylinder(3, 4.5, align=low)
        for x in (-15, 15):
            case -= Pos(x, 0, -4) * Cylinder(1, 6, align=low)
        return self.scene(BOARD, pcb=pcb.solid(), case=case.solid())

    def have(self, s, **want):
        for k, v in want.items():
            if isinstance(v, float):
                self.assertAlmostEqual(s[k], v, 6, (k, s))
            else:
                self.assertEqual(s[k], v, (k, s))

    def test_the_smallest_gap_is_not_where_it_first_was_too_small(self):
        """The guard stands 0.4 away up to Z 20, 0.25 up to 30, 0.1 up to 40. Too close from 7.834 on, beside Z 20; the smallest gap is there from 18 on, beside Z 30."""
        from build123d import Align, Box, Pos
        box = lambda x, y, z, a, b, c: Pos(x, y, z) * Box(a, b, c, align=(Align.MIN,) * 3)  # noqa: E731
        guard = (box(10.4, -10, .5, 9.6, 20, 19.5) + box(10.25, -10, 20, 9.75, 20, 10) + box(10.1, -10, 30, 9.9, 20, 10)).solid()
        some, page, m = self.lift(27.0, 0.3, guard)
        self.have(some[0], role="deciding", quantity="gap", value=0.1, limit=0.3, difference=0.2, side="missing", overlap=False)
        self.assertGreaterEqual(some[0]["at"]["value"], 18 - 0.01)
        self.assertAlmostEqual(some[0]["points_mm"][1][0], 10.1, 4)
        self.assertGreaterEqual(some[0]["points_mm"][1][2], 30 - 0.01)
        first = next(s for s in some if s["role"] == "first")
        self.assertAlmostEqual(first["at"]["value"], 8 - math.sqrt(.09 - .0625), delta=0.02)
        self.assertTrue(0.28 < first["value"] < 0.3, first)
        self.assertAlmostEqual(first["difference"], 0.3 - first["value"], 6)
        self.assertAlmostEqual(first["points_mm"][1][0], 10.25, 4)
        self.assertTrue(page["Smallest measured gap"].startswith("0.100 mm between block and other"), page)
        self.assertNotIn(f"{first['at']['value']:.3f}", page["Smallest measured gap"])
        self.assertTrue(page["Missing"].startswith("0.200 mm where it was measured; "), page)                # (found at the positions tried: between them it can be more, C-SW1)
        self.assertIn(f"{first['at']['value']:.3f}", page["First too close"])
        self.assertEqual([(x["mm"], x["against"]) for x in m["limits"]], [(0.05, "base"), (0.3, "base"), (0.3, "others")])
        for t in m["tracks"]["certified"]:
            if t["kind"] == "violation":
                self.assertEqual(t["requirement_mm"], 0.05 if t.get("stage") == "near_seat" else 0.3, t)

    def test_a_contact_later_on_the_way(self):
        """A shelf at Z 30 over a block that ends at 12: contact at 18, and closer than 0.9 from 17.1 on."""
        from workbench.tests.test_phase17_prove import box
        some, page, _m = self.lift(25.0, 0.9, box(-5, -5, 30, 10, 10, 5))
        self.assertEqual((some[0]["value"], some[0]["limit"], some[0]["side"]), (0.0, 0.9, "missing"))
        self.assertAlmostEqual(some[0]["at"]["value"], 18, 3)
        first = next(s for s in some if s["role"] == "first")
        self.assertAlmostEqual(first["at"]["value"], 17.105, delta=0.01)
        self.assertAlmostEqual(first["value"], 30 - 12 - first["at"]["value"], 5)
        self.assertIn("18.000", page["Smallest measured gap"])
        self.assertNotIn("17.1", page["Smallest measured gap"])

    def test_the_boards(self):
        """Whatever fails is said with its own limit: the offset by 0.6 has 0.35 of screw room too little and 0.35 of offset too much; a board 0.3 above its mounts sits 0.2 too high."""
        some, page, _m = self.board(0, 0)
        self.have(some[0], status="PASS", quantity="screw_room", value=0.35, limit=0.1, difference=0.25, side="spare", sense="min")
        self.assertEqual(page["To spare"], "0.250 mm")
        some, page, _m = self.board(0.6, 0)
        self.have(some[0], status="FAIL", quantity="screw_room", value=-0.25, limit=0.1, difference=0.35, side="missing")
        off = [s for s in some if s["quantity"] == "hole_offset"]
        self.assertEqual(len(off), 2)
        for s in off:
            self.have(s, status="FAIL", value=0.6, limit=0.25, difference=0.35, side="missing", sense="max")
        self.assertEqual(page["Missing"], "0.350 mm")
        some, page, _m = self.board(0, 0.3)
        self.have(some[0], status="FAIL", quantity="seating_gap", value=0.3, limit=0.1, difference=0.2, side="missing", sense="max")
        self.assertNotIn("FAIL", [s["status"] for s in some if s["quantity"] != "seating_gap"])
        self.assertEqual((page["Too much"], page["Required"]), ("0.200 mm", "at most 0.100 mm: gap between the board and its mount"))
        self.assertNotIn("Missing", page)
        self.assertNotIn("less room than required", page["What this covers"])

    def compared(self, *what):
        """The one row of the comparison of two results, and its text."""
        from motioncheck import compare, project
        files = []
        for k, (name, make) in enumerate(what):
            make()
            p = self.d / f"{k}.json"
            r = project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None)
            p.write_text(json.dumps(r))
            files.append((r, str(p)))
        c = compare.compare(files[0][0], files[1][0], before_file=files[0][1], after_file=files[1][1])
        (self.d / "c.json").write_text(json.dumps(c))
        return evidence.build_evidence(c, str(self.d / "c.json"), sha256="0" * 64)["comparison"]["rows"][0], compare.format_comparison_text(c)

    def test_each_side_of_a_comparison_has_its_own_limit(self):
        row, text = self.compared(("a", lambda: self.board(0, 0)), ("b", lambda: self.board(0, 0.3)))
        a, b = row["statements"]["before"], row["statements"]["after"]
        self.have(a, status="PASS", quantity="screw_room", value=0.35, limit=0.1, difference=0.25, side="spare")
        self.have(b, status="FAIL", quantity="seating_gap", value=0.3, limit=0.1, difference=0.2, side="missing")
        self.assertIn("gap between the board and its mount 0.300 mm, required at most 0.100 mm, 0.200 mm too much", row["pairs_note"])
        self.assertIn("limiting: pcb / case, hole at (-15.00, 0.00): gap between the board and its mount 0.3000 mm", text)
        # 1.0 mm apart: 0.5 required before, 1.2 after
        row, _text = self.compared(("a", lambda: self.result(1.0)), ("b", lambda: self.result(1.0, REST.replace("0.5", "1.2"))))
        a, b = row["statements"]["before"], row["statements"]["after"]
        self.have(a, status="PASS", value=1.0, limit=0.5, difference=0.5, side="spare")
        self.have(b, status="FAIL", value=1.0, limit=1.2, difference=0.2, side="missing")
        self.assertEqual([(p["requirement_before_mm"], p["requirement_after_mm"], p["before"]["value_mm"], p["after"]["value_mm"]) for p in row["pairs"]], [(0.5, 1.2, 1.0, 1.0)])
        self.assertIn("0.500 mm required before, 1.200 mm after", row["pairs_note"])

    def test_the_one_that_decides_among_several(self):
        """Four holes, one mount: the solid beside all four has one label ("case"), which is no name of a hole then. Whoever looked a hole up by it got the first one, a good one (set C of the
        independent test designer, C-BH2 and C-BH4). Shifts of the single mounts by hand: (a) one hole 0.3 off, at most 0.25: 0.05 too much, its room 0.05 of 0.02; (b) one hole 0.2 off: room
        0.15, at least 0.2; (c) two bad ones, 0.3 and 0.45 off: the second misses by 0.2 and decides, though it is the later one; (d) all good."""
        from build123d import Align, Box, Cylinder, Pos
        low = (Align.CENTER, Align.CENTER, Align.MIN)
        spots = ((-15, -10), (-15, 10), (15, 10), (15, -10))
        for shifts, room, want in (((0, 0, 0, 0.3), 0.02, ("hole_offset", 0.3, 0.25, 0.05, "missing", 3)), ((0, 0.2, 0, 0), 0.2, ("screw_room", 0.15, 0.2, 0.05, "missing", 1)),
                                   ((0, 0.3, 0, 0.45), 0.02, ("hole_offset", 0.45, 0.25, 0.2, "missing", 3)), ((0, 0, 0, 0), 0.1, ("screw_room", 0.35, 0.1, 0.25, "spare", None))):
            with self.subTest(shifts=shifts):
                pcb, case = Pos(0, 0, 0) * Box(44, 34, 1.6, align=low), Pos(0, 0, -5) * Box(60, 50, 1, align=low)
                for (x, y), d in zip(spots, shifts):
                    pcb -= Pos(x, y, -1) * Cylinder(1.6, 5, align=low)
                    case += Pos(x + d, y, -4.5) * Cylinder(3, 4.5, align=low)
                for (x, y), d in zip(spots, shifts):
                    case -= Pos(x + d, y, -4) * Cylinder(1, 6, align=low)
                what = BOARD.replace("expected_holes = 2", "expected_holes = 4").replace("min_radial_clearance_mm = 0.1", f"min_radial_clearance_mm = {room}").replace("case = {", "case1 = {").replace(
                    '"case"', '"case1"')
                some, page, _m = self.scene(what, pcb=pcb.solid(), case1=case.solid())
                quantity, value, limit, left, side, k = want
                self.have(some[0], role="deciding", quantity=quantity, value=value, limit=limit, difference=left, side=side)
                q = self.last["requirements"][0]
                self.assertEqual(len({it["key"] for it in q["items"]}), 4)
                if k is not None:
                    x, y = spots[k]
                    self.assertEqual([round(c, 3) for c in some[0]["point_mm"][:2]], [x, y])                          # the hole, and not the axis of its mount
                    self.assertAlmostEqual(some[0]["points_mm"][0][0], x, 3)
                    self.assertAlmostEqual(some[0]["points_mm"][0][1], y, 3)
                    self.assertIn(f"hole at ({x:.2f}, {y:.2f})", some[0]["of"])
                    item = next(it for it in q["items"] if it["key"] == f"hole:{some[0]['of']}")                       # and who looks it up by its name gets this one
                    self.assertEqual((item["status"], [round(c, 3) for c in item["where"]["xyz_mm"][:2]]), ("FAIL", [x, y]))

    def test_a_tolerance_case(self):
        """1.0 apart, 0.5 required, play along X. +/-0.3: 0.7 at worst, 0.2 to spare. +/-0.8: 0.2, 0.3 missing. +/-1.5: 0.5 into each other; the record has a distance of 0 there, and the
        checker's amount of 0.5 does not even reach the minimum (1.0 would)."""
        from motioncheck import project_report
        for play, value, left, side in ((0.3, 0.7, 0.2, "spare"), (0.8, 0.2, 0.3, "missing"), (1.5, 0.0, 0.5, "missing")):
            r = self.result(1.0, REST + f'[[tolerance]]\nid = "play"\nkind = "placement"\nparts = ["part"]\nx_mm = {play}\nbasis = "x"\n')
            rest, tol = self.evidence(r)["findings"]
            self.have(rest["statements"][0], value=1.0, limit=0.5, difference=0.5, side="spare", scenario=None)
            s, = tol["statements"]
            self.have(s, value=value, limit=0.5, difference=left, side=side, status="PASS" if side == "spare" else "FAIL")
            self.assertIn(f"+{play:.3f} mm", s["scenario"])
            said = [project_report.format_project_text(r), *(c["text"] for c in tol.get("changes") or [])]
            if play == 1.5:
                self.assertIsNone(s["overlap"])
                self.assertIsNone(tol["changes"][0]["checker_mm"])
                for x in said:
                    self.assertIn("the depth of an overlap comes on top of this amount", x)
                    self.assertNotIn("this reaches the minimum alone", x)
            elif play == 0.8:
                self.assertIn("this reaches the minimum alone", said[0])
                self.assertEqual(tol["changes"][0]["checker_mm"], 0.3)

    def test_the_command_line_says_it_too(self):
        from motioncheck import project, project_report
        self.board(0, 0.3)
        r = project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None)
        for text in (project_report.format_project_text(r), project_report.format_project_text(r, True), html.unescape(re.sub(r"<[^>]*>", " ", project_report.render_project(r)))):
            self.assertIn("gap between the board and its mount 0.3000 mm, required at most 0.1000 mm, 0.2000 mm too much", text)
            for line in text.splitlines():
                self.assertFalse("FAIL" in line and "margin +0.25" in line, line)

    def test_a_place_is_one_row(self):
        """designer rev A: the depth of 0.5 was measured 4 mm into the stroke, near Z 27; the first contact is at 2 mm, at Z 28. The checker's item has the point of the one beside the stroke of the
        other. enclosure_interior: the door is first too close at 17.206 degrees, and closest at 19.357."""
        from motioncheck import compare, project_report
        raw = json.loads((APP / "workbench" / "examples" / "designer" / "revA.json").read_text())
        words = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())  # noqa: E731
        page = project_report.render_project(raw)
        self.assertEqual(raw["procedures"][0]["operations"][0]["requirement"]["items"][0]["where"]["at_stroke_mm"], 2.0)
        self.assertIn("section plane Z = 27.00 ; 4.000 mm into the stroke", words(page))
        self.assertNotIn("Z = 27.00 ; 2.000 mm", words(page))                               # (module / housing, which passes, is closest at 2 mm: its own row)
        f = next(f for f in self.evidence(raw)["findings"] if f.get("aspect") != "procedure")
        for w in (f["where"], f["items"][0]["where"], f["changes"][0]["where"]):
            self.assertEqual((w["xyz_mm"], w["at_stroke_mm"], w.get("mover_xyz_mm")), ([0.0, 3.75, 27.0], 4.0, None))
        text = compare.format_comparison_text(compare.compare(raw, raw))
        self.assertIn("4.000 mm into the stroke", text)
        self.assertNotIn("Z = 27.00; 2.000 mm", text)
        raw = json.loads((APP / "workbench" / "examples" / "enclosure" / "enclosure" / "enclosure_interior.json").read_text())
        page = words(project_report.render_project(raw))
        self.assertIn("overlap beginning at angle = 19.357 deg", page)
        self.assertIn(f"{project_report.FIRST} ; XYZ", page)
        self.assertIn("at 17.206 deg", page)

    def halves_in_words(self, r, verdict, doc):
        """PASS and FAIL are of the check as it is stated. Its halves have six phrases, on the terminal, in the HTML of the command line, in a comparison and in the record's table."""
        from motioncheck import compare, project_report
        words = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())  # noqa: E731
        both = "as drawn: meets the limit; with tolerances: " + ("meets the limit" if verdict == "PASS" else "does not meet the limit")
        for text in (project_report.format_project_text(r), project_report.format_project_text(r, True), words(project_report.render_project(r)), compare.format_comparison_text(compare.compare(r, r)),
                     words(project_report.render_comparison(compare.compare(r, r)))):
            self.assertIn(verdict, text)
            self.assertNotRegex(text, r"nominal (PASS|FAIL)|(PASS|FAIL) nominal|(tolerance|tolerances:) (PASS|FAIL)|(PASS|FAIL) within")
            if verdict == "FAIL":
                text = re.sub(r"PASS\{|PASS after|[aA] PASS takes|PASS needs a proof|for a PASS|PASS is not allowed|PASS allowed: \w+", "", text)       # (a style; sentences about the word; the gate)
                self.assertNotIn("PASS", text)
        self.assertIn(f"room (clearance): {verdict}; {both}", project_report.format_project_text(r))
        rows = [(v, top["value"], bool(m.get("proved_mm"))) for _n, v, _w, m, top, _f in report._rows(doc["findings"])]
        self.assertEqual([v for v, _x, _p in rows], [verdict, "as drawn: meets the limit", both.split("; ")[1]])
        self.assertEqual([x for _v, x, _p in rows], [0.7, 1.0, 0.7] if verdict == "PASS" else [0.2, 1.0, 0.2])
        self.assertFalse(any("PASS" in f["headline"] for f in doc["findings"]) and verdict == "FAIL", [f["headline"] for f in doc["findings"]])

    def report(self, r):
        """The first page of an exported report, as {the heading of a check: {row: text}}."""
        doc, out = self.evidence(r), {}
        page = plainpage.render(doc, r, {"current": True}, lambda x: x.split(":")[-1], {}, False, lambda f: f["verdict"], lambda v: v, "now")
        for part in page.split("<h2>")[1:]:
            head, _, rest = part.partition("</h2>")
            out[html.unescape(head)] = {html.unescape(k): " ".join(html.unescape(re.sub(r"<[^>]*>", " ", v)).split()) for k, v in re.findall(r"<tr><th>(.*?)</th><td>(.*?)</td></tr>", rest, re.S)}
        return doc, out

    def test_a_check_with_tolerances_has_the_verdict_with_tolerances(self):
        """Set C, C-TO1 to C-TO3, by hand: 1.0 apart as drawn, 0.5 required. Play 0.8: 0.2 at worst, FAIL, 0.3 missing. Play 0.3: 0.7 at worst, PASS, 0.2 to spare. The drawing alone has 0.5 to spare:
        that stands beside it, says that it is the drawing, and is neither the heading nor the number of the check. The same for a way of 0.1."""
        play = '[[tolerance]]\nid = "play"\nkind = "placement"\nparts = ["part"]\n{}_mm = {}\nbasis = "x"\n'
        for x, verdict, gap, row, left in ((0.8, "FAIL", "0.200 mm", "Missing", "0.300 mm"), (0.3, "PASS", "0.700 mm", "To spare", "0.200 mm")):
            self.last = self.result(1.0, REST + play.format("x", x))
            doc, page = self.report(self.last)
            (head, rows), = page.items()
            self.assertEqual(head, f"room: {verdict}")
            self.assertTrue(rows["Smallest gap"].startswith(f"{gap} between part and wall"), rows)
            self.assertEqual(rows[row], left)
            self.assertEqual(rows["With tolerances"], "meets the limit" if verdict == "PASS" else "does not meet the limit")
            self.assertTrue(rows["As drawn"].startswith("meets the limit: 1.000 mm between part and wall") and rows["As drawn"].endswith("to spare: 0.500 mm. This is without the declared tolerances."), rows)
            self.assertEqual("Proven" in rows, verdict == "PASS")
            self.assertNotIn("0.499", rows.get("Proven", ""))                                # (of the drawing alone)
            self.halves_in_words(self.last, verdict, doc)
        # along Y past the wall, 1.0 from it in X: the play of 0.8 takes the gap to 0.2 on the whole way
        way = MOVE.format(0.1).replace("[1.0, 0.0, 0.0]", "[0.0, 1.0, 0.0]")
        doc, page = self.report(self.result(1.0, way + play.format("x", 0.8)))
        (head, rows), = page.items()
        self.assertTrue(head.endswith(": FAIL"), head)
        self.assertTrue(rows["Smallest measured gap"].startswith("0.200 mm between part and wall"), rows)
        self.assertEqual(rows["Missing"], "0.300 mm")
        f = next(f for f in doc["findings"] if f.get("aspect") == "operation")
        self.have(f["statements"][0], role="deciding", status="FAIL", value=0.2, difference=0.3, side="missing")
        self.assertIn("+0.800 mm", f["statements"][0]["scenario"])
        self.have(f["statements"][1], role="other", status="PASS", value=1.0, scenario=None)
        self.assertEqual((f["margin"]["value_mm"], round(f["margin"]["margin_mm"], 6), f["margin"]["kind"]), (0.2, -0.3, "worst_checked_scenario"))
        tol = next(t for t in doc["findings"] if t.get("aspect") == "tolerance")
        self.assertEqual(f["where"], tol["where"])                                             # the place of the case that decides, with the position on the way
        self.assertIn("+0.800 mm", f["where"]["scenario"]["text"])
        self.assertIsInstance(f["where"]["value"], float)

    def test_a_contact_that_is_no_seat(self):
        """C-LO4: the block stands on a second pad that the seat does not name. That contact decides, at the start, and no gap with something to spare stands beside the FAIL."""
        from build123d import Align, Box, Pos
        solid = lambda x, y, z, a, b, c: Pos(x, y, z) * Box(a, b, c, align=(Align.MIN,) * 3)  # noqa: E731
        tray = (solid(-20, -20, -5, 40, 40, 3) + solid(-9, -9, -2, 6, 6, 2) + solid(3, 3, -2, 6, 6, 2)).solid()
        some, page, _m = self.scene(SEAT.replace("moving_near_mm = [0, 0, 0]\nbase_near_mm = [0, 0, 0]", "moving_near_mm = [-6, -6, 0]\nbase_near_mm = [-6, -6, 0]") % (10.0, 0.3),
                                    tray=tray, block=solid(-10, -10, 0, 20, 20, 5), other=solid(100, 0, 0, 5, 5, 5))
        self.have(some[0], role="deciding", status="FAIL", value=0.0, overlap=False, limit=0.05, difference=0.05, side="missing", difference_at_least=False)
        self.assertEqual(some[0]["at"]["value"], 0.0)
        self.assertNotIn("To spare", page)
        self.assertEqual(page["Missing"], "0.050 mm")
        self.assertIn("at the start of the motion", page["Smallest measured gap"])
        self.assertNotIn("-0.0", page.get("Where", ""))

    def test_rows_of_other_kinds(self):
        """Records as the checker writes them, cut down to what is read. C-PL3: a plug 0.1 too wide on each side has no closest place in the record; its depth decides, and not the panel that it
        clears. C-SW1: 0.438 was found at the positions tried, it is 0.416 between two of them: 0.062 is missing there, and it can be more. C-SW2: nothing was measured, 0.416 is proven."""
        of = evidence.statements.of
        pairs = [{"moving": "plug", "obstacle": "panel", "status": "PASS", "requirement_mm": 0.5, "closest": {"distance_mm": 0.8, "travel_mm": -4.0, "stroke_mm": 16.0}},
                 {"moving": "plug", "obstacle": "socket", "status": "FAIL", "requirement_mm": 0.0, "allowed_contact": "usb_mating", "closest": None,
                  "dimension": {"overlap_mm": 0.1, "xyz_mm": [0.0, 1.0, 0.0]}, "violations": [{"s_from": -6.5, "min": 0.0, "kind": "interference", "overlap_max": 0.0066}]}]
        res = {"stroke": {}, "requirement": {"band_mm": 0.005}, "pairs": pairs, "first_violation": {"moving": "plug", "obstacle": "socket", "kind": "interference", "travel_mm": -6.5, "stroke_mm": 13.5}}
        some = of({"kind": "usb_mating", "verdict": "FAIL", "result": res})
        self.have(some[0], role="deciding", status="FAIL", between=["plug", "socket"], overlap=True, overlap_mm=0.1, limit=0.0, difference=0.1, side="missing", at=None, point_mm=[0.0, 1.0, 0.0])
        self.assertEqual([(s["role"], s["status"], s["between"][1]) for s in some[1:]], [("other", "PASS", "panel"), ("first", "FAIL", "socket")])
        pairs[1]["dimension"] = None                                                         # without a depth: the first stretch that fails
        some = of({"kind": "usb_mating", "verdict": "FAIL", "result": res})
        self.have(some[0], role="deciding", row="result.pairs[1].violations[0]", overlap=True, difference_at_least=True)
        self.assertEqual(some[0]["at"]["value"], -6.5)
        rule = {"min_clearance_mm": 0.5, "band_mm": 0.005}
        lim = {"pair": ["@1:arm", "@1:post"], "criterion": "floor", "worst_observed_mm": 0.438, "at_deg": 35.86, "margin_mm": -0.062}
        ff = {"angle_deg": 35.04, "pair": ["@1:arm", "@1:post"], "distance_mm": 0.495, "stage": "non_separated", "kind": "below_minimum"}
        some = of({"kind": "swing", "verdict": "FAIL", "result": {"requirement": rule, "limiting": lim, "first_failure": ff}})
        self.have(some[0], role="deciding", value=0.438, difference=0.062, side="missing", sampled=True)
        self.have(some[1], role="first", value=0.495, sampled=False)
        self.assertTrue(plainpage.left_over(some[0])[1].startswith("0.062 mm where it was measured; between the measured positions it can be more"))
        self.assertIn("0.0620 mm missing where it was measured", evidence.statements.words(some[0]))
        self.assertIn("at the measured positions -0.0616 mm (between them it can be smaller)", evidence.statements.measured("pair a / b, worst margin of this pair -0.0616 mm"))
        proven = {"requirement": {"min_clearance_mm": 0.3}, "others": [{"moving": "@1:arm", "obstacle": "@1:post", "status": "PASS", "certified_lower_bound_mm": 0.416, "closest": None}]}
        s, = of({"kind": "swing", "verdict": "PASS", "result": proven})
        self.have(s, value=None, at_least_mm=0.416, limit=0.3, between=["@1:arm", "@1:post"], difference=None)
        self.assertIn("at least 0.416 mm between", plainpage.found(s, {}, lambda x: x, None, "PASS"))
        self.assertEqual(plainpage.left_over(s), ("To spare", "at least 0.116 mm"))

    def test_the_advice_is_for_the_one_that_decides(self):
        """The checker's lines: the limit of the pair with the smallest margin, and the change of the first pair in the list. Both are of the one that decides; a user's words stay."""
        lines = evidence.statements.lines
        two = [{"key": "a", "status": "FAIL", "correction": "move a"}, {"key": "b", "status": "FAIL", "correction": "move b"}]
        said = ["limiting: b: margin -0.3 mm", "basis: change: move a", "change: move a"]
        self.assertEqual(lines({"kind": "clearance", "verdict": "FAIL", "margin": {"item": "b"}, "items": two}, said), [*said[:2], "change: move b"])
        self.assertEqual(lines({"kind": "clearance", "verdict": "FAIL", "margin": {"item": "a"}, "items": two}, said), said)
        rest = [{"key": k, "status": "PASS"} for k in "ab"]
        tol = {"verdict": "FAIL", "items": two, "worst_evaluated": {"item": "b"}}
        self.assertEqual(lines({"kind": "clearance", "verdict": "PASS", "margin": {"item": "a"}, "items": rest, "tolerance": tol}, said), [*said[:2], "change: move b"])
        self.assertEqual(lines({"kind": "clearance", "verdict": "PASS", "margin": {"item": "a"}, "items": rest}, said), said)

    def test_every_statement_is_one_row(self):
        """Every recorded result of the tree: what a statement says stands in the row that it names, and the difference is that of its own value and limit."""
        seen = set()
        for path in sorted({*APP.glob("workbench/tests/fixtures/results/*.json"), *APP.glob("workbench/examples/**/*.json")}):
            raw = json.loads(path.read_text())
            if not isinstance(raw, dict) or raw.get("kind") != "motioncheck.project_result":
                continue
            for f in self.evidence(raw)["findings"]:
                if f.get("aspect") == "procedure":
                    self.assertNotIn("statements", f)
                    continue
                some, rows = f["statements"], self.rows(raw, f)
                self.assertLessEqual([s["role"] for s in some].count("deciding"), 1, (path.name, f["id"]))
                self.assertLessEqual([s["role"] for s in some].count("first"), 1)
                for s in some:
                    seen.add((f["kind"], s["quantity"], s["role"]))
                    where = (path.name, f["id"], s)
                    row = rows(s["row"])
                    has = [round(abs(x), 6) for x in numbers(row)]
                    if s["value"]:
                        self.assertIn(round(abs(s["value"]), 6), has, where) if not s["row"].startswith("tolerance.worst") and s["role"] != "first" else None
                    if isinstance(row, list):                                            # every pair was left out by its box: nothing was measured, and nothing is said but the limit
                        self.assertEqual((s["value"], s["between"], s["at"], s["points_mm"]), (None,) * 4, where)
                    elif row.get("measured_at_stroke_mm") is not None:                     # a depth: at its own station, counted from the start of the way
                        c = rows(s["row"].replace("dimension", "closest"))
                        self.assertEqual((row["overlap_mm"], row["xyz_mm"]), (s["overlap_mm"], s["point_mm"]), where)
                        self.assertAlmostEqual(s["at"]["value"] - row["measured_at_stroke_mm"], c["travel_mm"] - c["stroke_mm"], 5, where)
                    elif s["at"]:
                        self.assertIn(round(abs(s["at"]["value"]), 6), has, where)
                    if None in (s["value"], s["limit"]):
                        self.assertIsNone(s["difference"], where)
                        continue
                    if not s["overlap"]:
                        left = s["value"] - s["limit"] if s["sense"] == "min" else s["limit"] - s["value"]
                        self.assertAlmostEqual(s["difference"], abs(left), 6, where)
                        self.assertEqual(s["side"], "spare" if left > -1e-9 else "missing", where)
                    else:
                        self.assertEqual((s["side"], s["difference_at_least"]), ("missing", s["overlap_mm"] is None), where)
                        self.assertAlmostEqual(s["difference"], s["limit"] + (s["overlap_mm"] or 0), 6)
                    if s["status"] == "FAIL":
                        self.assertEqual(s["side"], "missing", where)
        self.assertGreaterEqual(len(seen), 8, seen)

    @staticmethod
    def rows(raw, f):
        def find(o, out):
            if isinstance(o, dict):
                if o.get("id") == f["requirement_id"].rsplit("/", 1)[-1] and {"items", "result", "requirement"} & set(o):
                    out.append(o)
                for v in o.values():
                    find(v, out)
            elif isinstance(o, list):
                for v in o:
                    find(v, out)
            return out
        some = find(raw, [])

        def row(path):
            for q in some:
                for start in (q, q.get("requirement")):
                    try:
                        return dig(start, path)
                    except (KeyError, IndexError, TypeError):
                        continue
            raise AssertionError((f["id"], path))
        return row


class Changed(unittest.TestCase):
    """B11: a recorded FAIL that somebody turned into a PASS is a result that contradicts itself, also when nobody here made it. Every result of the tree as it is does not."""

    def results(self):
        for path in sorted({*APP.glob("workbench/tests/fixtures/results/*.json"), *APP.glob("workbench/examples/**/*.json"), *APP.glob("tests/fixtures/**/*.json")}):
            raw = json.loads(path.read_text())
            if isinstance(raw, dict) and raw.get("kind") == "motioncheck.project_result":
                yield path, raw

    def turn(self, x, keys, inside=False):
        """Every FAIL and INCONCLUSIVE under these keys becomes a PASS."""
        for k, v in list(x.items()) if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else []:
            if k in keys and v in ("FAIL", "INCONCLUSIVE"):
                x[k] = "PASS"
            elif isinstance(v, (dict, list)):
                self.turn(v, keys)

    def test_as_recorded(self):
        n = 0
        for path, raw in self.results():
            n += 1
            self.assertEqual(ownership.verdicts_disagree(raw, complete=False), [], path.name)
        self.assertGreaterEqual(n, 8)

    def test_what_the_command_line_writes(self):
        """The bare command line lowers a PASS that rests on a curved part. Whichever parts are curved, the result that it writes agrees with itself, or this Workbench would call it MALFORMED."""
        from motioncheck import words
        was = words._watching, dict(words._solids)
        self.addCleanup(lambda: (setattr(words, "_watching", was[0]), words._solids.clear(), words._solids.update(was[1])))
        words._watching, rnd, lowered = True, random.Random(19), 0
        def beside():
            """Each as it is; and one with operations alone, with a board on its mounts beside them that passes and rests on no curved search: its word has to stay."""
            for path, raw in self.results():
                yield path, raw
                if not raw.get("requirements") and raw.get("procedures"):
                    raw = json.loads(json.dumps(raw))
                    raw["requirements"] = [{"id": "board", "kind": "pcb_mounting", "verdict": "PASS", "overall": "PASS", "items": [], "result": {"verdict": "PASS"}}]
                    raw["verdict"]["nominal"] = "PASS"
                    self.assertEqual(ownership.verdicts_disagree(raw, complete=False), [], path.name)
                    yield path, raw
        for path, raw in beside():
            keys = sorted(set(re.findall(r"@\d+:[^\"|\\]+", json.dumps(raw))))
            for n in range(8):
                words._solids.clear()
                for slot, _file, sha in words._files(raw):
                    words._solids.setdefault(sha, {}).update({k.split(":", 1)[1].strip(): rnd.random() < n / 7 for k in keys if k.startswith(f"@{slot}:")})
                doc = words.qualify(json.loads(json.dumps(raw)))
                lowered += doc["verdict"].get("overall") != raw["verdict"].get("overall")
                self.assertEqual(ownership.verdicts_disagree(doc, complete=False), [], (path.name, n))
        self.assertGreater(lowered, 20)

    def test_turned_into_a_pass(self):
        seen = set()
        for path, raw in self.results():
            if raw["verdict"].get("overall") != "FAIL" or not raw.get("procedures") and not all(q.get("overall") for q in raw["requirements"]):
                continue                                                            # (an early version wrote no overall verdict of a check: nothing to compare with)
            for keys in (("verdict", "overall", "nominal", "tolerance", "procedures"), ("verdict", "overall", "nominal", "tolerance", "procedures", "status")):      # with the status of every row, too
                doc = json.loads(json.dumps(raw))
                self.turn(doc, keys)
                self.assertEqual(doc["verdict"]["overall"], "PASS")
                self.assertTrue(ownership.verdicts_disagree(doc, complete=False), (path.name, keys))
                seen.add(path.name)
            doc = json.loads(json.dumps(raw))                                       # only the first word of the file
            doc["verdict"]["overall"] = "PASS"
            self.assertTrue(ownership.verdicts_disagree(doc, complete=False), path.name)
        self.assertGreaterEqual(len(seen), 3, seen)

    def test_the_claim_and_the_page(self):
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-audit-")))
        self.addCleanup(shutil.rmtree, d, True)
        raw = json.loads((APP / "workbench" / "examples" / "designer" / "revA.json").read_text())
        (d / "as_it_was.json").write_text(json.dumps(raw))
        self.turn(raw, ("verdict", "overall", "nominal", "procedures", "status"))
        (d / "changed.json").write_text(json.dumps(raw))
        for name, status in (("as_it_was", "imported"), ("changed", "malformed")):
            cl = ownership.claim(str(d / f"{name}.json"), project=str(d / "p.toml"))
            self.assertEqual((cl["status"], cl["current"]), (status, False), cl["reasons"])
        self.assertIn("contradict", " ".join(plainpage.reasons(cl)))


class Files(unittest.TestCase):
    """B6: what is said of a file that the reader gets no shape from is true of that file."""

    def test_each_is_called_what_it_is(self):
        from motioncheck import stepfile
        from motioncheck.errors import SetupError
        from workbench.server.geometry import load_steps                            # as the Workbench has it: with stepfile in front of the loader
        from workbench.tests.test_phase17_prove import box, write_step
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-audit-")))
        self.addCleanup(shutil.rmtree, d, True)
        write_step(d / "whole.step", {"a": box(0, 0, 0, 1, 1, 1), "b": box(3, 0, 0, 1, 1, 1)})
        whole = (d / "whole.step").read_bytes()
        bare = whole[:whole.index(b"DATA;")] + b"DATA;\n#1=CARTESIAN_POINT('',(0.,0.,0.));\nENDSEC;\nEND-ISO-10303-21;\n"
        for name, data, want in (("text", b"this is no such file\n" * 20, "is not a STEP file"), ("cut", whole[:len(whole) * 6 // 10], "is not complete: its last line"), ("bare", bare, "holds no solid body"),
                                 ("empty", b"", "is empty: it has 0 bytes"), ("packed", b"PK\x03\x04" + bytes(200), "is a ZIP archive")):
            with self.subTest(name):
                p = d / f"{name}.step"
                p.write_bytes(data)
                self.assertIn(want, stepfile.why(str(p)))
                with self.assertRaises(SetupError) as e:
                    load_steps(str(p))
                self.assertIn(want, e.exception.message)
                self.assertNotIn("empty STEP export", e.exception.message)
                self.assertTrue(e.exception.next_step)
        self.assertEqual(len(load_steps(str(d / "whole.step")).leaves), 2)
        self.assertIsNone(stepfile.why(str(d / "not_there.step")))


class Undecided(Scenes):
    """B5: a check without an answer says what was measured, where it stays open and what to do; it names no amount as enough."""

    def test_a_gap_on_the_requirement(self):
        doc = self.evidence(self.result(0.502))                                     # 0.500 asked for, the band is 0.005
        f = doc["findings"][0]
        self.assertEqual(f["verdict"], "INCONCLUSIVE")
        self.assertEqual(f["next_steps"], [evidence.NEXT["near_threshold"]])
        page = html.unescape(re.sub(r"<[^>]*>", " ", plainpage._check("c", f, None, None, lambda x: x.split(":")[-1], {}, lambda f: f["verdict"])))
        for x in ("0.502 mm between part and wall", "This was measured; it is no answer.", "Next step", evidence.NEXT["near_threshold"]):
            self.assertIn(x, page)
        self.assertNotIn("To spare", page)

    def test_what_the_checker_records_is_passed_on(self):
        for code, step, want in (("coverage_gap", "raise it", evidence.NEXT["coverage_gap"]), ("part_missing", "name the part", "name the part"), ("other", None, None)):
            got = evidence.next_steps({"verdict": "INCONCLUSIVE", "reasons": [{"code": code, "next_step": step}] * 2})
            self.assertEqual(got, [want] if want else None)
        self.assertIsNone(evidence.next_steps({"verdict": "FAIL", "reasons": [{"code": "coverage_gap"}]}))


class Ends(Scenes):
    """Set C on the build of 20:43, 16 and 17: "found below 0.295 mm from 3.78 to 8.01 mm" of a lift of 8.000; "or the motion ends earlier" where the parts are too close at the start; and an
    "opening" in a design that has none."""

    def surfaces(self, r):
        """All that the command line and an exported report say of it, and the texts of the window."""
        from motioncheck import compare, project_report
        words = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())  # noqa: E731
        c, doc = compare.compare(r, r), self.evidence(r)
        page = plainpage.render(doc, r, {"current": True}, lambda x: x.split(":")[-1], {}, False, lambda f: f["verdict"], lambda v: v, "now")
        window = json.dumps([{k: f.get(k) for k in ("change", "changes", "lines")} | {"items": [i.get("correction") for i in f.get("items") or []]} for f in doc["findings"]])
        return doc, {"terminal": project_report.format_project_text(r), "brief": project_report.format_project_text(r, True), "html": words(project_report.render_project(r)),
                     "comparison": compare.format_comparison_text(c), "comparison html": words(project_report.render_comparison(c)), "report": words(page), "window": window}

    def inside(self, text, first, last, what, turn=False):
        """Every station that a page prints of a way of this length or these angles."""
        n = r"(-?\d+(?:\.\d+)?)"
        got = [float(x) for m in re.finditer(rf"from (?:about )?{n} to {n} mm after the start", text) for x in m.groups()] + [float(x) for x in re.findall(rf"{n} mm (?:after the start|into the stroke)", text)]
        turns = [float(x) for m in re.finditer(rf"from (?:about )?{n} to {n} degrees", text) for x in m.groups()] + [float(x) for x in re.findall(rf"(?<!turned )at {n} (?:degrees|deg)\b", text)]
        got = turns if turn else got                                     # (of this way: the page of a step can name the angle at which the one before it ended)
        for x in got:
            self.assertTrue(first - 1e-9 <= x <= last + 1e-9, (what, x, first, last))
        return len(got)

    def test_no_station_lies_outside_of_the_way(self):
        """Every recorded result of the tree, every kind of motion; then random stretches on ways with up to six decimals, in mm and in degrees."""
        n, kinds = 0, set()
        for path in sorted({*APP.glob("workbench/tests/fixtures/results/*.json"), *APP.glob("workbench/examples/**/*.json")}):
            raw = json.loads(path.read_text())
            if not isinstance(raw, dict) or raw.get("kind") != "motioncheck.project_result":
                continue
            doc = self.evidence(raw)
            motions = {m["id"]: m for m in doc["motions"]}
            for f in doc["findings"]:
                m = motions.get(f.get("motion_id"))
                if m and f.get("aspect") != "procedure":
                    t, r = m.get("translation"), m.get("rotation")
                    way = (0.0, abs(t["to_mm"] - t["from_mm"])) if t else (r["from_deg"], r["to_deg"])
                    page = html.unescape(re.sub(r"<[^>]*>", " ", plainpage._check("c", f, None, m, str, {}, lambda f: f["verdict"])))
                    n += self.inside(page, *way, (path.name, f["id"]), turn=bool(r))
                    kinds.add(f["kind"])
        self.assertGreater(n, 30)
        self.assertLessEqual({"move", "tool_approach", "swing", "slide", "lift_off"}, kinds)
        rnd = random.Random(16)
        for _ in range(3000):
            digits, a = rnd.choice((0, 1, 3, 6)), round(rnd.uniform(-40, 40), rnd.choice((0, 3, 6)))
            b = round(a + rnd.uniform(0.01, 90), digits) if rnd.random() < 0.9 else a + 8.0
            if b <= a:
                continue
            lo, hi = sorted(rnd.choice((a, b, min(max(round(rnd.uniform(a, b), 6), a), b))) for _ in (0, 1))
            way = {"from": lo, "to": hi, "below_mm": rnd.choice((0.295, -0.005, None)), "about": rnd.choice((None, {"from": lo, "to": hi}))}
            for motion, first, last in (({"translation": {"from_mm": a, "to_mm": b}}, 0.0, b - a), ({"rotation": {"from_deg": a, "to_deg": b}}, a, b)):
                text = plainpage._range(way, motion)
                self.assertGreaterEqual(self.inside(text, first, last, (a, b, way), turn="rotation" in motion), 2, text)
                x, y = map(float, re.search(r"from (?:about )?(-?[\d.]+) to (-?[\d.]+)", text).groups())
                off = a if "translation" in motion else 0.0
                if not way["about"]:                                              # and it is not shorter than what was found, but for the last digit of an end of the way
                    self.assertTrue(x <= lo - off + 1e-6 and y >= hi - off - 1e-6, (text, a, b, way))
            for k in (2, 4, 6):
                u, v = overlaps.outward(lo, hi, k, (a, b))
                self.assertTrue(a <= u <= lo + 1e-12 and hi - 1e-12 <= v <= b, (lo, hi, a, b, k))

    def test_a_lift_that_ends_too_close(self):
        """A lift of 8.000 beside a guard that is 0.2 away from Z 14 on: too close to the end. The stretch ends with the way."""
        from motioncheck import project
        from workbench.tests.test_phase17_prove import box, write_step
        write_step(self.d / "a.step", {"tray": box(-40, -30, -5, 80, 60, 5), "block": box(-10, -10, 0, 20, 20, 12), "other": box(10.2, -10, 14, 5, 20, 20)})
        (self.d / "p.toml").write_text(TOP + SEAT % (8.0, 0.3))
        _doc, said = self.surfaces(project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None))
        self.assertRegex(said["report"], r"to 8\.00 mm after the start of the motion")
        for k, x in said.items():
            self.assertNotIn("8.01", x, k)

    def test_when_an_earlier_end_helps(self):
        """The wall is ahead, 0.3 too close at the end of the way: to end earlier helps. The wall is behind, too close at the start: it does not. (0.5 is required.)"""
        from motioncheck import enough
        for direction, wall, helps in (("[1.0, 0.0, 0.0]", 3.2, True), ("[-1.0, 0.0, 0.0]", 0.3, False)):
            _doc, said = self.surfaces(self.result(wall, MOVE.format(3.0).replace("[1.0, 0.0, 0.0]", direction)))
            self.assertIn("FAIL", said["terminal"])
            advice = {k: re.search(r"ends? (?:the stroke )?earlier", x) is not None for k, x in said.items()}
            if helps:
                self.assertTrue(advice["report"] and advice["window"], advice)
            else:
                self.assertEqual({k for k, v in advice.items() if v}, set())
        said = "x comes within 0.3 mm of y, so open that gap by 0.2 mm: move the x face toward +X, or end the stroke earlier"
        for runs, where in ((((0, 2),), "start"), (((8, 10),), "end"), (((3, 5),), "middle"), (((0, 10),), "whole"), (((0, 1), (9, 10)), "middle"), ((), None)):
            pair = {"violations": [{"s_from": a, "s_to": b} for a, b in runs]}
            self.assertEqual(enough.lies(pair, 0.0, 10.0), where)
            self.assertEqual("earlier" in enough.fitted(said, "move", pair, 0.0, 10.0), where == "end", runs)

    def test_an_opening_only_where_there_is_one(self):
        """The part runs into a wall as large as itself. In a move nobody speaks of an opening; in a check that puts a plug or a part into one, the checker's words stay."""
        from motioncheck import enough
        _doc, said = self.surfaces(self.result(3.0, MOVE.format(4.5)))
        self.assertTrue(any("wall stands in the way" in x for x in said.values()), said["terminal"])
        for k, x in said.items():
            self.assertNotIn("opening", x, k)
            self.assertNotRegex(x, r"across its whole section[^.]*this reaches the minimum", k)
        raw = "plug runs into socket across its whole section at Z = 3.000 mm: the opening is missing, too small in both directions, or misplaced"
        self.assertEqual([enough.fitted(raw, k) == raw for k in ("usb_mating", "insertion", None, "move", "tool_approach")], [True, True, True, False, False])


class Coverage(Scenes):
    """The reviewer's scene (W1 of the rc4 packages), run for real: a part goes up between a wall beside it and a beam above it, and the beam is in the way from 3 mm on. With every part as an
    obstacle the check fails; told to leave the beam out it passes, and then every surface says that the beam was not checked."""

    def run_it(self, how, lift):
        from motioncheck import project
        from workbench.tests.test_phase17_prove import box, write_step
        write_step(self.d / "a.step", {"tray": box(-40, -30, -5, 80, 60, 5), "block": box(-10, -10, 0, 20, 20, 12), "wall": box(15, -10, 0, 5, 20, 40), "beam": box(-5, -5, 15, 10, 10, 5), "loose": box(60, 0, 0, 2, 2, 2)})
        parts = "".join(f'{n} = {{ input = "a", select = "{n}" }}\n' for n in ("block", "tray", "wall", "beam"))
        if lift:
            what = SEAT[SEAT.index("[seats.s]"):] % (6.0, 0.3)
        elif lift is None:                                                                     # an insertion: a motion that is no step of a procedure, and has no state
            what = ('[[requirement]]\nid = "up"\nkind = "insertion"\nmoving = "block"\ndirection = [0.0, 0.0, 1.0]\nstart_mm = 0.6\ntravel_mm = 5.4\nmin_clearance_mm = 0.3\nbasis = "own"\n'
                    'obstacles = "*"\n')
        else:
            what = MOVE.format(6.0).replace('"part"', '"block"').replace("[1.0, 0.0, 0.0]", "[0.0, 0.0, 1.0]").replace("from_mm = 0.0", "from_mm = 0.6")
        what = re.sub(r"obstacles = .*\n", how + "\n", what)
        (self.d / "p.toml").write_text(TOP + "[parts]\n" + parts + what)
        return project.run_project(project.load_project(str(self.d / "p.toml")), progress=lambda *a: None)

    def test_a_beam_in_the_way(self):
        from motioncheck import compare, project_report
        words = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())  # noqa: E731
        for lift in (True, False, None):
            other = ["@1:wall"] if not lift else ["@1:tray", "@1:wall"]
            self.assertEqual(self.run_it('obstacles = "*"', lift)["verdict"]["overall"], "FAIL")
            for how, why in (('exclude = ["beam"]', "excluded"), ('obstacles = ["wall"]', "not_named")):
                with self.subTest(lift=lift, how=how):
                    r = self.run_it(how, lift)
                    self.assertEqual(r["verdict"]["overall"], "PASS")
                    doc = self.evidence(r)
                    f = next(f for f in doc["findings"] if f.get("aspect") in ("operation", "nominal"))
                    loose = "loose" in str(f["coverage"]["left_out"]), f["coverage"].get("others", 0)     # a solid that the project does not name: by its key in a state, else as a number
                    self.assertEqual(loose, (False, 0) if why == "excluded" else (False, 1) if lift is None else (True, 0))
                    self.assertIn({"solid": "@1:beam", "why": why}, f["coverage"]["left_out"])
                    self.assertNotIn("@1:beam", f["coverage"]["against"])
                    self.assertLessEqual(set(other), set(f["coverage"]["against"]))
                    page = plainpage.render(doc, r, {"current": True}, lambda x: x.split(":")[-1], {}, False, lambda f: f["verdict"], lambda v: v, "now")
                    rows = {k: words(v) for k, v in re.findall(r"<tr><th>(.*?)</th><td>(.*?)</td></tr>", page, re.S)}
                    self.assertNotIn("beam", rows["Against"])
                    self.assertIn("beam", rows["Not checked"])
                    self.assertRegex(rows["What this covers"], r"against the parts named here, not against [^.]*beam")
                    c = compare.compare(r, r)
                    for text in (project_report.format_project_text(r), project_report.format_project_text(r, True), words(project_report.render_project(r)), compare.format_comparison_text(c),
                                 words(project_report.render_comparison(c))):
                        self.assertRegex(text, r"(?i)not checked:? [^.;]*beam[^.;]*, left out in the check")
                        self.assertNotRegex(text, r"(?i)checked against:? [^;.]*beam")

    CLAIM = r"every other present solid"

    def test_the_claim_covers_no_more_than_the_check(self):
        """Independent review of the rc5 packages (N2): a lift-off without its beam was a PASS, and its claim said "... and to every other present solid". On every surface the claim names what the line of
        the check names; and where nothing was left out it is the checker's own. The result object is not changed by a page: a run of the Workbench keeps the checker's record."""
        from motioncheck import project_report, scope
        text = lambda x: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())  # noqa: E731
        one = re.compile(r"every other solid that this check was made against \(([^;()]*); not checked: ([^()]*), left out in the check\)")
        names = lambda x: set(re.split(r", | and ", x))  # noqa: E731
        for how, looked, left in (('exclude = ["beam"]', {"wall", "loose"}, {"beam"}), ('obstacles = ["wall"]', {"wall"}, {"beam", "loose"})):
            with self.subTest(how=how):
                r = self.run_it(how, True)
                self.assertEqual(r["verdict"]["overall"], "PASS")
                self.assertRegex(json.dumps(r), self.CLAIM)                                 # the checker's own words
                before, page = json.dumps(r), text(project_report.render_project(r))
                self.assertEqual(json.dumps(r), before)
                f = next(f for f in self.evidence(r)["findings"] if f.get("aspect") == "operation")
                told = scope.tell(json.loads(before))
                for where in (page, json.dumps(f["claims"]), json.dumps({k: v for k, v in f.items() if k in ("headline", "lines")}), json.dumps(told)):
                    self.assertNotRegex(where, self.CLAIM)
                for where in (page, " ".join(f["claims"]), " ".join(told["procedures"][0]["operations"][0]["claims"]), told["procedures"][0]["operations"][0]["requirement"]["result"]["summary"]["headline"]):
                    said = [(names(a), names(b)) for a, b in one.findall(where)]
                    self.assertTrue(said, where[:200])
                    self.assertEqual([x for x in said if x != (looked, left)], [])
                self.assertEqual(json.dumps(scope.tell(json.loads(json.dumps(told)))), json.dumps(told))       # once is enough
                self.assertEqual(told["procedures"][0]["operations"][0]["requirement"].get("witnesses"), r["procedures"][0]["operations"][0]["requirement"].get("witnesses"))
        whole = {"subject": ["@1:a"], "against": ["@1:b"], "left_out": [], "others": 0}
        x = "no penetration, and to every other present solid over [0, 6]"
        self.assertEqual(scope.claim(x, whole), x)
        self.assertIn("(which ones is not recorded)", scope.claim(x, scope.of({})))
        swing = "no interpenetration at any angle; and every other present solid \u2265 floor, over the whole range"      # (swing.py; every recorded swing is a FAIL, and claims nothing)
        self.assertEqual(scope.claim(swing, {**whole, "left_out": [{"solid": "@1:c", "why": "excluded"}]}),
                         "no interpenetration at any angle; and every other solid that this check was made against (b; not checked: c, left out in the check) \u2265 floor, over the whole range")

    def test_the_claim_of_every_kind(self):
        """Recorded lifts, slides and swings, with one more part in their state that they did not look at: their page, their document and the file of the bare command line."""
        from motioncheck import project_report, scope
        kinds = set()
        for p in sorted((Path(__file__).parent / "fixtures" / "results").glob("*.json")) + sorted((Path(__file__).parents[1] / "examples").rglob("*.json")):
            r = json.loads(p.read_text())
            if not isinstance(r, dict) or r.get("kind") != "motioncheck.project_result":
                continue
            for q in r.get("procedures") or []:
                for o in q["operations"]:
                    if re.search(self.CLAIM, json.dumps(o.get("claims"))):
                        o["requirement"]["record"]["binding"]["current"]["context"]["state"]["present"].append("@1:left_out_beam")
                        kinds.add(o["kind"])
            if re.search(self.CLAIM, json.dumps([o.get("claims") for q in r.get("procedures") or [] for o in q["operations"]])):
                with self.subTest(p.name):
                    page = html.unescape(project_report.render_project(r))
                    self.assertNotRegex(page, self.CLAIM)
                    self.assertRegex(page, r"every other solid that this check was made against \([^)]*left_out_beam, left out in the check\)")
                    self.assertNotRegex(json.dumps(self.evidence(r)["findings"]), self.CLAIM)
                    self.assertNotRegex(json.dumps(scope.tell(r)["procedures"]), self.CLAIM)
        self.assertEqual(kinds, {"slide", "lift_off"})

    def test_nothing_is_assumed(self):
        """A record that does not say it: every surface says that, and none falls back on the parts that are there. A role that nobody knows counts as nothing."""
        from motioncheck import scope
        self.assertEqual(scope.view({}, ["@1:a", "@1:b"]), {"against": None, "left_out": None})
        self.assertIn("is not recorded", scope.line(scope.of({})))
        q = {"record": {"occurrences": [{"role": "moving", "solids": ["@1:a"]}, {"role": "obstacles", "solids": ["@1:b"]}, {"role": "witness", "solids": ["@1:c"]}]}}
        self.assertEqual(scope.view(q), {"against": ["@1:b"], "left_out": None, "subject": ["@1:a"]})
        self.assertEqual(scope.view(q, ["@1:a", "@1:b", "@1:c"])["left_out"], [{"solid": "@1:c", "why": "not_named"}])
        f = {"verdict": "PASS", "kind": "lift_off", "state": {"present": ["@1:a", "@1:b"]}, "coverage": {"against": None, "left_out": None}, "statements": []}
        text = plainpage._check("c", f, None, {"moving": ["@1:a"], "translation": {"from_mm": 0, "to_mm": 1, "direction": [0, 0, 1]}}, str, {}, lambda f: "x")
        self.assertNotIn("@1:b", text)
        self.assertEqual(text.lower().count("is not recorded"), 2)


class SamePart(Scenes):
    """Independent review of rc4 (N1): "pcb, case did not change", and two mounts of the case stood 0.6 mm off, one to each side. Equal volume, box and centre of mass are no equal part. A
    comparison says "did not change" of the same file by its bytes, and of nothing else. Run for real, with parts that a designer can make."""
    SENTENCE = "same volume, size and centre; whether a feature moved isn't known"
    MOVED = "same volume and size at another place; whether a feature changed isn't known"
    CLAIM = r"did not change|has not changed|same shape"

    def result(self, name, part, note=""):
        from motioncheck import project
        from workbench.tests.test_phase17_prove import box, write_step
        write_step(self.d / f"{name}.step", {"case": part, "pcb": box(0, 0, 50, 80, 40, 2)})
        if note:                                                                               # (the same solids in another file)
            text = (self.d / f"{name}.step").read_text()
            (self.d / f"{name}.step").write_text(text.replace("HEADER;", f"HEADER;\n/* {note} */", 1))
        (self.d / f"{name}.toml").write_text(TOP.replace("a.step", f"{name}.step") + '[parts]\ncase = { input = "a", select = "case" }\npcb = { input = "a", select = "pcb" }\n'
                                             '[[requirement]]\nid = "gap"\nkind = "clearance"\nparts = ["pcb"]\nagainst = ["case"]\nmin_clearance_mm = 1.0\nbasis = "own"\n')
        return project.run_project(project.load_project(str(self.d / f"{name}.toml")), progress=lambda *a: None)

    def test_what_a_comparison_says_of_a_part(self):
        """By hand, for a plate of 80 x 40 x 4 (12800 mm3). Two posts of 4 x 4 x 10 (160 each), moved 0.6 apart, one to each side: all sums equal. One moved by 0.3: the centre by 160 * 0.3 / 13120 =
        0.004 mm. A pocket of 2 x 2 x 4 (16) moved by 3: 16 * 3 / 12784 = 0.004 mm. A part like an S and its mirror image: the same volume, box and centre. Moved as a whole by 1 mm: another centre."""
        from motioncheck import compare, project_report
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
        from workbench.tests.test_phase17_prove import box
        both, less = lambda a, b: BRepAlgoAPI_Fuse(a, b).Shape(), lambda a, b: BRepAlgoAPI_Cut(a, b).Shape()  # noqa: E731
        plate = lambda x=0: box(x, 0, 0, 80, 40, 4)  # noqa: E731
        posts = lambda a, b: both(both(plate(), box(10 + a, 18, 4, 4, 4, 10)), box(66 + b, 18, 4, 4, 4, 10))  # noqa: E731
        pocket = lambda x: less(plate(), box(x, 20, 0, 2, 2, 4))  # noqa: E731
        s_like = lambda m: both(both(box(20, 15, 0, 40, 10, 4), box(20 if m else 50, 25, 0, 10, 15, 4)), box(50 if m else 20, 0, 0, 10, 15, 4))  # noqa: E731
        cases = {"the same file": (posts(0, 0), None, True, None), "the same part, another file": (posts(0, 0), posts(0, 0), None, self.SENTENCE),
                 "two posts, one to each side": (posts(0, 0), posts(-0.6, 0.6), None, self.SENTENCE), "one post": (posts(0, 0), posts(0, 0.3), None, self.SENTENCE),
                 "a pocket": (pocket(30), pocket(33), None, self.SENTENCE), "mirrored": (s_like(False), s_like(True), None, self.SENTENCE), "all of it": (plate(), plate(1), False, self.MOVED)}
        for name, (one, two, same, sentence) in cases.items():
            with self.subTest(name):
                a = self.result("one", one)
                b = a if two is None else self.result("two", two, note="exported again")
                c = compare.compare(a, json.loads(json.dumps(b)))
                case = next(p for p in c["parts"] if p["alias"] == "case")
                self.assertEqual((case["change"], case["same_geometry"]), ("moved" if same is False else "unchanged", same))
                view = next(p for p in evidence.build_evidence(c, origin="run")["comparison"]["parts"] if p["alias"] == "case")
                self.assertEqual((view["change"], view["same_geometry"]), (case["change"], same))
                text, page = compare.format_comparison_text(c), project_report.render_comparison(c)
                page = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page)).split())
                if same is True:
                    self.assertIn("case did not change: the same file", page)
                    self.assertNotIn(self.SENTENCE, text + page)
                    continue
                for where, begins, ends in ((" ".join(text.split()), "Parts:", None), (page, "Parts alias change", "Changes are measured")):
                    self.assertNotRegex(where, self.CLAIM)
                    parts = where[where.index(begins):where.index(ends) if ends else None]               # ("unchanged" elsewhere is said of a verdict)
                    self.assertIn(sentence, parts)
                    self.assertNotIn("unchanged", parts)
        old = json.loads(json.dumps(c))                                                             # a comparison that an earlier version wrote does not say it: then nobody knows
        for p in old["parts"]:
            p.pop("same_geometry")
        self.assertEqual({p["same_geometry"] for p in evidence.build_evidence(old, origin="run")["comparison"]["parts"]}, {None})

    def test_only_the_bytes_of_the_same_file(self):
        """Without a digest, with another node, or with no node at all, it is not known."""
        from motioncheck import compare
        res = {"inputs": [{"slot": 1, "sha256": "aa"}, {"slot": 2, "sha256": "bb"}]}
        part = lambda *n: {"nodes": [{"slot": s, "node_path": p} for s, p in n]}  # noqa: E731
        one = part((1, "case"), (2, "lid"))
        self.assertTrue(compare._same_file(one, part((2, "lid"), (1, "case")), res, res))
        for b, after in ((part((1, "case")), res), (part((1, "case"), (2, "lid#2")), res), (part(), res), ({}, res), (one, {}), (one, {"inputs": [{"slot": 1, "sha256": "aa"}, {"slot": 2, "sha256": "cc"}]}),
                         (one, {"inputs": [{"slot": 1, "sha256": "aa"}, {"slot": 2, "sha256": None}]})):
            self.assertFalse(compare._same_file(one, b, res, after), (b, after))
        self.assertFalse(compare._same_file(part(), part(), res, res))


class Neighbours(unittest.TestCase):
    """Two project files in one folder share its results/ (found by the walk of the interface lane): the list says whose each result is."""

    def test_whose_it_is(self):
        import hashlib
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-audit-")))
        self.addCleanup(shutil.rmtree, d, True)
        (d / "results").mkdir()
        (d / "a.toml").write_text('[project]\nname = "a"\n')
        (d / "b.toml").write_text('[project]\nname = "b"\n')
        raw = json.loads((APP / "workbench" / "examples" / "designer" / "revA.json").read_text())
        for name, file in (("of_a", d / "a.toml"), ("moved", d / "elsewhere" / "a.toml")):                # (the second one: a's own bytes, in another place)
            raw["project"] = {**raw["project"], "file": str(file), "sha256": hashlib.sha256((d / "a.toml").read_bytes()).hexdigest()}
            (d / "results" / f"{name}.json").write_text(json.dumps(raw))
        for project, want in (("a.toml", {"of_a": "here", "moved": "moved"}), ("b.toml", {"of_a": None, "moved": None})):
            got = report.latest_results(str(d / project))
            self.assertEqual({Path(f).stem: c["place"] for f, c in got["claims"].items()}, want)
            self.assertEqual({k for c in got["claims"].values() for k in c}, {"status", "origin", "current", "credit", "sha256", "place"})


class LastWords(unittest.TestCase):
    """The comments and blank lines at the very end of a project file are the user's. They were part of the last block, and gone when that was edited (found by the interface lane)."""
    HEAD = '# my project\nname = "x"\n'
    ONE, TWO = '\n# about a\n[[check]]\nid = "a"\nmm = 1\n', '\n# about b\n[[check]]\nid = "b"\nmm = 2\n'
    TAIL = "\n# to do: ask about the hinge\n\n#   and the lid\n\n"

    def test_whatever_happens_to_the_last_block(self):
        import tomllib
        from workbench.server import tomldoc
        whole = self.HEAD + self.ONE + self.TWO + self.TAIL
        doc = lambda *mm: {"name": "x", "check": [{"id": i, "mm": v} for i, v in mm]}  # noqa: E731
        for what, want in (("nothing", doc(("a", 1), ("b", 2))), ("edited", doc(("a", 1), ("b", 3))), ("first edited", doc(("a", 5), ("b", 2))), ("removed", doc(("a", 1))),
                           ("one more", doc(("a", 1), ("b", 2), ("c", 4))), ("both", doc(("a", 1), ("b", 9), ("c", 4))), ("all gone", {"name": "x"})):
            with self.subTest(what):
                text, mode = tomldoc.render(whole, want)
                self.assertEqual((mode, tomllib.loads(text)), ("preserved", want))
                self.assertTrue(text.endswith(self.TAIL), text)
                self.assertEqual((text.count("to do: ask"), text.startswith("# my project\n")), (1, True))
        self.assertEqual(tomldoc.render(whole, doc(("a", 1), ("b", 2)))[0], whole)                          # nothing changed: byte for byte

    def test_a_file_without_blocks(self):
        import tomllib
        from workbench.server import tomldoc
        want = {"name": "x", "check": [{"id": "a", "mm": 1}]}
        text, mode = tomldoc.render(self.HEAD + self.TAIL, want)
        self.assertEqual((mode, tomllib.loads(text)), ("preserved", want))
        self.assertTrue(text.startswith("# my project\n") and text.endswith(self.TAIL), text)
        text, _ = tomldoc.render("# only words\n\n# and more\n", want | {"name": "x"})                       # they are the beginning of the file, not its end
        self.assertTrue(text.startswith("# only words\n\n# and more\n"), text)
        self.assertEqual(tomldoc.render(self.HEAD + "# no line end", {"name": "x"})[0], self.HEAD + "# no line end\n")


class Commands(unittest.TestCase):
    """The line under a report is run as it is printed, in the folder and with the words that it names."""

    @classmethod
    def setUpClass(cls):
        from workbench.tests import _custody17 as C
        cls.C, cls.fx = C, C.Fixture.get()

    def setUp(self):
        self.fx.reset()
        self.addCleanup(self.fx.reset)

    def under(self, project, result, **more):
        st, rep = self.fx.export(self.fx.request(project, result, **more))
        self.assertEqual(st, 200, rep)
        text = html.unescape(re.sub(r"<[^>]*>", "", Path(rep["path"]).read_text()))
        line = re.search(r"[^\n]*bin/motioncheck project check .*", text[text.rindex("Evidence") if "Evidence" in text else 0:])
        self.assertIsNotNone(line, text[-900:])
        said = line[0]
        return said, re.search(r"(bin/motioncheck project check .*?)\. Without the Workbench", said)[1]

    def run_it(self, command, folder, files=()):
        out = self.fx.w / "again.json"
        env = {k: v for k, v in os.environ.items() if k != "MOTIONCHECK_RUN_TWICE"}
        r = subprocess.run(["sh", "-c", f"{command} --quiet --out '{out}'"], cwd=APP, capture_output=True, text=True, env={**env, "MOTIONCHECK_PYTHON": sys.executable, "FOLDER": str(folder), **dict(files)})
        self.assertIn(r.returncode, (0, 1, 3), r.stderr[-600:])
        return json.loads(out.read_text())

    def test_the_current_result_and_an_old_one(self):
        said, command = self.under(self.fx.toml, self.fx.B)
        self.assertIn("To repeat this check, run it in the Workbench again, or on the command line in the folder app of the Workbench, with FOLDER set to the folder of gadget.toml:", said)
        again, was = self.run_it(command, self.fx.proj), json.loads(self.fx.B.read_text())
        self.assertEqual([(q["id"], q.get("checker_verdict") or q["verdict"]) for q in again["requirements"]], [(q["id"], q["verdict"]) for q in was["requirements"]])
        self.assertEqual([i["sha256"] for i in again["inputs"]], [i["sha256"] for i in was["inputs"]])
        # the project asks for less now, and the earlier FAIL is exported: the same line would give the new answer, so it is not called a repetition
        said, _ = self.under(self.fx.toml, self.fx.A, historical=True)
        self.assertTrue(re.search(r"No command repeats this result: .+\. A new check, of the project as it is by then, which can answer otherwise, is made in the folder app", said), said)
        self.assertNotIn("To repeat this check", said)
        self.assertNotIn("Re-run", said)

    def test_no_state_but_a_current_one_or_a_trial_is_repeated(self):
        from workbench.tests.test_phase19_review import OneSource
        states = OneSource("test_every_state")
        states.fx, states.C = self.fx, self.C
        for name in OneSource.STATES:
            with self.subTest(state=name):
                self.fx.reset()
                project, result, _codes = getattr(states, name)()
                claim = self.fx.claim(result, project)
                said, command = self.under(project, result, historical=None if claim["current"] else True)
                self.assertEqual("To repeat this check" in said, claim["current"] or claim["trial"], said)
                self.assertEqual("A new check, of " in said, not (claim["current"] or claim["trial"]), said)
                self.assertNotIn(str(self.fx.w), said)
                states.doCleanups()

    def test_names_that_a_shell_would_read(self):
        """A project file and a STEP file with a blank, a quote, a dollar sign and a backslash in their names."""
        toml, step = 'my "$HOME" `x`.toml', "a \\ b $1.step"
        line = report._line(toml, f" --input a={report._quoted('$FOLDER/', step)}").replace("bin/motioncheck project check", "printf '%s\\n'")
        got = subprocess.run(["sh", "-c", line], capture_output=True, text=True, env={"FOLDER": "/f o", "PATH": os.environ["PATH"]}).stdout.split("\n")
        self.assertEqual(got[:3], [f"/f o/{toml}", "--input", f"a=/f o/{step}"])

    def test_the_head_of_a_new_project(self):
        from workbench.server import authoring
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-head-")))
        self.addCleanup(shutil.rmtree, d, True)
        text = Path(authoring.__file__).read_text()
        self.assertIn('#   bin/motioncheck project check "$FOLDER/{toml_path.name}"', text)
        self.assertNotRegex(text, r"Runs unchanged with")


if __name__ == "__main__":
    unittest.main()
