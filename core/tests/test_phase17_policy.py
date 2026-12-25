"""Phase 17 (contract M5, M6, M9, M10) unit tests: one exact comparison, decision and event from the same reading, text that
supports the relation it states.

Run with the qualified interpreter (development mode, as tests/test_core.py):
  MCCORE_PYTHON=<python> MCCORE_CHECKER_ROOT=<core>/vendor <python> -B -m unittest tests/test_phase17_policy.py
MCCORE_TEST_ROOT=<folder> runs the same tests on another core folder (an earlier release): the classes named Regression*
use only calls that release had, and fail there. Reference values are computed here with fractions, never by the code
under test."""
from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import types
import unittest
from decimal import ROUND_UP, Context, FloatOperation, Inexact, Rounded, localcontext
from fractions import Fraction as Q
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("MCCORE_TEST_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT))

NUM = r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?"


def q(x):
    """The exact fraction of a double's shortest representation (how a reader of the record sees it)."""
    return Q(repr(float(x)))


def u_of(d):
    return Q("2e-7") if q(d) < Q("1e-6") else Q("1e-8")


def rule(readings, F, b, lb=None, inter=False):
    """Reference decision (contract M5, M6) in fractions."""
    L, N = q(F) - q(b) - Q("0.001"), q(F) + q(b) + Q("0.001") + Q("0.00001")
    if inter or any(q(d) + u_of(d) < L for d in readings):
        return "FAIL"
    return "PASS" if lb is not None and q(lb) >= N else "UNDECIDED"


def static(readings, F, b, rows=None, exact=None):
    """engine._clearance_decision for one part `a` against one part per reading, with the record the checker writes."""
    from mccore import engine
    names = [f"b{k}" for k in range(len(readings))]
    c = types.SimpleNamespace(id="t", parts=("a",), against=tuple(names), min_clearance_mm=F, band_mm=b)
    if rows is None:
        rows = [{"a": "a", "b": n, "status": "PASS", "distance_mm": 0.0 if d <= 1e-4 else round(d, 6), "overlap_mm3": None,
                 "contained": False, "pruned_bound_mm": None} for n, d in zip(names, readings)]
    req = {"result": {"kind": "static_clearance", "requirement": {"min_clearance_mm": F, "band_mm": b}, "pairs": rows}}
    if exact is None:
        exact = {f"a|{n}": {"distance_mm": d, "point_a": [0, 0, 0], "point_b": [0, 0, 0]} for n, d in zip(names, readings)}
    return engine._clearance_decision(c, req, True, 0.001, {}, exact)


class RegressionC2(unittest.TestCase):
    """review rc3 C2: the reading plus its uncertainty equals the FAIL line exactly. Equality is not below."""

    D = 0.49999999999999994

    def test_the_sum_and_the_line_are_one_exact_comparison(self):
        for band, want in ((0.00599999000000006, "UNDECIDED"), (0.00599999000000007, "UNDECIDED"),
                           (0.00599999000000005, "FAIL"), (0.005999991, "UNDECIDED"), (0.005999989, "FAIL")):
            r = static([self.D], 0.507, band)
            self.assertEqual(rule([self.D], 0.507, band), want, band)
            self.assertEqual(r["decision"], want, band)
            self.assertEqual(r["events"]["distance_threshold"] is not None, want == "FAIL", band)

    def test_policy_decide_at_equality_and_both_neighbours(self):
        from mccore import policy
        for d, b0 in ((0.5, 0.00599999), (self.D, 0.00599999000000006)):
            for F, b in ((0.507, b0), (0.507, math.nextafter(b0, 0)), (0.507, math.nextafter(b0, 1)),
                         (math.nextafter(0.507, 0), b0), (math.nextafter(0.507, 1), b0)):
                self.assertEqual(policy.decide(floor=F, band=b, measured=d, lower_bound=d)[0], rule([d], F, b, d), (F, b, d))


class RegressionC2b(unittest.TestCase):
    """L (H1): the uncertainty steps at 1e-6 mm, so the lowest reading can be undecided while another one decides."""

    def test_the_reading_that_decides_is_the_event(self):
        for readings, F, who in (([0.99e-6, 1.05e-6], 0.0060011, "b1"), ([1.05e-6, 0.99e-6], 0.0060011, "b0"),
                                 ([0.99e-6, 1.05e-6], 0.0060013, "b0"), ([0.99e-6], 0.0060011, None)):
            r = static(readings, F, 0.005)
            ev = r["events"]["distance_threshold"]
            self.assertEqual(r["decision"], "FAIL" if who else "UNDECIDED", readings)
            self.assertEqual(ev and ev["member_b"], who, readings)


class RegressionC3(unittest.TestCase):
    """review rc3 C3: the action follows the reason, and a printed interval contains the value said to be inside it."""

    @staticmethod
    def action(F, b, d):
        from mccore import engine
        r = static([d], F, b)
        c = types.SimpleNamespace(min_clearance_mm=F, band_mm=b)
        return r, engine._action(c, r)

    def test_lo_names_the_uncertainty_not_missing_coverage(self):
        r, act = self.action(0.5, 0.005, 0.493999995)
        self.assertEqual(r["decision"], "UNDECIDED")
        self.assertIn("within_distance_uncertainty", [x["code"] for x in r["reasons"]])
        self.assertNotIn("cover", act)
        self.assertIn("uncertainty", act)
        for text in [act] + [x["message"] for x in r["reasons"] if x["code"] == "within_distance_uncertainty"]:
            m = re.search(rf"({NUM}) mm \(\+/- ({NUM}) mm\),? is below the FAIL line ({NUM}) mm by no more than", text)
            self.assertIsNotNone(m, text)
            x, u, line = (Q(v) for v in m.groups())
            self.assertTrue(x < line <= x + u, text)

    def test_tiny_floor_the_printed_interval_contains_the_printed_reading(self):
        for F in (1e-100, 5e-324, 1e-9):
            _, act = self.action(F, 0.005, 0.00601)
            m = re.search(rf"clearance, ({NUM}) mm .*lies inside the protected band \[({NUM}), ({NUM})\)", act)
            self.assertIsNotNone(m, act)
            x, lo, hi = (Q(v) for v in m.groups())
            self.assertTrue(lo <= x < hi, act[:200])
            self.assertEqual(hi, q(F) + Q("0.00601"), "the line is printed exactly")


class RegressionC5(unittest.TestCase):
    """Two texts printed a common volume without saying whose it is."""

    def test_static_reason_names_the_source(self):
        exact = {"a|b0": {"distance_mm": 0.0, "point_a": [0, 0, 0], "point_b": [0, 0, 0], "common_volume_mm3": 0.2,
                          "common_volume_location_mm": [0, 0, 0]}}
        rows = [{"a": "a", "b": "b0", "status": "FAIL", "distance_mm": 0.0, "overlap_mm3": 0.2, "contained": False,
                 "pruned_bound_mm": None}]
        r = static([0.0], 0.005, 0.005, rows=rows, exact=exact)
        self.assertEqual(r["decision"], "FAIL")
        msg = r["reasons"][0]["message"]
        for m in re.finditer(rf"({NUM}) mm3", msg):
            self.assertIn("kernel", msg[:m.start()], msg)


class Exact17(unittest.TestCase):
    """The arithmetic itself, against fractions."""

    def test_predicates_equal_fractions_on_random_and_neighbouring_doubles(self):
        from mccore import policy as P
        rnd = random.Random(17)
        n = 0
        for _ in range(4000):
            F = float(repr(round(rnd.choice([1e-9, 0.0061, 0.5, 5.0, 50.0]) * rnd.uniform(0.2, 1), rnd.randint(3, 15))))
            b = float(repr(round(rnd.uniform(0.005, 0.2), rnd.randint(3, 17))))
            if F <= 0:
                continue
            ln = P.Lines(F, b)
            L, N = q(F) - q(b) - Q("0.001"), q(F) + q(b) + Q("0.00101")
            self.assertEqual((Q(ln.fail), Q(ln.need)), (L, N))
            seeds = [float(max(Q(0), x)) for x in (L, L - Q("1e-8"), L - Q("2e-7"), L + Q("1e-8"), N, Q("1e-6"), Q("2e-7"))]
            for d in seeds:
                for x in (d, math.nextafter(d, -1), math.nextafter(d, 100)):
                    if x < 0:
                        continue
                    n += 1
                    self.assertEqual(ln.violated(x), q(x) + u_of(x) < L, (F, b, x))
                    low = Q(0) if q(x) <= Q("2e-7") else q(x) - u_of(x)
                    self.assertEqual(P.is_at_least(x, ln.fail), low >= L, (F, b, x))
                    self.assertEqual(ln.cleared(x), q(x) >= N, (F, b, x))
                    self.assertFalse(ln.violated(x) and P.is_at_least(x, ln.fail))
        self.assertGreater(n, 50000)

    def test_directed_rounding_to_binary(self):
        from mccore import policy as P
        rnd = random.Random(18)
        for _ in range(3000):
            a, b = rnd.uniform(-500, 500), rnd.uniform(1e-9, 1)
            x = P.add(a, b)
            lo, hi = P.down(x), P.up(x)
            self.assertTrue(Q(lo) <= Q(x) <= Q(hi) and q(lo) <= Q(x) <= q(hi))
            self.assertLessEqual(hi - lo, 3 * math.ulp(500))
            w = P.written_down(x)
            self.assertTrue(q(w) <= Q(x) and lo <= w <= hi)
            self.assertLessEqual(P.dist_lower(abs(b)), P.dist_upper(abs(b)))

    def test_the_callers_decimal_context_changes_nothing(self):
        from mccore import policy as P

        def everything():
            out = []
            for F, b, d in ((0.5, 0.005, 0.493999995), (1e-100, 0.005, 0.00601), (0.507, 0.00599999000000006, 0.49999999999999994),
                            (0.507, 0.00599999000000005, 0.49999999999999994), (0.5, 0.005, 0.0), (0.5, 0.005, 0.50601)):
                out.append(P.decide(floor=F, band=b, measured=d, lower_bound=d))
                ln = P.Lines(F, b)
                out.append((P.plain(ln.fail), P.up_text(ln.need, 6), P.meas_text(d, ln), P.bound_text(d, ln), P.down(ln.need)))
            out += [P.vol_text(1.00091e-9), P.vol_text(0.2), P.bracket_text([0.123456789, 0.2]), P.st_text(3e-8)]
            return out
        want = everything()
        with localcontext(Context(prec=3, rounding=ROUND_UP, Emin=-9, Emax=9, traps=[FloatOperation, Inexact, Rounded])):
            self.assertEqual(everything(), want)

    def test_a_value_that_is_not_finite_decides_nothing(self):
        from mccore import engine, policy as P
        for x in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                P.exact(x)
            self.assertIsNone(engine._num(x))
            r = static([0.7], 0.5, 0.005, exact={"a|b0": {"distance_mm": x}})
            self.assertNotEqual(r["decision"], "FAIL")
        self.assertIsNone(engine._num(10 ** 400))


class DecisionAndEvent17(unittest.TestCase):
    """M6 as a property over many static checks, and M7: the order of the pairs changes nothing."""

    def readings(self, rnd, L):
        out = []
        for _ in range(rnd.randint(1, 4)):
            base = rnd.choice([float(L) if L > 0 else 0.0, 1e-6, 2e-7, 0.0, 0.3, 0.506, 0.7])
            step = rnd.choice([0.0, 1e-8, -1e-8, 2e-7, -2e-7, 1e-17, -1e-17, 5e-8, 1e-3])
            out.append(max(0.0, base + step))
        return out

    def test_fail_on_distance_exactly_with_a_threshold_event(self):
        rnd = random.Random(19)
        seen = {"PASS": 0, "FAIL": 0, "UNDECIDED": 0}
        for _ in range(1500):
            F = rnd.choice([0.5, 0.0060011, 0.0060003, 0.006, 0.004, 0.507, 1e-9])
            b = rnd.choice([0.005, 0.005999989, 0.00599999])
            L = q(F) - q(b) - Q("0.001")
            ds = self.readings(rnd, L)
            r = static(ds, F, b)
            definite = [k for k, d in enumerate(ds) if q(d) + u_of(d) < L]
            ev = r["events"]["distance_threshold"]
            self.assertEqual(r["decision"], rule(ds, F, b, min(ds)), (F, b, ds))
            self.assertEqual(ev is not None, bool(definite), (F, b, ds))
            if ev:
                self.assertIn(int(ev["member_b"][1:]), definite, (F, b, ds))
                self.assertEqual(Q(ev["fail_line_exact_mm"]), L)
            if L <= 0:
                self.assertIsNone(ev)
            seen[r["decision"]] += 1
        self.assertTrue(all(v > 50 for v in seen.values()), seen)

    def test_order_of_pairs(self):
        from mccore import engine
        rnd = random.Random(20)
        for _ in range(200):
            ds = [rnd.choice([0.3, 0.3, 0.0, 1e-7, 0.493999995, 0.7]) for _ in range(4)]
            names = ["b0", "b1", "b2", "b3"]
            exact = {f"a|{n}": {"distance_mm": d, "point_a": [0, 0, d], "point_b": [0, 0, 0]} for n, d in zip(names, ds)}
            got = []
            for order in (names, names[::-1], ["b2", "b0", "b3", "b1"]):
                c = types.SimpleNamespace(id="t", parts=("a",), against=tuple(order), min_clearance_mm=0.5, band_mm=0.005)
                rows = [{"a": "a", "b": n, "status": "PASS", "distance_mm": 0.0 if ds[int(n[1])] <= 1e-4 else
                         round(ds[int(n[1])], 6), "overlap_mm3": None, "contained": False, "pruned_bound_mm": None}
                        for n in order]
                r = engine._clearance_decision(c, {"result": {"requirement": {"min_clearance_mm": 0.5, "band_mm": 0.005},
                                                              "pairs": rows}}, True, 0.001, {}, exact)
                r["action"] = engine._action(c, r)
                r["pairs"].sort(key=lambda p: p["b"])
                got.append(json.dumps(r, sort_keys=True))
            self.assertEqual(len(set(got)), 1, ds)

    def test_ties_are_broken_by_name_and_listed(self):
        r = static([0.3, 0.3, 0.7], 0.5, 0.005)
        ev, lim = r["events"]["distance_threshold"], r["limiting_event"]
        self.assertEqual((ev["member_b"], [t["member_b"] for t in ev["tied_pairs"]]), ("b0", ["b1"]))
        self.assertEqual((lim["member_b"], [t["member_b"] for t in lim["tied_pairs"]]), ("b0", ["b1"]))


class StaticRecord17(unittest.TestCase):
    """M4 for static checks: the checker's record covers exactly the required pairs, each once."""

    def rows(self, ds):
        return [{"a": "a", "b": f"b{k}", "status": "PASS", "distance_mm": round(d, 6), "overlap_mm3": None,
                 "contained": False, "pruned_bound_mm": None} for k, d in enumerate(ds)]

    def test_a_duplicate_never_hides_a_missing_pair(self):
        ds = [0.7, 0.8]
        ok = self.rows(ds)
        self.assertEqual(static(ds, 0.5, 0.005, rows=ok)["decision"], "PASS")
        for rows in ([ok[0], ok[0]], [ok[0]], ok + [ok[1]], [ok[1], dict(ok[0], b="x")], []):
            r = static(ds, 0.5, 0.005, rows=rows)
            self.assertEqual(r["decision"], "UNDECIDED", rows)
            self.assertIn("record_not_conforming", [x["code"] for x in r["reasons"]])
            self.assertEqual([p["b"] for p in r["pairs"]], ["b0", "b1"])
            # the core's own measurements still show a violation
            bad = static([0.7, 0.3], 0.5, 0.005, rows=rows)
            self.assertEqual((bad["decision"], bad["events"]["distance_threshold"]["member_b"]), ("FAIL", "b1"))

    def test_a_record_that_contradicts_the_core_decides_nothing(self):
        for d, row in ((0.7, {"distance_mm": 0.6}), (0.7, {"distance_mm": 0.0}), (0.3, {"distance_mm": None,
                                                                                       "pruned_bound_mm": 2.0}),
                       (0.7, {"overlap_mm3": 0.5})):
            r = static([d], 0.5, 0.005, rows=[dict(self.rows([d])[0], **row)])
            self.assertEqual(r["decision"], "UNDECIDED", row)
            self.assertIn("evidence_inconsistent", [x["code"] for x in r["reasons"]])
            self.assertEqual([e for e in r["events"].values() if e] + r["interference_events"], [], row)
            self.assertIsNone(r["measured_mm"], row)

    def test_less_evidence_never_says_more(self):
        """Every entry of the checker's record in turn is removed, or set to null: no PASS the whole record did not give, no higher
        lower bound, and a violation the core measured itself stands."""
        from mccore import engine

        def paths(x, p=()):
            for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                yield p + (k,)
                yield from paths(v, p + (k,))
        c = types.SimpleNamespace(id="t", parts=("a",), against=("b0", "b1", "b2"), min_clearance_mm=0.5, band_mm=0.005)
        runs = 0
        for ds in ([0.7, 0.8, 3.0], [0.7, 0.5, 3.0], [0.7, 0.3, 3.0], [0.7, 0.506011, 0.9]):
            for core in (True, False):
                rows = self.rows(ds)
                rows[2].update(distance_mm=None, pruned_bound_mm=ds[2])                      # one pair pruned by its boxes
                req = {"result": {"requirement": {"min_clearance_mm": 0.5, "band_mm": 0.005}, "pairs": rows}}
                exact = {f"a|b{k}": {"distance_mm": d} for k, d in enumerate(ds)} if core else {}
                whole = engine._clearance_decision(c, req, True, 0.001, {}, exact)
                self.assertEqual(whole["decision"], rule(ds, 0.5, 0.005, min(ds)), ds)
                for path in list(paths(req)):
                    for null in (False, True):
                        less = json.loads(json.dumps(req))
                        at = less
                        for k in path[:-1]:
                            at = at[k]
                        if null:
                            at[path[-1]] = None
                        else:
                            del at[path[-1]]
                        r = engine._clearance_decision(c, less, True, 0.001, {}, exact)
                        runs += 1
                        if whole["decision"] != "PASS":
                            self.assertNotEqual(r["decision"], "PASS", (ds, core, path, null))
                        if r["lower_bound_mm"] is not None:
                            self.assertLessEqual(r["lower_bound_mm"], whole["lower_bound_mm"], (ds, core, path, null))
                        if core and whole["decision"] == "FAIL":
                            self.assertEqual(r["decision"], "FAIL", (ds, path, null))
        self.assertGreater(runs, 400)

    def test_the_checkers_own_record_with_directed_rounding(self):
        """Without a core reading the 6-decimal record still decides, raised or lowered by its rounding."""
        for d, F, want in ((0.4939, 0.5, "FAIL"), (0.493999, 0.5, "FAIL"), (0.494, 0.5, "UNDECIDED"), (0.7, 0.5, "PASS"),
                           (0.0, 0.5, "FAIL"), (0.0, 0.00605, "UNDECIDED"), (0.50601, 0.5, "UNDECIDED")):
            r = static([d], F, 0.005, rows=self.rows([d]), exact={"a|b0": {}})
            self.assertEqual(r["decision"], want, d)
            ev = r["events"]["distance_threshold"]
            self.assertEqual((ev or {}).get("source"), "checker" if want == "FAIL" else None, d)
            self.assertEqual(r["measured_source"], "checker")


class Text17(unittest.TestCase):
    """M9: every printed number supports the relation stated with it."""

    def test_printed_reading_keeps_its_place(self):
        from mccore import policy as P
        rnd = random.Random(21)
        for _ in range(4000):
            F, b = rnd.choice([(0.5, 0.005), (0.507, 0.00599999), (0.0060011, 0.005), (0.4060001, 0.005)])
            ln = P.Lines(F, b)
            base = rnd.choice([ln.fail, ln.need, P.sub(ln.fail, 1e-8)])
            d = float(base) + rnd.choice([0.0, 1e-9, -1e-9, 1e-10, -1e-10, 1e-13, -1e-13, 3e-17, -3e-17, 4e-9, -4e-9])
            if d <= 2e-7:
                continue
            text = P.meas_text(d, ln)
            shown = Q(re.match(NUM, text).group(0))
            for line in (ln.fail, P.sub(ln.fail, P.dist_unc(d)), ln.need):
                self.assertEqual(shown < Q(line), q(d) < Q(line), (F, b, d, text))
            low = Q(P.bound_text(d, ln))
            self.assertTrue(low <= q(d) and (low >= Q(ln.need)) == (q(d) >= Q(ln.need)), (d, P.bound_text(d, ln)))
        self.assertGreaterEqual(Q(P.up_text(P.Lines(0.500000000001, 0.005).need, 6)), Q(P.Lines(0.500000000001, 0.005).need))

    def test_brackets_round_outward_but_stay_in_the_stroke(self):
        from mccore import policy as P
        rnd = random.Random(22)
        for _ in range(3000):
            s0 = round(rnd.uniform(-5, 5), rnd.randint(6, 12))
            s1 = s0 + rnd.choice([1e-9, 1e-7, 3.3e-7, 0.1, 5.0])
            a, b = sorted(rnd.choice([s0, s1, rnd.uniform(s0, s1)]) for _ in range(2))
            lo, hi = (Q(x) for x in re.findall(NUM, P.bracket_text([a, b], [s0, s1])))
            self.assertTrue(q(s0) <= lo <= q(a) <= q(b) <= hi <= q(s1), (s0, s1, a, b, P.bracket_text([a, b], [s0, s1])))
        self.assertEqual(P.bracket_text([3e-8, 3e-8], [3e-8, 0.1]), "[0.00000003, 0.00000003]")
        self.assertEqual(P.bracket_text([0.9999995, 0.9999996], [0.0, 0.9999996]), "[0.9999995, 0.9999996]")
        self.assertEqual(P.bracket_text([2.505999956, 2.5059999865175784]), "[2.5059999, 2.506]")

    def test_volumes_name_their_source(self):
        from mccore import engine, policy as P
        self.assertIn("kernel common volume", P.volume_text(0.2))
        self.assertIn("at least", P.volume_text(3e-7, "translated_copy"))
        self.assertIn("translated copy", P.volume_text(3e-7, "translated_copy"))
        self.assertIn("checker-recorded", P.volume_text(0.2, "checker"))
        e = {"member_a": "a", "member_b": "b", "violation_interval_mm": [0.1, 0.2], "overlap_max_mm3": 0.2}
        self.assertIn("checker-recorded common volume 0.2 mm3", engine._inter_text(e, [0.0, 1.0]))

    def test_the_action_follows_the_reason(self):
        from mccore import engine
        c = types.SimpleNamespace(min_clearance_mm=0.5, band_mm=0.005)
        act = lambda **d: engine._action(c, dict({"decision": "UNDECIDED"}, **d))        # noqa: E731
        self.assertIn("covered, but the proven lower bound", act(reasons=[{"code": "inside_protected_band"}], measured_mm=0.7))
        self.assertIn("does not cover", act(reasons=[{"code": "incomplete"}], measured_mm=0.7))
        self.assertIn("contradicts itself", act(reasons=[{"code": "probe_inconsistent"}]))
        self.assertIn("validated domain", act(reasons=[{"code": "outside_validated_domain"}], measured_mm=0.5))
        # a FAIL names the pair that decided it, and the lowest pair where that is another one
        r = static([0.99e-6, 1.05e-6], 0.0060011, 0.005)
        a = engine._action(types.SimpleNamespace(min_clearance_mm=0.0060011, band_mm=0.005), r)
        self.assertIn("between a and b1", a)
        self.assertIn("between a and b0", a)


if __name__ == "__main__":
    unittest.main()
