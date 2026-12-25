"""Phase-5 evidence (phase5/SPEC.md 4): witnesses, replay, longitudinal sections, the record / procedure /
fix pages, the run archive and the design-revision pairing.

Synthetic geometry only (build123d STEP files in a temp folder; the procedure fixture of
tests/fixtures/rigs/fixtures5.py with a Ø4.0 envelope reaching through a Ø4.3 bore with a Ø3.9 ridge).
Pages are graded with tests/fixtures/rigs/grade_report.py.
    bin/py -m unittest tests.test_report5
"""
import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

import contextlib
import io

import build123d as bd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "fixtures", "rigs"))

from motioncheck import archive as A  # noqa: E402
from motioncheck import pair as PAIR  # noqa: E402
from motioncheck import project_report as R  # noqa: E402
from motioncheck import replay as RP  # noqa: E402
from motioncheck import sections as S  # noqa: E402
from motioncheck import witnesses as W  # noqa: E402
from motioncheck.project_types import MotionContext  # noqa: E402
from motioncheck.step_loader import Leaf  # noqa: E402
import fixtures5 as FX  # noqa: E402

GRADER = os.path.join(ROOT, "tests", "fixtures", "rigs", "grade_report.py")


def grade(res, page, d):
    jp, hp = os.path.join(d, "g.json"), os.path.join(d, "g.html")
    with open(jp, "w") as fh:
        json.dump(res, fh)
    with open(hp, "w") as fh:
        fh.write(page)
    g = subprocess.run([sys.executable, GRADER, jp, hp], capture_output=True, text=True)
    return [ln for ln in g.stdout.splitlines() if ln.startswith("MISMATCH")], g.stdout


def at(shape, label, p):
    s = shape.moved(bd.Location(p))
    s.label = label
    return s


def scene(path, *solids):
    asm = bd.Compound(children=list(solids))
    asm.label = "assembly"
    assert bd.export_step(asm, path, timestamp="2026-01-01T00:00:00")


def run(toml):
    from motioncheck.project import load_project, run_project
    return json.loads(json.dumps(run_project(load_project(toml), progress=lambda *_: None)))


GATE_TOML = '''[project]
name = "gate"
units = "mm"
design_revision = "REV-7"
[inputs]
a = "gate.step"
[parts]
m = {input = "a", select = "mover"}
o = {input = "a", select = "gate"}
[[requirement]]
id = "travel"
kind = "insertion"
moving = "m"
direction = [1, 0, 0]
travel_mm = 8
min_clearance_mm = 0.25
obstacles = "*"
basis = "declared test value"
[[tolerance]]
id = "gate_shift"
kind = "placement"
parts = ["o"]
y_mm = [-1.4, 0]
applies_to = ["travel"]
basis = "declared test value"
'''

MID_TOML = '''[project]
name = "mid"
units = "mm"
[inputs]
a = "mid.step"
[parts]
m = {input = "a", select = "mover"}
o = {input = "a", select = "blocker"}
w = {input = "a", select = "wall"}
[[requirement]]
id = "travel"
kind = "insertion"
moving = "m"
direction = [1, 0, 0]
travel_mm = 8
min_clearance_mm = 0.25
obstacles = ["o"]
basis = "declared test value"
[[requirement]]
id = "static"
kind = "clearance"
parts = "m"
against = ["o", "w"]
min_clearance_mm = 0.25
basis = "declared test value"
'''


