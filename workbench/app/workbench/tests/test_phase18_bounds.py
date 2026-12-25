"""Phase 18 (D23, W1): a number that the Workbench calls certified, proven, at least or >= is never above the exact value, in no view.

The checker rounds a bound to nearest: to 6 decimals, or to 4 for a pair that it left out; it rounds again when it takes the floor off,
and once more in its texts. bounds.py takes all of that off, and what the kernel may be wrong by. Every expected value here comes from
the construction (cubes with a gap that is written down), in exact decimals: never from what the program says."""
import copy
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [p for p in (str(HERE.parents[2]),) if p not in sys.path]

from workbench.server import bounds, evidence, jobs, ownership  # noqa: E402

FLAT = {"searched": {}, "unproven": [], "again": {"measured_again": 0, "another_answer": 0, "free_form": 0}}
CURVED = {**FLAT, "again": {"measured_again": 4, "another_answer": 0, "free_form": 0}}
OTHER = {**FLAT, "again": {"measured_again": 4, "another_answer": 1, "free_form": 0}}
FREE = {**FLAT, "again": {"measured_again": 4, "another_answer": 0, "free_form": 2}}


def dec(x):
    return D(repr(x)) if isinstance(x, float) else D(str(x))


# ---- the checker's rounding, as motioncheck/project.py, check.py and engine.py do it (`raw`: what its kernel gives, a float)
def static(pairs, floor, band=0.005):
    """A static check of one part against walls; pairs: [(raw distance or box gap, left out?), ...]"""
    names, rows, items = [f"@1:w{i}" for i in range(len(pairs))], [], []
    for b, (g, out) in zip(names, pairs):
        rows.append({"a": "@1:car", "b": b, "status": "PASS", "distance_mm": None if out else round(g, 6), "requirement_mm": floor,
                     "pruned_bound_mm": round(g, 6) if out else None})
        if not out:
            items.append({"key": f"@1:car | {b}", "kind": "pair", "label": f"car / {b[3:]}", "parts": ["@1:car", b], "status": "PASS",
                          "value_mm": round(g, 6), "requirement_mm": floor, "margin_mm": round(g - floor, 6),
                          "margin_proved_mm": round(g - floor, 6), "margin_kind": "evaluated"})
    near = [r["distance_mm"] for r in rows if r["distance_mm"] is not None]
    res = {"kind": "static_clearance", "verdict": "PASS", "requirement": {"min_clearance_mm": floor, "band_mm": band}, "reasons": [], "pairs": rows,
           "closest": {"distance_mm": min(near)} if near else None, "coverage": {"pairs": len(rows), "evaluated": len(near), "pruned": len(rows) - len(near)}}
    return requirement("clearance", res, items, [r["pruned_bound_mm"] - floor for r in rows if r["pruned_bound_mm"] is not None])


def requirement(kind, res, items, left_out):
    low = round(min([i["margin_proved_mm"] for i in items] + left_out), 6)
    margin = {"margin_mm": low, "margin_proved_mm": low, "margin_kind": "at_least", "item": None, "label": "every pair, by bounding box",
              "requirement_mm": None, "value_mm": None} if not items else {
        **{k: min(items, key=lambda i: i["margin_mm"])[k] for k in ("margin_mm", "label", "requirement_mm", "value_mm")}, "margin_proved_mm": low,
        "item": min(items, key=lambda i: i["margin_mm"])["key"]}
    return {"id": "gap", "kind": kind, "verdict": "PASS", "overall": "PASS", "evaluated": True, "reasons": [], "items": items, "margin": margin, "result": res,
            "summary": {"headline": "gap: PASS", "lines": ["gap: PASS", f"limiting: {margin['label']}: margin {margin['margin_mm']:+.4f} mm; "
                                                           f"proven >= {margin['margin_proved_mm']:+.4f} mm"]}}


