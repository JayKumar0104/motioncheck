"""Phase 19: what a claim calls a result whose files are not the ones of now, and how long it holds.

(E2) The STEP file at its place was changed after the run. The claim said "REVISION: this result checked proj/part.step, not the project's declared
proj/part.step", which nobody can act on. A revision is a run that was given another file in the place of the declared one ("Load revision",
--input); a declared file with other bytes, and a project that declares another file since, make the result stale. (D) A claim is about the moment
when its files were read. An answer that was held up is as old as that moment, and says so."""
import copy
import html
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent)]
from workbench.tests import _custody17 as C                      # noqa: E402


class Labels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()

    def setUp(self):
        self.fx.reset()
        self.addCleanup(self.fx.reset)

    def codes(self, c):
        return {r["code"] for r in c["reasons"]}

    def legacy(self, result=None):
        from workbench.server import jobs
        return jobs.staleness(str(result or self.fx.B), str(self.fx.toml))

    def test_other_bytes_at_the_same_place(self):
        self.assertEqual(self.fx.claim()["status"], "current")
        step = self.fx.w / "rev" / "designer_revB.step"
        C.replace(step, step.read_bytes() + b"\n")
        c = self.fx.claim()
        self.assertEqual((c["status"], self.codes(c)), ("stale", {"input_changed"}))
        self.assertEqual([r["message"] for r in c["reasons"]], ["input a part.step changed since this result was written"])
        old = self.legacy()
        self.assertEqual((old["stale"], old["revision"]), (True, False))
        st, rep = self.fx.export(self.fx.request(result=self.fx.B, historical=True))
        self.assertEqual(st, 200, rep)
        page = html.unescape(re.sub(r"<[^>]*>", " ", self.fx.serve(rep["path"])[2].decode()))
        self.assertIn("STALE (at the time of writing)", page)
        self.assertNotIn("REVISION", page.replace("REVISION X", ""))

    def test_a_link_that_leads_to_another_file(self):
        C.link("../rev/designer_revA.step", self.fx.part)                                  # the declared name stays, the file behind it changes
        c = self.fx.claim()
        self.assertEqual((c["status"], self.codes(c)), ("stale", {"input_changed"}))

    def test_the_project_declares_another_file_since(self):
        text = self.fx.toml.read_text()
        for other in ("../rev/designer_revA.step", "../rev/copy_of_B.step"):                                      # other bytes, and the same ones
            self.fx.toml.write_text(text.replace('"part.step"', f'"{other}"'))
            c = self.fx.claim()
            self.assertEqual((c["status"], self.codes(c)), ("stale", {"project_changed", "input_redeclared"}), other)
            said = next(r["message"] for r in c["reasons"] if r["code"] == "input_redeclared")
            self.assertEqual(said, f"input a: the project declares rev/{Path(other).name} now, and this result checked proj/part.step: re-run the check")
            self.assertFalse(self.legacy()["revision"])

    def test_a_revision_is_a_run_with_another_file(self):
        import hashlib
        import json
        from workbench.server import provenance
        other = self.fx.w / "rev" / "copy_of_B.step"
        doc = json.loads(self.fx.B.read_text())
        next(i for i in doc["inputs"] if i["role"] == "a")["file"] = str(other)
        data, p = json.dumps(doc, indent=1).encode(), self.fx.results / "REV.json"
        p.write_bytes(data)
        rec = json.loads(Path(str(self.fx.B) + ".run.json").read_text())
        for argv, status, code in (([*rec["argv"], "--input", f"a={other}"], "revision", "revision_input"), (rec["argv"], "stale", "input_redeclared")):
            provenance.sign(str(p), job_id="j", argv=argv, project=str(self.fx.toml), basis=rec["basis"], verdict="PASS", python=sys.executable,
                            result_sha256=hashlib.sha256(data).hexdigest(), held=rec["held"])
            c = self.fx.claim(p)
            self.assertEqual((c["origin"], c["status"]), ("run", status), c["reasons"])
            self.assertIn(code, self.codes(c))
        from workbench.server.ownership import given_instead
        for argv, same_project, want in ((None, True, True), (None, False, False), (["x", "--input", "ab=f"], True, False), (["x", "--input", "a=f"], False, True)):
            self.assertEqual(given_instead(argv, "a", same_project), want)

    def test_when_a_claim_was_judged(self):
        from workbench.server import custody, ownership
        t = time.time()
        c = self.fx.claim()
        self.assertTrue(t <= c["judged_at"] <= time.time())
        self.assertEqual(c["fresh_for_s"], 15)
        real = custody.Snapshot.file

        def slow(snap, *a, **k):
            time.sleep(0.02)
            return real(snap, *a, **k)
        with mock.patch.object(custody.Snapshot, "file", slow):                        # files that are slow to read: counted from before the first
            t = time.time()
            c = self.fx.claim()
        self.assertLess(c["judged_at"] - t, 0.05)
        self.assertGreater(time.time() - c["judged_at"], 0.1)
        snap = custody.Snapshot()
        snap.began -= 40                                                                # a report that took long: as old as its first look
        c = ownership.claim(str(self.fx.B), project=str(self.fx.toml), runtime=self.fx.runtime, snapshot=snap)
        self.assertGreater(time.time() - c["judged_at"], 39)
        c = ownership.claim(str(self.fx.w / "no such result.json"), project=str(self.fx.toml), runtime=self.fx.runtime)
        self.assertTrue(c["judged_at"] and c["fresh_for_s"] == 15 and not c["current"])


