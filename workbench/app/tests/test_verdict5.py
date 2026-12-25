"""Phase-5 verdict layer (phase5/SPEC.md section 1): dependency accounting before filtering, gating (PASS needs
every required dependency resolved, every applicable tolerance applied, a confirmed binding and the required
proof; a verified failure still FAILs), lock schema 2 bindings, the rebind confirmation path, equivalence and fix
credit. Synthetic box fixtures only, generated in a temporary directory."""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build123d as bd  # noqa: E402

from motioncheck import project as P  # noqa: E402
from motioncheck.compare import compare  # noqa: E402
from motioncheck.identity import make_lock, read_lock, resolve_parts, write_lock  # noqa: E402
from motioncheck.project import diff_bindings, load_project, run_project  # noqa: E402

_DIR = None

# mover: 1 mm cube centred at the origin, travelling +X 8 mm; gate: 1 mm cube centred at (4.2, 2, 0): nominal
# gap 1.0 mm, and at y -1.4 the two overlap (The reviewer's P0 fixture, an independent review).
MOVER = (-0.5, -0.5, -0.5, 1, 1, 1)
GATE = (3.7, 1.5, -0.5, 1, 1, 1)
BLOCKER = (3.95, -0.25, -0.25, 0.5, 0.5, 0.5)           # in the path: nominal FAIL
FAR = (20, 20, 20, 1, 2, 3)                              # well away from the path
POST = lambda i: (-3 + 3 * i, 6, -0.5, 0.6, 0.6, 1)      # noqa: E731 - three posts beside the path


def _box(name, x, y, z, dx, dy, dz):
    p = bd.Box(dx, dy, dz, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z)))
    p.label = name
    return p


def scene(name, parts):
    path = os.path.join(_DIR, name + ".step")
    c = bd.Compound(children=[_box(n, *g) for n, g in parts.items()])
    c.label = "scene"
    assert bd.export_step(c, path)
    return path


HEAD = """
[project]
name = "verdict5"
units = "mm"

[inputs]
a = "{step}"

[parts]
{parts}
"""

TRAVEL = """
[[requirement]]
id = "{rid}"
kind = "insertion"
moving = "m"
direction = [1, 0, 0]
travel_mm = {travel}
min_clearance_mm = 0.25
obstacles = {obstacles}
"""


def project(name, step, parts, body):
    path = os.path.join(_DIR, name + ".toml")
    def one(a, s):
        many = isinstance(s, list) or a.endswith("_many")
        return f'{a.removesuffix("_many")} = {{ input = "a", select = {json.dumps(s)}{", many = true" if many else ""} }}'
    pl = "\n".join(one(a, s) for a, s in parts.items())
    with open(path, "w") as fh:
        fh.write(textwrap.dedent(HEAD.format(step=step, parts=pl)) + textwrap.dedent(body))
    return path


def travel(rid="travel", travel=8.0, obstacles='"*"'):
    return TRAVEL.format(rid=rid, travel=travel, obstacles=obstacles)


def gate_shift(y="[-1.4, 0.0]", applies='applies_to = ["travel"]', alias="o", tid="gate_shift"):
    return f"""
[[tolerance]]
id = "{tid}"
kind = "placement"
parts = ["{alias}"]
y_mm = {y}
{applies}
"""


def quiet(_):
    pass


def run(path, inputs=None, **kw):
    return run_project(load_project(path, inputs), progress=quiet, **kw)


def cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = P.main(list(argv))
    return code, buf.getvalue()


def req(res, rid="travel"):
    return next(r for r in res["requirements"] if r["id"] == rid)


def codes(r):
    return [x.get("code") for x in r["reasons"]]


def blocking(r, code=None):
    return [b for b in r["record"]["gate"]["blocking"] if code is None or b["code"] == code]


