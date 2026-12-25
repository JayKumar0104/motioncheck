"""Phase 19: a component with two solids, of which one is a part of the check and the other is ignored with a reason, or the other way round.

The checker knows a component by its name alone and takes both solids; the core measures the one that is named. The two do not fit, and
nothing positive may be made of that. Cubes of 1 mm; the car stands at 0, the solids at the x given: the gap is x - 1. Expected, from docs/SCOPE.md: a
violation of the named solid is a FAIL, one of the ignored solid is none, and there is no PASS (that would take a record of the named solid)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_phase18_replay as R  # noqa: E402


class TwoSolids(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p19s-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        R.install()

    def run_it(self, first, second, named, ignored):
        import build123d as bd
        two = bd.Compound([R.box(first), R.box(second)])
        two.label = "two"
        n = len(list(self.d.glob("s*.step")))
        sha = R.step(self.d / f"s{n}.step", [R.box(label="car"), two])
        p = self.d / f"p{n}.toml"
        p.write_text(f'schema = "motioncheck.core/1"\n[project]\nname = "p"\nunits = "mm"\n[inputs.a]\nfile = "s{n}.step"\nsha256 = "{sha}"\n' + "".join(
            f'[parts.{a}]\ninput = "a"\nselect = "{s}"\nconfirmed_by = "test"\n' for a, s in (("car", "car"), ("t", named))) + f'[ignore]\n"{ignored}" = "a sticker"\n'
            '[[clearance]]\nid = "rest"\nparts = ["car"]\nagainst = ["t"]\nmin_clearance_mm = 0.2\nband_mm = 0.005\nbasis = "test"\n' +
            R.move("go", "t", [0.0, 1.0, 0.0], 0.0, 0.5, "car"))
        out = self.d / f"r{n}.json"
        r = R.Records18.cli("check", p, "--quiet", "--json", out)
        rec = json.loads(out.read_text())
        self.assertEqual(r.returncode, {"FAIL": 1, "UNDECIDED": 3, "PASS": 0}[rec["overall"]])
        return out, rec

    def decisions(self, *scene):
        rec = self.run_it(*scene)[1]
        return {c["id"]: (c["decision"], c["measured_mm"]) for c in rec["checks"]}

    def test_the_named_solid_counts(self):
        for first, second, named, ignored, want, gap in (
                (3.0, 1.1, "two", "two#1", "UNDECIDED", 2.0),                        # the ignored one is 0.1 mm away: no failure of this check
                (0.5, 3.0, "two#1", "two", "UNDECIDED", 2.0),                        # ... or overlaps
                (1.1, 3.0, "two", "two#1", "FAIL", 0.1)):                            # the named one is
            got = self.decisions(first, second, named, ignored)
            self.assertEqual({k: v[0] for k, v in got.items()}, {"rest": want, "go": want}, (first, second, named))
            for _d, measured in got.values():
                self.assertAlmostEqual(measured, gap, places=9)

    # ---- replay. Of a component with two solids the checker's record holds both: beside `two` / car also `two#1` / car. `check` says so
    # (record_not_conforming) and uses nothing of it. Replay has to come to the same: it agrees with a clean result, says which
    # record was not used and why, and ends with 0. Everything that is not exactly this goes on to disagree.
    NOTE = "covers all solids of a component"

    def replay(self, rec, *more):
        f = self.d / "edited.json"
        if isinstance(rec, dict):
            f.write_text(json.dumps(rec))
        if isinstance(rec, dict) and not more:                               # (in this process: the edits are many)
            from mccore import replay
            r = replay.replay(str(f))
            return r["exit"], json.dumps(r.get("problems")) + json.dumps(r.get("notes"))
        r = R.Records18.cli("replay", f if isinstance(rec, dict) else rec, *more)
        return r.returncode, r.stdout + r.stderr

    def test_replay_agrees_with_a_clean_result(self):
        for scene, noted in (((3.0, 1.1, "two", "two#1"), True), ((1.1, 3.0, "two", "two#1"), True),        # UNDECIDED 2.0, FAIL 0.1
                             ((3.0, 1.1, "two#1", "two"), False), ((1.1, 3.0, "two#1", "two"), False)):    # FAIL 0.1, UNDECIDED 2.0: no record at all
            f, _rec = self.run_it(*scene)
            for more in ((), ("--recheck",)):
                code, said = self.replay(f, *more)
                self.assertEqual(code, 0, (scene, more, said[-900:]))
                self.assertEqual(self.NOTE in said, noted, said[-900:])
                if noted:
                    self.assertIn("rest (two: two, two#1), go (two: two, two#1) " + self.NOTE, said)
                    self.assertIn("was not used", said)

    def test_three_solids_in_the_way(self):
        """The component is the obstacle and has three solids; the first is named. The car goes 0.5 mm along y beside it: 2 mm, and no PASS."""
        import build123d as bd
        three = bd.Compound([R.box(3.0), R.box(5.0), R.box(7.0)])
        three.label = "three"
        sha = R.step(self.d / "t.step", [R.box(label="car"), three])
        p, out = self.d / "t.toml", self.d / "t.json"
        p.write_text(f'schema = "motioncheck.core/1"\n[project]\nname = "p"\nunits = "mm"\n[inputs.a]\nfile = "t.step"\nsha256 = "{sha}"\n' + "".join(
            f'[parts.{a}]\ninput = "a"\nselect = "{b}"\nconfirmed_by = "test"\n' for a, b in (("car", "car"), ("wall", "three"))) +
            '[ignore]\n"three#1" = "a sticker"\n"three#2" = "a sticker"\n' + R.move("go", "car", [0.0, 1.0, 0.0], 0.0, 0.5, "wall"))
        self.assertEqual(R.Records18.cli("check", p, "--quiet", "--json", out).returncode, 3)
        c, = json.loads(out.read_text())["checks"]
        self.assertAlmostEqual(c["measured_mm"], 2.0, places=9)
        for more in ((), ("--recheck",)):
            code, said = self.replay(out, *more)
            self.assertEqual(code, 0, said[-900:])
            self.assertIn("go (three: three, three#1, three#2) " + self.NOTE, said)

    @staticmethod
    def rows(rec, check):
        """The checker's pairs of one check, in the record that is embedded in a result."""
        r = rec["checker"]["result"]
        q = next(q for q in r["requirements"] if q["id"] == check) if check == "rest" else r["procedures"][0]["operations"][0]["requirement"]
        return q["result"]["pairs"]

    def coherent(self, rec, old, new):
        """The same edit wherever the result speaks of the pair: in the record, in the probe and in the public reasons."""
        return json.loads(json.dumps(rec).replace(old, new))

    def test_replay_still_disagrees_with_anything_else(self):
        _f, clean = self.run_it(3.0, 1.1, "two", "two#1")
        self.assertEqual(self.replay(clean)[0], 0)
        copy = lambda: json.loads(json.dumps(clean))  # noqa: E731
        cases = {}
        for check, k in (("rest", "b"), ("go", "moving")):
            at = next(i for i, p in enumerate(self.rows(clean, check)) if "#1" in p[k])
            foreign = copy()                                                                    # a pair of a solid that is not in the component
            self.rows(foreign, check)[at][k] = self.rows(foreign, check)[at][k].replace("two#1", "two#2")
            cases[f"{check}: a foreign pair"] = foreign
            twice = copy()
            self.rows(twice, check).append(self.rows(twice, check)[at])
            cases[f"{check}: the sibling twice"] = twice
            gone = copy()
            del self.rows(gone, check)[at]
            cases[f"{check}: the sibling is missing, and the result says it is there"] = gone
            silent = copy()                                                                     # the sibling is there, and the result does not say so
            c = next(c for c in silent["checks"] if c["id"] == check)
            c["reasons"] = [r for r in c["reasons"] if r["code"] != "record_not_conforming"]
            if check == "go":
                c["coverage"]["core_probe"]["checker_record"]["problems"] = []
                silent["checker"]["exact"]["go"]["checker_record"]["problems"] = []
            cases[f"{check}: not said"] = silent
            better = copy()                                                                     # the decision is altered
            c = next(c for c in better["checks"] if c["id"] == check)
            c.update(decision="PASS", reasons=[], lower_bound_mm=2.0)
            cases[f"{check}: PASS"] = better
            other = copy()
            next(c for c in other["checks"] if c["id"] == check)["measured_mm"] = 1.9
            cases[f"{check}: another distance"] = other
        everywhere = self.coherent(clean, "two#1 / car", "two#2 / car")                         # the foreign pair, told the same way everywhere
        self.rows(everywhere, "go")[next(i for i, p in enumerate(self.rows(clean, "go")) if "#1" in p["moving"])]["moving"] = "two#2"
        cases["go: a foreign pair, coherently"] = everywhere
        everywhere = self.coherent(clean, "car / @1:two#1", "car / @1:two#2")
        self.rows(everywhere, "rest")[next(i for i, p in enumerate(self.rows(clean, "rest")) if "#1" in p["b"])]["b"] = "@1:two#2"
        cases["rest: a foreign pair, coherently"] = everywhere
        bound = copy()                                                                          # the sibling's row states a bound that its poses do not prove
        row = next(p for p in self.rows(bound, "go") if "#1" in p["moving"])
        row["certified_lower_bound_mm"] = (row.get("certified_lower_bound_mm") or 0.0) + 0.01
        cases["go: a bound of the sibling"] = bound
        got = {k: self.replay(v) for k, v in cases.items()}
        self.assertEqual({k: v[0] for k, v in got.items()}, dict.fromkeys(cases, 1), {k: v[1][:400] for k, v in got.items() if v[0] != 1})

    def test_one_solid_and_a_forged_sibling(self):
        """A component with one solid has no sibling: a pair more is a foreign one, whatever it is called."""
        f, rec = self.run_it(3.0, 1.1, "two", "two#1")
        self.assertTrue(f.exists())
        for p in self.rows(rec, "go"):
            if "#1" in p["moving"]:
                p["moving"] = "car#1"                                                           # the car has one
        self.assertEqual(self.replay(rec)[0], 1)