class Ecad(unittest.TestCase):
    """What ECAD proved holds for the files that it read. The page of an older result went on with its proved bounds."""
    FINDING = {"id": "x/J1", "check": "components", "verdict": "PASS", "title": "J1 to wall",
               "reasons": [{"code": "certified", "message": "clearance >= 0.3 mm proved over the whole 12 mm stroke"},
                           {"code": "proved_with_cells", "message": "clearance >= 0.4 mm net"}, {"code": "clear", "message": "nothing near"}],
               "measured": {"value_mm": 0.5, "proved_lower_bound_mm": 0.4321987, "min_distance_mm": 0.5},
               "tolerance": {"stack": [], "proved_bound_mm": 0.3000005, "worst_checked_mm": 0.31}, "margin_mm": 0.2}

    def finding(self):
        from workbench.server.modules.ecad import EcadAdapter
        return EcadAdapter()._finding(copy.deepcopy(self.FINDING), {}, {}, "rerun")

    def test_a_bound_is_not_above_the_record(self):
        f = self.finding()
        low = {x["name"]: x["value"] for x in f["measured"] if x.get("bound") == "lower"}
        self.assertEqual(set(low), {"proved_lower_bound_mm", "proved lower bound over the tolerance box"})
        self.assertTrue(0.4321 < low["proved_lower_bound_mm"] <= 0.4321987 - 5e-7)                      # rounded to nearest there, and boxes
        self.assertTrue(0.2999 < low["proved lower bound over the tolerance box"] <= 0.3000005 - 5e-7)

    def test_of_other_files_nothing_is_proved(self):
        from workbench.server.modules.ecad import _nothing_proved
        f = self.finding()
        _nothing_proved(f)
        self.assertEqual([x["name"] for x in f["measured"] if x.get("bound") == "lower"], [])
        self.assertEqual(f["measured_raw"], {"value_mm": 0.5, "min_distance_mm": 0.5})
        self.assertIsNone(f["tolerance"]["proved_bound_mm"])
        self.assertNotRegex(f["what_happened"], r">= 0\.")
        self.assertIn("nothing near", f["what_happened"])
        self.assertIn("run the ECAD check again", f["proved_withheld"])
        self.assertEqual(f["module_outcome"]["value"], "PASS")                                                # as recorded; the review says stale