def setUpModule():
    global _DIR, S
    _DIR = tempfile.mkdtemp(prefix="mc-verdict5-")
    S = {
        "gate": scene("gate", {"mover": MOVER, "gate": GATE}),
        "renamed": scene("renamed", {"mover": MOVER, "gate_v2": GATE}),
        "gate_away": scene("gate_away", {"mover": MOVER, "gate": (3.7, 3.5, -0.5, 1, 1, 1)}),
        "blocked": scene("blocked", {"mover": MOVER, "blocker": BLOCKER, "gate": GATE}),
        "blocked_renamed": scene("blocked_renamed", {"mover": MOVER, "blocker": BLOCKER, "gate_v2": GATE}),
        "dup": scene("dup", {"mover": MOVER, "blocker": BLOCKER, "post": POST(0), "post ": POST(1)}),
        "posts3": scene("posts3", {"mover": MOVER, "post_1": POST(0), "post_2": POST(1), "post_3": POST(2)}),
        "posts2": scene("posts2", {"mover": MOVER, "post_1": POST(0), "post_2": POST(1)}),
        "posts4": scene("posts4", {"mover": MOVER, "post_1": POST(0), "post_2": POST(1), "post_3": POST(2),
                                   "post_4": (6, 6, -0.5, 0.6, 0.6, 1)}),
        "far": scene("far", {"mover": MOVER, "gate": GATE, "elsewhere": FAR}),
    }


def tearDownModule():
    shutil.rmtree(_DIR, ignore_errors=True)