def move(gaps, floor, band=0.005, lo=-0.5):
    """A part that travels from lo to 0 straight at walls, `gaps` away at the end; a pair is left out as the checker does it."""
    reach, rows, items, out, profiles = floor + band + 1.0, [], [], [], []
    for i, g in enumerate(gaps):
        row = {"moving": "car", "obstacle": f"w{i}", "status": "PASS", "requirement_mm": floor, "allowed_contact": None}
        if g > reach:
            out.append({**row, "pruned": {"bounding_box_lower_bound_mm": round(g, 4)}})
            continue
        poses = [(s, g - s) for s in (lo, lo / 2, lo / 8, 0.0)]
        bound = round(min([(min(a[1], reach) + min(b[1], reach) - (b[0] - a[0])) / 2 for a, b in zip(poses, poses[1:])] + [d for _s, d in poses]), 6)
        rows.append({**row, "closest": {"travel_mm": 0.0, "stroke_mm": round(-lo, 6), "distance_mm": round(g, 6)}, "certified_lower_bound_mm": bound,
                     "profile": [[round(s, 6), round(d, 6)] for s, d in poses]})
        items.append({"key": f"@1:car | @1:w{i}", "kind": "pair", "label": f"car / w{i}", "parts": ["@1:car", f"@1:w{i}"], "status": "PASS",
                      "value_mm": round(g, 6), "requirement_mm": floor, "margin_mm": round(g - floor, 6), "margin_proved_mm": round(bound - floor, 6),
                      "margin_kind": "evaluated", "where": {"at_stroke_mm": round(-lo, 6)}})
    least = min(rows, key=lambda r: r["closest"]["distance_mm"]) if rows else None
    res = {"verdict": "PASS", "motion": {"moving": ["car"], "direction": [1, 0, 0], "travel_mm": [lo, 0.0]}, "stroke": {"start_travel_mm": lo, "end_travel_mm": 0.0},
           "requirement": {"min_clearance_mm": floor, "band_mm": band}, "settings": {"margin": 1.0}, "selection": {"moving": ["car"], "obstacles": len(gaps)},
           "coverage": {"pairs_evaluated": len(rows), "pairs_pruned": len(out)}, "pairs": rows + out, "reasons": [], "first_violation": None,
           "closest_approach": least and {"moving": "car", "obstacle": least["obstacle"], "requirement_mm": floor, **least["closest"],
                                          "certified_lower_bound_mm": least["certified_lower_bound_mm"]}}
    q = requirement("insertion", res, items, [r["pruned"]["bounding_box_lower_bound_mm"] - floor for r in out])
    return {**q, "record": {"occurrences": [{"role": "moving", "solids": ["@1:car"]}]}}


def view(q, proof=FLAT, origin="run"):
    return evidence.build_evidence({"kind": evidence.PROJECT_KIND, "verdict": {"overall": "PASS"}, "requirements": [q]}, "/r.json", origin=origin, proof=proof)


SAID = re.compile(r"(?:(?<!not )prove[nd][^>≥]*(?:>=|≥)|by bounding box: margin|at least|limiting: None, margin) ([+-]?[\d.]+\d)(?!\d| mm toward)")   # (move it "at least 0.101 mm toward": an instruction)


