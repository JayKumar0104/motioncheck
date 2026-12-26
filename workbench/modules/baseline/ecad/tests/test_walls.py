"""Which wall, where, how close and by how much, when the board has play and the enclosure is one solid (independent reviews: rc6, finding 3, cases a4 and a5; rc4 packages, W2).

Two things were wrong. The search over the play stopped at the first shift that violated: 0.21 mm at -0.15 where 0.16 mm at -0.20 is true. And of an enclosure of one solid the place, the direction and the
amount were those of the wall that is closest as drawn: whoever did what the advice said still failed.

By hand, for a flat wall with the outward direction n, a gap g as drawn and a play of +/- t_k along the axes of the board:
    the least gap in the play   w = g - sum |n_k| t_k          margin = w - min
    a PASS takes                G = min + 0.005 (band) + |t| as drawn, |t| the length of the whole vector; so the wall gives way by G - g, rounded up to thousandths after 0.000002
    nothing less can do than    min + 0.005 + sum |n_k| t_k - g      (the same when the play is along n alone: then the sentence says "at least")
Every scene is judged with walls that are solids of their own and with the same walls as one solid; the answers have to be the same."""
import math
import random
import re
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ  # noqa: E402
from mcecad.checks import static  # noqa: E402
from mcecad.checks.base import up  # noqa: E402
from tests.test_amounts import DIR, MM, Edges, context, part, solid, way  # noqa: E402

BLOCK = (-1.5, -1.5, 1.6), (1.5, 1.5, 3.1)                                              # 3 x 3 x 1.5 on a board of 1.6


def one(shapes):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    out = shapes[0]
    for s in shapes[1:]:
        op = BRepAlgoAPI_Fuse(out, s)
        assert op.IsDone()
        out = op.Shape()
    some = occ.solids(out)
    assert len(some) == 1, len(some)
    return some[0]


def wall(side, gap, thick=1.0):
    """A wall beside BLOCK; all four are 1 mm thick and meet at the corners when they are longer than that."""
    k, up_ = "XYZ".index(side[1]), side[0] == "+"
    lo, hi = [-4.0, -4.0, 1.7], [4.0, 4.0, 4.0]
    lo[k], hi[k] = (BLOCK[1][k] + gap, BLOCK[1][k] + gap + thick) if up_ else (BLOCK[0][k] - gap - thick, BLOCK[0][k] - gap)
    return occ.box(lo, hi)


def judged(gaps, req, tol, joined, evidence="exact", thick=1.0, **kw):
    """The finding of the part J1 between walls {side: gap}: one solid "shell", or each a solid with the name of its side."""
    shapes = {s: wall(s, g, thick) for s, g in gaps.items()}
    obst = [solid("shell", one(list(shapes.values())))] if joined else [solid({"+": "plus", "-": "minus"}[s[0]] + s[1], x) for s, x in shapes.items()]
    ctx = context(obst, {"J1": part(occ.box(*BLOCK), evidence)}, tol=tol, **kw)
    f, = static.component_clearance(ctx, {"min_mm": req}, static.component_pairs(ctx, req + 3.0)).findings
    return f


def told(f):
    """[(amount, direction)] of the advice, the first one first, as a user reads it."""
    m = re.search(rf"^\w+ has to give way near \[[^\]]*\] by {MM} toward {DIR}, or J1 as much the other way", f.action)
    more = f.action.split("Also too close: ")[1].split(". No shift of the board")[0] if "Also too close: " in f.action else ""
    return [(float(m[1]), m[2])] + [(float(a), d) for a, d in re.findall(rf"\w+ by {MM} toward {DIR}", more)]