class DependencyAccounting(unittest.TestCase):
    def test_explicit_tolerance_target_missing_is_required_and_blocks_pass(self):
        p = project("p0", S["gate"], {"m": "mover", "o": "gate"}, travel() + gate_shift())
        self.assertEqual(cli("pin", p)[0], 0)
        lock = read_lock(os.path.join(_DIR, "p0.lock.json"))
        self.assertEqual(lock["schema"], 2)
        self.assertEqual(lock["bindings"]["travel"]["tolerances"], [{"id": "gate_shift", "solids": ["@1:gate"]}])
        before = run(p)
        self.assertEqual((req(before)["overall"], before["verdict"]["overall"]), ("FAIL", "FAIL"))
        res = run(p, {"a": S["renamed"]})
        r = req(res)
        self.assertEqual(r["verdict"], "PASS")                         # nominal: the gate is in the wildcard sweep
        self.assertEqual(r["tolerance"]["verdict"], "INCONCLUSIVE")
        self.assertEqual((r["overall"], res["verdict"]["overall"]), ("INCONCLUSIVE", "INCONCLUSIVE"))
        (dm,) = blocking(r, "dependency_missing")
        self.assertEqual((dm["alias"], dm["tolerance"], dm["rule"]), ("o", "gate_shift", "travel"))
        self.assertEqual(dm["candidate_rebind"]["selector"], "gate_v2")
        self.assertTrue(dm["candidate_rebind"]["fingerprint_match"])
        self.assertIn("--confirm", dm["candidate_rebind"]["command"])
        self.assertIn(dm, r["reasons"])
        rec = r["record"]
        self.assertEqual(rec["tolerances"]["not_applied"][0]["reason"], "target_unresolved")
        self.assertEqual(rec["tolerances"]["applicable"], ["gate_shift"])
        dep = next(d for d in rec["dependencies"] if d["alias"] == "o")
        self.assertEqual((dep["required"], dep["status"], dep["roles"]), (True, "missing", ["tolerance:gate_shift"]))
        self.assertEqual(rec["proof"], {"required": "tolerance", "obtained": "nominal_proved", "complete": False})
        kinds = {c["kind"] for c in rec["binding"]["changes"]}
        self.assertEqual(kinds, {"rebound", "narrowed"})              # obstacles rebound; the tolerance narrowed

        # dry run writes nothing; --confirm updates the lock only; the re-check reproduces the FAIL and its pose
        lockfile = os.path.join(_DIR, "p0.lock.json")
        with open(lockfile) as fh:
            before_lock = fh.read()
        self.assertEqual(cli("rebind", p, "o", "--to", "gate_v2", "--input", f"a={S['renamed']}", "--reason", "x")[0], 0)
        with open(lockfile) as fh:
            self.assertEqual(fh.read(), before_lock)
        with open(p) as fh:
            ptext = fh.read()
        self.assertEqual(cli("rebind", p, "o", "--to", "nothing_here", "--input", f"a={S['renamed']}",
                             "--reason", "x")[0], 3)
        self.assertEqual(cli("rebind", p, "o", "--to", "gate_v2", "--input", f"a={S['renamed']}",
                             "--reason", "renamed in CAD", "--confirm")[0], 0)
        with open(p) as fh:
            self.assertEqual(fh.read(), ptext)                         # the project file is never edited
        lock = read_lock(lockfile)
        (rb,) = lock["rebinds"]
        self.assertEqual((rb["id"], rb["alias"], rb["to"]["selector"], rb["fingerprint_match"]),
                         ("rb1", "o", "gate_v2", True))
        self.assertEqual(rb["affected"], {"requirements": ["travel"], "tolerances": ["gate_shift"]})
        after = run(p, {"a": S["renamed"]})
        r2 = req(after)
        self.assertEqual((r2["overall"], r2["tolerance"]["verdict"]), ("FAIL", "FAIL"))
        part = next(x for x in after["parts"] if x["alias"] == "o")
        self.assertEqual(part["binding_source"], "rebind rb1")
        self.assertEqual([x["id"] for x in r2["record"]["binding"]["rebinds"]], ["rb1"])
        w0, w1 = req(before)["tolerance"]["worst_evaluated"], r2["tolerance"]["worst_evaluated"]
        self.assertEqual(w0["scenario"], w1["scenario"])
        self.assertAlmostEqual(w0["margin_mm"], w1["margin_mm"], places=6)
        self.assertAlmostEqual(w0["where"]["at_stroke_mm"], w1["where"]["at_stroke_mm"], places=6)
        # a confirmed rebind between the runs: a reviewed remap, never a verified fix
        res_away = run(p, {"a": S["gate_away"]})                      # rebind selector no longer matches: missing
        self.assertNotEqual(req(res_away)["overall"], "PASS")

    def test_implicit_tolerance_with_wildcard_is_required(self):
        p = project("impl", S["gate"], {"m": "mover", "o": "gate"}, travel() + gate_shift(applies=""))
        r = req(run(p, {"a": S["renamed"]}))
        dep = next(d for d in r["record"]["dependencies"] if d["alias"] == "o")
        self.assertTrue(dep["required"])
        self.assertEqual(r["overall"], "INCONCLUSIVE")
        self.assertEqual(blocking(r)[0]["code"], "dependency_missing")
        self.assertEqual(blocking(r)[0]["blocks"], ["tolerance"])

    def test_implicit_tolerance_with_explicit_aliases_and_no_candidate_is_irrelevant(self):
        p = project("irr", S["far"], {"m": "mover", "o": "gate", "x": "faraway_part"},
                    travel(obstacles='["o"]') + gate_shift(alias="x", tid="x_shift", applies=""))
        res = run(p)
        r = req(res)
        dep = next(d for d in r["record"]["dependencies"] if d["alias"] == "x")
        self.assertFalse(dep["required"])
        self.assertIn("no wildcard role", dep["irrelevant_because"])
        self.assertEqual((r["verdict"], r["overall"]), ("PASS", "PASS"))
        self.assertEqual(r["record"]["tolerances"]["applicable"], [])
        self.assertEqual(r["record"]["gate"]["blocking"], [])
        self.assertEqual(r["record"]["proof"], {"required": "nominal", "obtained": "nominal_proved", "complete": True})

    def test_alias_used_only_by_another_requirement_does_not_affect(self):
        body = travel(obstacles='["o"]') + travel(rid="other", obstacles='["x"]') \
            + gate_shift(alias="x", tid="x_shift", applies='applies_to = ["other"]')
        p = project("other", S["gate"], {"m": "mover", "o": "gate", "x": "not_there"}, body)
        res = run(p)
        r = req(res)
        self.assertEqual(r["overall"], "PASS")
        self.assertNotIn("x", [d["alias"] for d in r["record"]["dependencies"]])
        self.assertEqual(r["record"]["tolerances"]["out_of_scope"][0]["id"], "x_shift")
        o = req(res, "other")
        self.assertEqual((o["overall"], o["reasons"][0]["code"], o["evaluated"]), ("INCONCLUSIVE", "part_missing", False))

    def test_ambiguous_obstacle_with_independent_verified_failure_still_fails(self):
        p = project("amb", S["dup"], {"m": "mover", "b": "blocker", "d": "post*"}, travel(obstacles='["b", "d"]'))
        r = req(run(p))
        self.assertEqual(r["record"]["dependencies"][-1]["status"], "ambiguous")
        self.assertEqual(r["overall"], "FAIL")                         # the blocker pair involves no candidate
        self.assertIs(r["record"]["gate"]["verified_failure"], True)
        self.assertIn("dependency_ambiguous", codes(r))

    def test_ambiguous_obstacle_blocks_pass(self):
        p = project("amb2", S["dup"], {"m": "mover", "d": "post*"}, travel(obstacles='["d"]'))
        r = req(run(p))
        self.assertEqual((r["overall"], r["evaluated"], r["reasons"][0]["code"]), ("INCONCLUSIVE", False, "part_ambiguous"))
        self.assertIn("dependency_ambiguous", codes(r))

    def test_partial_alias_blocks_pass(self):
        p = project("part", S["posts3"], {"m": "mover", "posts": ["post_1", "post_9"]}, travel(obstacles='["posts"]'))
        res = run(p)
        part = next(x for x in res["parts"] if x["alias"] == "posts")
        self.assertEqual((part["status"], part["identity"]), ("matched", "partial"))
        r = req(res)
        self.assertTrue(r["evaluated"])
        self.assertEqual(r["overall"], "INCONCLUSIVE")
        self.assertEqual(blocking(r)[0]["code"], "dependency_partial")

    def test_count_changed_and_narrowed_membership(self):
        p = project("cnt", S["posts3"], {"m": "mover", "posts_many": "post_*"}, travel(obstacles='["posts"]'))
        self.assertEqual(cli("pin", p)[0], 0)
        self.assertEqual(req(run(p))["overall"], "PASS")
        r = req(run(p, {"a": S["posts2"]}))
        self.assertEqual(r["overall"], "INCONCLUSIVE")
        self.assertTrue(r["evaluated"])
        cs = {b["code"] for b in blocking(r)}
        self.assertEqual(cs, {"dependency_count_changed", "binding_narrowed"})
        self.assertIn("part_count_changed", codes(r))

    def test_wildcard_membership_narrowed_vs_grown_against_the_pin(self):
        p = project("memb", S["posts3"], {"m": "mover"}, travel())
        self.assertEqual(cli("pin", p)[0], 0)
        grown = req(run(p, {"a": S["posts4"]}))
        self.assertEqual(grown["overall"], "PASS")                     # a grown membership is checked, never blocks
        self.assertEqual([c["kind"] for c in grown["record"]["binding"]["changes"]], ["grown"])
        narrowed = req(run(p, {"a": S["posts2"]}))
        self.assertEqual(narrowed["overall"], "INCONCLUSIVE")
        (b,) = blocking(narrowed)
        self.assertEqual((b["code"], b["blocks"]), ("binding_narrowed", ["nominal", "tolerance"]))
        self.assertIn("--accept-binding travel", b["next_step"])
        # accepting the binding re-pins it; the requirement then passes on the narrowed membership
        self.assertEqual(cli("rebind", p, "--accept-binding", "travel", "--input", f"a={S['posts2']}",
                             "--reason", "post 3 removed on purpose", "--confirm")[0], 0)
        lock = read_lock(os.path.join(_DIR, "memb.lock.json"))
        self.assertEqual(lock["rebinds"][-1]["accept_binding"], "travel")
        again = req(run(p, {"a": S["posts2"]}))
        self.assertEqual(again["overall"], "PASS")
        self.assertEqual(again["record"]["binding"]["accepted"], [lock["rebinds"][-1]["id"]])


