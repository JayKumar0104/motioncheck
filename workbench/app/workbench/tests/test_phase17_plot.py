"""Phase 17, contract P: what the evidence document says about a motion belongs to the pair, pose, frame and scenario it
is named for.

    bin/py -m unittest workbench.tests.test_phase17_plot            (from the repository root)

Small assemblies are built here and judged by the real checker; every true distance has a closed form, written out below,
so no expectation comes from evidence.py. Variants (rows in another order, a missing profile, an ambiguous pair ...) are
edits of those real results.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import os
import random
import shutil
import tempfile
import unittest

from workbench.server import evidence as E

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXAMPLES = os.path.join(APP, "workbench", "examples")
RUN = {}
TMP = None

LEDGE = '''[check]
name = "slide past a ledge"
assembly = "ledge.step"
[motion]
moving = ["slider"]
direction = [1, 0, 0]
travel = 20.0
[clearance]
min = 2.0
band = 0.005
obstacles = ["*"]
[[clearance.override]]
parts = ["ledge"]
min = 0.1
'''
CORNER = '''[check]
name = "past a corner"
assembly = "corner.step"
[motion]
moving = ["diamond"]
direction = [0, 0, 1]
travel = 6.0
[clearance]
min = 0.3
band = 0.005
obstacles = ["*"]
'''
TWINS = '''[project]
name = "one part name in two files"
units = "mm"
[inputs]
a = "cart.step"
b = "frame.step"
[parts]
cart = { input = "a", select = "cart" }
[[state]]
id = "assembled"
present = "*"
basis = "drawn pose"
[[procedure]]
id = "service"
basis = "test"
[[procedure.operation]]
id = "push"
state = "assembled"
kind = "move"
moving = "cart"
direction = [1, 0, 0]
from_mm = 0.0
to_mm = 20.0
min_clearance_mm = 0.3
band_mm = 0.005
obstacles = "*"
basis = "test"
'''
LIFT = '''[project]
name = "lift under a cap"
units = "mm"
[inputs]
a = "lift.step"
[parts]
base = { input = "a", select = "base" }
plate = { input = "a", select = "plate" }
[seats.on_pads]
moving = "plate"
base = "base"
normal = [0, 0, 1]
basis = "test geometry: the plate rests on two pads"
[seats.on_pads.variation]
start = "seated"
shared_mm = [-0.4, 0.4]
seated_gap_mm = 0.0
source = "test_value"
basis = "test value: both pads up to 0.4 mm short or tall"
[[seats.on_pads.pair]]
name = "pad_a"
moving_near_mm = [-15, 0, 0]
base_near_mm = [-15, 0, 0]
contact = "required"
[[seats.on_pads.pair]]
name = "pad_b"
moving_near_mm = [15, 0, 0]
base_near_mm = [15, 0, 0]
contact = "required"
[[state]]
id = "closed"
present = "*"
[[state]]
id = "open"
from = "closed"
remove = ["plate"]
checked_by = { plate = "lift" }
[[procedure]]
id = "service"
basis = "test"
[[procedure.operation]]
id = "lift"
state = "closed"
kind = "lift_off"
seat = "on_pads"
to_mm = 4.0
min_clearance_mm = 0.8
near_seat_mm = 1.0
near_seat_floor_mm = 0.05
obstacles = "*"
basis = "test"
'''


def _build(folder):
    import build123d as bd

    def box(label, x, y, z):
        b = bd.Box(x[1] - x[0], y[1] - y[0], z[1] - z[0], align=(bd.Align.MIN,) * 3)
        return named(b.moved(bd.Location((x[0], y[0], z[0]))), label)

    def named(part, label):
        s = bd.Solid(part.solids()[0].wrapped)
        s.label = label
        return s

    def fuse(label, *parts):
        f = bd.Part(parts[0].wrapped)
        for p in parts[1:]:
            f = f + bd.Part(p.wrapped)
        return named(f, label)

    def save(name, *parts):
        bd.export_step(bd.Compound(label="assembly", children=list(parts)), os.path.join(folder, name))

    # a wall 1.5 mm beside the whole path; near the end a bump of it comes to 0.5 mm
    ledge = fuse("ledge", box("", (-5, 25), (2.5, 3.5), (-3, 3)), box("", (17, 19), (1.5, 2.5), (-1, 1)))
    save("ledge.step", box("slider", (-1, 1), (-1, 1), (-1, 1)), ledge, box("post", (4, 6), (-7, -5), (-1, 1)))
    # a square block turned by 45 degrees: its box comes near the corner, its faces stay 2.1 mm away
    turned = bd.Box(4, 4, 2).moved(bd.Location((0, 0, 0), (0, 0, 45)))
    save("corner.step", named(turned, "diamond"), box("corner", (2.9, 5), (2.9, 5), (-20, 20)))
    # one part name in two files: the clip of file a is met first (0.2 mm), the clip of file b is the closest (0.1 mm)
    save("cart.step", box("cart", (-1, 1), (-1, 1), (-1, 1)), box("clip", (5, 6), (1.2, 2.2), (-1, 1)))
    save("frame.step", box("clip", (15, 16), (-2.2, -1.1), (-1, 1)), box("floor", (-5, 30), (-1, 1), (-9, -4)))
    # a plate on two pads under a cap: 1.0 mm is left at the end of the lift, 0.6 mm when the pads are 0.4 mm tall
    base = fuse("base", box("", (-20, 20), (-5, 5), (-6, -2)), box("", (-17, -13), (-5, 5), (-2, 0)),
                box("", (13, 17), (-5, 5), (-2, 0)))
    save("lift.step", base, box("plate", (-20, 20), (-5, 5), (0, 2)), box("cap", (-20, 20), (-5, 5), (7, 9)))


def setUpModule():
    global TMP
    from motioncheck.cli import main
    TMP = tempfile.mkdtemp(prefix="mc-p17-plot-")
    _build(TMP)
    for name, text, argv in (("ledge", LEDGE, ["check"]), ("corner", CORNER, ["check"]),
                             ("twins", TWINS, ["project", "check"]), ("lift", LIFT, ["project", "check"])):
        rule, out = os.path.join(TMP, name + ".toml"), os.path.join(TMP, name + ".json")
        with open(rule, "w") as fh:
            fh.write(text)
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            try:
                main(argv + [rule, "--out", out])
            except SystemExit:
                pass
        if not os.path.exists(out):
            raise RuntimeError(f"the checker wrote no result for {name}: {log.getvalue()[-800:]}")
        with open(out) as fh:
            RUN[name] = json.load(fh)


def tearDownModule():
    if TMP:
        shutil.rmtree(TMP, ignore_errors=True)


def _box_gap(a, b):
    """Distance of two axis-parallel boxes ((x0, x1), (y0, y1), (z0, z1))."""
    return math.sqrt(sum(max(q[0] - p[1], p[0] - q[1], 0.0) ** 2 for p, q in zip(a, b)))


def cart(s):
    return (s - 1, s + 1), (-1, 1), (-1, 1)


CLIP_A = ((5, 6), (1.2, 2.2), (-1, 1))
CLIP_B = ((15, 16), (-2.2, -1.1), (-1, 1))
A, B = ["@1:cart", "@1:clip"], ["@1:cart", "@2:clip"]


def bound_at(profile, limit, s):
    """The best lower bound the evaluated poses prove at s, for a clearance that changes by at most 1 mm per mm of travel;
    a recorded distance above `limit` proves "at least `limit`" only."""
    return max(0.0, max(min(d, limit) - abs(s - x) for x, d in profile))


def line_at(line, s):
    for (a, da), (b, db) in zip(line, line[1:]):
        if a - 1e-9 <= s <= b + 1e-9:
            return da if b == a else da + (db - da) * (s - a) / (b - a)
    raise AssertionError(f"{s} is not covered")


def doc(result):
    return E.build_evidence(copy.deepcopy(result), "/result.json", origin="run")


def engine_result(project):
    return project["procedures"][0]["operations"][0]["requirement"]["result"]


def items_of(project):
    return project["procedures"][0]["operations"][0]["requirement"]["items"]


def rows_named(result, moving, obstacle):
    return [p for p in result["pairs"] if (p["moving"], p["obstacle"]) == (moving, obstacle)]


def by_id(d, fid):
    return next(f for f in d["findings"] if f["id"] == fid)


class TheRunsAreWhatTheyShouldBe(unittest.TestCase):
    """The premises, from the checker's own records."""

    def test_verdicts_and_events(self):
        self.assertEqual([RUN["ledge"]["verdict"], RUN["corner"]["verdict"]], ["PASS", "PASS"])
        r = engine_result(RUN["twins"])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(len(rows_named(r, "cart", "clip")), 2)          # one pair of names, two pairs of solids
        self.assertEqual((r["closest_approach"]["travel_mm"], r["closest_approach"]["distance_mm"]), (14.0, 0.1))
        self.assertAlmostEqual(r["first_violation"]["travel_mm"], 4 - math.sqrt(0.3 ** 2 - 0.2 ** 2), delta=0.01)
        v = engine_result(RUN["lift"])["variation"]["first_failure"]
        self.assertEqual((v["pair"], round(v["s_mm"], 3), round(v["t_mm"], 3)), (["@1:plate", "@1:cap"], 4.206, 3.806))


