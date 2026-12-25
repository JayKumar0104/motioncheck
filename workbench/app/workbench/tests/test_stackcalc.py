"""phase13/SPEC.md section 1 (S1-S8, J1-J3) and errata P13-E1..E4: the restricted tolerance calculator.

Exactness, the strict grammar's refusals, the band rule at its edges, the independent verifier (including injected
disagreements), the fail-closed authority policy, records (matches / STALE / FOREIGN), saves, and the two stacks of
the field logger example (-0.06 / +0.14 mm)."""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path
from unittest import mock

os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp(prefix="wb-p13-home-"))

from workbench.server.stackcalc import grammar, service, solve, verify  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
STACKS = REPO / "examples" / "phase13" / "field_logger" / "stacks"
FL_STACK = STACKS / "cover_rib_to_c1_worst_case.stack.toml"
SRC = 'source = { kind = "drawing", ref = "test drawing", revision = "A" }'


def stack(dims, terms, *, kind="min", limit="0 mm", band="0.005 mm", sid="t", extra="", req_src=None):
    """Build stack text. dims: {name: (nominal, lower, upper[, source line])}; terms: [(name, coef) | ("=", const)]."""
    L = ['schema = "motioncheck.stack/1"', "[stack]", f'id = "{sid}"', 'title = "test"', f'band = "{band}"',
         'variables = "independent"', extra, "[requirement]", f'kind = "{kind}"', f'limit = "{limit}"',
         req_src or 'source = { kind = "requirement", ref = "spec", revision = "1" }']
    for n, v in dims.items():
        L += [f"[dimensions.{n}]", f'title = "{n}"', f'nominal = "{v[0]}"', f'lower = "{v[1]}"', f'upper = "{v[2]}"',
              v[3] if len(v) > 3 else SRC]
    for n, c in terms:
        if n == "=":
            L += ["[[term]]", f'constant = "{c}"', SRC]
        else:
            L += ["[[term]]", f'dimension = "{n}"', f'coefficient = "{c}"']
    return "\n".join(L) + "\n"


XY = {"x": ("6 mm", "5 mm", "7 mm"), "y": ("4 mm", "3 mm", "4.5 mm")}


def run(text, stem="t"):
    return service.compute(text, stem=stem)


