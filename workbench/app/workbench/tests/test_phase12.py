"""Phase 12 server behaviour (phase12/SPEC.md I2, I3, I7, I8, 5, 7, 8): cancellation, exit 4, staleness, mcdfma
classification and adapter, the report.

Run from the repository root:  bin/py -m unittest workbench.tests.test_phase12 -v
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp(prefix="wb-p12-home-"))

from workbench.server import dfma, jobs, report  # noqa: E402
from workbench.tests._again import again  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
POD = ROOT / "examples" / "phase12" / "sensor_pod"

FAKE = """#!/bin/sh
# fake checker: FAKE_MODE sleep | crash4 | pass_late
out=""
while [ $# -gt 0 ]; do [ "$1" = "--out" ] && out="$2"; shift; done
case "$FAKE_MODE" in
  sleep) sleep 30; printf '{"kind":"motioncheck.project_result","verdict":{"overall":"PASS"}}' > "$out"; exit 0 ;;
  crash4) echo "Traceback: boom" >&2; exit 4 ;;
esac
exit 2
"""


class Runner(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="wb-p12-"))
        fake = self.d / "fake_motioncheck"
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self._orig = jobs.MOTIONCHECK
        jobs.MOTIONCHECK = fake
        self.proj = self.d / "p.toml"
        self.proj.write_text('[project]\nname = "x"\nunits = "mm"\n[inputs]\na = "a.step"\n')
        (self.d / "a.step").write_text("ISO-10303-21;")
        self.runner = jobs.JobRunner(runs_root=self.d / "runs")

    def tearDown(self):
        jobs.MOTIONCHECK = self._orig
        os.environ.pop("FAKE_MODE", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def wait(self, jid, states=("done", "cancelled"), t=120):
        t0 = time.time()
        while time.time() - t0 < t:
            j = self.runner.get(jid)
            if j["state"] in states:
                return j
            time.sleep(0.05)
        self.fail(f"job {jid} did not finish")

    def test_cancel_running_job_is_never_a_verdict(self):
        os.environ["FAKE_MODE"] = "sleep"
        j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        t0 = time.time()
        while self.runner.get(j.id)["state"] != "running" and time.time() - t0 < 60:
            time.sleep(0.05)
        self.runner.cancel(j.id)
        d = self.wait(j.id)
        self.assertEqual(d["state"], "cancelled")
        self.assertIsNone(d["verdict"])
        self.assertIn("CANCELLED", d["outcome"])
        self.assertLess(time.time() - t0, 15)          # the sleeping process group was killed, not awaited

    def test_cancel_queued_job(self):
        os.environ["FAKE_MODE"] = "sleep"
        a = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        b = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        self.runner.cancel(b.id)
        self.assertEqual(self.runner.get(b.id)["state"], "cancelled")
        self.runner.cancel(a.id)
        self.wait(a.id)

    def test_exit_4_is_error(self):
        os.environ["FAKE_MODE"] = "crash4"
        j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        d = self.wait(j.id)
        self.assertEqual(d["verdict"], "ERROR")
        self.assertIn("exit 4", d["error_reason"])

    def test_input_hashes_are_recorded(self):
        os.environ["FAKE_MODE"] = "crash4"
        j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        d = self.wait(j.id)
        self.assertIn(str(self.proj.resolve()), d["inputs_sha"])
        self.assertTrue(any(k.endswith("a.step") for k in d["inputs_sha"]))


class Classification(unittest.TestCase):
    def test_mcdfma_results(self):
        d = Path(tempfile.mkdtemp(prefix="wb-p12c-"))
        p = d / "r.json"
        start = time.time() - 1
        p.write_text(json.dumps({"tool": "mcdfma", "schema": "mcdfma.result/1", "verdict": "FAIL"}))
        c = jobs.classify(1, str(p), start, "mcdfma.result")
        self.assertIsNone(c["verdict"])                       # P12-E4: a quarantined engine issues no job verdict
        self.assertEqual(c["engine_verdict"], "FAIL")
        self.assertEqual(jobs.classify(0, str(p), start, "mcdfma.result")["verdict"], "ERROR")   # exit disagrees
        self.assertEqual(jobs.classify(4, str(p), start, "mcdfma.result")["verdict"], "ERROR")
        p.write_text(json.dumps({"tool": "other", "verdict": "PASS"}))
        self.assertEqual(jobs.classify(0, str(p), start, "mcdfma.result")["verdict"], "ERROR")
        shutil.rmtree(d, ignore_errors=True)


class Staleness(unittest.TestCase):
    def test_changed_input_makes_result_stale(self):
        d = Path(tempfile.mkdtemp(prefix="wb-p12s-"))
        for f in ("sensor_pod.toml", "sensor_pod_revA.step"):
            shutil.copy(POD / f, d)
        out = d / "r.json"
        rc = subprocess.run([str(ROOT / "bin" / "motioncheck"), "project", "check", str(d / "sensor_pod.toml"),
                             "--out", str(out)], capture_output=True, timeout=600).returncode
        self.assertEqual(rc, 1)
        self.assertFalse(jobs.staleness(str(out))["stale"])
        with open(d / "sensor_pod.toml", "a") as fh:
            fh.write("\n# edited\n")
        st = jobs.staleness(str(out))
        self.assertTrue(st["stale"])
        self.assertTrue(any("project" in r for r in st["reasons"]))
        shutil.rmtree(d, ignore_errors=True)


class RevisionRun(unittest.TestCase):
    """review12 D1: a result made with "Load revision…" (an input override) is not the project's current verdict, and
    the report must say so and list the STEP the result actually checked."""

    def test_revision_result_is_not_the_projects_verdict(self):
        d = Path(tempfile.mkdtemp(prefix="wb-p12r-"))
        for f in ("sensor_pod.toml", "sensor_pod_revA.step", "sensor_pod_revB.step"):
            shutil.copy(POD / f, d / f)
        (d / "results").mkdir()
        out = d / "results" / "20990101T000000Z-motioncheck.json"
        rc = subprocess.run([str(ROOT / "bin" / "motioncheck"), "project", "check", str(d / "sensor_pod.toml"),
                             "--input", f"a={d / 'sensor_pod_revB.step'}", "--out", str(out)],
                            capture_output=True, timeout=600).returncode
        # rev B passes. (Phase 19: 3 and not 0, the bare command line measured it beside a curved housing and proves nothing there)
        self.assertEqual(rc, 3)
        v = json.loads(out.read_text())["verdict"]                                                # a curved part, and no second run that proves it (audit of rc3, 2)
        self.assertEqual((v["overall"], v["checker_verdict"]), ("INCONCLUSIVE", "PASS"))
        st = jobs.staleness(str(out))
        self.assertTrue(st["stale"])
        self.assertTrue(st["revision"])
        self.assertTrue(any("sensor_pod_revB.step" in r and "revision" in r for r in st["reasons"]))
        # Phase 14 (audit A05): a selected non-current result prints only as an explicit historical export
        html = Path(report.build(str(d / "sensor_pod.toml"), [str(out)], [], str(d / "r.html"),
                                 historical=True)["path"]).read_text()
        self.assertIn("STALE", html)
        self.assertIn("sensor_pod_revB.step", html)              # the input the result checked is listed
        # adopting the revision (the project now declares rev B) makes the same result current
        t = (d / "sensor_pod.toml").read_text().replace("sensor_pod_revA.step", "sensor_pod_revB.step")
        (d / "sensor_pod.toml").write_text(t)
        st2 = jobs.staleness(str(out))
        self.assertFalse(st2["revision"])
        self.assertTrue(st2["stale"])                            # the project file itself changed after the run
        shutil.rmtree(d, ignore_errors=True)


GEOMETRY = ROOT / "workbench" / "tests" / "fixtures" / "geometry"


class Review12Defects(unittest.TestCase):
    """Part names that repeat or collide, two board patterns, and a DFMA file without CAD."""

    def _project(self, step):
        from workbench.server import authoring as A, geometry as G
        d = tempfile.mkdtemp(prefix="wb-p12x-")
        p = A.new_project(os.path.join(d, "x"), "x", [str(step)])
        info = G.load_model([os.path.join(os.path.dirname(p), "inputs", os.path.basename(step))])
        return A, p, info, G.get_model(info["model_id"])

    def test_d5_aliases_keep_the_occurrence_index(self):
        A, p, info, model = self._project(GEOMETRY / "identity_brackets.step")
        key = {s["selector"]: s["key"] for s in info["solids"]}
        for sel, cid in (("bracket[2]", "c2"), ("bracket[1]", "c1"), ("frame/bracket", "c3")):
            spec = {"form": "clearance", "id": cid, "parts": {"parts": [{"solid": key[sel]}], "against": "*"},
                    "values": {"min_clearance_mm": 0.5}}
            A.apply(p, {"op": "put", "spec": spec}, model=model, commit=True)
        parts = A.open_document(p)["parts"]
        names = {x["alias"]: x["select"] for x in parts}
        self.assertEqual(names.get("bracket_2"), ["bracket[2]"])
        self.assertEqual(names.get("bracket_1"), ["bracket[1]"])
        self.assertEqual(names.get("bracket"), ["frame/bracket"])

    def test_d6_d7_collision_is_reported_and_refused_for_node_picks(self):
        A, p, info, model = self._project(GEOMETRY / "identity_collision.step")
        self.assertTrue(any("occurrence path" in w for w in info["warnings"]))
        spec = {"form": "clearance", "id": "c", "parts": {"parts": [{"node": "bracket[2]", "slot": 1}],
                                                          "against": "*"}, "values": {"min_clearance_mm": 0.5}}
        r = A.apply(p, {"op": "put", "spec": spec}, model=model, commit=False)
        self.assertTrue(any(x["code"] == "part_selector_collision" for x in r["problems"]) or
                        any(x["code"].startswith("part_") for x in r["problems"]), r["problems"])
        with self.assertRaises(A.AuthoringError):
            A.apply(p, {"op": "put", "spec": spec}, model=model, commit=True)

    def test_d8_two_pcb_patterns_do_not_crash_recognition(self):
        from workbench.server import features, geometry as G
        info = G.load_model([str(GEOMETRY / "caddy_revA.step")])
        r = features.recognize(info["model_id"])
        self.assertEqual(r["errors"], [])
        ids = [x["id"] for x in r["pcb_patterns"]]
        self.assertGreaterEqual(len(ids), 2)
        self.assertEqual(ids, sorted(ids))

    def test_d10_dfma_file_without_cad_runs_itself(self):
        d = Path(tempfile.mkdtemp(prefix="wb-p12y-"))
        f = d / "x.dfma.toml"
        f.write_text('[project]\nname = "no cad"\n')
        self.assertEqual(dfma.revision_copy(str(f), {0: "/nowhere.step"}, str(d / "run")), str(f))


class RealJobOwnership(unittest.TestCase):
    """review12 D2 with the real checker: a genuine run is accepted (with and without a revision override); a result of
    the same project recorded for another STEP is not this job's output (ERROR)."""

    def test_real_runs_are_accepted_and_foreign_step_result_is_not(self):
        d = Path(tempfile.mkdtemp(prefix="wb-p12o-"))
        for f in ("sensor_pod.toml", "sensor_pod_revA.step", "sensor_pod_revB.step"):
            shutil.copy(POD / f, d / f)
        runner = jobs.JobRunner(runs_root=d / "runs")

        def run(req):
            return again(lambda: run_once(req))

        def run_once(req):
            j = runner.submit(req)
            for _ in range(3000):
                g = runner.get(j.id)
                if g["state"] in ("done", "cancelled"):
                    return g
                time.sleep(0.1)
            self.fail("job did not finish")

        a = run({"kind": "project_check", "project": str(d / "sensor_pod.toml")})
        self.assertEqual(a["verdict"], "FAIL", a.get("error_reason"))
        b = run({"kind": "project_check", "project": str(d / "sensor_pod.toml"),
                 "inputs": {"a": str(d / "sensor_pod_revB.step")}})
        self.assertEqual(b["verdict"], "PASS", b.get("error_reason"))
        # a rev B result of the same project, injected as the output of a plain rev A job
        doc = json.loads(Path(b["outputs"]["result"]).read_text())
        fake = d / "inject.json"
        fake.write_text(json.dumps(doc))
        job = jobs.Job.__new__(jobs.Job)
        job.argv = ["motioncheck", "project", "check", str(d / "sensor_pod.toml")]
        job.inputs_sha = {f: jobs.sha256_file(f) for f in jobs.project_inputs(str(d / "sensor_pod.toml"))}
        self.assertIsNotNone(jobs._result_mismatch(str(fake), job))
        job.inputs_sha = {f: jobs.sha256_file(f) for f in
                          jobs.project_inputs(str(d / "sensor_pod.toml"), {"a": str(d / "sensor_pod_revB.step")})}
        self.assertIsNone(jobs._result_mismatch(str(fake), job))
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