class OneNameInTwoFiles(unittest.TestCase):
    """P1, P2, P3 on a real FAIL whose first and limiting pairs carry the same two names."""

    def setUp(self):
        self.d = doc(RUN["twins"])
        self.m = self.d["motions"][0]

    def test_the_bound_is_the_limiting_pairs(self):
        self.assertEqual(self.m["tracks"]["envelope_pair"], B)
        line = self.m["tracks"]["envelope"]
        own = next(p["profile"] for p in rows_named(engine_result(RUN["twins"]), "cart", "clip")
                   if p["closest"]["travel_mm"] == 14.0)
        for s, y in line:
            self.assertAlmostEqual(y, bound_at(own, 1.305, s), delta=2e-6)
            self.assertLessEqual(y, _box_gap(cart(s), CLIP_B) + 1e-6)      # a lower bound of THIS pair

    def test_it_is_not_the_bound_of_the_pair_that_failed_first(self):
        # at s = 5 the first clip is 0.2 mm away; the limiting pair's bound does not say so, and must not
        self.assertAlmostEqual(_box_gap(cart(5), CLIP_A), 0.2)
        self.assertGreater(line_at(self.m["tracks"]["envelope"], 5.0), 1.0)
        self.assertLessEqual(line_at(self.m["tracks"]["envelope"], 15.0), 0.1 + 1e-6)

    def test_every_event_names_its_own_solids(self):
        self.assertEqual(self.m["first_failure"]["pair"], A)
        for k in ("limiting", "worst"):
            self.assertEqual(self.m[k]["pair"], B)

    def test_the_evaluated_poses_of_the_two_clips_are_kept_apart(self):
        got = {}
        for s in self.m["tracks"]["sampled"]:
            got.setdefault(tuple(s.get("pair") or ()), []).append((s["value"], s["distance_mm"]))
        self.assertEqual(set(got), {tuple(A), tuple(B)})
        for pair, clip in ((A, CLIP_A), (B, CLIP_B)):
            exact = [(s, d) for s, d in got[tuple(pair)] if d <= 1.305]
            self.assertGreater(len(exact), 5)
            for s, d in exact:
                self.assertAlmostEqual(d, _box_gap(cart(s), clip), delta=2e-6)

    def test_the_curve_states_pair_role_coverage_and_source(self):
        c = self.m["curve"]
        self.assertEqual((c["role"], c["available"], c["pair"]), ("limiting", True, B))
        self.assertEqual(c["coverage"], {"scope": "pair", "pairs": 3, "evaluated": 2, "pruned": 1, "contact_pairs": 0})
        self.assertAlmostEqual(c["exact_up_to_mm"], 1.305)
        self.assertTrue(c["established"])
        own = next(p for p in rows_named(engine_result(RUN["twins"]), "cart", "clip") if p["closest"]["travel_mm"] == 14.0)
        self.assertEqual(E.resolve_path(RUN["twins"], c["json_path"]), own["profile"])
        self.assertEqual({p["id"]: p["roles"] for p in self.m["pairs"] if p["roles"]},
                         {c["pair_id"]: ["limiting"], self.m["first_failure"]["pair_id"]: ["first_violation"]})

    def test_locations_lie_at_their_own_clip(self):
        for k, clip in (("first_failure", CLIP_A), ("limiting", CLIP_B)):
            near = self.m[k]["near"]["xyz_mm"]
            for v, (lo, hi) in zip(near, clip):
                self.assertTrue(lo - 1e-4 <= v <= hi + 1e-4, (k, near))

    def test_margins_name_their_pair(self):
        op, pr = by_id(self.d, "operation:service/push"), by_id(self.d, "procedure:service")
        self.assertEqual((op["margin"]["pair"], op["margin"]["margin_mm"]), (B, -0.2))
        self.assertEqual((pr["margin"]["pair"], pr["margin"]["role"], pr["margin"]["margin_mm"]), (A, "first_blocked", -0.1))
        self.assertNotIn("proved_mm", op["margin"])