class Exactness(unittest.TestCase):
    def test_x_minus_y_band_edges(self):
        # minimum of x - y over the box is 5 - 4.5 = 0.5; delta 0.005
        cases = [("0.495 mm", "clears"),                         # margin exactly +delta
                 ("0.49500000000000000001 mm", "open_band"),     # 1e-20 inside
                 ("0.505 mm", "open_band"),                      # margin exactly -delta: not < -delta
                 ("0.50500000000000000001 mm", "violates"),      # 1e-20 beyond -delta
                 ("0.5 mm", "open_band")]
        for limit, want in cases:
            c = run(stack(XY, [("x", "+1"), ("y", "-1")], limit=limit))
            self.assertEqual(c["problems"], [])
            r = c["result"]
            self.assertEqual(r["outcome"], want, limit)
            self.assertEqual(F(r["worst"]["exact"]), F(1, 2))
            self.assertEqual(F(r["margin"]["exact"]), F(1, 2) - F(limit.split()[0]))
            self.assertEqual(c["verification"]["status"], "agrees")

    def test_witness_and_active_ends(self):
        r = run(stack(XY, [("x", "+1"), ("y", "-1")], limit="0.2 mm"))["result"]
        self.assertEqual({k: F(v["exact"]) for k, v in r["witness"].items()}, {"x": F(5), "y": F(9, 2)})
        act = {d["name"]: d["active"] for d in r["dimensions"]}
        self.assertEqual(act, {"x": "lower", "y": "upper"})

    def test_max_kind_reverses_ends(self):
        r = run(stack(XY, [("x", "+1"), ("y", "-1")], kind="max", limit="4.1 mm"))["result"]
        self.assertEqual(F(r["worst"]["exact"]), F(4))           # 7 - 3
        self.assertEqual(F(r["margin"]["exact"]), F(1, 10))
        self.assertEqual(r["outcome"], "clears")

    def test_cancellation_and_collection(self):
        c = run(stack(XY, [("x", "+1"), ("y", "+1"), ("x", "-1")], limit="2.9 mm"))
        r = c["result"]
        self.assertEqual(r["cancelled"], ["x"])
        self.assertEqual(F(r["worst"]["exact"]), F(3))
        self.assertEqual(r["outcome"], "clears")
        self.assertEqual(c["verification"]["status"], "agrees")
        r = run(stack(XY, [("x", "2"), ("x", "-1/2"), ("y", "-1")], limit="0 mm"))["result"]
        self.assertEqual(F(r["dimensions"][0]["net_coefficient"]["exact"]), F(3, 2))
        self.assertEqual(F(r["worst"]["exact"]), F(15, 2) - F(9, 2))

    def test_rational_coefficients_are_exact(self):
        r = run(stack({"x": ("1 mm", "1 mm", "1 mm")}, [("x", "1/3"), ("x", "1/3"), ("x", "1/3")], limit="1 mm",
                      band="0.005 mm"))["result"]
        self.assertEqual(F(r["worst"]["exact"]), F(1))
        self.assertEqual(F(r["margin"]["exact"]), F(0))
        self.assertEqual(r["outcome"], "open_band")

    def test_float_trap(self):
        # 0.1 + 0.2 - 0.3 is not 0 in binary floating point; here it is exactly 0, so the limit +delta clears exactly
        d = {"a": ("0.1 mm", "0.1 mm", "0.1 mm"), "b": ("0.2 mm", "0.2 mm", "0.2 mm")}
        r = run(stack(d, [("a", "+1"), ("b", "+1"), ("=", "-0.3 mm")], limit="-0.005 mm"))["result"]
        self.assertEqual(F(r["margin"]["exact"]), F(1, 200))
        self.assertEqual(r["outcome"], "clears")

    def test_units_exact(self):
        d = {"x": ("1 in", "1 in", "1 in"), "y": ("1000 thou", "1000 thou", "1000 thou"),
             "z": ("25400 um", "25400 um", "25400 um")}
        r = run(stack(d, [("x", "+1"), ("y", "-1"), ("z", "+1")], limit="25.395 mm"))["result"]
        self.assertEqual(F(r["worst"]["exact"]), F(127, 5))
        self.assertEqual(r["outcome"], "clears")                  # margin exactly 0.005

    def test_measurement_widens_only_its_end(self):
        meas = 'source_lower = { kind = "measurement", ref = "caliper", revision = "lot 3", uncertainty = "0.01 mm" }\n' \
               'source_upper = { kind = "drawing", ref = "dwg", revision = "B" }'
        d = {"x": ("6 mm", "5 mm", "7 mm", meas), "y": XY["y"]}
        r = run(stack(d, [("x", "+1"), ("y", "-1")], limit="0 mm"))["result"]
        x = r["dimensions"][0]
        self.assertTrue(x["widened"])
        self.assertEqual(F(x["effective_lower"]["exact"]), F(499, 100))
        self.assertEqual(F(x["effective_upper"]["exact"]), F(7))
        self.assertEqual(F(r["worst"]["exact"]), F(49, 100))

    def test_assumption_on_active_end_opens(self):
        split = 'source_lower = { kind = "drawing", ref = "dwg", revision = "B" }\n' \
                'source_upper = { kind = "assumption", ref = "guess" }'
        # y's upper end is active (coefficient -1): an assumption there opens the outcome
        d = {"x": XY["x"], "y": ("4 mm", "3 mm", "4.5 mm", split)}
        r = run(stack(d, [("x", "+1"), ("y", "-1")], limit="0 mm"))["result"]
        self.assertEqual(r["outcome"], "open_assumption")
        self.assertEqual(r["band_outcome"], "clears")
        # the same assumption on the inactive end (coefficient +1 makes the lower end active) does not
        r = run(stack(d, [("x", "+1"), ("y", "+1")], limit="0 mm"))["result"]
        self.assertEqual(r["outcome"], "clears")
        # a cancelled dimension's assumption does not matter
        r = run(stack(d, [("x", "+1"), ("y", "+1"), ("y", "-1")], limit="0 mm"))["result"]
        self.assertEqual(r["outcome"], "clears")

    def test_assumption_requirement_and_constant(self):
        r = run(stack(XY, [("x", "+1"), ("y", "-1")], limit="0 mm",
                      req_src='source = { kind = "assumption", ref = "maybe" }'))["result"]
        self.assertEqual(r["outcome"], "open_assumption")
        t = stack(XY, [("x", "+1"), ("y", "-1"), ("=", "0.1 mm")], limit="0 mm").replace(
            'constant = "0.1 mm"\n' + SRC, 'constant = "0.1 mm"\nsource = { kind = "assumption", ref = "x" }')
        self.assertEqual(run(t)["result"]["outcome"], "open_assumption")

    def test_degenerate_interval_counts_both_sources(self):
        split = 'source_lower = { kind = "drawing", ref = "dwg", revision = "B" }\n' \
                'source_upper = { kind = "assumption", ref = "guess" }'
        d = {"x": ("6 mm", "6 mm", "6 mm", split)}
        r = run(stack(d, [("x", "+1")], limit="1 mm"))["result"]
        self.assertEqual(r["outcome"], "open_assumption")