class Helper(unittest.TestCase):
    def test_down(self):
        for x, n, want in ((0.5126, 3, 0.512), (-0.1000004, 6, -0.100001), (-0.1000004, 2, -0.11), (300.0000049, 6, 300.000004), (0.3, 6, 0.3),
                           (2.675, 3, 2.675), (1e-7, 6, 0.0), (-1e-7, 6, -0.000001), (1e300, 6, 1e300), ("0.12345678", 6, 0.123456), (7, 0, 7.0)):
            self.assertEqual(bounds.down(x, n), want, (x, n))
        self.assertEqual(repr(bounds.down(-0.0)), "0.0")
        self.assertEqual([bounds.text(x) for x in (123.4567899, 1.34565, 7.0, 100.0, 0.0000007, -0.5123588, -0.0)],
                         ["123.456789", "1.34565", "7", "100", "0", "-0.512359", "0"])

    def test_never_above_and_never_a_whole_step_below(self):
        rnd = random.Random(18)
        for _ in range(3000):
            x, n = rnd.uniform(-1, 1) * 10 ** rnd.randrange(-7, 7), rnd.randrange(9)
            for got in (dec(bounds.down(x, n)), D(bounds.text(x, n))):
                self.assertTrue(0 <= dec(x) - got < D(1).scaleb(-n), (x, n, got))

    def test_the_subtraction_is_exact(self):
        self.assertEqual(bounds.least(0.5123588, 0.2000004), D("0.3123584"))
        self.assertEqual(bounds.least(0.512359, bounds.SIX, bounds.FLAT, 0.2000004), D("0.312358099"))
        self.assertEqual([bounds.again(x) for x in (0.2, 0.200001, 0.2000004, 300.0, 1e-7, None)], [0, 0, bounds.SIX, 0, bounds.SIX, bounds.SIX])

    def test_what_the_kernel_may_be_wrong_by(self):
        from workbench.server import closest, prove, referee
        for d in (0.0, 0.5, 60.0, 3000.0):
            self.assertGreaterEqual(float(bounds.Kernel(CURVED).distance(d)), referee.agree(d) - 1e-18)
        self.assertEqual(float(bounds.OTHER), prove.CLOSE + closest.TOL_MM)
        self.assertGreaterEqual(float(bounds.BOX), 2 * 3 ** 0.5 * referee.BOX_MM)
        self.assertEqual([bounds.Kernel(p).distance(1) for p in (FLAT, CURVED, None)], [bounds.FLAT, D("2.05e-7"), D("2.05e-7")])
        self.assertEqual(bounds.Kernel(OTHER).distance(1), D("0.000012205"))
        self.assertEqual([bounds.Kernel(p).box for p in (FLAT, FREE, None, {"again": {}}, {"again": {"measured_again": 0, "another_answer": 0}})],
                         [0, bounds.BOX, 0, bounds.BOX, bounds.BOX])                       # an earlier record does not say: it may be
        self.assertFalse(bounds.Kernel({"again": {}}).flat)

    def test_texts(self):
        flat = bounds.Kernel(FLAT)
        same = ("limiting: a / b: margin +0.4000 mm (value 0.6000 mm, requirement 0.2 mm)", "not proven >= 0.5050 mm between evaluated poses", "", None,
                "clearance >= 0.2 mm", "proved over the whole stroke")
        for x in same:
            self.assertEqual((bounds.said(x, flat), bounds.unsaid(x)), (x, x))
        for old, new, fine in (
                ("every pair, by bounding box: margin +1.2457 mm; proven >= +1.2457 mm", "every pair, by bounding box: margin +1.245599 mm; proven >= +1.245599 mm", 1.245648),
                ("not proven >= 0.5050 mm (proven >= 0.4321 mm)", "not proven >= 0.5050 mm (proven >= 0.431999 mm)", 0.432048),
                ("not proven over the whole range: proven margin >= 0.0049 mm", "not proven over the whole range: proven margin >= 0.004799 mm", 0.004848),
                ("proved over the whole range: margin >= -0.0001 mm", "proved over the whole range: margin >= -0.000201 mm", -0.000152),
                ("proven >= 0.123456 mm at t = 1 mm", "proven >= 0.123455 mm at t = 1 mm", 0.123455),
                ("(proved >= +0.5124)", "(proved >= +0.512299)", 0.512348), ("pruned (>= 2.125 mm)", "pruned (>= 2.124899 mm)", 2.124948),
                ("; proved >= +0.1000 -> +0.2000 mm", "; proved >= +0.099899 -> +0.199899 mm", None),
                ("; proved >= n/a -> +0.2000 mm", "; proved >= n/a -> +0.199899 mm", None),
                ("(bounding-box bound 41.3431 mm)", "(bounding-box bound 41.342999 mm)", 41.343048),
                ("proven >= 0.0000 mm over the stroke", "proven >= 0 mm over the stroke", None),
                ("proven margin >= 0.0000 mm", "proven margin >= -0.000101 mm", -0.000052),
                ("contradicts the proved bound 0.0123 mm (", "contradicts the proved bound 0.012199 mm (", 0.012248)):
            self.assertEqual(bounds.said(old, flat), new)
            if fine is not None:
                self.assertIn(f"{fine:.6f}".rstrip("0"), bounds.said(old, flat, coarse=False))
            self.assertNotRegex(bounds.unsaid(old).replace("not proven >= 0.5050 mm", ""), r"(?:>=|bound|margin) [+-]?\d")

    def test_a_text_of_the_checker_is_never_above_the_truth(self):
        """Also where all of its three roundings go up: the bound of a pair that was left out, the margin with a floor of 7 decimals, the
        text. 0.0001 mm less was not enough for that (2.14545001 less 0.1668505 read 1.9786)."""
        rnd = random.Random(4)
        cases = [(2.14545001, 0.1668505)] + [(round(round(rnd.uniform(1.4, 3), 4) - 5e-5 + rnd.randrange(1, 40) * 1e-8, 8),
                                              round(rnd.randrange(500, 4000) * 1e-4 + rnd.uniform(5e-5, 5.05e-5), 7)) for _ in range(3000)]
        for gap, floor in cases:
            text = f"proven >= {round(round(gap, 4) - floor, 6):+.4f} mm"
            got, true = D(SAID.search(bounds.said(text, bounds.Kernel(FLAT)))[1]), dec(gap) - dec(floor)
            self.assertTrue(true - D("0.000203") <= got <= true, (gap, floor, got))