class Gating(unittest.TestCase):
    def test_failure_verified_only_when_unapplied_range_contains_zero(self):
        # the blocker fails nominally; the gate (only in an explicit tolerance) is renamed and unresolved
        zero = project("vz", S["blocked"], {"m": "mover", "o": "gate"}, travel() + gate_shift(y="[-1.4, 0.0]"))
        r = req(run(zero, {"a": S["blocked_renamed"]}))
        self.assertEqual((r["verdict"], r["overall"]), ("FAIL", "FAIL"))
        self.assertIs(r["record"]["gate"]["verified_failure"], True)
        nz = project("vnz", S["blocked"], {"m": "mover", "o": "gate"}, travel() + gate_shift(y="[-1.4, -0.5]"))
        r = req(run(nz, {"a": S["blocked_renamed"]}))
        self.assertEqual((r["verdict"], r["overall"]), ("INCONCLUSIVE", "INCONCLUSIVE"))
        g = r["record"]["gate"]
        self.assertIs(g["verified_failure"], False)
        self.assertIn("nominal", g["unverified_failure"]["aspects"])
        self.assertIn("(c)", g["unverified_failure"]["why"])

    def test_mover_unresolved_is_not_evaluated(self):
        p = project("mov", S["gate"], {"m": "mover_v9", "o": "gate"}, travel())
        r = req(run(p))
        self.assertEqual((r["overall"], r["evaluated"], r["result"]), ("INCONCLUSIVE", False, None))
        self.assertEqual(r["reasons"][0]["code"], "part_missing")
        self.assertEqual(blocking(r)[0]["code"], "dependency_missing")

    def test_no_tolerance_run_is_nominal_only(self):
        p = project("nt", S["gate_away"], {"m": "mover", "o": "gate"}, travel() + gate_shift(y="[-0.2, 0.0]"))
        r = req(run(p, no_tolerance=True))
        self.assertEqual((r["overall"], r["tolerance"]), ("PASS", None))
        self.assertEqual(r["record"]["proof"], {"required": "tolerance", "obtained": "nominal_only", "complete": False})
        r = req(run(p))
        self.assertEqual(r["record"]["proof"]["obtained"], "tolerance_proved")
        self.assertTrue(r["record"]["proof"]["complete"])