class FieldLogger(unittest.TestCase):
    """The air between the cover rib and C1. Worst case: 29.90 - 5.30 - 8.10 - 1.76 - 14.5 = 0.24 mm against 0.3 mm; with C1 limited to
    14.3 mm it is 0.44 mm."""

    def test_worst_case_and_low_profile(self):
        worst = run(FL_STACK.read_text(), "cover_rib_to_c1_worst_case")
        low = run((STACKS / "cover_rib_to_c1_lowprofile.stack.toml").read_text(), "cover_rib_to_c1_lowprofile")
        self.assertEqual(worst["problems"], [])
        self.assertEqual(F(worst["result"]["margin"]["exact"]), F(24, 100) - F(3, 10))
        self.assertEqual(worst["result"]["outcome"], "violates")
        self.assertEqual(F(low["result"]["margin"]["exact"]), F(44, 100) - F(3, 10))
        self.assertEqual(low["result"]["outcome"], "clears")
        for c in (worst, low):
            self.assertEqual(c["verification"]["status"], "agrees")
            self.assertEqual(c["result"]["controlling"][0], "c1")
            self.assertFalse(c["authority"]["enabled"])


class Grammar(unittest.TestCase):
    def codes(self, text, stem="t"):
        return {p["code"] for p in grammar.read(text, stem=stem)[1]}

    def good(self):
        return stack(XY, [("x", "+1"), ("y", "-1")])

    def test_good_is_good(self):
        self.assertEqual(self.codes(self.good()), set())

    def test_refusals(self):
        g = self.good()
        cases = {
            "wrong_type": g.replace('nominal = "6 mm"', "nominal = 6.0"),
            "bare_number": g.replace('nominal = "6 mm"', 'nominal = "6"'),
            "bad_unit": g.replace('nominal = "6 mm"', 'nominal = "6 furlong"'),
            "bad_length": g.replace('nominal = "6 mm"', 'nominal = "6e0 mm"'),
            "zero_coefficient": g.replace('coefficient = "+1"', 'coefficient = "0"'),
            "bad_coefficient": g.replace('coefficient = "+1"', 'coefficient = "1 mm"'),
            "unknown_key": g.replace('title = "x"', 'title = "x"\ncolour = "red"'),
            "band_too_small": g.replace('band = "0.005 mm"', 'band = "0.002 mm"'),
            "schema_mismatch": g.replace("motioncheck.stack/1", "motioncheck.stack/2"),
            "bad_variables": g.replace('variables = "independent"', 'variables = "correlated"'),
            "bad_kind": g.replace('kind = "min"', 'kind = "least"'),
            "empty_range": g.replace('upper = "7 mm"', 'upper = "4 mm"'),
            "nominal_outside": g.replace('nominal = "6 mm"', 'nominal = "8 mm"'),
            "undeclared_dimension": g.replace('dimension = "y"', 'dimension = "z"'),
            "source_conflict": g.replace(SRC, SRC + '\nsource_lower = { kind = "drawing", ref = "a", revision = "1" }', 1),
            "uncertainty_required": g.replace(SRC, 'source = { kind = "measurement", ref = "m", revision = "1" }', 1),
            "uncertainty_forbidden": g.replace(SRC, 'source = { kind = "drawing", ref = "m", revision = "1", '
                                                    'uncertainty = "0.1 mm" }', 1),
            "bad_source_kind": g.replace(SRC, 'source = { kind = "rumour", ref = "m", revision = "1" }', 1),
            "id_mismatch": g,
            "measured_limit": g.replace('source = { kind = "requirement", ref = "spec", revision = "1" }',
                                        'source = { kind = "measurement", ref = "m", revision = "1", uncertainty = '
                                        '"0.01 mm" }'),
            "toml_syntax": g + "\n[[[",
        }
        for code, text in cases.items():
            got = self.codes(text, stem="other" if code == "id_mismatch" else "t")
            self.assertIn(code, got, f"{code}: got {got}")
            c = service.compute(text, stem="other" if code == "id_mismatch" else "t")
            self.assertIsNone(c["result"], code)                 # an invalid file is never evaluated

    def test_unused_dimension_and_missing_revision(self):
        g = stack({**XY, "z": ("1 mm", "1 mm", "1 mm")}, [("x", "+1"), ("y", "-1")])
        self.assertIn("unused_dimension", self.codes(g))
        g = self.good().replace(SRC, 'source = { kind = "drawing", ref = "m" }', 1)
        self.assertIn("missing_key", self.codes(g))
        g = self.good().replace(SRC, 'source = { kind = "assumption", ref = "m" }', 1)
        self.assertEqual(self.codes(g), set())

    def test_measured_constant_refused(self):
        t = stack(XY, [("x", "+1"), ("y", "-1"), ("=", "0.1 mm")]).replace(
            'constant = "0.1 mm"\n' + SRC,
            'constant = "0.1 mm"\nsource = { kind = "measurement", ref = "m", revision = "1", uncertainty = "0.01 mm" }')
        self.assertIn("measured_constant", self.codes(t))

    def test_unicode_digits_refused(self):
        self.assertIn("bad_length", self.codes(self.good().replace('nominal = "6 mm"', 'nominal = "\u0666 mm"')))

    def test_size_limit(self):
        g = self.good() + "#" * (grammar.MAX_BYTES - len(self.good().encode()) + 1)
        self.assertIn("too_large", self.codes(g))