class Records(unittest.TestCase):
    """Every number of a document, for records rounded as the checker rounds them."""

    def held(self, q, gaps, floor, proof, below):
        d, true = view(q, proof), {i: dec(g) for i, g in enumerate(gaps)}
        (f,), least = d["findings"], min(true.values())
        got = f["margin"].get("proved_mm")
        self.assertIsNotNone(got, f["margin"])
        shown = [(got, least - dec(floor))]
        if f["margin"].get("kind") == "at_least":
            shown.append((f["margin"]["margin_mm"], least - dec(floor)))
        for it in f.get("items") or []:
            shown.append((it["margin_proved_mm"], true[int(it["parts"][1][4:])] - dec(floor)))
        for x in f["lines"]:
            shown += [(v, least - dec(floor)) for v in SAID.findall(x)]
        for m in d["motions"]:
            shown += [(r["bound_mm"], true[int(r["pair"][1][-1])]) for r in m["pairs"]]
            shown += [(v, least) for v in SAID.findall(json.dumps(m["curve"], ensure_ascii=False))]
            shown += [(o[k], true[int((o.get("pair") or [0, o.get("member_b")])[1][-1])]) for o, k in (
                (m["curve"], "bound_mm"), (m.get("limiting") or {}, "proved_bound_mm"), *((e, "proved_bound_mm") for e in m["events"])) if o.get(k) is not None]
            for e in m["tracks"].get("envelopes") or []:
                shown += [(y, true[int(e["pair"][1][-1])] - dec(s)) for s, y in e["points"]]
        for x, t in shown:
            self.assertLessEqual(dec(x), t, (gaps, floor, shown))
        self.assertLessEqual(least - dec(floor) - dec(got), below, (gaps, floor, got))
        return len(shown)

    def test_many(self):
        rnd, n = random.Random(23), 0
        for _ in range(400):
            size = rnd.choice((0.0, 0.0, 0.0, 299.0, 1500.0))
            floor = round(size + rnd.uniform(0.01, 0.9), rnd.randrange(1, 9))
            near = [round(floor + rnd.uniform(0.006, 0.9), rnd.randrange(4, 9)) for _ in range(rnd.randrange(0, 3))]
            far = [round(floor + rnd.uniform(1.006, 3), rnd.randrange(4, 10)) for _ in range(rnd.randrange(0 if near else 1, 3))]
            n += self.held(static([(g, False) for g in near] + [(g, True) for g in far], floor), near + far, floor, FLAT, D("0.000003"))
            n += self.held(move(near + far, floor), near + far, floor, FLAT, D("0.0001022") if not near else D("0.2"))
        self.assertGreater(n, 5000)

    def test_a_distance_that_the_kernel_puts_too_high(self):
        """As far as the second run lets it pass, on curved parts; and a box that is as much too small as it may be."""
        rnd = random.Random(5)
        for _ in range(200):
            floor, g = round(rnd.uniform(0.1, 0.4), 7), round(rnd.uniform(0.5, 1.2), 7)
            self.held(static([(g + 2e-7 + 5e-9 * g, False)], floor), [g], floor, CURVED, D("0.0000035"))
            self.held(static([(g + 1.2e-5, False)], floor), [g], floor, OTHER, D("0.00003"))
            self.held(move([g + 2e-7 + 5e-9 * g], floor), [g], floor, CURVED, D("0.2"))
            self.held(move([2 + g + 3.46e-5], floor), [2 + g], floor, FREE, D("0.00014"))
            self.held(static([(2 + g + 3.46e-5, True)], floor), [2 + g], floor, FREE, D("0.00004"))

    def test_the_example_of_the_audit(self):
        """0.5123588 - 0.2000004 = 0.3123584. The checker takes the floor from 0.512359: 0.312359, which was shown as certified."""
        q = move([0.5123588], 0.2000004)
        row = q["result"]["pairs"][0]
        row["certified_lower_bound_mm"] = q["result"]["closest_approach"]["certified_lower_bound_mm"] = 0.512359       # the search ends at the wall
        row["profile"] = [[0.0, 0.512359], [0.0, 0.512359]]
        q["result"]["stroke"] = {"start_travel_mm": 0.0, "end_travel_mm": 0.0}
        q["margin"]["margin_proved_mm"] = q["items"][0]["margin_proved_mm"] = 0.312359
        f, m = view(q)["findings"][0], view(q)["motions"][0]
        self.assertEqual((f["margin"]["proved_mm"], f["items"][0]["margin_proved_mm"], m["pairs"][0]["bound_mm"], m["limiting"]["proved_bound_mm"]),
                         (0.312358, 0.312358, 0.512358, 0.512358))
        self.assertEqual((f["margin"]["margin_mm"], f["margin"]["value_mm"]), (0.312358, 0.512359))                    # measured, as recorded

    def test_which_member_limits(self):
        """Two walls that are 0.0000002 mm apart have one record: the least of what each proves, whichever comes first."""
        for gaps in ([0.9000004, 0.9000006], [0.9000006, 0.9000004]):
            self.held(move(gaps, 0.3333333), gaps, 0.3333333, FLAT, D("0.2"))

    def test_near_zero(self):
        self.held(static([(0.0004004, False)], 0.0002, 0.00005), [0.0004004], 0.0002, FLAT, D("0.000003"))
        b = evidence._Builder({}, origin="run", proof=FLAT)
        self.assertEqual((b.least_bound(0.0, {}), b.least_bound(None, {})), (0.0, None))                               # no distance is below 0

    def test_stages_and_negative_margins(self):
        """What a lift-off, slide or swing states: no list of pairs, the least of its searches."""
        rnd = random.Random(7)
        for kind in ("lift_off", "slide", "swing"):
            for _ in range(500):
                floor, near = round(rnd.uniform(0.05, 0.4), rnd.randrange(2, 9)), round(rnd.uniform(0.01, 0.05), rnd.randrange(3, 9))
                seen, out = round(rnd.uniform(0.0, 1.2), 9), round(rnd.uniform(1.4, 3.0), 9)
                rec = {"requirement": {"min_clearance_mm": floor}, "path": {"from_deg": 0} if kind == "swing" else {},
                       "others": [{"pruned_bound_mm": round(out, 4)}], **({"near_seat": {"floor_mm": near}} if kind == "lift_off" else {})}
                g = near if kind == "lift_off" else floor
                x = round(min(round(seen, 6) - g, round(out, 4) - floor), 6)
                b, true = evidence._Builder({}, origin="run", proof=FLAT), min(dec(seen) - dec(g), dec(out) - dec(floor))
                got = dec(b.least_margin(x, rec, kind))
                self.assertTrue(true - D("0.000103") <= got <= true, (kind, floor, near, seen, out, got, true))
                self.assertLessEqual(dec(b.least_bound(round(min(seen, round(out, 4)), 6), rec)), min(dec(seen), dec(out)))

    def test_a_seat_is_not_lowered_by_what_lies_elsewhere(self):
        """The margin of the whole check rests on the least of all searches; that of the seat, guide or hinge on its own."""
        rec = {"requirement": {"min_clearance_mm": 0.2}, "traces": [{"certified_lower_bound_mm": 3.0}], "others": [{"pruned_bound_mm": 1.8765}]}
        b = evidence._Builder({}, origin="run", proof=FLAT)
        self.assertEqual((b.least_margin(1.6765, rec, "slide"), b.least_margin(2.8, rec, "slide", others=False)), (1.67645, 2.799999))
        self.assertEqual([b.least_margin(x, rec, "slide") for x in (None, "0.3", True, float("nan"))], [None] * 4)

    def test_a_tolerance_range(self):
        b = evidence._Builder({}, origin="run", proof=FLAT)
        for x, kind, want in ((-0.05, "clearance", -0.050001), (0.3, "insertion", 0.299998), (1.0050, "insertion", 1.004948), (0.3, "clearance", 0.299999)):
            self.assertEqual(b.least_in_tolerance(x, {}, 0.2, 0.005, kind), want)
        items = [{"formula": {"placement_box_mm": {"x_mm": [-0.1, 0.1], "y_mm": [-0.2, 0.1], "z_mm": [0, 0]}}}]
        self.assertEqual(b.least_in_tolerance(0.3, {"items": items}, None, 0.005, "pcb_mounting"), 0.299983)

    def test_a_contact_has_no_bound_of_the_whole_way(self):
        """A declared stop is reached: the bound that the checker writes for it holds until shortly before."""
        q = move([0.6, 0.7], 0.2)
        q["result"]["pairs"][1]["allowed_contact"] = "end_of_travel"
        r = view(q)["motions"][0]["pairs"][1]
        self.assertEqual((r.get("bound_mm"), r["bound_withheld"]), (None, evidence.BY_CONTACT))

    def test_more_than(self):
        """ "More than x mm" is a lower bound, too, and so is what a note says (it had 6 significant digits)."""
        for floor, want in ((0.2000006, "1.205"), (1000.4567008, "1001.4617"), (300.0000005, "301.005")):
            q = move([floor + 0.9], floor)
            c = view(q)["motions"][0]["curve"]
            self.assertEqual(c["exact_up_to_mm"], float(want))
            self.assertIn(f"clipped to {want} mm", c["note"])
            self.assertLessEqual(D(want), dec(floor) + D("1.005"))
        self.assertEqual(evidence.exact_up_to(0.2, 0.005, 1.0, bounds.Kernel(FREE)), 1.204965)

    def test_nothing_is_certified_of_another_file(self):
        """Nor of a run that the second one did not confirm: lowering a number vouches for nothing."""
        q = move([0.5123588, 1.9], 0.2000004)
        wrong = {"searched": {"gap": ["@1:car"]}, "unproven": [], "again": {}}
        for proof, origin in ((FLAT, None), (FLAT, "imported"), (FLAT, "altered"), (wrong, "run"), ({"error": "it crashed"}, "run"), ({**FLAT, "broken": "car"}, "run"),
                              ({**wrong, "undecided": {"gap": "not proven >= 0.5 mm (proven >= 0.4321 mm)"}}, "run")):
            d = view(copy.deepcopy(q), proof, origin)
            f, m = d["findings"][0], d["motions"][0]
            self.assertNotIn("proved_mm", f["margin"])
            self.assertTrue(f["margin"]["proved_withheld"])
            self.assertFalse(any(i.get("margin_proved_mm") is not None for i in f["items"]))
            self.assertFalse([x for x in (*m["pairs"], m["curve"]) if x.get("bound_mm") is not None] + [
                x for x in (m["limiting"], *m["events"]) if x.get("proved_bound_mm") is not None])
            self.assertNotIn("0.4321", json.dumps(d))
        q["result"]["pairs"].pop()                                                                          # a pair is gone
        self.assertNotIn("proved_mm", view(q)["findings"][0]["margin"])