class Walls(unittest.TestCase):
    def check(self, gaps, req, tol, worst, shift, advice, need):
        """worst: the least gap in the play; shift: where; advice: [(amount, side)]; need: {side: nothing less than this can do}."""
        for joined in (False, True):
            with self.subTest(one_solid=joined):
                f = judged(gaps, req, tol, joined)
                self.assertEqual(f.verdict, "FAIL")
                side = advice[0][1]
                k, s = "XYZ".index(side[1]), 1 if side[0] == "+" else -1
                self.assertAlmostEqual(f.margin_mm, worst - req, places=6)
                self.assertEqual(f.tolerance["worst_checked_mm"], round(worst, 6))
                self.assertEqual(f.measured["at_shift"], {"shift_mm": shift, "value_mm": round(worst, 6), "same_place_as_drawn_mm": round(gaps[side], 6)})
                self.assertEqual(f.location["shift_mm"], shift)
                self.assertEqual(f.measured["value_mm"], round(min(gaps.values()) if joined else gaps[side], 6))     # (as drawn the closest place of the solid, which can be at another wall)
                p, q = f.location["points"][-2:]                                                             # on the two faces that look at each other, at that shift
                self.assertAlmostEqual(p[k], s * 1.5 + shift[k], places=4)
                self.assertAlmostEqual(q[k], s * (1.5 + gaps[side]), places=4)
                self.assertAlmostEqual(math.dist(p, q), worst, places=3)
                self.assertEqual(f.viewer["segments"], [[p, q]])
                self.assertEqual(told(f), advice, f.action)
                near = [float(x) for x in re.search(r"near \[([^\]]*)\]", f.action)[1].split(",")]
                self.assertAlmostEqual(near[k], s * (1.5 + gaps[side]), places=4)
                # carried out: all of it is a PASS, and 0.002 less than what is needed at any one wall is none
                done = {**gaps, **{d: gaps[d] + a for a, d in advice}}
                after = judged(done, req, tol, joined)
                self.assertEqual(after.verdict, "PASS", (f.action, after.reasons, after.action))
                for d, n in need.items():
                    self.assertNotEqual(judged({**done, d: gaps[d] + n - 0.002}, req, tol, joined).verdict, "PASS", d)
                yield joined, f

    def test_a5(self):
        """South 0.28, west 0.36, play 0.20 in x, 0.25 asked for. West: 0.36 - 0.20 = 0.16 at -0.20, margin -0.09; south keeps 0.28. G - g = 0.25 + 0.005 + 0.2 - 0.36 = 0.095: 0.096 as it is written.
        The program said 0.21 at -0.15, margin -0.04, and 0.176 toward -Y."""
        for _ in self.check({"-Y": 0.28, "-X": 0.36}, 0.25, {"board_position_mm": [0.2, 0.0, 0.0]}, 0.16, [-0.2, 0.0, 0.0], [(0.096, "-X")], {"-X": 0.095}):
            pass

    def test_a4(self):
        """North 0.27, east 0.33, play 0.15 in x: 0.33 - 0.15 = 0.18 at +0.15, margin -0.07; 0.25 + 0.005 + 0.15 - 0.33 = 0.075. The program said 0.136 toward +Y."""
        for _ in self.check({"+Y": 0.27, "+X": 0.33}, 0.25, {"board_position_mm": [0.15, 0.0, 0.0]}, 0.18, [0.15, 0.0, 0.0], [(0.076, "+X")], {"+X": 0.075}):
            pass

    def test_play_in_two_directions(self):
        """W2: x 0.40 and y 0.45, play 0.05 and 0.20, 0.30 asked for. x keeps 0.35, y 0.25 at +0.20: margin -0.05. |t| = 0.206155: G - g = 0.305 + 0.206155 - 0.45 = 0.061155: 0.062 (enough); nothing under
        0.305 + 0.20 - 0.45 = 0.055 can do. The program said 0.112 toward +X."""
        for _joined, f in self.check({"+X": 0.40, "+Y": 0.45}, 0.3, {"board_position_mm": [0.05, 0.2, 0.0]}, 0.25, [0.0, 0.2, 0.0], [(0.062, "+Y")], {"+Y": 0.055}):
            self.assertIn("(enough; ", f.action)

    def test_two_walls_that_both_fail(self):
        """North 0.30, east 0.33, play 0.15 in both, 0.25 asked for: 0.15 and 0.18. |t| = 0.212132: north 0.255 + 0.212132 - 0.30 = 0.167132, east 0.137132. Needed: 0.105 and 0.075. Both are said, the worse one first;
        done at the first one alone it still fails."""
        gaps, tol = {"+Y": 0.30, "+X": 0.33}, {"board_position_mm": [0.15, 0.15, 0.0]}
        for joined, f in self.check(gaps, 0.25, tol, 0.15, [0.0, 0.15, 0.0], [(0.168, "+Y"), (0.138, "+X")], {"+Y": 0.105, "+X": 0.075}):
            again = judged({**gaps, "+Y": 0.30 + 0.168}, 0.25, tol, joined)
            self.assertEqual((again.verdict, round(again.margin_mm, 6), told(again)), ("FAIL", -0.07, [(0.138, "+X")]))

    def test_without_play(self):
        """0.10 and 0.20 as drawn, 0.25 asked for: 0.155 and 0.055 are missing. Of one solid only the closer wall was named."""
        for joined in (False, True):
            gaps = {"-X": 0.20, "+Y": 0.10}
            f = judged(gaps, 0.25, {}, joined)
            self.assertEqual((f.verdict, round(f.margin_mm, 6), told(f)), ("FAIL", -0.15, [(0.156, "+Y"), (0.056, "-X")]), f.action)
            self.assertNotIn("shift_mm", f.location)
            self.assertEqual([judged({"-X": 0.20 + a, "+Y": 0.10 + b}, 0.25, {}, joined).verdict == "PASS" for a, b in ((0.056, 0.156), (0.054, 0.156), (0.056, 0.154))], [True, False, False])

    def test_too_close_as_drawn_already(self):
        """0.15 as drawn, play 0.10, 0.20 asked for: 0.05 in the play, margin -0.15 and not -0.05. G - g = 0.205 + 0.10 - 0.15 = 0.155."""
        for joined, f in self.check({"+X": 0.15, "+Y": 0.5}, 0.2, {"board_position_mm": [0.1, 0.0, 0.0]}, 0.05, [0.1, 0.0, 0.0], [(0.156, "+X")], {"+X": 0.155}):
            self.assertIn("below_minimum", [r["code"] for r in f.reasons])

    def test_they_meet_in_the_play(self):
        """0.10 as drawn and a play of 0.30: they meet, and behind a wall of 0.05 mm the part has room again (0.15 behind it at the end of the play). The least gap is 0, margin -0.2, and the wall has
        to give way by 0.205 + 0.30 - 0.10 = 0.405."""
        for thick in (1.0, 0.05):
            for joined in (False, True):
                gaps, tol = {"+X": 0.10, "+Y": 0.6}, {"board_position_mm": [0.3, 0.0, 0.0]}
                f = judged(gaps, 0.2, tol, joined, thick=thick)
                self.assertEqual((f.verdict, round(f.margin_mm, 6), f.measured["at_shift"]["value_mm"]), ("FAIL", -0.2, 0.0), (thick, joined, f.reasons))
                self.assertTrue(0.1 - 1e-6 <= f.location["shift_mm"][0] <= 0.3, f.location)
                self.assertEqual(told(f), [(0.406, "+X")], f.action)
                self.assertEqual([judged({**gaps, "+X": 0.10 + a}, 0.2, tol, joined, thick=thick).verdict == "PASS" for a in (0.406, 0.403)], [True, False])

    def test_two_that_meet_in_the_play(self):
        """0.078 and 0.030 as drawn, play 0.202: both come to 0; -Y is missing 0.172 and +Y 0.124, so -Y is named first."""
        for joined in (False, True):
            f = judged({"+Y": 0.078, "-Y": 0.03, "+X": 0.341}, 0.2, {"board_position_mm": [0.165, 0.202, 0.0]}, joined)
            self.assertEqual((f.verdict, round(f.margin_mm, 6), [d for _a, d in told(f)]), ("FAIL", -0.2, ["-Y", "+Y", "+X"]), f.action)

    def test_what_shows_no_violation(self):
        """An envelope that comes too close is no demonstrated collision: INCONCLUSIVE as before. Place, amount and wall are those of the play all the same."""
        for joined in (False, True):
            f = judged({"-Y": 0.28, "-X": 0.36}, 0.25, {"board_position_mm": [0.2, 0.0, 0.0]}, joined, "envelope")
            self.assertEqual((f.verdict, f.location["shift_mm"], told(f)), ("INCONCLUSIVE", [-0.2, 0.0, 0.0], [(0.096, "-X")]), f.action)
            self.assertIsNone(f.tolerance["worst_checked_mm"])
            f = judged({"-Y": 0.28, "-X": 0.36}, 0.25, {"board_position_mm": [0.2, 0.0, 0.0]}, joined, "courtyard")
            self.assertEqual(f.verdict, "INCONCLUSIVE")

    def test_the_words(self):
        """Nothing proves that no place in the play is closer, so nothing says it."""
        f = judged({"-Y": 0.28, "-X": 0.36}, 0.25, {"board_position_mm": [0.2, 0.0, 0.0]}, True)
        said = [r["message"] for r in f.reasons if r["code"] == "at_a_shift"]
        self.assertEqual(said, ["the closest place that was found is shell with the board shifted by [-0.2, 0.0, 0.0] mm, inside its declared play: 0.1600 mm there, 0.3600 mm as drawn"])

    def test_random_rooms(self):
        """Two to four walls around the part, and any play."""
        rnd, seen = random.Random(20261225), set()
        for n in range(90):
            sides = rnd.sample(["+X", "-X", "+Y", "-Y"], rnd.choice((2, 3, 4)))
            if set(sides) in ({"+X", "-X"}, {"+Y", "-Y"}):
                sides.append(rnd.choice([s for s in ("+X", "-X", "+Y", "-Y") if s not in sides]))                     # (two walls that do not meet are no solid)
            t = [rnd.choice((0.0, round(rnd.uniform(0.02, 0.25), 3))) for _ in range(2)] + [0.0]
            req, size = 0.2, math.hypot(*t)
            gaps = {s: round(rnd.uniform(0.03, 0.75), 3) for s in sides}
            least = {s: gaps[s] - t["XY".index(s[1])] for s in sides}
            order = sorted(sides, key=least.get)
            if any(abs(least[s] - req) < 0.012 for s in sides) or len({round(x, 3) for x in least.values()}) < len(sides):
                continue
            bad = [s for s in order if least[s] < req]
            for joined in (False, True):
                f = judged(gaps, req, {"board_position_mm": t}, joined)
                with self.subTest(n=n, gaps=gaps, t=t, joined=joined):
                    if not bad:
                        self.assertNotEqual(f.verdict, "FAIL")
                        seen.add(f.verdict)
                        continue
                    self.assertEqual(f.verdict, "FAIL")
                    worst = max(least[order[0]], 0.0)
                    self.assertAlmostEqual(f.margin_mm, worst - req, places=6)
                    self.assertEqual([d for _a, d in told(f)], bad, f.action)
                    for a, d in told(f):
                        self.assertAlmostEqual(a, up(req + 0.005 + size - gaps[d]), places=9)
                    done = {**gaps, **{d: gaps[d] + a for a, d in told(f)}}
                    if all(done[s] >= req + 0.005 + size for s in sides):                                         # (else a wall that holds needs the cells, whose work is limited)
                        self.assertEqual(judged(done, req, {"board_position_mm": t}, joined).verdict, "PASS", f.action)
                        seen.add("done")
                    for d in bad:
                        less = {**done, d: gaps[d] + req + 0.005 - least[d] - 0.002}
                        self.assertNotEqual(judged(less, req, {"board_position_mm": t}, joined).verdict, "PASS", (d, f.action))
                    seen.add((joined, len(bad), order[0] == min(gaps, key=gaps.get)))
        self.assertTrue({"done", "PASS", (True, 1, True), (True, 1, False), (True, 2, True)} <= seen, seen)

    def test_slanted_walls(self):
        """A corner of the part and a slanted wall with the direction n: g = c - 1.5 (|nx| + |ny|) and w = g - |nx| tx - |ny| ty. Two of them, as one solid and as two, and
        the board with all of it turned in the assembly: the play is a box in the frame of the board. The last scenes leave less than 0.001 mm: there the two closest points are almost one."""
        rnd = random.Random(48)
        for n in range(16):
            turn = rnd.uniform(0, 360) if n % 2 else 0.0
            T, R = occ.mat_rot_axis((0, 0, 1), turn), occ.mat_rot_axis((0, 0, 1), turn)[:2, :2]
            t, req, shapes, gap, least, ns = [round(rnd.uniform(0.02, 0.2), 3), round(rnd.uniform(0.02, 0.2), 3), 0.0], 0.25, [], [], [], []
            for a in (rnd.uniform(15, 75), rnd.uniform(105, 165)):
                nn = np.array([math.cos(math.radians(a)), math.sin(math.radians(a))])
                g = rnd.uniform(0.28, 0.6) if n < 12 or ns else float(np.abs(nn) @ t[:2]) + rnd.uniform(1e-4, 1e-3)
                gap.append(g)
                least.append(g - float(np.abs(nn) @ t[:2]))
                ns.append(nn)
                shapes.append(occ.moved(occ.box((1.5 * float(np.abs(nn).sum()) + g, -9, 1.7), (1.5 * float(np.abs(nn).sum()) + g + 1, 9, 4)), occ.mat_rot_axis((0, 0, 1), a)))
            k = int(np.argmin(least))
            if least[k] > req - 0.012:
                continue
            shapes = [occ.moved(s, T) for s in shapes]
            for obst in ([solid("shell", one(shapes))], [solid("a", shapes[0]), solid("b", shapes[1])]):
                ctx = context(obst, {"J1": part(occ.box(*BLOCK))}, tol={"board_position_mm": t}, T=T)
                f, = static.component_clearance(ctx, {"min_mm": req}, static.component_pairs(ctx, req + 3.0)).findings
                self.assertEqual(f.verdict, "FAIL")
                self.assertAlmostEqual(f.margin_mm, max(least[k], 0.0) - req, places=5)
                amount, d = told(f)[0]
                self.assertLess(float(np.abs(way(d)[:2] - R @ ns[k]).max()), 1.1e-6, (least, f.action))         # (as it is written, to six places)
                self.assertAlmostEqual(amount, up(req + 0.005 + math.hypot(*t) - gap[k]), delta=0.00101)
                self.assertEqual(len(told(f)), sum(x < req + 0.005 for x in least), (least, f.action))

    def test_a_pin_in_a_bore(self):
        """Round: a pin of radius 4 in a bore of 5, play 0.1 and 0.1: 1 - 0.141421 = 0.858579 in the corner of the play. As drawn every place is as close as any other."""
        bore = occ.cut(occ.box((-8, -8, 0), (8, 8, 6)), occ.cylinder((0, 0, -1), (0, 0, 1), 5.0, 8.0))
        ctx = context([solid("shell", bore)], {"J1": part(occ.cylinder((0, 0, 1), (0, 0, 1), 4.0, 3.0))}, tol={"board_position_mm": [0.1, 0.1, 0.0]})
        f, = static.component_clearance(ctx, {"min_mm": 0.95}, static.component_pairs(ctx, 3.95)).findings
        self.assertEqual(f.verdict, "FAIL")
        self.assertAlmostEqual(f.margin_mm, 1 - math.hypot(0.1, 0.1) - 0.95, places=5)
        self.assertEqual([abs(x) for x in f.location["shift_mm"]], [0.1, 0.1, 0.0])