class SchemaOneLock(unittest.TestCase):
    def test_schema_1_lock_is_read_and_bindings_count_as_not_pinned(self):
        p = project("s1", S["gate"], {"m": "mover", "o": "gate"}, travel())
        prj = load_project(p)
        from motioncheck.step_loader import load_steps
        asm = load_steps(S["gate"])
        lock = make_lock(asm, resolve_parts(asm, prj.parts, {"a": 1}, None), {"a": S["gate"]})
        self.assertEqual(lock["schema"], 1)
        write_lock(prj.lock_path, lock)
        res = run(p)
        r = req(res)
        self.assertEqual(r["overall"], "PASS")
        self.assertIs(r["record"]["binding"]["pinned"], False)
        self.assertEqual(r["record"]["binding"]["changes"], [])
        self.assertEqual(res["lock"]["schema"], 1)
        self.assertEqual(next(x for x in res["parts"] if x["alias"] == "o")["identity"], "unchanged")


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = project("cmp", S["gate"], {"m": "mover", "o": "gate"}, travel())
        assert cli("pin", cls.p)[0] == 0
        cls.blocked = run(cls.p, {"a": S["blocked"]})                 # FAIL (blocker)
        cls.fixed = run(cls.p, {"a": S["gate"]})                      # PASS

    def no_credit(self, c):
        """No comparison of this version holds one, whatever its status (independent review of rc2, W1)."""
        self.assertEqual((c["summary"]["verified_fixes"], c["summary"]["verified_fix_rows"]), (0, []))
        text = json.dumps(c)
        for word in ('"verified_fix"', '"credited"', '"after_proof"', "confirmed binding", "required proof", '"complete": true'):
            self.assertNotIn(word, text)
        for r in c["requirements"]:
            if "transition" in r:
                self.assertEqual([x["code"] for x in r["transition"]["not_established"]][-2:], ["proof", "cause"])

    def test_restored_geometry_same_rule_counts_and_credits_nothing(self):
        self.assertEqual(req(self.blocked)["overall"], "FAIL")
        c = compare(self.blocked, self.fixed)
        row = next(r for r in c["requirements"] if r["id"] == "travel")
        self.assertEqual((row["transition"]["status"], row["transition"]["counted"]), ("fail_to_pass", True))
        self.assertEqual([x["code"] for x in row["transition"]["not_established"]], ["proof", "cause"])      # pinned, one project, one requirement: that much is recorded
        self.assertEqual((c["same_project"], c["same_requirements"]), (True, True))
        self.assertEqual((c["summary"]["fail_to_pass"], c["summary"]["fail_before_pass_after_count"]), (["travel"], 1))
        self.assertTrue(c["summary"]["headline"].startswith("0 new failure(s), 1 FAIL before and PASS after"))
        self.no_credit(c)

    def test_shorter_travel_on_the_same_broken_geometry_is_requirement_changed(self):
        short = project("cmp_short", S["gate"], {"m": "mover", "o": "gate"}, travel(travel=2.0))
        after = run(short, {"a": S["blocked"]})
        self.assertEqual(req(after)["overall"], "PASS")
        c = compare(self.blocked, after)
        row = next(r for r in c["requirements"] if r["id"] == "travel")
        self.assertTrue(row["semantic_changed"])
        self.assertEqual(row["definition_changes"], [{"field": "travel_mm", "before": 8.0, "after": 2.0}])
        self.assertEqual((row["transition"]["status"], row["transition"]["counted"]), ("requirement_changed", False))
        self.assertIn("travel_mm 8 → 2", row["transition"]["text"])
        self.assertEqual(c["summary"]["unverified_resolutions"][0]["status"], "requirement_changed")
        self.assertIn("1 not counted", c["summary"]["headline"])
        self.assertEqual((c["summary"]["fail_to_pass"], c["summary"]["fail_before_pass_after_count"], c["same_requirements"]), ([], 0, False))
        self.no_credit(c)

    def test_edited_selector_is_requirement_changed(self):
        edited = project("cmp_sel", S["blocked"], {"m": "mover", "o": "gate"}, travel(obstacles='["o"]'))
        before = run(edited)
        self.assertEqual(req(before)["overall"], "PASS")              # only the gate is checked: clear
        both = project("cmp_sel", S["blocked"], {"m": "mover", "o": "blocker"}, travel(obstacles='["o"]'))
        failing = run(both)
        self.assertEqual(req(failing)["overall"], "FAIL")
        back = project("cmp_sel", S["blocked"], {"m": "mover", "o": "gate"}, travel(obstacles='["o"]'))
        c = compare(failing, run(back))
        row = next(r for r in c["requirements"] if r["id"] == "travel")
        self.assertEqual(row["transition"]["status"], "requirement_changed")
        self.no_credit(c)
        self.assertEqual(row["definition_changes"][0]["field"], "selectors")

    def test_equivalence_across_a_renamed_requirement_id(self):
        renamed = project("cmp_id", S["gate"], {"m": "mover", "o": "gate"}, travel(rid="push_travel"))
        after = run(renamed)
        c = compare(self.blocked, after)
        row = next(r for r in c["requirements"] if r["id"] == "push_travel")
        self.assertEqual((row["matched_by"], row["before_id"], row["presence"]), ("equivalence", "travel", "both"))
        # another project file: another project, whatever its text; the same file with another id: the same check
        self.assertEqual((row["transition"]["status"], row["transition"]["counted"], c["same_project"]), ("other_project", False, False))
        self.assertEqual(c["summary"]["fail_before_pass_after_count"], 0)
        after["project"]["file"] = self.blocked["project"]["file"]
        c = compare(self.blocked, after)
        row = next(r for r in c["requirements"] if r["id"] == "push_travel")
        self.assertEqual((row["transition"]["status"], row["transition"]["counted"], row["matched_by"]), ("fail_to_pass", True, "equivalence"))
        self.no_credit(c)

    def test_nominal_only_rerun_is_never_credited(self):
        p = project("cmp_tol", S["gate"], {"m": "mover", "o": "gate"}, travel() + gate_shift())
        before = run(p)
        self.assertEqual(req(before)["overall"], "FAIL")              # tolerance FAIL
        after = run(p, {"a": S["gate_away"]}, no_tolerance=True)
        self.assertEqual(req(after)["overall"], "PASS")
        row = next(r for r in compare(before, after)["requirements"] if r["id"] == "travel")
        self.assertEqual(row["transition"]["status"], "nominal_only")
        self.assertIn("switched off with --no-tolerance", row["transition"]["text"])

    def test_rebind_between_runs_is_a_reviewed_remap(self):
        p = project("cmp_rb", S["blocked"], {"m": "mover", "o": "blocker"}, travel(obstacles='["o"]'))
        self.assertEqual(cli("pin", p)[0], 0)
        before = run(p)
        self.assertEqual(req(before)["overall"], "FAIL")
        self.assertEqual(cli("rebind", p, "o", "--to", "gate", "--reason", "it was the gate", "--confirm")[0], 0)
        mid = req(run(p))                       # P5-E9: the confirmed rebind accounts for the pinned member
        self.assertEqual(mid["overall"], "PASS")
        self.assertEqual(blocking(mid), [])
        rb = [c for c in mid["record"]["binding"]["changes"] if c["kind"] == "rebound"]
        self.assertEqual([(c["via"], c["fingerprint_match"]) for c in rb], [("rebind rb1", False)])
        self.assertNotIn("narrowed", [c["kind"] for c in mid["record"]["binding"]["changes"]])
        self.assertEqual(cli("rebind", p, "--accept-binding", "travel", "--reason", "checked", "--confirm")[0], 0)
        after = run(p)
        self.assertEqual(req(after)["overall"], "PASS")
        row = next(r for r in compare(before, after)["requirements"] if r["id"] == "travel")
        self.assertEqual(row["transition"]["status"], "reviewed_remap")
        self.assertIn("rebind_applied", [c["kind"] for c in row["binding_changes"]])

    def test_fix_conditions_in_order_on_synthetic_results(self):
        a = copy.deepcopy(self.blocked)
        b = copy.deepcopy(self.fixed)
        rb = req(b)
        rb["record"]["gate"]["blocking"] = [{"code": "binding_narrowed", "tolerance": None, "alias": None}]
        self.assertEqual(compare(a, b)["requirements"][0]["transition"]["status"], "binding_changed")
        b = copy.deepcopy(self.fixed)
        req(b)["record"]["proof"] = {"required": "nominal", "obtained": "none", "complete": False}
        self.assertEqual(compare(a, b)["requirements"][0]["transition"]["status"], "proof_incomplete")
        b = copy.deepcopy(self.fixed)
        b["inputs"] = copy.deepcopy(a["inputs"])
        self.assertEqual(compare(a, b)["requirements"][0]["transition"]["status"], "same_geometry")