class Verifier(unittest.TestCase):
    def test_injected_disagreements_are_withheld(self):
        text = stack(XY, [("x", "+1"), ("y", "-1")], limit="0.2 mm")
        si, _ = grammar.read(text, stem="t")
        good = solve.evaluate(si)
        for field, bad in (("worst", good["worst"] + F(1, 10**9)), ("margin", good["margin"] + 1),
                           ("outcome", "violates"), ("constant", F(1))):
            p = copy.deepcopy(good)
            p[field] = bad
            self.assertEqual(verify.verify(text, p)["status"], "disagrees", field)
        p = copy.deepcopy(good)
        p["witness"] = {"x": F(7), "y": F(9, 2)}                  # inside the box, not the extremal corner
        self.assertEqual(verify.verify(text, p)["status"], "disagrees")
        with mock.patch.object(solve, "evaluate", lambda si: {**good, "worst": good["worst"] - 1,
                                                                "margin": good["margin"] - 1}):
            c = service.compute(text, stem="t")
        self.assertEqual(c["verification"]["status"], "disagrees")
        self.assertIsNone(c["result"]["outcome"])
        self.assertIsNone(c["result"]["margin"])
        self.assertTrue(c["withheld"].startswith("verifier disagreement"))

    def test_budget(self):
        def many(n):
            dims = {f"d{i}": ("1 mm", "0.9 mm", "1.1 mm") for i in range(n)}
            return stack(dims, [(f"d{i}", "+1") for i in range(n)], limit="0 mm")
        c16 = run(many(16))
        self.assertEqual(c16["verification"]["status"], "agrees")
        self.assertEqual(c16["verification"]["corners"], 1 << 16)
        c17 = run(many(17))
        self.assertEqual(c17["verification"]["status"], "refused")
        self.assertIsNone(c17["result"]["outcome"])
        self.assertIsNotNone(c17["result"]["margin"])             # numbers only (ERRATA N8)