class Projects(unittest.TestCase):
    """Two small projects run through project.py: witnesses come out of the _witnesses hook."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = cls.tmp.name
        scene(os.path.join(d, "gate.step"), at(bd.Box(1, 1, 1), "mover", (0, 0, 0)), at(bd.Box(1, 1, 1), "gate", (4.2, 2, 0)))
        with open(os.path.join(d, "gate.toml"), "w") as fh:
            fh.write(GATE_TOML)
        scene(os.path.join(d, "mid.step"), at(bd.Box(1, 1, 1), "mover", (0, 0, 0)),
              at(bd.Box(.5, .5, .5), "blocker", (4.2, 0, 0)), at(bd.Box(1, 1, 1), "wall", (0, 0, 1.1)))
        with open(os.path.join(d, "mid.toml"), "w") as fh:
            fh.write(MID_TOML)
        cls.gate = run(os.path.join(d, "gate.toml"))
        cls.mid = run(os.path.join(d, "mid.toml"))
        for n, r in (("gate", cls.gate), ("mid", cls.mid)):
            with open(os.path.join(d, n + ".json"), "w") as fh:
                json.dump(r, fh)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def ws(self, res, rid):
        return {w["id"]: w for q in res["requirements"] if q["id"] == rid for w in q["witnesses"]}

    def test_motion_witnesses(self):
        ws = self.ws(self.mid, "travel")
        self.assertEqual(sorted(ws), ["travel/first_violation", "travel/interference", "travel/limiting"])
        fv = ws["travel/first_violation"]
        self.assertNotIn("error", fv)
        res = next(q for q in self.mid["requirements"] if q["id"] == "travel")["result"]
        self.assertEqual(fv["pose"]["stroke_mm"], res["first_violation"]["stroke_mm"])
        # blocker face at x 3.95; mover front at 0.5 + s: the gap 3.45 - s is a definite violation (< 0.245)
        self.assertAlmostEqual(fv["expected"]["distance_mm"], 3.45 - fv["pose"]["stroke_mm"], places=6)
        self.assertTrue(fv["expected"]["definite_violation"])
        self.assertLess(fv["expected"]["distance_mm"], 0.245)
        self.assertEqual(fv["mover"], {"solids": ["@1:mover"], "envelope": None, "key": "@1:mover"})
        self.assertEqual(fv["obstacle"]["solids"], ["@1:blocker"])
        self.assertEqual(fv["pose"]["mover_translation_mm"], [fv["pose"]["travel_mm"], 0.0, 0.0])
        self.assertEqual(fv["inputs"][0]["sha256"], self.mid["inputs"][0]["sha256"])
        it = ws["travel/interference"]
        self.assertGreater(it["expected"]["overlap_mm3"], W.VOL_TOL_MM3)
        s = it["pose"]["stroke_mm"]
        self.assertAlmostEqual(it["expected"]["overlap_mm3"], 0.25 * (s - 3.45), places=6)   # 0.5 x 0.5 x depth

    def test_static_witnesses(self):
        ws = self.ws(self.mid, "static")
        # mover vs wall: 0.1 mm gap in Z (FAIL below 0.25, no overlap); mover vs blocker 3.2 mm clear
        self.assertIn("static/first_violation", ws)
        w = ws["static/first_violation"]
        self.assertEqual(w["obstacle"]["solids"], ["@1:wall"])
        self.assertIsNone(w["pose"]["stroke_mm"])
        self.assertAlmostEqual(w["expected"]["distance_mm"], 0.1, places=6)
        self.assertAlmostEqual(w["expected"]["margin_mm"], -0.15, places=6)
        self.assertEqual(ws["static/limiting"]["obstacle"]["solids"], ["@1:wall"])

    def test_tolerance_worst_witness_offsets(self):
        ws = self.ws(self.gate, "travel")
        w = ws["travel/tolerance_worst"]
        self.assertEqual(w["pose"]["solid_offsets_mm"], {"@1:gate": [0.0, -1.4, 0.0]})
        self.assertEqual(w["pose"]["scenario"], {"gate_shift": {"x_mm": 0.0, "y_mm": -1.4, "z_mm": 0.0}})
        self.assertAlmostEqual(w["expected"]["margin_mm"], -0.25, places=6)       # the boxes share volume
        self.assertGreater(w["expected"]["overlap_mm3"], 0.0)
        self.assertEqual(w["reported"]["difference_mm"], 0.0)
        lim = ws["travel/limiting"]
        self.assertAlmostEqual(lim["expected"]["margin_mm"], 0.75, places=6)
        self.assertEqual(lim["reported"]["difference_mm"], 0.0)

    def test_replay_agrees_then_detects(self):
        for n, res in (("mid", self.mid), ("gate", self.gate)):
            rep = RP.replay(res, base_dir=self.d)
            self.assertEqual(rep["exit"], 0, [r for r in rep["witnesses"] if r["status"] != "agree"])
            self.assertTrue(all(abs(r["differences"]["distance_mm"]) <= 1e-9 for r in rep["witnesses"]))
        bad = copy.deepcopy(self.mid)
        bad["requirements"][0]["witnesses"][0]["expected"]["distance_mm"] += 1e-4
        rep = RP.replay(bad, base_dir=self.d)
        self.assertEqual(rep["exit"], 1)
        self.assertEqual([r["status"] for r in rep["witnesses"]][0], "disagree")
        bad = copy.deepcopy(self.mid)
        bad["requirements"][0]["witnesses"][1]["pose"]["mover_translation_mm"][0] -= 0.05
        self.assertEqual(RP.replay(bad, base_dir=self.d, witness_ids=["travel/interference"])["exit"], 1)
        rep = RP.replay(self.mid, base_dir=self.d, witness_ids=["nope"])
        self.assertEqual(rep["exit"], 3)

    def test_replay_cli_and_changed_input(self):
        out = os.path.join(self.d, "r.json")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = RP.main([os.path.join(self.d, "gate.json"), "--witness", "travel/tolerance_worst", "--out", out])
        self.assertEqual(rc, 0)
        rep = json.load(open(out))
        self.assertEqual(rep["kind"], "motioncheck.replay")
        self.assertEqual([r["id"] for r in rep["witnesses"]], ["travel/tolerance_worst"])
        moved = os.path.join(self.d, "gate_copy.step")
        with open(os.path.join(self.d, "gate.step"), "rb") as a, open(moved, "wb") as b:
            b.write(a.read() + b"\n")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = RP.main([os.path.join(self.d, "gate.json"), "--input", f"1={moved}"])
        self.assertEqual(rc, 3)

    def test_pages_grade_clean(self):
        for res in (self.mid, self.gate):
            page = R.render_project(res)
            bad, _ = grade(res, page, self.d)
            self.assertEqual(bad, [])
            self.assertIn('data-mc-panel="witnesses"', page)
            self.assertIn('data-mc-panel="quantities"', page)
            for q in ("first-failure", "worst-observed", "proved-bound"):
                self.assertIn(f'data-mc-quantity="{q}"', page)
        page = R.render_project(self.gate)
        self.assertIn('data-mc-field="design_revision" data-mc-value="&quot;REV-7&quot;">REV-7</span>', page)

    def test_archive(self):
        from motioncheck.project import load_project
        prj = load_project(os.path.join(self.d, "gate.toml"))
        path = A.write_archive(self.gate, prj, os.path.join(self.d, "arch"))
        run_id = os.path.basename(path)
        raw = open(os.path.join(path, "result.json"), "rb").read()
        self.assertRegex(run_id, r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")
        self.assertEqual(run_id[-8:], hashlib.sha256(raw).hexdigest()[:8])
        self.assertEqual(json.loads(raw), self.gate)
        names = sorted(os.listdir(path))
        self.assertEqual(names, ["MANIFEST.sha256", "manifest.json", "project.toml", "report.html", "result.json"])
        for ln in open(os.path.join(path, "MANIFEST.sha256")).read().splitlines():
            sha, name = ln.split("  ", 1)
            self.assertEqual(hashlib.sha256(open(os.path.join(path, name), "rb").read()).hexdigest(), sha, name)
        m = json.load(open(os.path.join(path, "manifest.json")))
        self.assertEqual((m["kind"], m["schema"], m["run_id"], m["design_revision"]), ("motioncheck.run_archive", 1, run_id, "REV-7"))
        self.assertEqual(m["inputs"][0]["sha256"], self.gate["inputs"][0]["sha256"])
        self.assertEqual(m["inputs"][0]["bytes"], os.path.getsize(os.path.join(self.d, "gate.step")))
        self.assertEqual(m["rules"][0]["id"], "travel")
        self.assertEqual(m["rules"][0]["overall"], "FAIL")
        self.assertRegex(m["tool"]["source_sha256"], r"^[0-9a-f]{64}$")
        self.assertIsNone(m["lock"])
        self.assertEqual(m["project"]["sha256"], hashlib.sha256(open(os.path.join(self.d, "gate.toml"), "rb").read()).hexdigest())

    def test_check_cli_archive_and_design_revision_option(self):
        from motioncheck.project import main as project_main
        out, arch = os.path.join(self.d, "cli.json"), os.path.join(self.d, "cli_arch")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = project_main(["check", os.path.join(self.d, "gate.toml"), "--out", out, "--archive", arch,
                               "--design-revision", "REV-9", "--quiet"])
        self.assertEqual(rc, 1)
        res = json.load(open(out))
        self.assertEqual(res["design_revision"], "REV-9")                  # the option wins over [project]
        (run,) = os.listdir(arch)
        m = json.load(open(os.path.join(arch, run, "manifest.json")))
        self.assertEqual(m["design_revision"], "REV-9")
        self.assertEqual(open(os.path.join(arch, run, "result.json"), "rb").read(), open(out, "rb").read())
        self.assertIn("REV-9", open(os.path.join(arch, run, "report.html")).read())

    def test_pair(self):
        elec = {"command": "check", "tool_version": "0.1.0", "result": "PASS", "finding_count": 0,
                "identity": {"tool": "circuitique", "tool_version": "0.1.0", "created_utc": "2026-12-02T09:03:08Z",
                             "files": [{"path": "/x/spec.yaml", "sha256": "a" * 64, "bytes": 3, "role": "spec"}]}}
        ep = os.path.join(self.d, "check.json")
        with open(ep, "w") as fh:
            json.dump(elec, fh)
        mp = os.path.join(self.d, "gate.json")
        out, page = os.path.join(self.d, "pair.json"), os.path.join(self.d, "pair.html")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = PAIR.main(["--design-revision", "REV-7", "--mechanical", mp, "--electrical", ep, "--out", out, "--html", page])
        self.assertEqual(rc, 0)
        p = json.load(open(out))
        self.assertEqual((p["kind"], p["consistent"], p["design_revision"]), ("motioncheck.design_pair", True, "REV-7"))
        self.assertEqual(p["mechanical"]["verdict"]["overall"], "FAIL")
        self.assertEqual(p["electrical"]["result"], "PASS")
        self.assertEqual(p["electrical"]["files"][0]["role"], "spec")
        self.assertNotIn("verdict", p)                    # never combined
        self.assertNotIn("<script", open(page).read())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(PAIR.main(["--design-revision", "REV-8", "--mechanical", mp, "--electrical", ep]), 3)
        nodr = copy.deepcopy(self.gate)
        nodr["design_revision"] = None
        np_ = os.path.join(self.d, "nodr.json")
        with open(np_, "w") as fh:
            json.dump(nodr, fh)
        p = PAIR.pair("REV-7", np_, ep)
        self.assertFalse(p["consistent"])
        self.assertIn("states no design_revision", p["problems"][0])


class Procedure(unittest.TestCase):
    """The tool-approach fixture: envelope witnesses, longitudinal sections, the procedure page."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.res = json.loads(json.dumps(FX.procedure_result(cls.tmp.name)))
        cls.q = cls.res["procedures"][0]["operations"][0]["requirement"]
        cls.page = R.render_project(cls.res)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_envelope_witnesses_analytic(self):
        ws = {w["id"]: w for w in self.q["witnesses"]}
        fv = ws["service/reach_screw/first_violation"]
        self.assertEqual(fv["mover"]["solids"], [])
        env = fv["mover"]["envelope"]
        self.assertEqual((env["name"], env["diameter_mm"], env["length_mm"], env["tip_mm"]), ("ph_tip", 4.0, 2.0, [0.0, 0.0, 10.2]))
        self.assertEqual(fv["pose"]["tip_xyz_mm"], [0.0, 0.0, 3.91])
        self.assertAlmostEqual(fv["expected"]["distance_mm"], 0.09, places=6)       # -6.2 - s at s = -6.29
        self.assertAlmostEqual(fv["expected"]["margin_mm"], -0.01, places=6)
        it = ws["service/reach_screw/interference"]
        self.assertAlmostEqual(it["expected"]["overlap_mm3"], FX.RIDGE_OVERLAP_AT_61, places=5)

    def test_envelope_measured_without_record(self):
        q = copy.deepcopy(self.q)
        q.pop("record")
        with tempfile.TemporaryDirectory() as d:
            _, ctx, _ = FX.build_scene(d)
            ws = W.compute(q, ctx)
        env = ws[0]["mover"]["envelope"]
        self.assertEqual(env["source"], "measured from the envelope solid")
        self.assertAlmostEqual(env["diameter_mm"], 4.0, places=9)
        self.assertAlmostEqual(env["length_mm"], 2.0, places=9)
        self.assertEqual([round(c, 9) for c in env["tip_mm"]], [0.0, 0.0, 10.2])

    def test_replay_envelopes(self):
        rep = RP.replay(self.res, base_dir=self.tmp.name)
        self.assertEqual(rep["exit"], 0, rep["witnesses"])
        self.assertEqual(len(rep["witnesses"]), 3)            # head_gap carries none
        self.assertTrue(all(r["path"].startswith("procedures[service].operations[reach_screw].requirement.witnesses[")
                            for r in rep["witnesses"]))

    def test_longitudinal_sections(self):
        secs = {s["id"]: s for s in self.q["sections"]}
        lon = secs["service/reach_screw/nominal_failure/longitudinal"]
        tr = secs["service/reach_screw/nominal_failure"]
        self.assertEqual((tr["cut"], lon["cut"]), ("transverse", "longitudinal"))
        self.assertEqual(lon["role"], "nominal_failure")
        self.assertTrue(lon["gap_vector"]["axial"])
        self.assertEqual(lon["plane"]["normal"], [0.0, 1.0, 0.0])                    # u = Z, w = 0 -> X; Z x X = Y
        self.assertEqual(lon["plane"]["label"], "Y = 0.00")
        self.assertAlmostEqual(lon["gap_mm"], 0.09, places=6)
        mu, ou = lon["points"]["mover_uv"], lon["points"]["obstacle_uv"]
        self.assertAlmostEqual(math.dist(mu, ou), 0.09, places=6)                   # the gap is drawn at full length
        self.assertNotIn("cut_offset_mm", lon["mover"])
        self.assertEqual(tr["mover"].get("cut_offset_mm"), -0.09)                    # the transverse cut is auxiliary
        self.assertEqual(lon["pose_detail"]["tip_xyz_mm"], [0.0, 0.0, 3.91])
        self.assertFalse(lon["limiting_pose"]["same_pose"])
        self.assertEqual(lon["limiting_pose"]["stroke_mm"], 8.0)

    def test_markers_on_their_surfaces(self):
        """phase5 FIXES_AFTER_RUN1: at the overlapping limiting pose the kernel's mover point lies inside the mover;
        the marker is drawn on its surface and the section keeps its kernel orientation (still axial)."""
        secs = {s["id"]: s for s in self.q["sections"]}
        lim = secs["service/reach_screw/nominal_limiting"]
        self.assertTrue(any("nearest point of its surface" in n for n in lim.get("notes") or []), lim.get("notes"))
        self.assertIn("service/reach_screw/nominal_limiting/longitudinal", secs)

    def test_page(self):
        with tempfile.TemporaryDirectory() as d:
            bad, out = grade(self.res, self.page, d)
        self.assertEqual(bad, [], out)
        self.assertNotIn("<script", self.page.lower())
        self.assertNotIn("data-mc-section=", self.page)                             # operation figures: own attribute
        self.assertEqual(self.page.count('data-mc-op-section="'), len(self.q["sections"]))
        fb = re.search(r'data-mc-panel="first-blocked">(.*?)</div>', self.page, re.S).group(1)
        for f in ("procedures[service].first_blocked.operation", "procedures[service].first_blocked.pose.stroke_mm",
                  "procedures[service].first_blocked.pose.tip_xyz_mm[2]", "procedures[service].first_blocked.dependents[0]",
                  "procedures[service].first_blocked.pair[1]", "procedures[service].first_blocked.margin_mm"):
            self.assertIn(f'data-mc-field="{f}"', fb)
        st = re.search(r'data-mc-panel="states">(.*?)</div>', self.page, re.S).group(1)
        self.assertIn("assumed, not checked", st)
        self.assertIn('data-mc-requirement="service/lift_cover"', self.page)
        self.assertIn('data-mc-field="procedures[service].operations[lift_cover].blocked_by[0]"', self.page)
        self.assertIn('data-mc-field="procedures[service].operations[reach_screw].requirement.sections[3].cut" '
                      'data-mc-value="&quot;longitudinal&quot;"', self.page)
        self.assertIn("pose differs from the limiting item", self.page)
        inf = re.search(r'data-mc-panel="informational-failures">(.*?)</div>', self.page, re.S).group(1)
        self.assertIn('data-mc-field="procedures[service].informational_failures[0].operation"', inf)
        self.assertIn('data-mc-field="procedures[service].informational_failures[0].margin_mm"', inf)
        self.assertNotIn("head_gap", fb)                                            # P5-E2: never the first blocked
        self.assertIn('data-mc-field="procedures[service].operations[head_gap].effective_required"', self.page)
        self.assertIn('data-mc-field="procedures[service].operations[reach_screw].required_by[0]"', self.page)
        self.assertIn("no [[requirement]]: the verdict is over procedures only", self.page)   # P5-E3
        self.assertIn("Candidate correction", self.page)
        self.assertIn("an axial position (seat height, stop, end of travel) is a candidate", self.page)