class EditedResults(unittest.TestCase):
    """The pair is found by the record's own names and numbers, never by its place in a list."""

    def setUp(self):
        self.p = copy.deepcopy(RUN["twins"])
        self.r = engine_result(self.p)

    def motion(self):
        return doc(self.p)["motions"][0]

    @staticmethod
    def content(m):
        return (m["curve"]["pair"], m["tracks"]["envelope"], m["first_failure"]["pair"], m["first_failure"]["value"],
                m["limiting"]["pair"], m["limiting"]["value"], m["floor"]["mm"])

    def test_row_order_changes_nothing(self):
        before = self.content(self.motion())
        self.r["pairs"].reverse()
        items_of(self.p).reverse()
        self.assertEqual(self.content(self.motion()), before)

    def test_rows_in_another_order_than_their_descriptions(self):
        m0 = self.motion()
        self.r["pairs"].reverse()                      # the items no longer describe the rows one by one
        m = self.motion()
        self.assertEqual(m["tracks"]["envelope"], m0["tracks"]["envelope"])
        self.assertNotEqual(m["curve"]["pair_id"], m["first_failure"]["pair_id"])

    def test_two_rows_that_cannot_be_told_apart(self):
        for p in rows_named(self.r, "cart", "clip"):
            if p["closest"]["travel_mm"] != 14.0:
                p.update(copy.deepcopy(next(q for q in self.r["pairs"] if q["closest"]["travel_mm"] == 14.0)))
                break
        m = self.motion()
        self.assertFalse(m["curve"]["available"])
        self.assertEqual(m["curve"]["reason"]["code"], "pair_ambiguous")
        self.assertNotIn("envelope", m["tracks"])

    def _limiting(self):
        return next(p for p in rows_named(self.r, "cart", "clip") if p["closest"]["travel_mm"] == 14.0)

    def test_a_limiting_pair_without_a_profile_has_no_curve(self):
        self._limiting().pop("profile")
        m = self.motion()
        self.assertNotIn("envelope", m["tracks"])
        self.assertNotIn("envelope_pair", m["tracks"])
        self.assertEqual((m["curve"]["available"], m["curve"]["reason"]["code"]), (False, "no_profile"))
        self.assertEqual(m["first_failure"]["pair"], A)              # the first violation keeps its own marker

    def test_a_limiting_pair_that_is_not_listed_has_no_curve(self):
        self.r["closest_approach"]["obstacle"] = "gone"
        m = self.motion()
        self.assertNotIn("envelope", m["tracks"])
        self.assertEqual(m["curve"]["reason"]["code"], "pair_not_listed")

    def test_a_record_that_disagrees_with_its_row_has_no_curve(self):
        self.r["closest_approach"]["distance_mm"] = 0.05
        m = self.motion()
        self.assertNotIn("envelope", m["tracks"])
        self.assertEqual(m["curve"]["reason"]["code"], "record_mismatch")

    def test_no_pair_evaluated(self):
        for p in self.r["pairs"]:
            p.pop("profile", None)
            p["pruned"] = {"bounding_box_lower_bound_mm": 5.0}
        for k in ("closest_approach", "first_violation"):
            self.r[k] = None
        m = self.motion()
        self.assertNotIn("envelope", m["tracks"])
        self.assertEqual(m["curve"]["reason"]["code"], "all_pairs_pruned")

    def test_first_and_limiting_pair_equal(self):
        other = next(p for p in rows_named(self.r, "cart", "clip") if p["closest"]["travel_mm"] != 14.0)
        i = self.r["pairs"].index(other)
        self.r["pairs"].remove(other)
        items_of(self.p).pop(i)
        own = self._limiting()
        run = own["violations"][0]
        self.r["first_violation"].update(travel_mm=run["s_from"], stroke_mm=run["stroke_from_mm"],
                                         bracket_mm=run["bracket_from"], translation_mm=[run["s_from"], 0.0, 0.0])
        m = self.motion()
        self.assertEqual((m["curve"]["pair"], m["first_failure"]["pair"]), (B, B))
        self.assertEqual([p["roles"] for p in m["pairs"] if p["roles"]], [["limiting", "first_violation"]])