class Samples(unittest.TestCase):
    """`/api/probe`: whether the distance of a sample is proven was said in a sentence about all of them (request of the interface lane)."""

    def test_every_sample_says_whether_it_is_proven(self):
        import os
        import shutil
        import tempfile
        from workbench.server import closest, geometry, measure
        from workbench.tests import test_phase17_prove as P
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="p19s-")))
        self.addCleanup(shutil.rmtree, d, True)
        P.write_step(d / "a.step", {"ball": P.ball(0, 0, 0, 2), "near": P.box(3, -5, -5, 1, 10, 10), "round": P.ball(-13, 0, 0, 2), "plate": P.overlapping_holes()})
        model = geometry.load_model([str(d / "a.step")])["model_id"]
        motion = {"kind": "translation", "translation": {"direction": [1.0, 0.0, 0.0]}, "parameter": {"unit": "mm"}}

        def samples(against, values=(0.0, 0.5)):
            return measure.probe(model, motion, ["@1:ball"], [f"@1:{x}" for x in against], list(values))
        r = samples(["near", "round"])                                              # 3 - 2 = 1 mm to the wall, 0.5 after half a millimetre; 9 to the other
        self.assertEqual([(round(x["distance_mm"], 6), x["exact"], "at_least_mm" in x) for x in r["samples"]], [(1.0, True, False), (0.5, True, False)])
        self.assertNotIn("not proven", r["note"])
        whole = closest.Search.closest
        for proven, exact in ((0.4123456789, False), (5.0, True)):                  # a search that stops early, below the least distance and beyond it
            def short(q, *a, **k):
                got = whole(q, *a, **k)
                return got if min(q.x.curved_faces, q.y.curved_faces) == 0 and exact else dict(got, complete=False, proven_mm=proven)
            with mock.patch.object(closest.Search, "closest", short):
                r = samples(["near", "round"], [0.0])
            x = r["samples"][0]
            self.assertEqual((x["exact"], x.get("at_least_mm")), (exact, None if exact else 0.412345), x)
            self.assertEqual("not proven" in r["note"], not exact)
        x = samples(["plate"], [0.0])["samples"][0]                                 # not a valid solid: nothing measured on it means anything
        self.assertEqual((x["exact"], x["at_least_mm"]), (False, 0.0))