class Jobs(unittest.TestCase):
    TEXT = "  limiting: car / wall, margin +0.5124 mm (proved >= +0.5124 mm) against 0.2 mm\n"

    def shown(self, state, proof, text=TEXT):
        job = jobs.Job.__new__(jobs.Job)
        job.state, job.proof = state, proof
        return job._as_shown(text)

    def test_the_log_certifies_nothing(self):
        """The page and /api/jobs show what the checker prints: 0.5124 for a margin of 0.5123588. A log is history: it does not learn that a
        file has changed since, so no proven number stands in it, whatever the second run said. The findings have it, while it is current."""
        for state, proof in (("done", FLAT), ("running", None), ("running", FLAT), ("cancelled", None), ("error", None), ("done", None), ("done", {"error": "x"}),
                             ("done", {**FLAT, "searched": {"gap": []}}), ("done", {**FLAT, "unproven": [["gap", "x"]]}), ("done", {**FLAT, "broken": "x"}),
                             ("done", {k: v for k, v in FLAT.items() if k != "again"})):
            self.assertIn("margin +0.5124 mm (proved >= (see the finding) mm)", self.shown(state, proof), (state, proof))
        words = "    basis: proven >= 0.5000 mm by the maker\n"                                   # the user's own text, in a line of its own
        self.assertEqual(self.shown("done", FLAT, words + self.TEXT)[:len(words)], words)
        self.assertEqual(self.shown("running", None, self.TEXT * 2 + "tail").count("(see the finding)"), 2)
        self.assertEqual(self.shown("done", FLAT, "1 verified fix(es); no verified fix\n"), "1 FAIL before, PASS after (not verified); no verified fix\n")

    def test_the_reason_of_the_second_run(self):
        why = "the second run could not decide it: not proven >= 0.2050 mm between evaluated poses (proven >= 0.2041 mm)"
        said = ownership._unproven({"unproven": [["gap", why]], "again": {}}, "r.json")[0]
        self.assertEqual(SAID.findall(said), [])                                  # not current: nothing of it is certified
        self.assertTrue(said.endswith("not proven >= 0.2050 mm between evaluated poses"), said)


