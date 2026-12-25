"""Phase 19: controls of the Workbench's own kinds of checks, whose answers are closed forms. All were written down before the checker ran on them.

Every one is looked at from the calculation to the number on the page: the verdict, the claim, the certified margin (never above the truth, and
not far below it), and where a failure begins. Flat parts, so that the arithmetic is short; the curved ones are test_phase17_prove.py's."""
import json
import math
import re
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))
from workbench.tests import test_phase17_prove as P  # noqa: E402

box, rod, joined, without = P.box, P.rod, P.joined, P.without
HINGE = '''
[hinges.pivot]
moving = "lever"
base = "plate"
axis_direction = [0, 0, 1]
axis_point_mm = [0, 0, 0]
basis = "by construction"

[[hinges.pivot.interface]]
name = "pin"
kind = "cylinder"
moving_near_mm = [2, 0, -2]
base_near_mm = [-2, 0, -2]
''' + P.STATE + '''
[[procedure.operation]]
id = "turn"
state = "assembled"
kind = "swing"
hinge = "pivot"
from_deg = 0.0
to_deg = {to}
min_clearance_mm = 0.2
obstacles = "*"
basis = "by construction"
'''


def degrees(gap):
    """Where the lever's side is `gap` away from the post's corner (1, 11): 11 cos t - sin t - 2 = sqrt(122) cos(t + atan(1/11)) - 2 = gap."""
    return math.degrees(math.acos((2 + gap) / math.sqrt(122)) - math.atan(1 / 11))