class WhatWouldHelp(unittest.TestCase):
    """The corrections of a check, one for each place that fails, and how they relate. `change` is the first one alone: who followed it still had the others."""
    HERE = Path(__file__).resolve().parents[1]
    FACE = "{o} reaches 0.100 mm into the path of {m} in {a} (its face at {a} = {at:.3f} mm, the plug's edge at {a} = 9.000 mm): move that {o} face by at least {mm:.3f} mm toward {d}"

    def finding(self, result, some):
        from workbench.server import evidence
        doc = evidence.build_evidence(result)
        self.assertEqual([u for u in doc["unsupported"] if u["code"] == "adapter_error"], [])
        return next(f for f in doc["findings"] if some in f["id"])

    def of(self, *asked):
        """The entries of a made-up check: (label, part, axis, height of the face, amount, direction) each, None for a pair without a correction."""
        from workbench.server import evidence
        out = []
        for k, x in enumerate(asked):
            text = x and self.FACE.format(o=x[1], m=x[0], a=x[2], at=x[3], mm=x[4], d=x[5])
            parts = [f"@1:m{k}", f"@1:{x[1]}" if x else "@1:o"]
            c = evidence._correction(text, {"change_mm": x[4], "direction": x[5]} if x else None, parts)
            out.append({"item": f"i{k}", "label": x[0] if x else f"m{k} / o", "text": text, "included_in": None, "amount_mm": x and x[4], **c})
        said = evidence._related(out)
        return [c["included_in"] for c in out], said

    def test_the_same_face_or_not(self):
        z = ("plate", "Z", 10.3)
        self.assertEqual(self.of(("a", *z, 0.1, "+Z"), ("b", *z, 0.6, "+Z"), ("c", *z, 0.6, "+Z")), (["i1", None, "i1"],
                         "The 0.600 mm for b include the 0.100 mm for a, the 0.600 mm for c: the same face of plate (Z = 10.300 mm), the same direction +Z."))
        each = "None of these settles another: each has to be seen to by itself."
        self.assertEqual(self.of(("a", *z, 0.1, "+Z"), ("b", "plate", "Z", 12.0, 0.6, "+Z")), ([None, None], each))          # a second face, as high up as it likes
        self.assertEqual(self.of(("a", *z, 0.1, "+Z"), ("b", "lid", "Z", 10.3, 0.6, "+Z")), ([None, None], each))              # another part
        got, said = self.of(("a", "rib", "Y", 1.0, 0.1, "+Y"), ("b", "rib", "Y", 3.0, 0.6, "-Y"))
        self.assertEqual((got, said), ([None, None], each + " rib is asked for both ways along Y: to move it as a whole cannot do both."))
        got, said = self.of(("a", *z, 0.1, "+Z"), ("b", *z, 0.6, "+Z"), ("c", "lid", "X", 1.0, 0.2, "-X"), None)
        self.assertEqual(got, ["i1", None, None, None])
        self.assertTrue(said.endswith("Apart from that none settles another: each has to be seen to by itself. For m3 / o the checker gives no correction."), said)
        self.assertEqual(self.of(("a", *z, 0.1, "+Z")), ([None], None))

    def test_what_a_sentence_says(self):
        from workbench.server.evidence import _correction as read
        two = ["@1:m", "@1:o"]
        both = "o reaches into the path of m on both Y sides (up to 0.200 mm), met at X = 3.000 mm: move each face outward by at least 0.500 mm (0.200 mm overlap + 0.3 mm requirement)"
        self.assertEqual(read(both, {"change_mm": 0.5, "direction": "+Y"}, two), {"part": "@1:o", "direction": "both Y sides", "checker_mm": 0.5, "at": None})
        static = "move the o surface near (1.00, -2.00, 3.00) at least 0.301 mm toward +X-Z (away from m), or m the other way; clearance 0.200 mm < 0.5 mm"
        self.assertEqual(read(static, None, two), {"part": "@1:o", "direction": "+X-Z", "checker_mm": 0.301, "at": None})
        for text in ("m and o overlap: separate them by the overlap plus 0.3 mm; section near (1.00, 2.00, 3.00)", "o touches m near XYZ (1.0, 2.0, 3.0)",
                     "move the mount under the hole at (1.00, 2.00) by +0.60 mm in X and -0.10 mm in Y, or move the board hole by -0.60 mm in X", None):
            self.assertEqual(read(text, None, two), {"part": None, "direction": None, "checker_mm": None, "at": None}, text)       # not told: not guessed

    def test_one_pair(self):
        import json
        res = json.loads((self.HERE / "examples/designer/revA.json").read_text())
        f = self.finding(res, "lower_module")
        c, = f["changes"]
        self.assertEqual((c["label"], c["part"], c["amount_mm"], c["direction"], c["at"], c["included_in"]),
                         ("module / cable_clip", "@1:cable_clip", 0.837, "+Y", {"axis": "Y", "mm": 3.5}, None))
        self.assertEqual((c["text"], c["item"]), (f["change"]["text"], f["change"]["item"]))
        # 0.5 into the path and 0.3 required, as expected.json says; what a PASS takes on top is test_phase19_enough.py's
        self.assertEqual({k: v for k, v in c["contains"].items() if k != "proof_mm" and v is not None}, {"overlap_mm": 0.5, "required_mm": 0.3, "band_mm": 0.005})
        self.assertAlmostEqual(sum(v for v in c["contains"].values() if v is not None), c["amount_mm"], places=6)
        self.assertEqual((c["checker_mm"], c["margin_mm"], c["direction_vector"]), (0.8, -0.8, [0.0, 1.0, 0.0]))
        self.assertIn("at least 0.800 mm", c["checker_text"])
        self.assertIsNone(f.get("changes_note"))
        (way,) = c["stretches"]                                                      # expected.json: below the floor for s from -25.295 to -12.705
        self.assertEqual((way["param"], way["unit"]), ("s", "mm"))
        self.assertAlmostEqual(way["from"], -25.295, delta=0.002)
        self.assertAlmostEqual(way["to"], -12.705, delta=0.002)

    def test_a_hinge_and_checks_without_a_correction(self):
        import json
        f = self.finding(json.loads((self.HERE / "examples/enclosure/enclosure/enclosure_interior.json").read_text()), "swing_door")
        c, = f["changes"]
        self.assertEqual((c["text"], c["part"], c["amount_mm"], c["direction"], c["included_in"]), (None,) * 5)
        self.assertEqual([(w["param"], w["unit"], round(w["from"], 3), round(w["to"], 3)) for w in c["stretches"]], [("theta", "deg", 17.206, 84.873)])
        self.assertEqual(f["changes_note"], "For door / enclosure (hinge door_hinge) the checker gives no correction.")
        self.assertIsNone(f.get("change"))
        log = json.loads((self.HERE / "tests/fixtures/results/field_logger.json").read_text())
        self.assertEqual([(c["text"], c["stretches"][0]["param"]) for c in self.finding(log, "remove_cover")["changes"]], [(None, "t")])
        self.assertEqual(self.finding(log, "c1_to_cover")["changes"][0]["amount_mm"], 0.306)
        holes = self.finding(log, "board_mounts")
        self.assertEqual({(c["part"], c["checker_mm"], c["amount_mm"], c["contains"], c["direction"], c["included_in"]) for c in holes["changes"]},
                         {("@1:housing", 0.6, None, None, "+X", None)})                          # what passes is not known of a hole: the words of the checker stay
        self.assertTrue(holes["changes_note"].endswith("All 4 ask the same of housing: 0.600 mm toward +X."), holes["changes_note"])
        for name in ("examples/designer/revB.json", "examples/enclosure/enclosure/enclosure_short_swing.json"):                    # PASS, INCONCLUSIVE
            from workbench.server import evidence
            for f in evidence.load_evidence(str(self.HERE / name))["findings"]:
                self.assertNotIn("changes", f, name)


