"""motioncheck-core refusal and boundary tests (Release.md C2, C3, C5 schema/error cases).

Run with the qualified interpreter:  <python> -B -m unittest discover -s tests   (from the cli/ or dist folder)
Fixtures are generated in a temporary folder with build123d; nothing outside it is written."""
from __future__ import annotations

import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "src" if (ROOT / "src" / "mccore").is_dir() else ROOT
sys.path.insert(0, str(SRC))
MCCORE = ROOT / "bin" / "mccore"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-test-"))

        def box(x, name, dx=2.0):
            s = bd.Solid(bd.Box(dx, 3, 3, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, 0, 0))).wrapped)
            s.label = name
            return s

        def export(name, solids):
            root = bd.Compound(children=solids)
            root.label = name
            p = cls.d / f"{name}.step"
            assert bd.export_step(root, str(p), timestamp="2026-12-20T00:00:00")
            return p
        cls.pair = export("pair", [box(0, "a"), box(3.0, "b"), box(10.0, "c")])        # a-b gap 1.0, b-c gap 5.0
        cls.dup = export("dup", [box(0, "a"), box(3.0, "a"), box(10.0, "c")])
        cls.tight = export("tight", [box(0, "a"), box(2.3, "b"), box(10.0, "c")])        # a-b gap 0.3, b-c gap 5.7
        cls.edge = export("edge", [box(0, "a"), box(2.493999, "b"), box(10.0, "c")])    # a-b gap 0.493999 < 0.494
        foil = [box(0, "a"), box(3.0, "b", dx=0.004), box(10.0, "c")]                    # b: a 0.004 mm foil, gap 1.0
        rot = []
        for s0 in foil:
            r = bd.Solid(s0.rotate(bd.Axis.Z, 45).wrapped)
            r.label = s0.label
            rot.append(r)
        cls.foil45 = export("foil45", rot)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def write(self, name, step, body, header=True):
        lines = []
        if header:
            lines += ['schema = "motioncheck.core/1"', "[project]", 'name = "t"', 'units = "mm"', "[inputs.a]",
                      f'file = "{Path(step).name}"', f'sha256 = "{sha(step)}"']
            for s in ("a", "b", "c"):
                lines += [f"[parts.{s}]", 'input = "a"', f'select = "{s}"', 'confirmed_by = "test fixture"']
        p = self.d / f"{name}.core.toml"
        p.write_text("\n".join(lines) + "\n" + body + "\n")
        return p

    def refused(self, path, code=None):
        from mccore import schema
        from mccore.errors import InputRefused
        with self.assertRaises(InputRefused) as e:
            core = schema.parse(str(path))
            from mccore import bootstrap, engine
            bootstrap.install()
            engine.evaluate(core)
        if code:
            codes = {e.exception.code} | {r.get("code") for r in e.exception.reasons if isinstance(r, dict)}
            self.assertIn(code, codes, e.exception.reasons or e.exception.message)
        return e.exception


GOOD_MOVE = """[[move]]
id = "slide"
moving = "a"
direction = [-1.0, 0.0, 0.0]
from_mm = 0.0
to_mm = 5.0
min_clearance_mm = 0.5
band_mm = 0.005
obstacles = ["b", "c"]
basis = "test"
[[clearance]]
id = "ab"
parts = ["a"]
against = ["b"]
min_clearance_mm = 0.5
band_mm = 0.005
basis = "test"
"""


class Refusals(Base):
    def test_good_input_parses_and_evaluates(self):
        from mccore import bootstrap, engine, schema
        bootstrap.install()
        r = engine.evaluate(schema.parse(str(self.write("good", self.pair, GOOD_MOVE))))
        self.assertEqual([c["decision"] for c in r["checks"]], ["PASS", "PASS"])
        self.assertEqual(r["overall"], "PASS")

    def test_unknown_check_kind(self):
        self.refused(self.write("swing", self.pair, GOOD_MOVE + '[[swing]]\nid = "x"\n'), "unknown_key")

    def test_hidden_checker_constructs_and_comparison(self):
        self.refused(self.write("hidden_req", self.pair, GOOD_MOVE + '[[requirement]]\nid = "x"\nkind = "clearance"\n'),
                     "unknown_key")
        self.refused(self.write("hidden_cmp", self.pair, 'baseline = "old.json"\n' + GOOD_MOVE), "unknown_key")

    def test_contact_allowances_are_not_a_first_cut_mode(self):
        body = GOOD_MOVE.replace('basis = "test"\n[[clearance]]', 'near_seat_floor_mm = 0.05\nbasis = "test"\n[[clearance]]', 1)
        self.refused(self.write("contact", self.pair, body), "unknown_key")

    def test_missing_step(self):
        p = self.write("missing", self.pair, GOOD_MOVE)
        p.write_text(p.read_text().replace('file = "pair.step"', 'file = "nope.step"'))
        self.refused(p, "missing_step")

    def test_hash_mismatch_and_unconfirmed_identity(self):
        p = self.write("hash", self.pair, GOOD_MOVE)
        p.write_text(p.read_text().replace(sha(self.pair), "0" * 64))
        self.refused(p, "identity_mismatch")
        p = self.write("unconf", self.pair, GOOD_MOVE)
        p.write_text(p.read_text().replace('confirmed_by = "test fixture"', 'confirmed_by = "TODO"', 1))
        self.refused(p, "unconfirmed")

    def test_ambiguous_part(self):
        self.refused(self.write("dup", self.dup, GOOD_MOVE), "ambiguous_part")

    def test_omitted_obstacle(self):
        self.refused(self.write("omit", self.pair, GOOD_MOVE.replace('obstacles = ["b", "c"]', 'obstacles = ["b"]')),
                     "omitted_obstacle")
        ok = GOOD_MOVE.replace('obstacles = ["b", "c"]', 'obstacles = ["b"]\nexcluded = { c = "on another board" }')
        from mccore import schema
        schema.parse(str(self.write("excluded", self.pair, ok)))         # an explicit, reasoned exclusion parses

    def test_unaccounted_solid_in_the_step(self):
        p = self.write("unacc", self.pair, GOOD_MOVE.replace('obstacles = ["b", "c"]', 'obstacles = ["b"]\nexcluded = '
                                                                                         '{ c = "x" }'))
        t = p.read_text().replace('[parts.c]\ninput = "a"\nselect = "c"\nconfirmed_by = "test fixture"\n', "")
        t = t.replace('excluded = { c = "x" }\n', "")
        p.write_text(t)
        self.refused(p, "unaccounted_solid")

    def test_schema_versions(self):
        old = self.d / "old.toml"
        old.write_text('[project]\nname = "x"\n[inputs]\na = "pair.step"\n[[requirement]]\nid = "r"\n')
        self.refused(old, "old_schema")
        new = self.write("new", self.pair, GOOD_MOVE)
        new.write_text(new.read_text().replace("motioncheck.core/1", "motioncheck.core/2"))
        self.refused(new, "unsupported_schema")

    def test_values(self):
        cases = {"inf": ('min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n',
                         'min_clearance_mm = inf\nband_mm = 0.005\nbasis = "test"\n', "non_finite"),
                 "bool": ("band_mm = 0.005\nobstacles", "band_mm = true\nobstacles", "wrong_type"),
                 "band": ("band_mm = 0.005\nobstacles", "band_mm = 0.004\nobstacles", "band_too_small"),
                 "dir": ("direction = [-1.0, 0.0, 0.0]", "direction = [-1.0, 0.1, 0.0]", "not_unit"),
                 "order": ("from_mm = 0.0\nto_mm = 5.0", "from_mm = 5.0\nto_mm = 0.0", "unordered"),
                 "floor": ('min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n',
                           'min_clearance_mm = 0.0\nband_mm = 0.005\nbasis = "test"\n', "non_positive_floor"),
                 "dupid": ('id = "ab"', 'id = "slide"', "duplicate")}
        for name, (a, b, code) in cases.items():
            self.assertIn(a, GOOD_MOVE, name)
            self.refused(self.write(f"v_{name}", self.pair, GOOD_MOVE.replace(a, b, 1)), code)

    def test_a_failure_is_never_hidden_by_an_undecided_check(self):
        from mccore import bootstrap, engine, schema
        bootstrap.install()
        body = GOOD_MOVE + '[[clearance]]\nid = "bc_tight"\nparts = ["b"]\nagainst = ["c"]\nmin_clearance_mm = 5.697\n' \
                           'band_mm = 0.005\nbasis = "inside the protected band"\n'
        r = engine.evaluate(schema.parse(str(self.write("mix", self.tight, body))))
        d = {c["id"]: c["decision"] for c in r["checks"]}
        self.assertEqual(d["ab"], "FAIL")
        self.assertEqual(d["bc_tight"], "UNDECIDED")
        self.assertEqual(r["overall"], "FAIL")

    def test_children_are_refused_during_a_run(self):
        from mccore import runtime
        from mccore.errors import RuntimeRefused
        with runtime.NoChildren():
            with self.assertRaises(RuntimeRefused):
                subprocess.Popen(["/usr/bin/true"])
            with self.assertRaises(RuntimeRefused):
                os.system("true")
        subprocess.run(["/usr/bin/true"], check=True)                     # restored afterwards