class Authority(unittest.TestCase):
    def policy(self, d):
        tmp = Path(tempfile.mkdtemp()) / "stack_status.json"
        tmp.write_text(json.dumps(d) if not isinstance(d, str) else d)
        return mock.patch.object(service, "POLICY_PATH", tmp)

    def test_shipped_policy_is_disabled(self):
        a = service.authority()
        self.assertFalse(a["enabled"])
        self.assertEqual(a["state"], "DISABLED_PENDING_REVIEW")

    def test_fail_closed(self):
        base = json.loads(service.POLICY_PATH.read_text())
        variants = [
            "{not json",
            {**base, "authority": "enabled"},
            {**base, "authority": "ENABLED"},                                         # no reviewer
            {**base, "authority": "ENABLED", "reviewer": "R", "reviewed_at": "2026-12-19"},   # no / wrong hash
            {**base, "authority": "ENABLED", "reviewer": "R", "reviewed_at": "2026-12-19",
             "calculator_source_sha256": "0" * 64},
            {**base, "authority": "ENABLED", "reviewer": "R", "reviewed_at": "2026-12-19",
             "calculator_source_sha256": service.source_sha256(), "extra": 1},       # unknown key
        ]
        for v in variants:
            with self.policy(v):
                self.assertFalse(service.authority()["enabled"], v)
        ok = {**base, "authority": "ENABLED", "reviewer": "R", "reviewed_at": "2026-12-19",
              "calculator_source_sha256": service.source_sha256()}
        with self.policy(ok):
            self.assertTrue(service.authority()["enabled"])
        with mock.patch.object(service, "POLICY_PATH", Path("/nonexistent/stack_status.json")):
            self.assertFalse(service.authority()["enabled"])


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="stk-"))
        (self.dir / "stacks").mkdir()
        shutil.copy(FL_STACK, self.dir / "stacks")
        self.p = self.dir / "stacks" / FL_STACK.name

    def test_save_roundtrip_history_conflict(self):
        d = service.doc(self.p)
        m = d["model"]
        self.assertEqual(m["dimensions"][4]["name"], "c1")
        m["dimensions"][4]["upper"] = "14.3 mm"
        nd = service.save(self.p, m, base_sha256=d["sha256"])
        self.assertEqual(F(nd["compute"]["result"]["margin"]["exact"]), F(14, 100))
        self.assertEqual(len(list((self.dir / "history").glob("*.stack.toml"))), 1)
        with self.assertRaises(service.StackError) as e:
            service.save(self.p, m, base_sha256=d["sha256"])        # stale base
        self.assertEqual(e.exception.code, "conflict")

    def test_new_list_delete(self):
        d = service.new_stack(self.dir, "lid_gap", "Lid gap")
        self.assertFalse(d["compute"]["valid"])                    # a new stack has no limit or dimension yet
        ids = [s["id"] for s in service.list_stacks(self.dir)["stacks"]]
        self.assertEqual(sorted(ids), ["cover_rib_to_c1_worst_case", "lid_gap"])
        r = service.delete(d["path"])
        self.assertTrue(Path(r["kept_as"]).exists())
        with self.assertRaises(service.StackError):
            service.new_stack(self.dir, "Bad Id", "x")

    def test_records(self):
        r = service.record(self.p)
        self.assertEqual(r["status"]["status"], "matches")
        rec = json.loads(Path(r["record"]).read_text())
        self.assertEqual(rec["schema"], "motioncheck.stack-record/1")
        self.assertEqual(rec["policy"]["state"], "DISABLED_PENDING_REVIEW")
        self.assertIn("engineering verification (authority disabled pending review)", rec["not_claimed"])
        # forged: same input hash, different stored margin -> FOREIGN (P13-E4)
        forged = dict(rec)
        forged["result"] = dict(rec["result"], margin={"exact": "1/20", "decimal": "0.05", "terminating": True},
                                outcome="clears")
        Path(r["record"]).write_text(json.dumps(forged))
        self.assertEqual(service.latest_record(self.p)["status"], "FOREIGN")
        Path(r["record"]).write_text(json.dumps(rec))
        self.assertEqual(service.latest_record(self.p)["status"], "matches")
        # the stack changes -> STALE; another file's record -> FOREIGN
        self.p.write_text(self.p.read_text().replace('upper = "14.5 mm"', 'upper = "14.4 mm"'))
        self.assertEqual(service.latest_record(self.p)["status"], "STALE")
        other = dict(rec)
        other["input"] = dict(rec["input"], path=str(self.dir / "stacks" / "x.stack.toml"))
        Path(r["record"]).write_text(json.dumps(other))
        self.assertEqual(service.latest_record(self.p)["status"], "FOREIGN")

    def test_record_refused_for_invalid(self):
        self.p.write_text(self.p.read_text().replace('band = "0.005 mm"', 'band = "0.001 mm"'))
        with self.assertRaises(service.StackError):
            service.record(self.p)