def dense(line, n=16):
    """The line at its points and n - 1 times between two of them."""
    out = [tuple(line[-1])]
    for (a, da), (b, db) in zip(line, line[1:]):
        out += [(a + (b - a) * k / n, da + (db - da) * k / n) for k in range(n)]
    return out


class TheLineIsABound(unittest.TestCase):
    """review rc2, W-P: the plot calls its green line a certified lower bound. It was drawn from numbers rounded to 6 decimals, up to 5e-7 mm above
    the true clearance; and (found by the lead beside it) straight across a gap in which nothing is proven, up to 0.1 mm above."""

    @staticmethod
    def recorded(truth, stations):
        """What the checker writes of these poses."""
        return [(round(s, 6), round(truth(s), 6)) for s in stations]

    def judge(self, truth, stations, cap):
        prof = self.recorded(truth, stations)
        line = E.certified_line(prof, cap)
        self.assertTrue(all(b[0] >= a[0] for a, b in zip(line, line[1:])))
        for s, y in dense(line):
            self.assertLessEqual(y, truth(s), (s, y))
            self.assertGreaterEqual(y, 0.0)
            # nor lower than it has to be: 1e-6 for the rounding, and a pose farther away can win by its own rounding (2e-6)
            self.assertGreaterEqual(y, bound_at(prof, cap, s) - 3.1e-6, (s, y))
        return prof, line

    def test_the_reviewers_two_cases(self):
        """Four unit cubes: a passes d at 0.1 mm; a ball of radius 1 passes another at 0.25 mm, 12 mm of travel each."""
        cubes, balls = lambda s: math.hypot(max(8 - s, s - 10, 0.0), 0.1), lambda s: math.hypot(s - 6.321, 2.25) - 2
        at_11 = E.lower_bound_envelope(self.recorded(cubes, [10.5, 11.0, 12.0]), 1.055)
        self.assertGreater(line_at(at_11, 11.0), cubes(11.0) + 4e-7)                                        # what the plot showed
        for truth in (cubes, balls):
            for n in (24, 189, 1024):
                self.judge(truth, [12 * k / n for k in range(n + 1)], 1.055)

    def test_a_gap_in_which_nothing_is_proven(self):
        prof, line = self.judge(lambda s: 0.2, [0.0, 0.8, 1.0], 1.305)
        self.assertGreater(line_at(E.lower_bound_envelope(prof, 1.305), 0.2), 0.1 - 1e-9)                    # the straight line
        self.assertEqual([line_at(line, s) for s in (0.2, 0.4, 0.6)], [0.0, 0.0, 0.0])

    def test_random_moves(self):
        rnd = random.Random(17)
        for n in range(400):
            boxes = [((x, x + rnd.uniform(0.1, 5)), (y, y + rnd.uniform(0.1, 3)), (z, z + 1)) for x, y, z in (
                (rnd.uniform(-9, 9), rnd.uniform(-3, 3), rnd.uniform(-2, 2)) for _ in range(3))]
            lo, hi = sorted((rnd.uniform(-20, 0), rnd.uniform(0, 20)))

            def truth(s):
                (x0, x1), y, z = boxes[0]
                return min(_box_gap(((x0 + s, x1 + s), y, z), b) for b in boxes[1:])
            stations = sorted({lo, hi, *(rnd.uniform(lo, hi) for _ in range(rnd.choice((0, 3, 40))))})
            with self.subTest(n):
                self.judge(truth, stations, rnd.choice((0.3, 1.305, 50.0)))