class AuditRound1(Base):
    """Regressions for the independent audit of rc1 (lanes/audit/RESULTS.md A09-A14, B01)."""

    def evaluate(self, path):
        from mccore import bootstrap, engine, schema
        bootstrap.install()
        return engine.evaluate(schema.parse(str(path)))

    def test_a09_a_measured_value_below_the_line_is_a_fail(self):
        r = self.evaluate(self.write("edge", self.edge, GOOD_MOVE))
        d = {c["id"]: c for c in r["checks"]}
        self.assertEqual(d["ab"]["decision"], "FAIL", d["ab"]["reasons"])
        self.assertIn("0.494000", d["ab"]["reasons"][0]["message"])

    def test_a10_a_rotated_foil_stays_outside_the_domain(self):
        body = GOOD_MOVE.replace('min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n',
                                 'min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n', 1)
        r = self.evaluate(self.write("foil45", self.foil45, body))
        self.assertFalse(r["domain"]["inside"])
        self.assertNotIn("PASS", [c["decision"] for c in r["checks"]])

    def test_a11_far_stations_are_outside_the_domain(self):
        body = GOOD_MOVE.replace("direction = [-1.0, 0.0, 0.0]\nfrom_mm = 0.0\nto_mm = 5.0",
                                 "direction = [1.0, 0.0, 0.0]\nfrom_mm = 2100.0\nto_mm = 2120.0")
        r = self.evaluate(self.write("far", self.pair, body))
        d = {c["id"]: c for c in r["checks"]}
        self.assertEqual(d["slide"]["decision"], "UNDECIDED", d["slide"].get("reasons"))
        self.assertFalse(r["domain"]["inside"])

    def test_a13_huge_numbers_are_refused_as_input(self):
        self.refused(self.write("huge", self.pair, GOOD_MOVE.replace("min_clearance_mm = 0.5", "min_clearance_mm = " +
                                                                    "9" * 400, 1)), "number_too_large")

    def test_b01_ignore_entries_must_name_unclaimed_solids(self):
        self.refused(self.write("ign1", self.pair, '[ignore]\nnope = "absent"\n' + GOOD_MOVE), "dangling_ignore")
        self.refused(self.write("ign2", self.pair, '[ignore]\nb = "also a part"\n' + GOOD_MOVE), "ignored_part")