class RecordAndFix(unittest.TestCase):
    """SPEC 1.8 record and SPEC 1.7 fix statuses on synthetic results."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = cls.tmp.name
        scene(os.path.join(d, "gate.step"), at(bd.Box(1, 1, 1), "mover", (0, 0, 0)), at(bd.Box(1, 1, 1), "gate", (4.2, 2, 0)))
        with open(os.path.join(d, "gate.toml"), "w") as fh:
            fh.write(GATE_TOML)
        cls.base = run(os.path.join(d, "gate.toml"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_record_panel(self):
        res = FX.record_result(self.base)
        page = R.render_project(res)
        bad, out = grade(res, page, self.d)
        self.assertEqual(bad, [], out)
        rec = re.search(r'data-mc-panel="record">(.*)', page, re.S).group(1)
        P = "requirements[travel].record"
        for f in (f"{P}.gate.blocking[0].code", f"{P}.gate.blocking[0].rule", f"{P}.gate.blocking[0].alias",
                  f"{P}.gate.blocking[0].candidate_rebind.command", f"{P}.dependencies[1].status",
                  f"{P}.tolerances.not_applied[0].reason", f"{P}.proof.required", f"{P}.proof.obtained",
                  f"{P}.occurrences[1].count", f"{P}.frame.inputs[0].sha256", f"{P}.semantic_sha256"):
            self.assertIn(f'data-mc-field="{f}"', rec)
        self.assertIn("motioncheck project rebind alias.toml gate --to gate_v2 --reason TEXT --confirm", rec)
        self.assertIn("required proof not obtained", rec)
        self.assertIn('data-mc-field="requirements[travel].overall"', page)
        self.assertIn("design revision:", page)
        self.assertIn("not stated", page)

    def comparison(self, fix, definition_changed=False):
        res = copy.deepcopy(self.base)
        row = {"id": "travel", "kind": "insertion", "presence": "both", "definition_changed": definition_changed,
               "nominal": {"before": "FAIL", "after": "PASS", "change": "resolved_failure"},                    # (as the earlier versions wrote it: transitions.renamed reads it)
               "tolerance": {"before": None, "after": None, "change": None},
               "margin": {"nominal": {"before": -0.25, "after": 0.75}, "nominal_proved": {"after": 0.7}}}
        if fix is not None:
            row.update(fix=fix, semantic_changed=fix["status"] == "requirement_changed",
                       definition_changes=[{"field": "travel_mm", "before": 8, "after": 2}] if fix["status"] == "requirement_changed" else [],
                       binding_changes=[])
        sm = {"new_failures": 0, "resolved_failures": 1, "reduced_margins": 0, "lines": []}
        if fix is not None:
            sm["verified_fixes"] = int(fix["status"] == "verified_fix")
            sm["unverified_resolutions"] = [] if fix["status"] == "verified_fix" else [
                {"id": "travel", "status": fix["status"], "why": fix["why"]}]
        res["comparison"] = {"kind": "motioncheck.comparison", "before": {"file": "before.json", "inputs": res["inputs"]},
                             "after": {"inputs": res["inputs"]}, "requirements": [row], "summary": sm}
        return res

    def fixblock(self, page):
        return re.search(r'data-mc-block="transition">(.*?)</table>', page, re.S).group(1)

    def test_a_file_that_credits_a_fix(self):
        """A result of an earlier version holds a credit: its page states what was recorded, and repeats no word of it (independent review of rc2, W1)."""
        res = self.comparison({"status": "verified_fix", "credited": True, "why": "like for like, with a confirmed binding",
                               "after_proof": {"required": "tolerance", "obtained": "tolerance_proved", "complete": True}})
        page = R.render_project(res)
        fx = self.fixblock(page)
        self.assertIn("Recorded as FAIL before and as PASS after.", fx)
        self.assertIn("that a change of the design is the reason", fx)
        for word in ("verified_fix", "like for like", "confirmed binding", "credited", "tolerance_proved"):
            self.assertNotIn(word, fx)
        self.assertNotIn("fix.after_proof", page)
        self.assertEqual(grade(res, page, self.d)[0], [])
        now = self.comparison(None, definition_changed=False)                                                    # and one of this version, with the names of this version
        now["comparison"]["requirements"][0]["nominal"]["change"] = "fail_before_pass_after"
        now["comparison"]["summary"]["fail_before_pass_after_count"] = now["comparison"]["summary"].pop("resolved_failures")
        page = R.render_project(now)
        self.assertIn("Recorded as FAIL before and as PASS after.", self.fixblock(page))
        self.assertEqual(grade(now, page, self.d)[0], [])

    def test_what_keeps_it_from_being_the_same_check(self):
        for st, says in (("requirement_changed", "that the requirement is the same"), ("reviewed_remap", "a selection was changed between the two runs"),
                         ("binding_changed", "its selection is not settled"), ("nominal_only", "that it holds with the tolerances"),
                         ("proof_incomplete", "looked at everything it had to"), ("same_geometry", "every input file is the same, byte for byte")):
            page = R.render_project(self.comparison({"status": st, "credited": False, "why": f"because {st}"}))
            fx = self.fixblock(page)
            self.assertIn(says, fx, st)
            self.assertNotIn("fix verified by", fx.lower(), st)
            self.assertIn("none is tried until the check runs again", page)
        self.assertIn('data-mc-field="comparison.requirements[0].definition_changes[0].field"',
                      R.render_project(self.comparison({"status": "requirement_changed", "credited": False, "why": "w"})))

    def test_legacy_comparison(self):
        """No `fix` (a comparison made before phase 5): the same page; another definition is another requirement."""
        self.assertNotIn("that the requirement is the same", self.fixblock(R.render_project(self.comparison(None, definition_changed=False))))
        self.assertIn("that the requirement is the same", self.fixblock(R.render_project(self.comparison(None, definition_changed=True))))

    def test_a_credit_in_the_summary_alone(self):
        res = self.comparison({"status": "verified_fix", "credited": True, "why": "w"})
        res["comparison"]["requirements"][0].pop("fix")
        page = R.render_project(res)
        self.assertIn("Recorded as FAIL before and as PASS after.", self.fixblock(page))
        self.assertNotIn("1 verified", page)


class SectionGeometry(unittest.TestCase):
    def test_axial_criterion(self):
        u = (0.0, 0.0, -1.0)
        self.assertTrue(S.axial_gap((0, 0, 1), (0, 0, 0.75), u)["axial"])                 # purely axial
        self.assertTrue(S.axial_gap((0, 0, 1), (0.071, 0, 0.766), u)["axial"])            # 0.957 of the length
        self.assertFalse(S.axial_gap((0, 0, 1), (0.5, 0, 0.6), u)["axial"])               # 0.62 of it
        self.assertTrue(S.axial_gap((0, 0, 0), (0.005, 0, 0), u)["axial"])                # transverse <= 0.01
        self.assertFalse(S.axial_gap((0, 0, 0), (0.02, 0, 0), u)["axial"])

    def test_longitudinal_normal(self):
        self.assertEqual(S.longitudinal_normal((0, 0, 1), (0, 0, 0.5), (0, 0, -1)), (0.0, 1.0, 0.0))   # w = 0: X
        self.assertEqual(S.longitudinal_normal((0, 0, 1), (0.1, 0, 0.5), (0, 0, -1)), (0.0, 1.0, 0.0))  # w along X
        n = S.longitudinal_normal((0, 0, 1), (0, 0.1, 0.5), (0, 0, -1))                                 # w along Y
        self.assertEqual(tuple(round(c, 12) for c in n), (1.0, 0.0, 0.0))
        self.assertEqual(S.longitudinal_normal((0, 0, 0), (1, 0, 0), (1, 0, 0)), (0.0, 0.0, 1.0))      # u = X: w = Y
        n = S.longitudinal_normal((0, 0, 0), (0, 0, 1), (1, 0, 0))                                      # w along Z
        self.assertEqual(tuple(round(c, 12) + 0.0 for c in n), (0.0, 1.0, 0.0))

    def test_transverse_gap_gets_no_longitudinal(self):
        """A mover passing a wall to its side (phase-4 MotionSection geometry): one transverse section."""
        def box(x0, x1, y0, y1, z0, z1):
            return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0))).wrapped
        m = Leaf(path="mover", label="mover", ancestors=(), shape=box(0, 10, -30, -20, 0, 10), slot=1, file="", node="mover")
        o = Leaf(path="wall", label="wall", ancestors=(), shape=box(10.5, 20, -5, 5, 0, 10), slot=1, file="", node="wall")
        it = {"key": "@1:mover | @1:wall", "kind": "pair", "parts": ["@1:mover", "@1:wall"], "status": "PASS",
              "requirement_mm": 0.25, "margin_mm": 0.25,
              "where": {"xyz_mm": [10.5, 0.0, 5.0], "mover_xyz_mm": [10.0, 0.0, 5.0], "at_stroke_mm": 25.0}}
        req = {"id": "push", "items": [it], "margin": {"item": it["key"], "margin_mm": 0.25}, "tolerance": None, "result": {}}
        ctx = MotionContext(requirement_id="push", kind="insertion", asm=SimpleNamespace(leaves=[m, o]), band=0.005,
                            tolerances=[], budget=None, nominal_items=[], movers=[m], obstacles=[o], min_clearance=0.25,
                            rule=SimpleNamespace(direction=(0.0, 1.0, 0.0), start=0.0, travel=40.0))
        secs = S.compute(req, ctx)
        self.assertEqual([(s["id"], s["cut"]) for s in secs], [("push/nominal_limiting", "transverse")])
        self.assertFalse(secs[0]["gap_vector"]["axial"])
        self.assertTrue(secs[0]["limiting_pose"]["same_pose"])
        self.assertEqual(secs[0]["pose"], {"stroke_mm": 25.0, "travel_mm": 25.0, "scenario": None})   # phase-4 shape kept


if __name__ == "__main__":
    unittest.main()