class PairWithItsOwnRequirement(unittest.TestCase):
    """P4, P5 on a real PASS: the ledge may come to 0.1 mm, everything else to 2.0 mm."""

    @staticmethod
    def truth(s):
        slider = ((s - 1, s + 1), (-1, 1), (-1, 1))
        return min(_box_gap(slider, ((-5, 25), (2.5, 3.5), (-3, 3))), _box_gap(slider, ((17, 19), (1.5, 2.5), (-1, 1))))

    def test_the_certified_line_is_never_above_the_true_clearance(self):
        m = doc(RUN["ledge"])["motions"][0]
        line = m["tracks"]["envelope"]
        self.assertAlmostEqual(self.truth(0), 1.5)
        for s, y in dense(line):
            self.assertLessEqual(y, self.truth(s), f"at {s} mm")                     # no slack (review rc2, W-P: 4.4e-7 mm)
        self.assertLessEqual(min(y for _s, y in line), 0.5)

    def test_poses_above_the_pairs_own_limit_are_upper_bounds(self):
        m = doc(RUN["ledge"])["motions"][0]
        self.assertAlmostEqual(m["curve"]["exact_up_to_mm"], 1.105)
        for s in m["tracks"]["sampled"]:
            self.assertEqual(bool(s.get("upper_bound")), s["distance_mm"] > 1.105 + 1e-6)
            if not s.get("upper_bound"):
                self.assertAlmostEqual(s["distance_mm"], self.truth(s["value"]), delta=2e-6)
        self.assertEqual(m["floor"]["mm"], 0.1)

    def test_the_certified_margin_is_the_least_over_every_pair(self):
        mg = doc(RUN["ledge"])["findings"][0]["margin"]
        least = min(p["certified_lower_bound_mm"] - p["requirement_mm"] if "pruned" not in p else
                    p["pruned"]["bounding_box_lower_bound_mm"] - p["requirement_mm"] for p in RUN["ledge"]["pairs"])
        self.assertTrue(least - 2.1e-6 < mg["proved_mm"] < least, (mg, least))    # Phase 18: below the record, which is rounded
        self.assertLessEqual(mg["proved_mm"], 0.5 - 0.1)             # no more than what is really left
        self.assertEqual(mg["proved_scope"], {"pairs": 2, "evaluated": 1, "pruned": 1, "contact_pairs": 0})
        self.assertEqual(mg["pair_bound"]["pair"], ["@1:slider", "@1:ledge"])

    def test_no_certified_margin_unless_every_pair_has_a_bound(self):
        r = copy.deepcopy(RUN["ledge"])
        r["pairs"][1]["pruned"] = {}
        mg = doc(r)["findings"][0]["margin"]
        self.assertNotIn("proved_mm", mg)
        self.assertIn("pair_bound", mg)                                # the one pair's distance stays, under its name

    def test_no_certified_margin_on_a_result_that_is_not_pass(self):
        r = copy.deepcopy(RUN["ledge"])
        r["verdict"] = "INCONCLUSIVE"
        self.assertNotIn("proved_mm", doc(r)["findings"][0]["margin"])