class Lid(unittest.TestCase):
    def test_the_underside_and_a_rib_of_one_lid(self):
        """W2, input_lid: the underside 0.50 above the part, a rib of the same lid 0.38 beside it, play 0.05 in x and 0.25 in z, 0.30 asked for. The underside comes to 0.25: margin -0.05; the rib keeps 0.33. |t| =
        0.254951: 0.305 + 0.254951 - 0.50 = 0.059951: 0.060; nothing under 0.305 + 0.25 - 0.50 = 0.055 can do. The program said "0.180 mm toward +X"."""
        def run(over, beside=0.38, joined=True):
            top, rib = occ.box((-6, -6, 3.1 + over), (6, 6, 5.0)), occ.box((1.5 + beside, -4, 2.0), (3.0, 4, 4.0))
            obst = [solid("lid", one([top, rib]))] if joined else [solid("lid", top), solid("rib", rib)]
            ctx = context(obst, {"J1": part(occ.box(*BLOCK))}, tol={"board_position_mm": [0.05, 0.0, 0.25]})
            f, = static.component_clearance(ctx, {"min_mm": 0.3}, {}, "lid", side_slice="above").findings
            return f
        for joined in (False, True):
            f = run(0.5, joined=joined)
            self.assertEqual((f.verdict, f.title, round(f.margin_mm, 6), f.location["shift_mm"], f.measured["at_shift"]["value_mm"]), ("FAIL", "J1 to lid (above)", -0.05, [0.0, 0.0, 0.25], 0.25))
            self.assertRegex(f.action, r"^raise lid over J1 by 0\.060 mm \(enough")
            # The rib keeps 0.33, and is not called too close. But the cells cannot prove that of a play in two directions with 0.025 to spare: 0.305 + 0.254951 - 0.38 = 0.179951 more is the room for it
            self.assertNotIn("Also too close", f.action)
            self.assertRegex(f.action, r"No shift of the board was found at which the minimum is not kept there, but that is not proven for the whole play; a PASS takes more room there, too: \w+ by 0\.180 mm")
            half = run(0.5 + 0.060, joined=joined)
            self.assertEqual((half.verdict, half.action.startswith("No shift of the board was found")), ("INCONCLUSIVE", True), half.action)
            self.assertEqual([run(0.5 + a, 0.38 + b, joined).verdict == "PASS" for a, b in ((0.060, 0.180), (0.053, 0.180))], [True, False])