class WhatIsSaid(unittest.TestCase):
    """Review 0.1.4 rc3, C15: a FAIL of a later solid gave below_floor alone; nobody read that the checker had not found the solid. Where nothing of
    the checker's record is used, the result says which solid it is about, what the checker said, and whose measurement the decision rests on.

    Cubes of 1 mm: the car at 0, a post at -2.5 (1.5 mm from the car), the component `two` with one solid at 1 + the gap and the other one 5 mm behind it.
    Static floor 0.5, floor of the moves 0.2, 0.5 mm along y: the cubes stay side by side, so every distance is the gap."""

    CORE = {"FAIL": "The FAIL rests on the core's own measurement alone", "UNDECIDED": "The distance given is the core's own measurement; "
                                                                                      "without a record of exactly this check there is no PASS"}
    SEVERAL = ["rest", "go", "by"]                                                               # static, the part moves, the car moves
    EXPORT = "export the bodies of the component two as components of their own, or join them to one solid"
    AGAIN = "run the check again on this build, and report the input if it repeats"

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p19n-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.build = R.install()

    def scene(self, name, named, gap):
        """The result of `check`, and its file."""
        import build123d as bd
        from mccore import engine, schema
        at = [1 + gap, 6 + gap]
        two = bd.Compound([R.box(x) for x in (at if named == "two" else at[::-1])])
        two.label = "two"
        sha = R.step(self.d / f"{name}.step", [R.box(label="car"), R.box(-2.5, label="post"), two])
        gaps = "".join(f'[[clearance]]\nid = "{i}"\nparts = ["car"]\nagainst = ["{b}"]\nmin_clearance_mm = 0.5\nband_mm = 0.005\nbasis = "test"\n'
                       for i, b in (("easy", "post"), ("rest", "t")))
        p = self.d / f"{name}.toml"
        p.write_text(f'schema = "motioncheck.core/1"\n[project]\nname = "p"\nunits = "mm"\n[inputs.a]\nfile = "{name}.step"\nsha256 = "{sha}"\n' + "".join(
            f'[parts.{a}]\ninput = "a"\nselect = "{s}"\nconfirmed_by = "test"\n' for a, s in (("car", "car"), ("post", "post"), ("t", named))) +
            f'[ignore]\n"{"two#1" if named == "two" else "two"}" = "a sticker"\n' + gaps +
            R.move("go", "t", [0.0, 1.0, 0.0], 0.0, 0.5, "car", excluded=("post",)) + R.move("by", "car", [0.0, 1.0, 0.0], 0.0, 0.5, "t", excluded=("post",)))
        self.core = schema.parse(str(p))
        rec = json.loads(json.dumps(engine.evaluate(self.core, build=self.build)))
        f = self.d / f"{name}.json"
        f.write_text(json.dumps(rec))
        return rec, f

    def test_every_decision_says_whose_measurement_it_is(self):
        from mccore import cli, replay
        for named, gap, want, codes, said in (
                ("two#1", 0.1, "FAIL", ["below_floor"], "INCONCLUSIVE (part_missing, dependency_missing)"),
                ("two#1", 4.0, "UNDECIDED", ["incomplete", "no_lower_bound"], "INCONCLUSIVE (part_missing, dependency_missing)"),
                ("two", 0.1, "FAIL", ["below_floor"], "FAIL (below_minimum)"),
                ("two", 4.0, "UNDECIDED", ["incomplete", "no_lower_bound"], "PASS")):
            with self.subTest(named=named, gap=gap):
                rec, f = self.scene(f"s{named[3:].replace('#', '_')}{int(gap)}", named, gap)
                checks, report = {c["id"]: c for c in rec["checks"]}, cli.text_report(rec)
                self.assertEqual((checks["easy"]["decision"], checks["easy"]["checker_note"]), ("PASS", None))        # an ordinary check needs no word
                for cid in self.SEVERAL:
                    c, note = checks[cid], checks[cid]["checker_note"]
                    self.assertEqual(c["decision"], want)
                    self.assertAlmostEqual(c["measured_mm"], gap, places=9)
                    self.assertEqual([r["code"] for r in c["reasons"] if r["code"] not in ("record_not_conforming", "not_delivered")], codes)
                    if named == "two":
                        self.assertIn("the checker's record of this check is not used (pair(s) repeated or not required: ", note)
                        self.assertIn("two#1", note.split(")")[1])
                        self.assertIn("takes two with all its 2 solids (part t is the first of them)", note)
                    else:
                        self.assertTrue(note.startswith("the checker has no record of this check: "), note)
                        self.assertIn("finds no solid two#1 (part t)", note)
                    self.assertIn(f"Its own verdict, {said}, is not used. {self.CORE[want]}", note)
                    self.assertIn(f"  checker: {note}\n", report)
                    self.assertTrue(c["action"].startswith("change the design: " if want == "FAIL" else self.EXPORT), c["action"])
                    self.assertNotIn(self.AGAIN, c["action"])
                self.assertEqual(report.count("  checker: "), 3)
                for again in (False, True):                                                       # plain replay, and with --recheck
                    r = replay.replay(str(f), self.build, recheck=again)
                    notes = "\n".join(r["notes"])
                    self.assertEqual((r["exit"], r["summary"]["disagree"], r["recheck"]["status"]), (0, 0, "agree" if again else "not run"), r.get("problems"))
                    self.assertGreater(r["summary"]["witnesses"], 0)                             # of the ordinary check: the others have to be told apart
                    if named == "two":
                        self.assertIn("the checker's record of rest (two: two, two#1), go (two: two, two#1), by (two: two, two#1) covers all solids", notes)
                    else:
                        for cid in self.SEVERAL:
                            self.assertIn(f"{cid}: {checks[cid]['checker_note']}. That measurement was made again and agrees", notes)
                    self.assertNotIn("easy", notes)

    def test_a_documented_limit_is_no_reason_to_run_again(self):
        """The limit comes again with every run: another export helps, and nobody has to report it. What contradicts itself is another matter."""
        from mccore import engine
        aliases = {"@1:car": "car", "@1:post": "post"}
        for named in ("two", "two#1"):
            rec, _ = self.scene("again" + named[4:], named, 0.497)                                # inside of the static band, [0.494, 0.50601): both ways out are needed
            raw, exact = rec["checker"]["result"], rec["checker"]["exact"]
            of = {c["id"]: c for c in rec["checks"]}
            self.assertTrue(of["rest"]["action"].startswith("decide in CAD: the lowest measured clearance, 0.49700000 mm"), of["rest"]["action"])
            self.assertIn("; and " + self.EXPORT, of["rest"]["action"])
            self.assertTrue(of["go"]["action"].startswith(self.EXPORT), of["go"]["action"])
            names = {**aliases, f"@1:{named}": "t"}
            out = {c["id"]: c for c in engine.decide_checks(self.core, raw, ["t: a solid beyond the limit"], names, exact)}
            for cid in ("easy", *self.SEVERAL):                                                   # outside of the domain
                self.assertEqual(out[cid]["decision"], "UNDECIDED")
                self.assertTrue(out[cid]["action"].startswith("bring the geometry inside the validated domain"), out[cid]["action"])
                self.assertEqual("; and " + self.EXPORT in out[cid]["action"], cid != "easy")
                self.assertNotIn(self.AGAIN, out[cid]["action"])
            broken = json.loads(json.dumps(exact))
            broken["go"]["stroke_mm"] = [0.0, 9.0]                                                # the core's own probe is not one of this move: no documented limit
            c = next(c for c in engine.decide_checks(self.core, raw, [], names, broken) if c["id"] == "go")
            self.assertEqual((c["decision"], c["reasons"][0]["code"]), ("UNDECIDED", "invalid_evidence_record"))
            self.assertIn(self.AGAIN, c["action"])

    def test_the_words_are_held_like_every_other_field(self):
        from mccore import replay
        rec, _ = self.scene("held", "two#1", 0.1)
        for word in (None, "", "the checker agrees", rec["checks"][1]["checker_note"].replace("two#1", "two")):
            bad = json.loads(json.dumps(rec))
            next(c for c in bad["checks"] if c["id"] == "rest")["checker_note"] = word
            (self.d / "bad.json").write_text(json.dumps(bad))
            r = replay.replay(str(self.d / "bad.json"), self.build)
            self.assertEqual(r["exit"], 1, word)
            self.assertIn("rest.checker_note differs from its re-derivation", json.dumps(r["problems"]))

    def test_the_report_and_replay_of_the_command(self):
        rec, f = self.scene("command", "two#1", 0.1)
        note = next(c for c in rec["checks"] if c["id"] == "rest")["checker_note"]
        r = R.Records18.cli("check", self.d / "command.toml", "--quiet")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"  checker: {note}\n", r.stdout)
        r = R.Records18.cli("replay", f)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"note: rest: {note}. That measurement was made again and agrees\n", r.stdout)

    def test_nothing_measured_and_nothing_delivered(self):
        """What a clean run never holds: the core has no reading of its own, the checker leaves the check out, or its record is not one of this check."""
        from mccore import engine
        rec, _ = self.scene("bare", "two", 0.1)
        aliases, raw = {"@1:car": "car", "@1:post": "post", "@1:two": "t"}, rec["checker"]["result"]

        def notes(raw, exact):
            return {c["id"]: c for c in engine.decide_checks(self.core, raw, [], aliases, exact)}
        for cid, c in notes(raw, {}).items():
            if cid != "easy":
                self.assertEqual((c["decision"], c["measured_mm"]), ("UNDECIDED", None))
                self.assertTrue(c["checker_note"].endswith("is not used. No measurement is used either, and nothing is decided"), c["checker_note"])
        left_out = {**raw, "requirements": [], "procedures": []}
        for c in notes(left_out, rec["checker"]["exact"]).values():
            self.assertEqual((c["decision"], [r["code"] for r in c["reasons"]], c["checker_note"]), (
                "UNDECIDED", ["not_delivered"], "the checker has no record of this check. No measurement is used either, and nothing is decided"))
        damaged = json.loads(json.dumps(raw))                                                     # no matter of a component: only what is wrong with the record
        next(q for q in damaged["requirements"] if q["id"] == "easy")["result"]["pairs"][0]["requirement_mm"] = 0.4
        c = notes(damaged, rec["checker"]["exact"])["easy"]
        self.assertEqual((c["decision"], c["measured_mm"]), ("UNDECIDED", 1.5))
        self.assertEqual(c["checker_note"], "the checker's record of this check is not used (the requirement of a row is not the one of this check). Its own "
                         "verdict, PASS, is not used. " + self.CORE["UNDECIDED"])
        self.assertIn(self.AGAIN, c["action"])                                                    # this one is worth a report
        self.assertNotIn("export", c["action"])
        bare = {"decision": "UNDECIDED", "measured_mm": 1.5, "measured_source": "core", "reasons": [{"code": k} for k in ("incomplete", "no_lower_bound", "curved")]}
        self.assertTrue(engine._action(self.core.checks[0], bare).startswith("not proven: the evidence does not cover every pair"))       # no bound for a surface


if __name__ == "__main__":
    unittest.main()