class ClosestApproachAboveTheExactLimit(unittest.TestCase):
    """P5: nothing came within the search distance, so which pose is closest is not established."""

    def test_it_is_stated_as_an_upper_bound(self):
        true = (2.9 * math.sqrt(2)) - 2.0
        d = doc(RUN["corner"])
        m = d["motions"][0]
        self.assertAlmostEqual(m["worst"]["distance_mm"], true, places=5)
        self.assertGreater(m["worst"]["distance_mm"], 1.305)
        self.assertTrue(m["worst"]["upper_bound"])
        self.assertFalse(m["curve"]["established"])
        self.assertTrue(m["curve"]["message"])
        self.assertLessEqual(max(y for _s, y in m["tracks"]["envelope"]), 1.305 + 1e-9)
        self.assertTrue(d["findings"][0]["margin"]["upper_bound"])

    def test_a_proven_distance_is_not_a_margin(self):
        mg = doc(RUN["corner"])["findings"][0]["margin"]
        lb = RUN["corner"]["pairs"][0]["certified_lower_bound_mm"]
        self.assertTrue(lb - 0.3 - 2.1e-6 < mg["proved_mm"] < lb - 0.3, (mg, lb))


class LiftOffWithHeightVariation(unittest.TestCase):
    """P6: the event of a scenario stands at its own place on the motion's axis, under its scenario."""

    def setUp(self):
        self.d = doc(RUN["lift"])
        self.m = self.d["motions"][0]

    @staticmethod
    def cap_gap(s):
        return 7 - (2 + s)

    def test_the_first_failure_stands_where_the_cap_is_too_close(self):
        s = self.m["first_failure"]["value"]
        self.assertLess(self.cap_gap(s), 0.8)
        self.assertAlmostEqual(self.cap_gap(s), 0.79375, places=6)
        self.assertEqual(self.m["first_failure"]["scenario"]["values"]["shared_mm"], 0.4)
        for f in self.d["findings"]:
            self.assertAlmostEqual(f["at"]["value"], s)
        self.assertEqual(self.m["param"]["name"], "s")

    def test_every_evaluated_pose_is_a_true_distance_at_its_value(self):
        gap = {"@1:cap": self.cap_gap, "@1:base": lambda s: s}
        near = [x for x in self.m["tracks"]["sampled"] if x["pair"][1] == "@1:cap"]
        self.assertGreaterEqual(len(near), 2)
        for x in near:
            self.assertAlmostEqual(x["distance_mm"], gap[x["pair"][1]](x["value"]), delta=2e-6)

    def test_the_margin_of_the_failed_procedure_is_the_failing_scenarios(self):
        mg = by_id(self.d, "procedure:service")["margin"]
        self.assertAlmostEqual(mg["margin_mm"], 0.79375 - 0.8, places=6)
        self.assertEqual(mg["pair"], ["@1:plate", "@1:cap"])
        self.assertEqual(mg["scenario"]["values"]["shared_mm"], 0.4)
        self.assertAlmostEqual(E.resolve_path(RUN["lift"], mg["json_path"]), mg["margin_mm"])

    def test_the_nominal_limiting_record_says_so(self):
        self.assertEqual((self.m["limiting"]["scope"], self.m["curve"]["scope"]), ("nominal geometry",) * 2)
        self.assertEqual(self.m["curve"]["reason"]["code"], "not_a_profile")