class OperationContext(unittest.TestCase):
    """A requirement carrying req.context (as procedure.py compiles operations): datums, state, semantic and
    binding extras go into the record and the hashes."""

    def setUp(self):
        from motioncheck.step_loader import load_steps
        p = project("ctx", S["gate"], {"m": "mover", "o": "gate", "x": "not_in_this_file"}, travel())
        self.prj = load_project(p)
        self.asm = load_steps(S["gate"])
        self.matches = resolve_parts(self.asm, self.prj.parts, {"a": 1}, None)
        self.tols = P._resolve_tolerances(self.prj, self.matches)
        self.base = self.prj.requirements[0]

    def req(self, **ctx):
        b = self.base
        c = {"datums": [], "envelopes": [], "state": {"id": "closed", "unresolved": []}, "semantic": None,
             "binding": None}
        c.update(ctx)
        return P.ReqDef(b.id, b.kind, b.raw, b.values, b.aliases, context=c)

    def evaluate(self, r):
        return P.evaluate_requirement(self.prj, r, self.asm, self.matches, self.tols, quiet, False, None)

    def test_unresolved_datum_stops_before_geometry(self):
        dm = {"id": "ax", "kind": "axis", "source": "measured", "status": "missing", "message": "no face qualifies"}
        out = self.evaluate(self.req(datums=[dm]))
        self.assertEqual((out["evaluated"], out["overall"]), (False, "INCONCLUSIVE"))
        self.assertTrue(P.GATES_UNRESOLVED_DATUMS)
        (b,) = blocking(out)
        self.assertEqual((b["code"], b["datum"], b["rule"]), ("datum_unresolved", "ax", "travel"))
        self.assertEqual(out["record"]["frame"]["datums"], [dm])
        self.assertEqual(out["record"]["frame"]["state"]["id"], "closed")

    def test_state_chain_alias_unresolved_blocks_pass(self):
        u = {"state": "closed", "alias": "x", "status": "missing", "identity": "not_pinned"}
        out = self.evaluate(self.req(state={"id": "closed", "unresolved": [u]}))
        self.assertTrue(out["evaluated"])
        self.assertEqual(out["overall"], "INCONCLUSIVE")
        (b,) = blocking(out, "dependency_missing")
        self.assertEqual((b["alias"], b["state"], b["blocks"]), ("x", "closed", ["nominal", "tolerance"]))

    def test_context_semantic_and_binding_fold_into_the_hashes(self):
        a = self.evaluate(self.req(semantic={"op": "lift", "to_mm": 25.0}, binding={"tip_mm": [0, 0, 0]}))
        b = self.evaluate(self.req(semantic={"op": "lift", "to_mm": 25.0}, binding={"tip_mm": [0, 0, 0.5]}))
        c = self.evaluate(self.req(semantic={"op": "lift", "to_mm": 20.0}, binding={"tip_mm": [0, 0, 0]}))
        self.assertEqual(a["semantic_sha256"], b["semantic_sha256"])
        self.assertNotEqual(a["binding_sha256"], b["binding_sha256"])
        self.assertNotEqual(a["semantic_sha256"], c["semantic_sha256"])
        self.assertEqual(a["record"]["semantic_sha256"], a["semantic_sha256"])

    def test_unevaluated_requirement_hook(self):
        out = P.unevaluated_requirement(self.prj, self.req(), self.asm, self.matches, self.tols,
                                        [{"code": "part_not_in_state", "message": "m is not present in state closed"}])
        self.assertEqual((out["evaluated"], out["overall"], out["reasons"][0]["code"]),
                         (False, "INCONCLUSIVE", "part_not_in_state"))
        self.assertFalse(out["record"]["gate"]["pass_allowed"])
        self.assertEqual(out["record"]["gate"]["blocking"][0]["rule"], "travel")
        self.assertTrue(out["semantic_sha256"])