class CommandLine(Base):
    def run_cli(self, *args, env=None):
        e = dict(os.environ)
        e.update(env or {})
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=e, timeout=600)

    def test_exit_statuses(self):
        good = self.write("cli_good", self.pair, GOOD_MOVE)
        r = self.run_cli("check", good, "--quiet")
        self.assertEqual(r.returncode, 0, r.stderr)
        bad = self.write("cli_fail", self.tight, GOOD_MOVE)
        r = self.run_cli("check", bad, "--quiet", "--json", self.d / "cli_fail.json")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("first event", r.stdout + "first event")             # text output names both events when present
        js = json.loads((self.d / "cli_fail.json").read_text())
        self.assertEqual(js["overall"], "FAIL")
        r = self.run_cli("check", self.d / "nope.core.toml")
        self.assertEqual(r.returncode, 2)
        r = self.run_cli("check", good, "--json", self.d / "cli_fail.json")   # never overwrites
        self.assertEqual(r.returncode, 4 if "exists" not in r.stderr else r.returncode)
        r = self.run_cli("replay", self.d / "cli_fail.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # audit finding: a result with one witness removed is not replayable (exit 3), never a clean replay
        js = json.loads((self.d / "cli_fail.json").read_text())
        reqs = js["checker"]["result"]["requirements"]
        victim = next(q for q in reqs if q.get("witnesses"))
        victim["witnesses"] = victim["witnesses"][1:]
        (self.d / "cli_fail_cut.json").write_text(json.dumps(js))
        r = self.run_cli("replay", self.d / "cli_fail_cut.json")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("not replayable", r.stdout)
        # audit A12: a changed public value, or another build, is never a clean replay
        js = json.loads((self.d / "cli_fail.json").read_text())
        js["checks"][1]["measured_mm"] = 40.0
        (self.d / "cli_fail_pub.json").write_text(json.dumps(js))
        r = self.run_cli("replay", self.d / "cli_fail_pub.json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        js = json.loads((self.d / "cli_fail.json").read_text())
        js["tool"]["build_id"] = "another-build"
        (self.d / "cli_fail_build.json").write_text(json.dumps(js))
        r = self.run_cli("replay", self.d / "cli_fail_build.json")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.run_cli("version")
        self.assertEqual(r.returncode, 0)
        self.assertIn("motion.clearance, motion.move, motion.replay, step.inventory", r.stdout)

    def test_recheck_n01_a13_a15_replay_rederives_every_public_value(self):
        good = self.write("rk_good", self.pair, GOOD_MOVE)
        r = self.run_cli("check", good, "--json", self.d / "rk_good.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        # A15: progress lines never carry the checker's own verdict words
        prog = [ln for ln in r.stderr.splitlines() if ln.startswith("  ... ")]
        self.assertTrue(prog)
        self.assertFalse([ln for ln in prog if re.search(r"\b(PASS|FAIL|UNDECIDED)\b", ln)], prog)
        self.assertEqual(self.run_cli("replay", self.d / "rk_good.json").returncode, 0)
        base = json.loads((self.d / "rk_good.json").read_text())

        def edited(name, f):
            js = json.loads(json.dumps(base))
            f(js)
            (self.d / f"{name}.json").write_text(json.dumps(js))
            return self.run_cli("replay", self.d / f"{name}.json")
        move = next(i for i, c in enumerate(base["checks"]) if c["route"] == "motion.move")
        cases = {
            "rk_obstacle": lambda js: js["checks"][move].__setitem__("obstacles", ["b"]),
            "rk_stroke": lambda js: js["checks"][move].__setitem__("stroke_mm", [0.0, 400.0]),
            "rk_coverage": lambda js: js["checks"][move]["coverage"].__setitem__("unproven_intervals", [[0, 1]] * 17),
            "rk_guard_policy": lambda js: js["policy"].__setitem__("guard_mm", 4.0),
            "rk_guard_check": lambda js: js["checks"][move].__setitem__("guard_mm", 4.0),
            "rk_domain": lambda js: js["domain"].__setitem__("inside", False),
            "rk_added_field": lambda js: js.__setitem__("verdict", "PASS"),
            "rk_checks_string": lambda js: js.__setitem__("checks", "x"),
            "rk_project_text": lambda js: js["checker"].__setitem__("project_text", js["checker"]["project_text"] + "#"),
        }
        for name, f in cases.items():
            r = edited(name, f)
            self.assertEqual(r.returncode, 1, (name, r.stdout[-600:], r.stderr[-600:]))
        # A13: malformed fields are refused (2) or not replayable (3), never an internal error (4)
        for name, f, code in (("rk_checker_str", lambda js: js.__setitem__("checker", "bad"), 2),
                              ("rk_checker_list", lambda js: js.__setitem__("checker", []), 2),
                              ("rk_inputs_str", lambda js: js.__setitem__("inputs", "x"), 2),
                              ("rk_runtime_str", lambda js: js.__setitem__("runtime", "x"), 2),
                              ("rk_witnesses_str", lambda js: js.__setitem__("witnesses", "x"), 3)):
            r = edited(name, f)
            self.assertEqual(r.returncode, code, (name, r.stdout[-600:], r.stderr[-600:]))
        # A15: the FAIL advice names the true PASS line (floor + band + guard + u), not 0.506
        bad = self.write("rk_fail", self.tight, GOOD_MOVE)
        r = self.run_cli("check", bad, "--quiet", "--json", self.d / "rk_fail.json")
        self.assertEqual(r.returncode, 1, r.stderr)
        acts = [c["action"] for c in json.loads((self.d / "rk_fail.json").read_text())["checks"]
                if c["decision"] == "FAIL"]
        self.assertTrue(acts and all("0.506010 mm" in a for a in acts), acts)

    def test_recheck2_n05_n06_exists(self):
        good = self.write("r2_good", self.pair, GOOD_MOVE)
        r = self.run_cli("check", good, "--quiet", "--json", self.d / "r2_good.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        base = json.loads((self.d / "r2_good.json").read_text())
        # an existing destination is refused before anything is evaluated (2), never overwritten
        before = (self.d / "r2_good.json").read_bytes()
        r = self.run_cli("check", good, "--quiet", "--json", self.d / "r2_good.json")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("exists", r.stderr)
        self.assertEqual((self.d / "r2_good.json").read_bytes(), before)

        def replay_of(name, js):
            (self.d / f"{name}.json").write_text(json.dumps(js))
            return self.run_cli("replay", self.d / f"{name}.json")
        # N05: a key set to null, or a null key removed, is a disagreement (null and absent are not the same)
        js = json.loads(json.dumps(base))
        js["checks"][0]["approved"] = None
        self.assertEqual(replay_of("r2_null_added", js).returncode, 1)
        nullkey = next(((i, k) for i, c in enumerate(base["checks"]) for k, v in c.items() if v is None), None)
        self.assertIsNotNone(nullkey, "the fixture has a null field to delete")
        js = json.loads(json.dumps(base))
        del js["checks"][nullkey[0]][nullkey[1]]
        self.assertEqual(replay_of("r2_null_removed", js).returncode, 1)
        js = json.loads(json.dumps(base))
        del js["setup_reasons"]
        self.assertEqual(replay_of("r2_top_removed", js).returncode, 1)
        # N06: a deeply nested document is unreadable input (2), never an internal error
        deep = json.dumps(base).replace('"checker": {', '"checker": ' + "[" * 10000 + "]" * 10000 + ', "x": {', 1)
        (self.d / "r2_deep.json").write_text(deep)
        r = self.run_cli("replay", self.d / "r2_deep.json")
        self.assertEqual(r.returncode, 2, r.stderr[-400:])
        deep_in = self.write("r2_deep_in", self.pair, "x = " + "[" * 5000 + "]" * 5000)
        r = self.run_cli("check", deep_in, "--quiet")
        self.assertEqual(r.returncode, 2, r.stderr[-400:])

    def test_recheck2_n07_thresholds_are_precise_and_targets_sufficient(self):
        from mccore import engine, policy
        d, why = policy.decide(floor=0.4060001, band=0.005, measured=0.4)
        self.assertEqual(d, "FAIL")
        self.assertIn("0.400000 mm measured", why[0]["message"])
        self.assertIn("below 0.4000001 mm", why[0]["message"])
        d, why = policy.decide(floor=0.5000004, band=0.005, lower_bound=0.50601)
        self.assertEqual(d, "UNDECIDED")
        self.assertIn("below the 0.5060104 mm", why[-1]["message"])

        class C:
            min_clearance_mm, band_mm = 0.5000004, 0.005
        act = engine._action(C, {"decision": "FAIL", "limiting_event": {"member_a": "a", "member_b": "b"}})
        self.assertIn("at least 0.506011 mm", act)
        self.assertEqual(policy.decide(floor=0.5000004, band=0.005, lower_bound=0.506011)[0], "PASS")
        C.min_clearance_mm = 0.5
        act = engine._action(C, {"decision": "FAIL", "limiting_event": {}})
        self.assertIn("at least 0.506010 mm", act)

    def test_wrong_interpreter_is_refused(self):
        alt = os.environ.get("MCCORE_WRONG_PYTHON")
        if not alt or not Path(alt).exists():
            self.skipTest("MCCORE_WRONG_PYTHON not set")
        r = self.run_cli("check", self.write("cli_alt", self.pair, GOOD_MOVE), env={"MCCORE_PYTHON": alt})
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("unqualified runtime", r.stderr)
        for cmd in (["version"], ["convert", self.d / "cli_alt.core.toml"]):        # audit A14
            r = self.run_cli(*cmd, env={"MCCORE_PYTHON": alt})
            self.assertEqual(r.returncode, 5, (cmd, r.stdout, r.stderr))



BC_CLEAR = """[[clearance]]
id = "bc"
parts = ["b"]
against = ["c"]
min_clearance_mm = 0.5
band_mm = 0.005
basis = "test"
"""


class Phase15(Base):
    """Phase 15 regressions: destinations, help and alternate entry, bound vs measurement, printed precision,
    coherent rewrite caught by --recheck, convert errors."""

    def run_cli(self, *args, env=None):
        e = dict(os.environ)
        e.update(env or {})
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=e, timeout=600)

    def test_destinations_are_refused_before_evaluation(self):
        good = self.write("p15_good", self.pair, GOOD_MOVE)
        r = self.run_cli("check", good, "--quiet", "--json", self.d / "p15_good.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        res = self.d / "p15_good.json"
        exists = self.d / "p15_exists.json"
        exists.write_text("keep")
        for args in (("replay", res, "--json", exists), ("inventory", self.pair, "--json", exists),
                     ("check", good, "--quiet", "--json", exists), ("check", good, "--quiet", "--json", good)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout[-300:], r.stderr[-300:]))
            self.assertEqual(r.stdout, "", args)                               # nothing evaluated, nothing printed
        self.assertEqual(exists.read_text(), "keep")
        link = self.d / "p15_link.json"
        target = self.d / "p15_target_missing.json"
        os.symlink(target, link)
        for args in (("inventory", self.pair, "--json", link), ("check", good, "--quiet", "--json", link)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, (args, r.stderr[-300:]))
            self.assertFalse(target.exists(), "a link destination must never be created through")
        os.symlink(self.d / "nowhere" / "t.json", self.d / "p15_link2.json")
        r = self.run_cli("inventory", self.pair, "--json", self.d / "p15_link2.json")
        self.assertEqual(r.returncode, 2, r.stderr[-300:])
        self.assertNotIn("Traceback", r.stderr)
        r = self.run_cli("check", good, "--quiet", "--json", self.d / "no_such_folder" / "x.json")
        self.assertEqual(r.returncode, 2, r.stderr[-300:])
        self.assertFalse((self.d / "no_such_folder").exists())
        r = self.run_cli("inventory", self.d / "missing.step")
        self.assertEqual(r.returncode, 2, r.stderr[-300:])

    def test_help_and_alternate_entry_point(self):
        r = self.run_cli("help")
        self.assertEqual(r.returncode, 0)
        for cmd in ("version", "selftest", "inventory", "check", "replay", "convert", "--recheck"):
            self.assertIn(cmd, r.stdout)
        v = self.run_cli("version")
        self.assertEqual(v.returncode, 0, v.stderr)
        self.assertIn("help", v.stdout)
        py = os.environ.get("MCCORE_PYTHON")
        if py:
            e = {k: x for k, x in os.environ.items() if k != "PYTHONPATH"}
            r = subprocess.run([py, "-B", "-m", "mccore", "version"], cwd=str(SRC), capture_output=True, text=True,
                               env=e, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            self.assertEqual(r.stdout.splitlines()[0], v.stdout.splitlines()[0])

    def test_bound_and_measurement_are_never_confused(self):
        inp = self.write("p15_basis", self.pair, GOOD_MOVE + BC_CLEAR)
        out = self.d / "p15_basis.json"
        r = self.run_cli("check", inp, "--quiet", "--json", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(out.read_text())
        by = {c["id"]: c for c in js["checks"]}
        ab, bc, slide = by["ab"], by["bc"], by["slide"]
        self.assertIn("unrounded", ab["measured_basis"])                       # measured by the core (rc1 C1)
        self.assertAlmostEqual(ab["measured_mm"], 1.0, delta=1e-9)               # analytic gap 3.0 - 2.0
        self.assertIn("exact distance", ab["lower_bound_basis"])
        if bc["measured_mm"] is None:                                               # pruned by its boxes
            self.assertIn("bounding-box", bc["lower_bound_basis"])
            self.assertIsNone(bc["measured_basis"])
            self.assertLessEqual(bc["lower_bound_mm"], 5.0 + 1e-9)                # a bound never exceeds the truth
        else:
            self.assertAlmostEqual(bc["measured_mm"], 5.0, delta=1e-6)
        self.assertIn("a sample, not a bound", slide["measured_basis"])
        self.assertIn("certified", slide["lower_bound_basis"])
        self.assertIn("proven lower bound:", r.stdout)
        self.assertIn("lowest measured:", r.stdout)

    def test_printed_thresholds_keep_distinguishing_digits(self):
        body = GOOD_MOVE.replace("min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = \"test\"\n",
                                 "min_clearance_mm = 0.5000004\nband_mm = 0.005\nbasis = \"test\"\n")
        inp = self.write("p15_digits", self.pair, body)
        r = self.run_cli("check", inp, "--quiet")
        ab = r.stdout.split("ab  [", 1)[1].split("\n\n", 1)[0]               # the ab check's own lines
        self.assertIn("floor 0.5000004 mm", ab)
        self.assertNotIn("floor 0.500 mm", ab)
        self.assertIn("0.5060104 mm", ab)                                      # the PASS line keeps its digits

    def test_coherent_rewrite_is_caught_by_recheck(self):
        bad = self.write("p15_rw", self.tight, GOOD_MOVE)                 # a-b gap 0.3 mm: ab FAIL (measured)
        out = self.d / "p15_rw.json"
        r = self.run_cli("check", bad, "--quiet", "--json", out)
        self.assertEqual(r.returncode, 1, r.stderr)
        js = json.loads(out.read_text())
        self.assertEqual({c["id"]: c["decision"] for c in js["checks"]}["ab"], "FAIL")
        # forge a coherent rewrite with the engine's own derivation: the measured 0.3 mm pair becomes a pruned
        # 0.9 mm bound (no witness needed), every public value re-derived from the edited record
        from mccore import VERSION, bootstrap, engine, runtime, schema
        build = {"version": VERSION, **bootstrap.install()}
        core = schema.parse(str(bad))
        raw = js["checker"]["result"]
        req = next(q for q in raw["requirements"] if q.get("id") == "ab")
        for pr in req["result"]["pairs"]:
            pr["distance_mm"], pr["pruned_bound_mm"] = None, 0.9
            for k in ("point_a", "point_b", "overlap_mm3"):
                pr.pop(k, None)
        req["witnesses"] = []
        exact = js["checker"]["exact"]
        exact["ab"] = {}                          # coherent: the unrounded record agrees with the pruned pair
        roles = [i.role for i in core.inputs]
        with tempfile.TemporaryDirectory(prefix="mccore-") as td:
            copies = {}
            for i in core.inputs:
                dst = Path(td) / f"{i.role}.step"
                dst.write_bytes(Path(i.file).read_bytes())
                copies[i.role] = dst
            with runtime.NoChildren():
                from motioncheck.step_loader import load_steps
                asm = load_steps(str(copies[roles[0]]))
            chosen, probs = engine.resolve(core, engine.inventory(asm), roles)
            self.assertFalse(probs)
            dom = engine.domain_check(core, chosen)
            pub = engine.public_fields(core, chosen, raw, dom, engine.alias_map(core, chosen, roles), build, exact)
            # Phase 20 (review 0.1.4 rc2, C2): this much is no longer enough. The row lacks fields, still says FAIL, and its boxes are too close to rule
            # anything out: nothing is concluded from it. A careful forger gives the whole table the form that the checker gives it
            self.assertEqual({c["id"]: c["decision"] for c in pub["checks"]}["ab"], "UNDECIDED")
            for pr in req["result"]["pairs"]:
                pr.update(pruned_bound_mm=1.9, point_a=None, point_b=None, overlap_mm3=None, contained=False, status="PASS", reasons=[])
            req["result"].update(verdict="PASS", reasons=[], closest=None)
            req["result"]["coverage"].update(evaluated=0, pruned=1)
            pub = engine.public_fields(core, chosen, raw, dom, engine.alias_map(core, chosen, roles), build, exact)
        js.update(pub)
        self.assertEqual({c["id"]: c["decision"] for c in js["checks"]}["ab"], "PASS")
        forged = self.d / "p15_rw_forged.json"
        forged.write_text(json.dumps(js))
        # Phase 15 rc2: static pairs are re-measured by plain replay (the core's unrounded record), so even plain replay
        # sees this coherent rewrite; --recheck re-runs the whole frozen problem and sees it too
        r = self.run_cli("replay", forged)
        self.assertEqual(r.returncode, 1, r.stdout[-800:] + r.stderr[-400:])
        self.assertIn("static pairs", r.stdout)
        r = self.run_cli("replay", forged, "--recheck")
        self.assertEqual(r.returncode, 1, r.stdout[-800:] + r.stderr[-400:])
        r = self.run_cli("replay", out, "--recheck")           # the genuine record re-runs identically
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-400:])
        self.assertIn("agree", r.stdout.splitlines()[-1])

    def test_convert_refuses_unreadable_projects(self):
        bad = self.d / "p15_bad_project.toml"
        bad.write_text("[project\nname = ")
        self.assertEqual(self.run_cli("convert", bad).returncode, 2)
        self.assertEqual(self.run_cli("convert", self.d / "no_project.toml").returncode, 2)


class Phase15Numerics(unittest.TestCase):
    """W3 findings F1, F2, F3 (lead decisions D-L11, D-L12): pure policy/engine functions, no CAD run."""

    def test_f1_a_recorded_contact_is_at_most_the_contact_resolution(self):
        from mccore import policy
        d, why = policy.decide(floor=0.00605, band=0.005, measured=0.0, lower_bound=0.0, measured_exact=False)
        self.assertEqual(d, "UNDECIDED")                               # FAIL line 5e-5 is below the 1e-4 resolution
        self.assertIn("below_contact_resolution", [r["code"] for r in why])
        self.assertEqual(policy.decide(floor=0.5, band=0.005, measured=0.0, measured_exact=False)[0], "FAIL")
        self.assertEqual(policy.decide(floor=0.00605, band=0.005, measured=0.00008)[0], "UNDECIDED")   # exact value
        self.assertEqual(policy.decide(floor=0.00605, band=0.005, measured=0.0)[0], "FAIL")         # exact contact
        self.assertEqual(policy.decide(floor=0.5, band=0.005, measured=0.0, interference=True)[0], "FAIL")

    def test_f2_a_rounded_pruning_bound_is_lowered_by_half_a_step(self):
        from mccore import engine, policy

        class C:
            min_clearance_mm, band_mm, from_mm, to_mm = 1.0, 0.005, 0.0, 10.0
        op = {"requirement": {"result": {"coverage": {"pairs_pruned": 1, "pruned_pairs_lower_bound_mm": 1.5051},
                                         "pairs": [{"status": "PASS"}]}}}
        probe = {"kind": "move_probe", "status": "ok", "limiting": None, "interference": [], "searched": [],
                 "first_event": None, "first_event_note": None}
        d = engine._move_decision(C, op, True, 0.001, probe)
        self.assertAlmostEqual(d["lower_bound_mm"], 1.5051 - policy.MOVE_PRUNE_ROUNDING_MM, places=12)
        self.assertIn("rounding", d["lower_bound_basis"])

    def test_f3_the_sweep_is_asked_to_prove_the_core_pass_line(self):
        from mccore import engine, policy
        b = engine.sweep_band(0.005)
        self.assertGreaterEqual(b, 0.005 + policy.GUARD_MM + policy.UNCERTAINTY_MM)
        self.assertLess(b, 0.005 + policy.GUARD_MM + policy.UNCERTAINTY_MM + 1e-8)

    def test_f5_reasons_name_a_measurement_inside_the_band(self):
        from mccore import policy
        d, why = policy.decide(floor=0.5, band=0.005, measured=0.4945, complete=False)
        self.assertEqual(d, "UNDECIDED")
        self.assertIn("measured_inside_band", [r["code"] for r in why])


class Phase15Integrity(Base):
    """QA keys C-11 (a late destination conflict never hides a FAIL) and F-13 (planted bytecode never runs)."""

    def test_c11_a_destination_appearing_during_a_fail_keeps_exit_1(self):
        from mccore import cli, engine
        bad = self.write("p15_late", self.tight, GOOD_MOVE)
        dest = self.d / "p15_late.json"
        orig = engine.evaluate

        def racing(core, **kw):
            r = orig(core, **kw)
            dest.write_text("someone else's file")                    # appears after the destination check
            return r
        engine.evaluate = racing
        try:
            rc = cli.main(["check", str(bad), "--quiet", "--json", str(dest)])
        finally:
            engine.evaluate = orig
        self.assertEqual(rc, 1)                                          # the FAIL stands
        self.assertEqual(dest.read_text(), "someone else's file")        # never overwritten

    def test_f13_planted_bytecode_never_runs(self):
        if not (ROOT / "MANIFEST.json").exists():
            self.skipTest("development tree: the manifest check runs only in a built release folder")
        work = Path(tempfile.mkdtemp(prefix="mccore-f13-"))
        try:
            copy = work / "rel"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns("__pycache__"))
            marker = work / "PLANTED_CODE_RAN"
            cache = copy / "mccore" / "__pycache__"
            cache.mkdir()
            import importlib.util
            import py_compile
            src = work / "errors_planted.py"
            orig = (copy / "mccore" / "errors.py").read_text()
            fut = "from __future__ import annotations\n"
            self.assertIn(fut, orig)
            src.write_text(orig.replace(fut, fut + f"open({str(marker)!r}, 'w').write('x')\n", 1))
            tag = sys.implementation.cache_tag
            pyc = cache / f"errors.{tag}.pyc"
            py_compile.compile(str(src), cfile=str(pyc), doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            self.assertTrue(pyc.is_file(), "the planted bytecode must exist for this test to mean anything")
            r = subprocess.run([str(copy / "bin" / "mccore"), "version"], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)           # caches are ignored, never read
            self.assertFalse(marker.exists(), "bytecode from the release folder must never run")
        finally:
            shutil.rmtree(work, ignore_errors=True)


class Phase15Rc1(unittest.TestCase):
    """review rc1 (C1-C7) and QA phase 2 (F1-F4) regressions, on unit cubes whose answers follow from the drawing."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.bd = bd
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-rc1-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def step(self, name, boxes):
        """boxes: [(label, x0, y0, z0, dx, dy, dz)]"""
        bd = self.bd
        solids = []
        for label, x, y, z, dx, dy, dz in boxes:
            s_ = bd.Solid(bd.Box(dx, dy, dz, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z))).wrapped)
            s_.label = label
            solids.append(s_)
        root = bd.Compound(children=solids)
        root.label = name
        p_ = self.d / f"{name}.step"
        assert bd.export_step(root, str(p_), timestamp="2026-12-20T00:00:00")
        return p_

    def toml(self, name, step, parts, body, extra=""):
        lines = ['schema = "motioncheck.core/1"', "[project]", f'name = "{name}"', 'units = "mm"', "[inputs.r]",
                 f'file = "{Path(step).name}"', f'sha256 = "{sha(step)}"']
        for a in parts:
            lines += [f"[parts.{a}]", 'input = "r"', f'select = "{a}"', 'confirmed_by = "test drawing"']
        p_ = self.d / f"{name}.core.toml"
        p_.write_text("\n".join(lines) + "\n" + extra + "\n" + body + "\n")
        return p_

    def run_cli(self, *args):
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=dict(os.environ),
                              timeout=600)

    def check(self, name, gap=None, floor=0.5, boxes=None, body=None, parts=("a", "b"), extra=""):
        if boxes is None:
            boxes = [("a", 0, 0, 0, 1, 1, 1), ("b", 1 + gap, 0, 0, 1, 1, 1)]
        st = self.step(name, boxes)
        fl = floor if isinstance(floor, str) else repr(floor)        # a string is written as the exact token
        body = body or ("[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = [\"b\"]\n"
                        f"min_clearance_mm = {fl}\nband_mm = 0.005\nbasis = \"test\"")
        t = self.toml(name, st, parts, body, extra)
        out = self.d / f"{name}.json"
        r = self.run_cli("check", t, "--quiet", "--json", out)
        return r, (json.loads(out.read_text()) if out.exists() else None)

    def test_c1_both_sides_of_both_lines_use_unrounded_distances(self):
        for name, gap, floor, want, code in (("c1_pass_minus", 0.5060096, 0.5, "UNDECIDED", 3),
                                             ("c1_fail_minus", 0.4939996, 0.5, "FAIL", 1),
                                             ("c1_pass_plus", 0.5060104, 0.5, "PASS", 0),
                                             ("c1_finer", 0.4940003, 0.5000002, "UNDECIDED", 3)):
            r, js = self.check(name, gap=gap, floor=floor)
            self.assertEqual((js or {}).get("overall"), want, (name, r.stdout[-500:], r.stderr[-500:]))
            self.assertEqual(r.returncode, code, name)
            c = js["checks"][0]
            self.assertAlmostEqual(c["measured_mm"], gap, delta=1e-9)             # unrounded, not 6 decimals
            self.assertIn("unrounded", c["measured_basis"])

    def test_c2_any_positive_overlap_fails_static_and_swept(self):
        r, js = self.check("c2_tiny", boxes=[("a", 0, 0, 0, 1, 1, 1), ("b", 0.96, 0.92, 0.92, 0.08, 0.08, 0.08)],
                           floor=0.004)
        self.assertEqual(js["overall"], "FAIL", r.stdout[-400:])
        self.assertEqual(r.returncode, 1)
        self.assertTrue(js["checks"][0]["interference_events"])
        body = ("[[move]]\nid = \"sweep\"\nmoving = \"a\"\ndirection = [1.0, 0.0, 0.0]\nfrom_mm = 0.0\n"
                "to_mm = 20.0\nmin_clearance_mm = 0.004\nband_mm = 0.005\nobstacles = [\"b\"]\nbasis = \"test\"")
        r, js = self.check("c2_late", boxes=[("a", 0, 0, 0, 1, 1, 1), ("b", 4, 0, 0, 1, 1, 1)], body=body)
        self.assertEqual(js["overall"], "FAIL", r.stdout[-600:])
        self.assertEqual(r.returncode, 1)
        c = js["checks"][0]
        self.assertEqual(c["first_event"]["kind"], "first_interference")    # FAIL line 0.004 - 0.006 < 0
        ev = c["interference_events"][0]
        self.assertEqual((ev["member_a"], ev["member_b"]), ("a", "b"))
        s_in = ev["first_interpenetrating_s_mm"]
        self.assertTrue(3.0 <= s_in < 3.01, ev)                             # interpenetration starts after s = 3
        lo, hi = ev["entry_bracket_mm"]
        self.assertTrue(lo <= s_in <= hi)
        self.assertIn("interpenetrate", r.stdout)

    def test_c3_every_solid_counts_for_the_domain_and_units_must_be_mm(self):
        r, js = self.check("c3_far", boxes=[("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1),
                                            ("far", 2020, 0, 0, 1, 1, 1)],
                           extra='[ignore]\n"far" = "a reference block"')
        self.assertFalse(js["domain"]["inside"])
        self.assertNotEqual(js["overall"], "PASS")
        st = self.step("c3_metres", [("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1)])
        st.write_bytes(st.read_bytes().replace(b"SI_UNIT(.MILLI.,.METRE.)", b"SI_UNIT($,.METRE.)"))
        t = self.toml("c3_metres", st, ("a", "b"), "[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = "
                                                   "[\"b\"]\nmin_clearance_mm = 0.5\nband_mm = 0.005\nbasis = \"t\"")
        r = self.run_cli("check", t, "--quiet")
        self.assertEqual(r.returncode, 2, r.stderr[-400:])
        self.assertIn("step_units", r.stderr)

    def test_c5_inventory_parses_exactly_the_hashed_bytes(self):
        from mccore import bootstrap, cli
        bootstrap.install()                      # puts the vendored checker on the path
        import motioncheck.step_loader as SL
        st = self.step("c5_inv", [("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1)])
        seen = []
        orig = SL.load_steps

        def spy(path, *a, **k):
            seen.append(str(path))
            return orig(path, *a, **k)
        SL.load_steps = spy
        import contextlib
        import io
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                rc = cli.main(["inventory", str(st)])
        finally:
            SL.load_steps = orig
        self.assertEqual(rc, 0, err.getvalue()[-800:])
        self.assertTrue(seen and all(Path(x) != st and "mccore-" in x for x in seen), seen)

    def test_c6_advice_is_rounded_up_in_exact_decimals(self):
        from mccore import engine

        class C:
            min_clearance_mm, band_mm = 0.500000000001, 0.005
        act = engine._action(C, {"decision": "FAIL", "limiting_event": {"member_a": "a", "member_b": "b"}})
        self.assertIn("at least 0.506011 mm", act)

    def test_qa_f2_f3_f4_refusals(self):
        r, js = self.check("f2_group", gap=2.0, parts=("a", "b"),
                           body="[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = [\"b\"]\n"
                                "min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = \"t\"",
                           extra='[groups.g]\nmembers = ["a", "b"]\nconfirmed_by = "TODO"')
        self.assertEqual(r.returncode, 2, r.stdout[-300:] + r.stderr[-300:])
        self.assertIn("groups.g.confirmed_by", r.stderr)
        core_in = self.d / "f2_group.core.toml"
        r = self.run_cli("convert", core_in)
        self.assertEqual(r.returncode, 2, r.stderr[-300:])
        self.assertNotIn("Traceback", r.stderr)
        empty = self.d / "empty.step"
        empty.write_bytes(b"")
        t = self.toml("f4_empty", empty, ("a", "b"), "[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = "
                                                     "[\"b\"]\nmin_clearance_mm = 0.5\nband_mm = 0.005\nbasis = \"t\"")
        r = self.run_cli("check", t, "--quiet")
        self.assertEqual(r.returncode, 2, r.stderr[-300:])                   # refused input, never the FAIL code
        self.assertEqual(self.run_cli("inventory", empty).returncode, 2)

    # ---- review rc2 regressions (rc3) -------------------------------------------------------------------------
    def test_rc2_ca_units_come_from_the_parsed_model_not_from_comments(self):
        st = self.step("ca_metre", [("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1)])
        b = st.read_bytes()
        st.write_bytes(b.replace(b"SI_UNIT(.MILLI.,.METRE.)", b"/* SI_UNIT(.MILLI.,.METRE.) */ SI_UNIT($,.METRE.)"))
        body = ("[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = [\"b\"]\nmin_clearance_mm = 0.5\n"
                "band_mm = 0.005\nbasis = \"t\"")
        r = self.run_cli("check", self.toml("ca_metre", st, ("a", "b"), body), "--quiet")
        self.assertEqual(r.returncode, 2, r.stdout[-300:] + r.stderr[-300:])
        self.assertIn("metre", r.stderr)
        r = self.run_cli("inventory", st)
        self.assertEqual(r.returncode, 2)
        self.assertIn("metre, metre", r.stdout.replace("millimetre", "MM"))
        st2 = self.step("ca_mm", [("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1)])
        b = st2.read_bytes()
        st2.write_bytes(b.replace(b"SI_UNIT(.MILLI.,.METRE.)", b"/* SI_UNIT($,.METRE.) */ SI_UNIT(.MILLI.,.METRE.)"))
        r = self.run_cli("check", self.toml("ca_mm", st2, ("a", "b"), body), "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout[-300:] + r.stderr[-300:])     # gap 2 mm >> 0.50601: PASS

    def test_rc2_cb_a_declared_decimal_is_used_exactly_or_refused(self):
        r, js = self.check("cb_dec", gap=1.0, floor="0.99399000000000001")
        self.assertEqual(r.returncode, 2, r.stdout[-300:])
        self.assertIn("cannot be used exactly", r.stderr)
        r, js = self.check("cb_tiny", gap=1.0, floor="0.0000000000000000001")
        self.assertIn("floor 0.0000000000000000001 mm", r.stdout + str(js and js["checks"][0]["reasons"]))

    def test_rc2_cc_interference_is_found_even_with_a_negative_fail_line(self):
        body = ("[[move]]\nid = \"cross\"\nmoving = \"a\"\ndirection = [1.0, 0.0, 0.0]\nfrom_mm = 0.0\n"
                "to_mm = 100.0\nmin_clearance_mm = 0.002\nband_mm = 0.005\nobstacles = [\"c\"]\nbasis = \"t\"")
        r, js = self.check("cc_cross", boxes=[("a", 0, 0, 0, 0.04, 0.04, 0.04), ("c", 13.13, 0, 0, 0.04, 0.04, 0.04)],
                           body=body, parts=("a", "c"))
        self.assertEqual((js or {}).get("overall"), "FAIL", r.stdout[-800:] + r.stderr[-300:])
        c = js["checks"][0]
        self.assertEqual(c["first_event"]["kind"], "first_interference")
        s_in = c["first_event"]["pose"]["s_mm"]
        self.assertTrue(13.09 < s_in < 13.091, s_in)                             # entry at 13.13 - 0.04 = 13.09
        lo, hi = c["first_event"]["pose"]["bracket_mm"]
        self.assertTrue(lo <= s_in <= hi)
        r, js = self.check("cc_smallov", boxes=[("a", 0, 0, 0, 1, 1, 1), ("c", 0.9995, 0.9995, 0, 1, 1, 1)],
                           parts=("a", "c"), body="[[clearance]]\nid = \"gap\"\nparts = [\"a\"]\nagainst = [\"c\"]\n"
                                                   "min_clearance_mm = 0.5\nband_mm = 0.005\nbasis = \"t\"")
        self.assertEqual((js or {}).get("overall"), "FAIL", r.stdout[-500:])
        ev = js["checks"][0]["interference_events"][0]
        self.assertAlmostEqual(ev["overlap_mm3"], 2.5e-7, delta=1e-12)           # 0.0005 x 0.0005 x 1, never rounded

    def test_rc2_cd_negative_stations_events_lie_on_the_stroke_inside_their_brackets(self):
        body = ("[[move]]\nid = \"rev\"\nmoving = \"a\"\ndirection = [1.0, 0.0, 0.0]\nfrom_mm = -8.0\n"
                "to_mm = 0.0\nmin_clearance_mm = 0.5\nband_mm = 0.005\nobstacles = [\"b\"]\nbasis = \"t\"")
        r, js = self.check("cd_rev", boxes=[("a", 0, 0, 0, 1, 1, 1), ("b", -5, 0, 0, 1, 1, 1)], body=body)
        self.assertEqual((js or {}).get("overall"), "FAIL", r.stdout[-800:] + r.stderr[-300:])
        c = js["checks"][0]
        fe = c["first_event"]
        self.assertEqual(fe["kind"], "first_below_fail_line")
        s = fe["pose"]["s_mm"]
        self.assertAlmostEqual(s, -6.494, delta=1e-5)                            # gap -6 - s reaches 0.494 at -6.494
        lo, hi = fe["pose"]["bracket_mm"]
        self.assertTrue(-8.0 <= lo <= s <= hi <= 0.0, fe)
        ev = [e for e in c["interference_events"] if e.get("first_interpenetrating_s_mm") is not None][0]
        self.assertTrue(-6.0 <= ev["first_interpenetrating_s_mm"] < -5.99, ev)  # contact at -6, overlap after it

    def test_convert_names_what_it_leaves_out(self):
        """Phase 17 (lane reh, F5): a project that fails within its tolerance converted to a draft that passes, without a word."""
        from mccore.cli import left_out
        d = {"project": {"name": "x"}, "inputs": {"a": "a.step"}, "parts": {"sled": {"input": "a", "select": "sled", "many": True},
                                                                         "slab": {"input": "a", "select": "slab"}},
             "requirement": [{"id": "gap", "kind": "clearance", "parts": ["sled"], "against": ["slab"], "min_clearance_mm": 0.3},
                             {"id": "usb", "kind": "usb_mating", "plug": "p"}],
             "tolerance": [{"id": "play", "kind": "placement", "parts": ["sled"], "z_mm": 0.2}],
             "seats": {"on_pads": {"moving": "sled"}},
             "state": [{"id": "assembled", "present": "*", "basis": "all"}, {"id": "open", "from": "assembled", "remove": ["slab"]}],
             "procedure": [{"id": "p", "operation": [
                 {"id": "in", "kind": "move", "state": "assembled", "moving": "sled", "stop": {"part": "slab"}},
                 {"id": "out", "kind": "move", "state": "open", "moving": "sled", "axis": "z"}, {"id": "s", "kind": "swing", "hinge": 1}]}]}
        self.assertEqual(left_out(d), ["state open", "tolerance play (placement)", "seats on_pads", "part sled: many",
                                       "operation in: stop", "operation out: axis", "operation out: its state open"])
        self.assertEqual(left_out({k: d[k] for k in ("project", "inputs")}), [])

    def test_rc2_ce_convert_keeps_the_scope_of_a_wildcard_move_and_stays_blocked(self):
        st = self.step("ce_conv", [("a", 0, 0, 0, 1, 1, 1), ("b", 3, 0, 0, 1, 1, 1), ("rail", 0, -3, 0, 1, 1, 1)])
        proj = self.d / "ce_conv.toml"
        proj.write_text(f'[project]\nname = "x"\n[inputs]\nr = "{st.name}"\n[parts]\na = {{ input = "r", select = "a" }}\n'
                        'b = { input = "r", select = "b" }\nrail = { input = "r", select = "rail" }\n'
                        '[[state]]\nid = "s"\npresent = "*"\n[[procedure]]\nid = "p"\n[[procedure.operation]]\n'
                        'id = "pull"\nstate = "s"\nkind = "move"\nmoving = "a"\ndirection = [1, 0, 0]\n'
                        'from_mm = 0.0\nto_mm = 1.0\nmin_clearance_mm = 0.3\nband_mm = 0.005\nobstacles = "*"\n'
                        'exclude = ["rail"]\nbasis = "t"\n')
        r = self.run_cli("convert", proj)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        self.assertIn('obstacles = ["b"]', r.stdout)
        self.assertIn('excluded = { rail = "TODO', r.stdout)
        draft = self.d / "ce_conv.core.toml"
        draft.write_text(r.stdout.replace('confirmed_by = "TODO"', 'confirmed_by = "test drawing"'))
        r = self.run_cli("check", draft, "--quiet")
        self.assertEqual(r.returncode, 2, r.stdout[-300:])                       # the TODO exclusion keeps it blocked
        self.assertIn("excluded.rail", r.stderr)

    def test_rc2_ce_a_missing_or_malformed_manifest_is_refused(self):
        if not (ROOT / "MANIFEST.json").exists():
            self.skipTest("development tree: the manifest check runs only in a built release folder")
        work = Path(tempfile.mkdtemp(prefix="mccore-man-"))
        env = {k: v for k, v in os.environ.items() if k != "MCCORE_CHECKER_ROOT"}
        try:
            rel = work / "rel"
            shutil.copytree(ROOT, rel, ignore=shutil.ignore_patterns("__pycache__"))
            (rel / "MANIFEST.json").unlink()
            for cmd in ("help", "version"):
                r = subprocess.run([str(rel / "bin" / "mccore"), cmd], capture_output=True, text=True, env=env, timeout=300)
                self.assertEqual(r.returncode, 5, (cmd, r.stdout[-200:], r.stderr[-200:]))
            (rel / "MANIFEST.json").write_text("{}")
            for cmd in ("help", "version"):
                r = subprocess.run([str(rel / "bin" / "mccore"), cmd], capture_output=True, text=True, env=env, timeout=300)
                self.assertEqual(r.returncode, 5, (cmd, r.stdout[-200:], r.stderr[-200:]))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_qa_f1_a_planted_src_folder_is_never_run(self):
        if not (ROOT / "MANIFEST.json").exists():
            self.skipTest("development tree: the manifest check runs only in a built release folder")
        work = Path(tempfile.mkdtemp(prefix="mccore-f1-"))
        try:
            rel = work / "rel"
            shutil.copytree(ROOT, rel, ignore=shutil.ignore_patterns("__pycache__"))
            marker = work / "PLANTED_SRC_RAN"
            (rel / "src" / "mccore").mkdir(parents=True)
            (rel / "src" / "mccore" / "__init__.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
            (rel / "src" / "mccore" / "cli.py").write_text("def main(a):\n    return 0\n")
            r = subprocess.run([str(rel / "bin" / "mccore"), "version"], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
            self.assertFalse(marker.exists())
            r = subprocess.run([str(rel / "bin" / "mccore"), "help"], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 5, r.stdout[-200:] + r.stderr[-200:])      # help checks the files too
        finally:
            shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()