class ShippedStageResults(unittest.TestCase):
    """Lift-off and rotation results that ship with the examples."""

    @staticmethod
    def load(*p):
        from workbench.tests.test_evidence import checkers
        with open(os.path.join(EXAMPLES, *p)) as fh:
            return checkers(json.load(fh))                                   # (the command line lowers what it does not prove: what is certified is in the checker's own result)

    def test_margin_value_and_floor_belong_to_one_stage(self):
        d = doc(self.load("quickstart", "result.json"))
        f = by_id(d, "operation:demo/lift_lid")
        mg, m = f["margin"], next(x for x in d["motions"] if x["id"] == f["motion_id"])
        self.assertAlmostEqual(mg["value_mm"] - mg["requirement_mm"], mg["margin_mm"], delta=2e-6)
        self.assertEqual((m["floor"]["stage"], m["floor"]["mm"]), (mg["stage"], mg["requirement_mm"]))
        self.assertFalse(m["curve"]["available"])
        self.assertNotIn("envelope", m["tracks"])

    def test_rotation_distances_above_floor_and_band_are_upper_bounds(self):
        n = 0
        d = doc(self.load("enclosure", "enclosure", "enclosure_repaired.json"))
        for m in d["motions"]:
            if m["kind"] != "rotation":
                continue
            limit = m["curve"]["exact_up_to_mm"]
            for s in m["tracks"]["sampled"]:
                if s.get("scenario") is None and s.get("stage") != "seated":
                    n += 1
                    self.assertEqual(bool(s.get("upper_bound")), s["distance_mm"] > limit + 1e-6, s)
        self.assertGreater(n, 0)