class Edge(unittest.TestCase):
    def test_a_rim_of_one_solid(self):
        """W2, input_edge: a rim 0.35 from the right edge and 0.30 from the back one, play 0.20 in x, 0.20 asked for. The right wall comes to 0.15, margin -0.05, and has to give way by 0.205 + 0.20 - 0.35 = 0.055:
        0.056; the back wall keeps 0.30. The back edge ends beside the right wall, and fails there: it was told to open the back wall by 0.106."""
        ed = Edges()
        tol = {"board_position_mm": [0.2, 0.0, 0.0]}
        bad = ed.run_check([2.0, 2.0, 0.35, 0.30], 0.2, tol, 0.0)
        self.assertGreaterEqual(len(bad), 2)
        for f in bad:
            self.assertEqual((f.verdict, round(f.margin_mm, 6), f.location["shift_mm"], f.measured["at_shift"]["value_mm"]), ("FAIL", -0.05, [0.2, 0.0, 0.0], 0.15), f.title)
            m = re.search(rf"^open the enclosure at \[([^\]]*)\] by {MM} toward {DIR}", f.action)
            self.assertEqual((float(m[1].split(",")[0]), m[2], m[3]), (40.35, "0.056", "+X"), f.action)
            self.assertNotIn("+Y", f.action)
        self.assertEqual(ed.run_check([2.0, 2.0, 0.35 + 0.056, 0.30], 0.2, tol, 0.0), [])
        self.assertNotEqual(ed.run_check([2.0, 2.0, 0.35 + 0.054, 0.30], 0.2, tol, 0.0), [])
        self.assertNotEqual(ed.run_check([2.0, 2.0, 0.35, 0.30 + 0.106], 0.2, tol, 0.0), [])                          # (what it said before)