class Protocol(unittest.TestCase):
    """The bare command line ends with 3 for a PASS that it measured and did not prove, and says so in its file (app/tests/test_phase19_words.py).
    The Workbench's own runs do not: their result file and exit code are the checker's, and the second run decides what is proven."""

    @classmethod
    def setUpClass(cls):
        from workbench.tests import test_phase17_prove as P
        cls.P = P
        P.Runs.setUpClass.__func__(cls)

    def test_two_walls_in_the_way(self):
        """A block of 2 mm between two walls, 0.3 mm from the one and 0.1 mm from the other; 0.4 asked for. Moving either wall alone does not help."""
        P = self.P
        p = P.Runs.project(self, {"block": P.box(0, 0, 0, 2, 2, 2), "left": P.box(-1.3, 0, 0, 1, 2, 2), "right": P.box(2.1, 0, 0, 1, 2, 2)},
                           P.GAP.format(a="block", b="left", floor=0.4).replace('against = ["left"]', 'against = ["left", "right"]'))
        j, _c, doc = P.Runs.run_it(self, p)
        f = doc["findings"][0]
        self.assertEqual(j.verdict, "FAIL")
        self.assertEqual([(c["label"], c["part"], c["direction"], c["included_in"], c["stretches"]) for c in f["changes"]],
                         [("block / left", "@1:left", "-X", None, []), ("block / right", "@1:right", "+X", None, [])])
        for c, need in zip(f["changes"], (0.1, 0.3)):                      # and the band of 0.005 at rest, rounded up to the next thousandth
            self.assertAlmostEqual(c["amount_mm"], need + 0.006, places=9)
            self.assertIn(f"at least {c['amount_mm']:.3f} mm", c["text"])
        self.assertEqual(f["changes_note"], "None of these settles another: each has to be seen to by itself.")
        worst = f["changes"][1]                                                        # the wall at 0.1 mm decides (audit of rc3, 1): the finding's own pair, amount and lines are those of it
        self.assertEqual((f["change"]["item"], f["margin"]["item"], f["statements"][0]["between"][1], f["change"]["text"]), (worst["item"], worst["item"], "@1:right", worst["text"]))
        lines = [x for x in f["lines"] if x.startswith("change: ")]                    # the checker's line of it names the same amount, wherever the window prints it
        self.assertEqual(lines, [f"change: {worst['text']}"])

    def test_the_cartridge(self):
        """examples/cartridge, revision A. The boss has its tip at Z 10.30; the connector's top is at 10.10 and the shield can's at 10.60, and 0.3 mm are asked
        for: the tip has to be at 10.40 for the one (0.10 up) and at 10.90 for the other (0.60 up). Both are the same face. The connector (X 28 to
        32) is below 0.295 from s = 2 - sqrt(0.295^2 - 0.2^2) = 1.783 to 8 + 0.217 = 8.217, the can (X 18 to 24) from 10 - 0.295 to 18 + 0.295."""
        import shutil
        import subprocess
        import tempfile
        from workbench.server import evidence, jobs, report
        d = Path(tempfile.mkdtemp(prefix="mc-cart-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        src = Path(__file__).resolve().parents[2] / "examples/cartridge"
        for n in ("cartridge.toml", "cartridge_revA.step"):
            (d / n).write_bytes((src / n).read_bytes())
        r = subprocess.run([str(jobs.MOTIONCHECK), "project", "check", str(d / "cartridge.toml"), "--quiet", "--brief", "--out", str(d / "revA.json")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        f = next(f for f in evidence.load_evidence(str(d / "revA.json"))["findings"] if "extract" in f["id"])
        self.assertEqual([(c["label"], c["part"], c["checker_mm"], c["direction"], c["at"], c["included_in"]) for c in f["changes"]],
                         [("connector / latch_boss", "@1:latch_boss", 0.1, "+Z", {"axis": "Z", "mm": 10.3}, "@1:shield_can | @1:latch_boss"),
                          ("shield_can / latch_boss", "@1:latch_boss", 0.6, "+Z", {"axis": "Z", "mm": 10.3}, None)])
        small, large = (c["amount_mm"] for c in f["changes"])
        self.assertEqual(large, 0.630)                                                     # 0.605 passes nothing: test_phase19_enough.py
        self.assertTrue(0.105 < small < 0.15, small)
        for c, a, b in zip(f["changes"], (1.783, 9.705), (8.217, 18.295)):
            (way,) = c["stretches"]
            self.assertAlmostEqual(way["from"], a, delta=0.003)
            self.assertAlmostEqual(way["to"], b, delta=0.003)
        self.assertEqual(f["changes_note"], f"The 0.630 mm for shield_can / latch_boss include the {small:.3f} mm for connector / latch_boss: the same face of latch_boss "
                                            "(Z = 10.300 mm), the same direction +Z.")
        self.assertEqual((f["change"]["item"], f["margin"]["item"]), ("@1:shield_can | @1:latch_boss",) * 2)                     # the old field: of the pair that the finding names (audit of rc3), not the first
        page = Path(report.build(str(d / "cartridge.toml"), [str(d / "revA.json")], dfma_results=[], out=str(d / "r.html"), historical=True)["path"]).read_text()
        page = html.unescape(re.sub(r"<[^>]*>", "", page))
        # (below 0.3 itself from 2 - sqrt(0.3^2 - 0.2^2) = 1.776, and from 10 - 0.3 for the can)
        for words in ("connector / latch_boss (s: below 0.300 mm from about 1.77", "; found below 0.295 mm from 1.78", "shield_can / latch_boss (s: below 0.300 mm from about 9.70", "at least 0.630 mm toward +Z", f["changes_note"], "the check has to run again"):
            self.assertIn(words, page)

    def test_a_curved_pass(self):
        """A ball of 2 mm and a wall 3 mm from its middle: 1 mm, 0.4 asked for. A true PASS, and curved."""
        import json
        import os
        import subprocess
        from workbench.server import evidence, jobs
        P = self.P
        p = P.Runs.project(self, {"ball": P.ball(0, 0, 0, 2), "wall": P.box(3, -5, -5, 1, 10, 10)}, P.GAP.format(a="ball", b="wall", floor=0.4))
        j, c, doc = P.Runs.run_it(self, p)
        self.assertEqual((j.verdict, j.exit_code, c["status"], c["reasons"]), ("PASS", 0, "current", []))
        self.assertAlmostEqual(doc["findings"][0]["margin"]["proved_mm"], 0.6, places=5)
        mine, log = json.loads(Path(j.outputs["result"]).read_text()), Path(j.outputs["log"]).read_text()
        self.assertNotIn("not_proven", mine)
        self.assertNotIn("not proven", log.lower())
        self.assertRegex(log, r"proved >= \+0\.5998\d*")                                          # 0.6000 in the record: in the log no higher than what it proves (review of rc2, W2)
        bare = p.parent / "bare.json"
        r = subprocess.run([str(jobs.MOTIONCHECK), "project", "check", str(p), "--quiet", "--out", str(bare)], capture_output=True, text=True,
                           env={**{k: v for k, v in os.environ.items() if k != "MOTIONCHECK_RUN_TWICE"}, "MOTIONCHECK_PYTHON": sys.executable})
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        theirs = json.loads(bare.read_text())
        self.assertEqual(theirs["not_proven"]["checks"], [{"id": "gap", "verdict": "INCONCLUSIVE", "checker_verdict": "PASS", "parts": ["ball"]}])
        self.assertEqual((theirs["verdict"]["overall"], theirs["verdict"]["checker_verdict"]), ("INCONCLUSIVE", "PASS"))

        def lasting(x):
            return {k: lasting(v) for k, v in x.items() if k != "seconds"} if isinstance(x, dict) else [lasting(v) for v in x] if isinstance(x, list) else x
        # The bare command line writes a proven number into its texts no higher than it is (review of rc2, W2), and states what it cannot prove as INCONCLUSIVE (audit of rc3); the file of a job
        # keeps the checker's words. Nothing else is different.
        from motioncheck import words
        self.assertIn("proven >= +0.6000 mm", json.dumps(mine))
        was, words._watching = words._watching, True
        try:
            lowered = words.texts(words.qualify({**json.loads(json.dumps(mine)), "not_proven": {"why": "", "checks": [{"id": "gap", "verdict": "PASS", "parts": ["ball"]}]}}))
        finally:
            words._watching = was
        self.assertEqual(lasting(lowered), lasting(theirs))
        shown = evidence.load_evidence(str(bare))
        self.assertEqual((shown["verdict"]["overall"], shown["findings"][0]["verdict"]), ("INCONCLUSIVE", "INCONCLUSIVE"))
        self.assertIn("not_proven", [x["code"] for x in shown["findings"][0]["reasons"]])
        self.assertEqual([w for w in shown["warnings"] if "not proven" in w], ["measured, and not proven, says the command line that wrote this result: gap"])
        self.assertFalse([w for w in doc["warnings"] if "not proven" in w])
        n = self.runner.submit({"kind": "compare", "before": str(bare), "after": j.outputs["result"], "out": str(p.parent / "c.json")})
        while n.state in ("queued", "running"):
            time.sleep(0.05)
        self.assertEqual((n.exit_code, n.verdict, "not_proven" in json.loads((p.parent / "c.json").read_text())), (0, None, False), n.error_reason)


if __name__ == "__main__":
    unittest.main()