class WhatWasLeftOut(unittest.TestCase):
    """review rc3, W1: the checker writes the bound of a pair that it left out with 4 decimals, and the numbers in its texts as well: up to
    0.00005 mm above what is proven, in a text twice that. (Real runs of such a pair: test_phase17_prove.py.)"""

    def test_numbers(self):
        self.assertEqual([E.bounds.down(E.bounds.least(*x)) for x in ((1.3457, 0.1, 5e-5), (1.3456, 0.1, 5e-5), (0.3, 0.1, 0.0), (0.1234567,), (-0.1234567,))],
                         [1.24565, 1.24555, 0.2, 0.123456, -0.123457])
        self.assertEqual([E.proven_text(x) for x in (123.4567899, 1.34565, 7.0)], ["123.456789", "1.34565", "7"])
        self.assertIsNone(E.left_out_mm({"pairs": [{"pruned_bound_mm": None, "certified_lower_bound_mm": 0.1}]}))
        self.assertEqual(E.left_out_mm({"a": [{"pruned_bound_mm": 5.1}, {"b": {"pruned": {"bounding_box_lower_bound_mm": 2.5}}}]}), 2.5)

    def test_texts(self):
        same = ("limiting: a / b: margin +0.4000 mm (value 0.6000 mm, requirement 0.2 mm)", "not proven >= 0.5050 mm between evaluated poses",
                "at least 1.3457 mm", "")
        for old, new in [(x, x) for x in same] + [
                ("limiting: every pair, by bounding box: margin +1.2457 mm; proven >= +1.2457 mm",
                 "limiting: every pair, by bounding box: margin +1.245598 mm; proven >= +1.245598 mm"),
                ("not proven >= 0.5050 mm (proven >= 0.4321 mm)", "not proven >= 0.5050 mm (proven >= 0.431998 mm)"),
                ("proved over the whole range: margin >= -0.0001 mm", "proved over the whole range: margin >= -0.000202 mm"),
                ("proven >= 0.25 mm over the stroke", "proven >= 0.249898 mm over the stroke"),
                ("proven >= 0.123456 mm", "proven >= 0.123454 mm"), ("certified lower bound 0.29995 mm", "certified lower bound 0.299948 mm"),
                ("(bounding-box bound 41.3431 mm)", "(bounding-box bound 41.342998 mm)"), ("proven >= 0.0 mm", "proven >= 0 mm")]:
            self.assertEqual(E.as_proven(old), new)
        self.assertIsNone(E.as_proven(None))
        r = ShippedStageResults.load("quickstart", "result.json")
        q = r["procedures"][0]["operations"][0]["requirement"]
        q["summary"]["lines"] = ["limiting: lid / base: margin +0.3000 mm; proven >= +0.3000 mm", "basis: proven >= 0.5 mm by the maker"]
        lines = by_id(doc(r), "operation:demo/lift_lid")["lines"]
        self.assertEqual(lines, ["limiting: lid / base: margin +0.3000 mm; proven >= +0.299898 mm", "basis: proven >= 0.5 mm by the maker"])

    def test_a_pair_that_was_rightly_left_out(self):
        """With a floor of 0.12344 the checker looks 1.12844 mm far, and writes 1.1284 for a pair that is no nearer: withheld until then."""
        for gap, why in ((1.1284, None), (1.1285, None), (1.1283, "was left out although"), (1.12, "was left out although")):
            row = {"pruned": {"bounding_box_lower_bound_mm": gap}}
            got = E._unsupported(row, E.exact_limit(0.12344, 0.005, 1.0), 0.0, 5.0)
            self.assertEqual(got is None, why is None, (gap, got))
            self.assertIn(why or "", got or "")

    def test_the_least_of_several_searches(self):
        """A lift-off and a door take the least of their searches, the ones that were left out among them. 0.2 (or 0.05 near the seat) is wanted."""
        for load, op in ((("quickstart", "result.json"), "operation:demo/lift_lid"),
                         (("enclosure", "enclosure", "enclosure_repaired.json"), None)):
            r = ShippedStageResults.load(*load)
            clean = doc(r)
            f = by_id(clean, op) if op else next(f for f in clean["findings"] if f["kind"] == "swing" and f["margin"].get("proved_mm") is not None)
            q = next(o["requirement"] for pr in r["procedures"] for o in pr["operations"] if f["id"].endswith(f"{pr['id']}/{o['id']}"))
            proved, T = f["margin"]["proved_mm"], q["result"]["requirement"]["min_clearance_mm"]
            self.assertAlmostEqual(proved, q["margin"]["margin_proved_mm"] - 1e-6, delta=1e-9)             # what was left out is far away
            q["result"]["others"][0].update(pruned_bound_mm=round(T + proved, 4), certified_lower_bound_mm=round(T + proved, 4))
            d = doc(r)
            g = by_id(d, f["id"])
            self.assertAlmostEqual(g["margin"]["proved_mm"], round(T + proved, 4) - T - 5e-5, delta=1.1e-6)
            self.assertEqual(g["margin"]["margin_mm"], f["margin"]["margin_mm"])                            # what was measured stays
            for i, old in zip(g["items"], q["items"]):
                self.assertLessEqual(i["margin_proved_mm"], old["margin_proved_mm"] - (5e-5 if i["kind"] == "pruned_obstacles" else 0.0) + 1e-9)
            m = next(m for m in d["motions"] if m["id"] == g["motion_id"])
            self.assertLessEqual(m["limiting"]["proved_bound_mm"], round(T + proved, 4) - 5e-5 + 1e-9)


class ComparisonLocation(unittest.TestCase):
    """P6: a resolved failure is located by the before result, at the pose it was recorded at."""

    def test_the_result_and_the_pose_are_stated(self):
        with open(os.path.join(EXAMPLES, "designer", "A_to_B.json")) as fh:
            raw = json.load(fh)
        row = next(r for r in doc(raw)["comparison"]["rows"] if r.get("where"))
        self.assertEqual((row["where"]["side"], row["where"]["at_stroke_mm"]), ("before", 4.0))           # where its depth was measured; at 2.0 the two only touch (statements.place)
        self.assertEqual(E.resolve_path(raw, row["where"]["json_path"])["xyz_mm"], row["where"]["xyz_mm"])


if __name__ == "__main__":
    unittest.main()