class Opening(unittest.TestCase):
    def test_the_access_of_a_connector(self):
        """A profile of 6 x 2 in an opening of one wall: 0.35 on +Y, 0.90 on -Y, 0.30 above, 0.60 below; play 0.15 in y, 0.25 asked for. As drawn the top is closest; +Y comes to 0.20: margin -0.05. It
        has to give way by 0.255 + 0.15 - 0.35 = 0.055. The top keeps 0.30."""
        from types import SimpleNamespace as N
        from mcecad.checks import motion

        def run(right, joined=True):
            sides = [occ.box((10, 3 + right, 0), (11, 8, 8)), occ.box((10, -8, 0), (11, -3.9, 8)), occ.box((10, -8, 5.3), (11, 8, 8)), occ.box((10, -8, 0), (11, 8, 2.4))]
            obst = [solid("wall", one(sides))] if joined else [solid(n, s) for n, s in zip(("right", "left", "top", "bottom"), sides)]
            comp = part(occ.box((4, -3, 3), (9, 3, 5)))
            ctx = context(obst, {"J1": comp}, tol={"board_position_mm": [0.0, 0.15, 0.0]}, board=N(thickness=1.6, footprints={"J1": N(x=6.0, y=0.0, rot=0.0, side="top")}))
            f, = motion.connector(ctx, {"ref": "J1", "axis": "+x", "min_mm": 0.25, "reach_mm": 5.0, "profile": {"kind": "rect", "width_mm": 6.0, "height_mm": 2.0}})
            return f
        for joined in (False, True):
            f = run(0.35, joined)
            self.assertEqual((f.verdict, round(f.margin_mm, 6), f.measured["at_shift"]["value_mm"], f.location["shift_mm"]), ("FAIL", -0.05, 0.2, [0.0, 0.15, 0.0]), f.reasons)
            m = re.search(rf"\w+ has to give way near \[([^\]]*)\] by {MM} toward {DIR}", f.action)
            self.assertEqual((float(m[1].split(",")[1]), m[2], m[3]), (3.35, "0.056", "+Y"), f.action)
            self.assertNotIn("Also too close", f.action)
            self.assertEqual([run(0.35 + a, joined).verdict == "PASS" for a in (0.056, 0.053)], [True, False])


if __name__ == "__main__":
    unittest.main()