class Real(unittest.TestCase):
    """The checker itself, through the job runner, and everything that is made of its result."""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p18b-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.runner = jobs.JobRunner(runs_root=cls.d / "runs")

    def run_it(self, name, gaps, floor):
        """Unit cubes in lanes 10 mm apart, that move along -X up to `gaps` before their walls; and the same at rest."""
        from workbench.tests.test_phase17_prove import box, write_step
        from workbench.tests._again import again
        w = self.d / name
        (w / "results").mkdir(parents=True)
        cars = [f"car{i}" for i in range(len(gaps))]
        write_step(w / "a.step", {**{c: box(0, 10 * i, 0, 1, 1, 1) for i, c in enumerate(cars)},
                                  **{f"wall{i}": box(-1 - float(g), 10 * i, 0, 1, 1, 1) for i, g in enumerate(gaps)}})
        p = w / "p.toml"
        p.write_text(f'[project]\nname = "{name}"\nunits = "mm"\n\n[inputs]\na = "a.step"\n\n[parts]\n' + "".join(
            f'{k} = {{ input = "a", select = "{k}" }}\n' for i, c in enumerate(cars) for k in (c, f"wall{i}")) + (
            f'\n[groups.rail]\nmembers = {json.dumps(cars)}\nbasis = "b"\n' if len(cars) > 1 else "") + f'''
[[requirement]]
id = "still"
kind = "clearance"
parts = {json.dumps(cars)}
against = {json.dumps([f"wall{i}" for i in range(len(gaps))])}
min_clearance_mm = {floor}
basis = "b"

[[state]]
id = "all"
present = "*"

[[procedure]]
id = "p"

[[procedure.operation]]
id = "go"
state = "all"
kind = "move"
moving = "{'rail' if len(cars) > 1 else 'car0'}"
direction = [-1, 0, 0]
from_mm = -0.5
to_mm = 0.0
min_clearance_mm = {floor}
obstacles = "*"
basis = "b"
''')
        n = iter(range(99))

        def once():
            out = w / "results" / f"r{next(n)}.json"
            j = self.runner.submit({"kind": "project_check", "project": str(p), "out": str(out)})
            while j.state in ("queued", "running"):
                time.sleep(0.05)
            return {"error_reason": j.error_reason, "job": j}
        j = again(once)["job"]
        out = Path(j.outputs["result"])
        t = json.loads(out.read_text())["tool"]
        rt = {"version": t["version"], "kernel": t["kernel"], "python": sys.executable}
        c = ownership.claim(str(out), project=str(p), runtime=rt)
        from workbench.server import report
        page = re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", Path(report.build(str(p), runtime=rt)["path"]).read_text()))
        return j, c, evidence.load_evidence_bytes(str(out), out.read_bytes(), origin=c["origin"], proof=c["proof"]), " ".join(page.split())

    def test_every_view(self):
        for name, gaps, floor, verdict, still, go in (
                ("audit", ["0.5123588"], "0.2000004", "PASS", 0.312358, 0.312358),
                ("out", ["2.1454503"], "0.1668505", "PASS", 1.978599, 1.978599),
                ("group", ["2.2345678", "0.8123458", "0.8123456"], "0.3000007", "PASS", 0.512344, None),
                ("large", ["300.6123456"], "300.0000004", "PASS", 0.612345, None),
                ("fail", ["0.0999996"], "0.2", "FAIL", None, None)):
            with self.subTest(name):
                true, k = min(map(D, gaps)) - D(floor), min(map(D, gaps))
                j, c, d, page = self.run_it(name, gaps, floor)
                self.assertEqual((j.verdict, c["status"], c["proof"]["again"]["free_form"]), (verdict, "current", 0), c["reasons"])
                f = {x["kind"]: x for x in d["findings"]}
                got = [f[x]["margin"].get("proved_mm") for x in ("clearance", "move")]
                if verdict == "FAIL":
                    self.assertEqual(got, [None, None])
                else:
                    self.assertEqual(got[0], still)
                    self.assertTrue(true - D("0.0051") <= dec(got[1]) <= true and go in (None, got[1]), got)
                    self.assertGreaterEqual(page.count(f"{still}"), 1)
                log = j.to_dict()["log_tail"]
                self.assertEqual(SAID.findall(log), [])                            # a log certifies nothing; it names the finding
                self.assertGreater(log.count("(see the finding)"), 1 if verdict == "PASS" else -1, log)
                self.assertIn("source data, not certificates", Path(j.outputs["log"]).read_text())
                # Phase 19: the first page names the gap itself, not the margin: "Proven for the whole way: at least 0.512 mm." It is held against the true gap
                whole = re.compile(r"Proven for the whole way: at least ([\d.]+) mm")
                self.assertTrue(all(D(x) <= k for x in whole.findall(page)) and (verdict == "FAIL" or whole.search(page)), (k, whole.findall(page)))
                page = whole.sub(" ", page)
                texts = SAID.findall(page) + [v for x in d["findings"] for s in (x["headline"], *(x.get("lines") or [])) for v in SAID.findall(s)]
                texts += [y[1] for y in re.findall(r"(≥|remaining, at least) ([+-]?[\d.]+\d)", page)]
                self.assertTrue(all(D(x) <= true for x in texts), (true, texts))
                (m,) = d["motions"]
                for r in m["pairs"]:
                    a, b = (int(x[-1]) for x in r["pair"])
                    exact = (D(gaps[b]) ** 2 + max(0, 10 * abs(a - b) - 1) ** 2).sqrt()
                    self.assertTrue(dec(r["bound_mm"]) <= exact, (r["pair"], r["bound_mm"], exact))
                for x in SAID.findall(json.dumps(m, ensure_ascii=False)):
                    self.assertLessEqual(D(x), k)

    def test_a_ring_is_counted(self):
        """The box of a ring or a free-form shape may be a little too small: the second run says that one was asked for."""
        from OCP.Bnd import Bnd_Box
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeTorus
        from workbench.server import referee
        said = referee.Said()
        old, referee.said = referee.said, said
        self.addCleanup(setattr, referee, "said", old)
        for s, n in ((BRepPrimAPI_MakeBox(1, 1, 1).Shape(), 0), (BRepPrimAPI_MakeTorus(5, 1).Shape(), 1)):
            b = Bnd_Box()
            referee._Boxes(__import__("OCP.BRepBndLib", fromlist=["x"]).BRepBndLib).Add_s(s, b, False)
            self.assertEqual(said.summary()["free_form"], n)


if __name__ == "__main__":
    unittest.main()