class Bindings(unittest.TestCase):
    def test_diff_bindings_kinds(self):
        fp = lambda c: {"solids": 1, "volume_mm3": 1.0, "extents_mm": [1, 1, 1], "centroid_mm": c}  # noqa: E731
        pinned = {"roles": {"obstacles": [{"key": "@1:a", "fingerprint": fp([0, 0, 0])},
                                          {"key": "@1:b", "fingerprint": fp([5, 0, 0])},
                                          {"key": "@1:c", "fingerprint": fp([9, 0, 0])}]},
                  "tolerances": [{"id": "t", "solids": ["@1:b"]}], "datums": [{"id": "d", "point_mm": [0, 0, 0]}]}
        current = {"roles": {"obstacles": [{"key": "@1:a", "fingerprint": fp([0, 0, 0.5])},
                                           {"key": "@1:b2", "fingerprint": fp([5, 0, 0])},
                                           {"key": "@1:e", "fingerprint": fp([30, 0, 0])}]},
                   "tolerances": [{"id": "t", "solids": ["@1:b2"]}], "datums": [{"id": "d", "point_mm": [0, 0, 0.001]}]}
        kinds = sorted(c["kind"] for c in diff_bindings(pinned, current))
        self.assertEqual(kinds, ["changed", "datum_moved", "grown", "narrowed", "rebound"])
        self.assertEqual(diff_bindings(pinned, pinned), [])


if __name__ == "__main__":
    unittest.main()