class ReadOnly(unittest.TestCase):
    def test_examples_are_read_only(self):
        from workbench.server import workspace as W
        self.assertIsNotNone(W.read_only_reason(FL_STACK))
        self.assertIsNotNone(W.read_only_reason(REPO / "examples" / "phase12" / "sensor_pod" / "sensor_pod.toml"))
        self.assertIsNone(W.read_only_reason(Path(tempfile.gettempdir()) / "anything.toml"))

    def test_example_copy_is_writable_and_complete(self):
        from workbench.server import app, workspace as W
        cat = app.examples()
        cp = W.copy_example("field_logger", cat)
        self.assertIsNone(W.read_only_reason(cp["folder"]))
        names = sorted(p.name for p in (Path(cp["folder"]) / "stacks").glob("*.stack.toml"))
        self.assertEqual(names, sorted(p.name for p in STACKS.glob("*.stack.toml")))

    def test_recent_list(self):
        from workbench.server import workspace as W
        p = Path(tempfile.mkdtemp()) / "a.toml"
        p.write_text("")
        W.recent_add(str(p), "project")
        it = W.recent_list()["items"][0]
        self.assertEqual((it["path"], it["exists"]), (str(p), True))
        p.unlink()
        self.assertFalse(W.recent_list()["items"][0]["exists"])
        W.recent_clear(str(p))
        self.assertFalse(any(x["path"] == str(p) for x in W.recent_list()["items"]))


if __name__ == "__main__":
    unittest.main()