class Controls(unittest.TestCase):
    project, run_it, certified = P.Runs.project, P.Runs.run_it, P.Runs.certified

    @classmethod
    def setUpClass(cls):
        P.Runs.setUpClass.__func__(cls)

    def finding(self, parts, checks, name="p"):
        """(job, finding, motion or None, the text of the exported page) of a project with one check."""
        p = self.project(parts, checks, name)
        j, c, doc = self.run_it(p)
        self.assertEqual((c["status"], c["reasons"]), ("current", []))
        f = [x for x in doc["findings"] if x["kind"] != "procedure"]
        self.assertEqual(len(f), 1, [x["id"] for x in f])
        return j, f[0], (doc["motions"] or [None])[0], doc

    def margin(self, f, true, slack):
        """The certified margin is not above the true one, and within `slack` of it."""
        got = f["margin"]["proved_mm"]
        self.assertTrue(true - slack <= got <= true + 1e-12, (got, true))
        return got

    def begins(self, motion, floor, line):
        """The first failure is bracketed around the place where the floor less the band is reached, and lies behind that where the floor is."""
        f = motion["first_failure"]
        lo, hi = f["bracket"]
        self.assertTrue(lo - 1e-6 <= line <= hi + 1e-6 and hi - lo <= 0.0021, (lo, line, hi))
        self.assertTrue(floor < f["value"] <= hi)
        self.assertEqual(f["kind"], "below_minimum")

    # ---- hinge
    def lever(self, to):
        """A lever on a pin, y from -2 to 2 and 15 long, turns towards a post with a corner at (1, 11)."""
        plate = without(box(-20, -20, -5, 40, 40, 5), rod(0, 0, -6, 2, 8))
        lever = joined(rod(0, 0, 0.5, 4, 4.5), box(0, -2, 0.5, 15, 4, 4.5), rod(0, 0, -4, 2, 5))
        return self.finding({"plate": plate, "lever": lever, "post": box(-1, 11, 0.5, 2, 2, 4.5)}, HINGE.format(to=to))

    def test_a_lever_that_stops_in_time(self):
        """At 73 degrees 11 cos 73 - sin 73 - 2 = 0.259784 mm are left, and before that more: 0.059784 beyond the floor of 0.2."""
        true = 11 * math.cos(math.radians(73)) - math.sin(math.radians(73)) - 2
        self.assertAlmostEqual(true, 0.259784, places=6)
        j, f, m, _doc = self.lever(73.0)
        self.assertEqual((j.verdict, f["verdict"]), ("PASS", "PASS"))
        self.margin(f, true - 0.2, 0.06)                                       # (its bound is made of steps of angle: it may stay below)
        self.assertAlmostEqual(f["margin"]["margin_mm"], true - 0.2, places=3)

    def test_a_lever_that_does_not(self):
        """0.2 mm are reached at 73.3166 degrees, 0.195 at 73.3431: sqrt(122) cos(t + 5.1944) = 2.2 and 2.195."""
        self.assertAlmostEqual(degrees(0.2), 73.3166, places=3)
        self.assertAlmostEqual(degrees(0.195), 73.3431, places=3)
        j, f, m, _doc = self.lever(90.0)
        self.assertEqual((j.verdict, f["verdict"]), ("FAIL", "FAIL"))
        self.assertNotIn("proved_mm", {k: v for k, v in f["margin"].items() if v is not None})
        self.begins(m, degrees(0.2), degrees(0.195))

    # ---- guide
    def drawer(self, post):
        """A drawer with a fin 0.2 mm wide, whose edge at y = 20.4 passes a post that begins at y = `post`, x from 24 to 24.4, between 8.9 and
        9.5 mm of its 20 mm. Beside the fin there are 0.4 mm more, and 1 mm under it."""
        base = box(0, 0, 0, 60, 30, 5)
        lid = joined(box(5, 10, 5, 20, 10, 7), box(14.9, 19, 6, 0.2, 1.4, 6))
        return self.finding({"lid": lid, "base": base, "other": box(24, post, 5.5, 0.4, 5, 6)},
                            P.SLIDE.replace("[20, 8, 5]", "[20, 15, 5]"))

    def test_a_fin_that_passes(self):
        """0.25 mm for 0.6 mm of the way: 0.05 beyond the floor. Both ends of the stroke have more than 0.6."""
        j, f, m, _doc = self.drawer(20.65)
        self.assertEqual((j.verdict, f["verdict"]), ("PASS", "PASS"))
        self.margin(f, 0.05, 0.0451)

    def test_a_fin_that_does_not(self):
        """0.15 mm: sqrt(dx^2 + 0.15^2) is 0.2 at dx = 0.132288, 0.195 at 0.124600. The fin's front edge starts 8.9 mm before the post."""
        j, f, m, _doc = self.drawer(20.55)
        self.assertEqual((j.verdict, f["verdict"]), ("FAIL", "FAIL"))
        self.begins(m, 8.9 - math.sqrt(0.2 ** 2 - 0.15 ** 2), 8.9 - math.sqrt(0.195 ** 2 - 0.15 ** 2))

    # ---- seat
    def lid(self, other):
        return self.finding({"lid": box(0, 0, 10, 40, 30, 3), "base": box(0, 0, 0, 40, 30, 10), "other": other}, P.LIFT)

    def test_a_lid_beside_a_post(self):
        """0.3 mm beside the lid over the whole lift: 0.1 beyond the floor."""
        j, f, m, _doc = self.lid(box(40.3, 5, 11, 5, 5, 20))
        self.assertEqual((j.verdict, f["verdict"]), ("PASS", "PASS"))
        self.margin(f, 0.1, 0.0951)

    def test_a_lid_under_a_hook(self):
        """The hook hangs 4.1 mm over the lid: 0.2 mm are left after 3.9 mm, 0.195 after 3.905."""
        j, f, m, _doc = self.lid(box(35, 5, 17.1, 10, 5, 5))
        self.assertEqual((j.verdict, f["verdict"]), ("FAIL", "FAIL"))
        self.begins(m, 3.9, 3.905)

    # ---- tolerance
    def test_a_corner_in_a_tolerance_box(self):
        """Corner to corner (0.9, 0.6): 1.081665 mm. With 0.1 in x and 0.2 in y the least is sqrt(0.8^2 + 0.4^2) = 0.894427, at a corner of the box.
        The first bound that a shift of |(0.1, 0.2)| allows is 1.081665 - 0.223607 = 0.858058: the checker may stop there when that is enough."""
        worst, first = math.hypot(0.8, 0.4), math.hypot(0.9, 0.6) - math.hypot(0.1, 0.2)
        parts = {"car": box(0, 0, 0, 2, 2, 2), "wall": box(2.9, 2.6, 0, 2, 2, 2)}
        play = '\n[[tolerance]]\nid = "t"\nkind = "placement"\nparts = ["car"]\nx_mm = 0.1\ny_mm = 0.2\nbasis = "by construction"\n'
        for floor, verdict in ((0.8, "PASS"), (0.89, "INCONCLUSIVE"), (0.9, "FAIL")):
            with self.subTest(floor):
                p = self.project(parts, P.GAP.format(a="car", b="wall", floor=floor) + play)
                j, c, doc = self.run_it(p)
                self.assertEqual((j.verdict, c["status"]), (verdict, "current"), c["reasons"])
                tol, raw = [x for x in doc["findings"] if "tolerance" in x["id"]], json.dumps(doc["findings"])
                self.assertTrue(tol, [x["id"] for x in doc["findings"]])
                got = tol[0]["margin"].get("proved_mm")
                if verdict != "FAIL":
                    self.assertTrue(got is None and verdict == "INCONCLUSIVE" or first - floor - 1e-5 <= got <= worst - floor, (got, worst - floor))
                for x in re.findall(r"(?:proven|proved)[^.;]{0,40}>= ([-+]?\d+\.\d+)", raw):              # and in no text more
                    self.assertLessEqual(float(x), max(worst, math.hypot(0.9, 0.6) - floor), x)

    # ---- the same geometry, given in another way
    def test_order_place_and_repetition_change_nothing(self):
        """Gaps of 0.3125 and 0.71 mm, 0.2 asked for: 0.1125 beyond it. The parts in another order, 700 mm away, and once more."""
        def parts(at, turn):
            some = {"car": box(at, 0, 0, 2, 2, 2), "near": box(at + 2.3125, 0, 0, 1, 2, 2), "far": box(at, 2.71, 0, 2, 1, 2)}
            return dict(reversed(some.items())) if turn else some
        check = P.GAP.replace('["{b}"]', "{b}")
        got = set()
        for at, turn in ((0, False), (0, False), (0, True), (700, True)):
            against = '["far", "near"]' if turn else '["near", "far"]'
            j, f, _m, _doc = self.finding(parts(at, turn), check.format(a="car", b=against, floor=0.2))
            self.assertEqual(j.verdict, "PASS")
            self.assertIn("near", str(f["margin"].get("pair") or f["margin"]["item"]))
            got.add(self.margin(f, 0.1125, 1.5e-6))
        self.assertLessEqual(max(got) - min(got), 1e-6)

    def test_a_file_in_inches(self):
        """0.25 inch is 6.35 mm. The importer converts, and the check is made in millimetres."""
        from OCP.Interface import Interface_Static
        parts = {"car": box(0, 0, 0, 2, 2, 2), "wall": box(2 + 6.35, 0, 0, 2, 2, 2)}
        p = self.project(parts, P.GAP.format(a="car", b="wall", floor=6.0))
        self.assertTrue(Interface_Static.SetCVal_s("write.step.unit", "INCH"))
        try:
            P.write_step(p.parent / "a.step", parts)                                    # the same solids, their coordinates in inches
        finally:
            Interface_Static.SetCVal_s("write.step.unit", "MM")
        self.assertIn("INCH", (p.parent / "a.step").read_text().upper())
        j, c, doc = self.run_it(p)
        self.assertEqual((j.verdict, c["status"]), ("PASS", "current"), (j.error_reason, c["reasons"]))
        f = next(x for x in doc["findings"] if x["kind"] == "clearance")
        self.margin(f, 0.35, 1e-5)


if __name__ == "__main__":
    unittest.main()
