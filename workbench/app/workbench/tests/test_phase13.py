"""phase13/SPEC.md A1 (rigid groups), J5 (read-only examples over HTTP) and J2 (calculator outcomes never reach the
MotionCheck side)."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp(prefix="wb-p13b-home-"))

from workbench.server import authoring as A  # noqa: E402
from workbench.tests._again import again  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
POD = REPO / "examples" / "phase12" / "sensor_pod"


def pod_copy():
    d = Path(tempfile.mkdtemp(prefix="pod-"))
    for n in ("sensor_pod.toml", "sensor_pod_revA.step"):
        shutil.copy(POD / n, d / n)
    return d / "sensor_pod.toml"


class Groups(unittest.TestCase):
    def test_create_use_and_delete_guard(self):
        p = pod_copy()
        r = A.apply(str(p), {"op": "put_group", "name": "inner", "members": [{"alias": "connector"}, {"alias": "battery"}],
                             "basis": "moves as one"}, commit=True)
        self.assertEqual(r["validation"]["status"], "ok")
        doc = A.open_document(str(p))
        self.assertEqual(doc["groups"][0]["members"], ["connector", "battery"])
        # use the group as the moving part of a move: the checker's loader accepts it
        spec = {"form": "move", "id": "lift_inner", "procedure": "checks", "state": "assembled",
                "parts": {"moving": [{"group": "inner"}], "obstacles": "*"},
                "values": {"direction": [0, 0, 1], "from_mm": 0, "to_mm": 5, "min_clearance_mm": 0.1},
                "faces": {}, "support": {}}
        r = A.apply(str(p), {"op": "put", "spec": spec}, commit=True)
        self.assertEqual(r["validation"]["status"], "ok")
        self.assertIn('moving = "inner"', r["text"])
        doc = A.open_document(str(p))
        self.assertEqual(doc["groups"][0]["used_by"], ["operation:checks/lift_inner"])
        with self.assertRaises(A.AuthoringError) as e:
            A.apply(str(p), {"op": "delete_group", "name": "inner"}, commit=True)
        self.assertEqual(e.exception.code, "group_in_use")
        with self.assertRaises(A.AuthoringError) as e:
            A.apply(str(p), {"op": "put_group", "name": "inner", "members": [{"alias": "lid"}, {"alias": "battery"}],
                             "replace": "renamed"}, commit=False)
        self.assertEqual(e.exception.code, "rename_refused")
        # edit members in place, then delete after its user is gone
        r = A.apply(str(p), {"op": "put_group", "name": "inner", "members": [{"alias": "lid"}, {"alias": "battery"}],
                             "replace": "inner"}, commit=True)
        self.assertIn('members = ["lid", "battery"]', r["text"])
        A.apply(str(p), {"op": "delete", "ref": "operation:checks/lift_inner"}, commit=True)
        r = A.apply(str(p), {"op": "delete_group", "name": "inner"}, commit=True)
        self.assertNotIn("[groups", r["text"])

    def test_refusals(self):
        p = pod_copy()
        for action, code in [
            ({"op": "put_group", "name": "g", "members": [{"alias": "lid"}]}, "too_few_members"),
            ({"op": "put_group", "name": "g", "members": [{"alias": "lid"}, {"alias": "lid"}]}, "too_few_members"),
            ({"op": "put_group", "name": "lid", "members": [{"alias": "lid"}, {"alias": "battery"}]}, "duplicate_id"),
            ({"op": "put_group", "name": "Bad", "members": [{"alias": "lid"}, {"alias": "battery"}]}, "bad_name"),
            ({"op": "delete_group", "name": "nope"}, "stale_ref"),
        ]:
            with self.assertRaises(A.AuthoringError) as e:
                A.apply(str(p), action, commit=True)
            self.assertEqual(e.exception.code, code, action)
        self.assertEqual((POD / "sensor_pod.toml").read_bytes(), (POD / "sensor_pod.toml").read_bytes())


class Provenance(unittest.TestCase):
    """lane Q D1 (high): a copied, hand-edited or imported checker result is never the project's current verdict; only
    the bytes a Workbench job wrote, with a verifying run record, are."""

    def test_real_run_copy_edit_and_forgery(self):
        import time
        from workbench.server import jobs, provenance, report
        d = Path(tempfile.mkdtemp(prefix="wb-p13p-"))
        for n in ("sensor_pod.toml", "sensor_pod_revA.step"):
            shutil.copy(POD / n, d / n)
        (d / "results").mkdir()
        runner = jobs.JobRunner(runs_root=d / "runs")

        def run(name):
            j = runner.submit({"kind": "project_check", "project": str(d / "sensor_pod.toml"), "out": str(d / "results" / name)})
            for _ in range(3000):
                g = runner.get(j.id)
                if g["state"] in ("done", "cancelled"):
                    break
                time.sleep(0.1)
            return g
        g = again(lambda: run("20261219T050000Z-motioncheck.json"))
        self.assertEqual(g["verdict"], "FAIL", g.get("error_reason"))
        genuine = d / "results" / "20261219T050000Z-motioncheck.json"
        self.assertEqual(provenance.check(genuine)["status"], "run")
        self.assertEqual(jobs.staleness(str(genuine), str(d / "sensor_pod.toml"))["provenance"]["status"], "run")
        # the QA reproduction: a later copy with every FAIL turned into PASS (input hashes unchanged)
        forged = d / "results" / "20261219T050100Z-motioncheck.json"
        forged.write_text(genuine.read_text().replace('"FAIL"', '"PASS"'))
        st = jobs.staleness(str(forged), str(d / "sensor_pod.toml"))
        self.assertEqual(st["provenance"]["status"], "imported")
        self.assertFalse(st["stale"])                      # its inputs do match: only provenance tells it apart
        # copying the genuine run record next to the forgery does not help
        shutil.copy(provenance.record_path(genuine), provenance.record_path(forged))
        self.assertEqual(provenance.check(forged)["status"], "altered")
        # editing the genuine result after the run
        genuine.write_text(genuine.read_text().replace('"FAIL"', '"PASS"', 1))
        self.assertEqual(provenance.check(genuine)["status"], "altered")
        # a forged record with a made-up MAC
        rec = json.loads(provenance.record_path(forged).read_text())
        rec.update(result=forged.name, result_sha256=provenance._sha(forged), hmac="0" * 64)
        provenance.record_path(forged).write_text(json.dumps(rec))
        self.assertEqual(provenance.check(forged)["status"], "altered")
        # reopen order: verified runs first, so a newer forgery is never the default current result
        again(lambda: run("20261219T045900Z-motioncheck.json"))
        first = report.latest_results(str(d / "sensor_pod.toml"))["motioncheck"][0]
        self.assertEqual(Path(first).name, "20261219T045900Z-motioncheck.json")
        shutil.rmtree(d, ignore_errors=True)


class ComparisonProvenance(unittest.TestCase):
    """P13-E6: a comparison's fixes are verified repair only when this Workbench computed it from its own runs; a run
    whose baseline was not such a run keeps its own verdict but not the fix credit of its embedded comparison."""

    def test_comparisons_rest_on_their_inputs(self):
        import time
        from workbench.server import jobs, provenance
        d = Path(tempfile.mkdtemp(prefix="wb-p13c-"))
        for n in ("sensor_pod.toml", "sensor_pod_revA.step", "sensor_pod_revB.step"):
            shutil.copy(POD / n, d / n)
        (d / "results").mkdir()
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

        proj, rev_b = str(d / "sensor_pod.toml"), str(d / "sensor_pod_revB.step")
        a, b = d / "results" / "a.json", d / "results" / "b.json"
        self.assertEqual(run({"kind": "project_check", "project": proj, "out": str(a)})["verdict"], "FAIL")
        g = run({"kind": "project_check", "project": proj, "out": str(b), "inputs": {"a": rev_b}, "baseline": str(a)})
        self.assertEqual(g["verdict"], "PASS", g.get("error_reason"))
        self.assertEqual(provenance.check(b)["status"], "run")
        self.assertNotIn("baseline", provenance.check(b))            # its baseline is a genuine run
        # the Workbench's own comparison of its own runs
        c1 = d / "results" / "c1.json"
        g = run({"kind": "compare", "before": str(a), "after": str(b), "out": str(c1)})
        self.assertNotEqual(g["verdict"], "ERROR", g.get("error_reason"))
        self.assertEqual(jobs.staleness(str(c1))["provenance"]["status"], "run")
        # a copy of it with no record, and the original edited afterwards
        c3 = d / "results" / "c3.json"
        shutil.copy(c1, c3)
        self.assertEqual(jobs.staleness(str(c3))["provenance"]["status"], "imported")
        c1.write_text(c1.read_text() + " ")
        self.assertEqual(jobs.staleness(str(c1))["provenance"]["status"], "altered")
        # a genuine compare job of a forged "after" (rev A's result with FAIL turned into PASS)
        forged = d / "results" / "forged.json"
        forged.write_text(a.read_text().replace('"FAIL"', '"PASS"'))
        c2 = d / "results" / "c2.json"
        g = run({"kind": "compare", "before": str(a), "after": str(forged), "out": str(c2)})
        pv = jobs.staleness(str(c2))["provenance"] if c2.exists() else None
        if pv is not None:
            self.assertNotEqual(pv["status"], "run")
            if g["verdict"] != "ERROR":
                self.assertEqual(pv["status"], "imported")
                self.assertIn("forged.json", pv["why"])
        # a run against a forged baseline: its own verdict stays current, its comparison is not verified repair
        e = d / "results" / "e.json"
        g = run({"kind": "project_check", "project": proj, "out": str(e), "inputs": {"a": rev_b},
                 "baseline": str(forged)})
        if g["verdict"] not in (None, "ERROR"):
            pv = provenance.check(e)
            self.assertEqual(pv["status"], "run")
            self.assertEqual(pv["baseline"]["status"], "imported")
        # lane Q D1c, and the review of rc2: the report prints what was recorded before and after, never a repair
        from workbench.server import report
        import re
        e2, a_copy = d / "results" / "e2.json", d / "results" / "a_copy.json"
        shutil.copy(a, a_copy)                                   # a record-less copy of a genuine run as baseline
        g = run({"kind": "project_check", "project": proj, "out": str(e2), "inputs": {"a": rev_b},
                 "baseline": str(a_copy)})
        self.assertEqual(g["verdict"], "PASS", g.get("error_reason"))
        self.assertEqual(provenance.check(e2)["baseline"]["status"], "imported")
        # Phase 14 (audit A05): a selected non-current result prints its verdicts only as an explicit historical export
        html = Path(report.build(proj, results=[str(e2)], out=str(d / "r_weak.html"), historical=True)["path"]).read_text()
        self.assertIn("Baseline IMPORTED", html)
        self.assertIn("This comparison verifies no repair.", html)
        self.assertIsNone(re.search(r"(?i)verified fix|fix as recorded", html))
        # Phase 14 (contracts/RESULT_OWNERSHIP.md): a revision run (input override) is not the project's current
        # verification, so its fixes are as recorded; and verified-fix claims are disabled in this preview
        html = Path(report.build(proj, results=[str(b)], out=str(d / "r_own.html"), historical=True)["path"]).read_text()
        self.assertIsNone(re.search(r"(?i)verified fix|fix as recorded", html))
        self.assertIn("that a change of the design is the reason", html)
        # positive control: adopt rev B in the project, re-run against the genuine baseline: the comparison is owned
        # (current, an owned unchanged baseline of the same project), and still credits nothing
        from workbench.server import ownership
        Path(proj).write_text(Path(proj).read_text().replace("sensor_pod_revA.step", "sensor_pod_revB.step"))
        f2 = d / "results" / "f2.json"
        g = run({"kind": "project_check", "project": proj, "out": str(f2), "baseline": str(a)})
        self.assertEqual(g["verdict"], "PASS", g.get("error_reason"))
        rt = {"version": json.loads(f2.read_text())["tool"]["version"], "kernel": json.loads(f2.read_text())["tool"]["kernel"]}
        c = ownership.claim(str(f2), project=proj, runtime=rt)
        self.assertEqual((c["status"], c["current"], c["comparison_owned"], c["credit"]), ("current", True, True, False), c["reasons"])
        html = Path(report.build(proj, results=[str(f2)], out=str(d / "r_adopted.html"), runtime=rt)["path"]).read_text()
        self.assertIsNone(re.search(r"(?i)verified fix|fix as recorded", html))
        self.assertIn("This comparison verifies no repair.", html)
        self.assertIn("that a change of the design is the reason", html)
        Path(proj).write_text(Path(proj).read_text().replace("sensor_pod_revB.step", "sensor_pod_revA.step"))
        # P13-E7: a record without `basis` (written before baseline tracking) cannot vouch for an embedded comparison
        rp = provenance.record_path(b)
        rec = json.loads(rp.read_text())
        body = {k: v for k, v in rec.items() if k not in ("hmac", "basis")}
        rp.write_text(json.dumps(dict(body, hmac=provenance._mac(body))))
        pv = provenance.check(b)
        self.assertEqual(pv["status"], "run")
        self.assertEqual(pv["baseline"]["status"], "imported")
        self.assertIn("predates", pv["baseline"]["why"])
        rp2 = provenance.record_path(a)                         # a result without a comparison is unaffected
        rec = json.loads(rp2.read_text())
        body = {k: v for k, v in rec.items() if k not in ("hmac", "basis")}
        rp2.write_text(json.dumps(dict(body, hmac=provenance._mac(body))))
        self.assertNotIn("baseline", provenance.check(a))
        shutil.rmtree(d, ignore_errors=True)


class Http(unittest.TestCase):
    """J5 over the real routes: a shipped example is never written; a working copy is."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        cls.srv = app.make_server(port=0, token="t13")
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-MC-Token": "t13", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_writes_into_examples_refused(self):
        before = {p: p.read_bytes() for p in POD.glob("*.toml")}
        dial = REPO / "examples" / "phase13" / "field_logger" / "stacks" / "cover_rib_to_c1_worst_case.stack.toml"
        cases = [
            ("POST", "/api/authoring/apply", {"path": str(POD / "sensor_pod.toml"), "commit": True,
                                              "action": {"op": "delete", "ref": "requirement:connector_to_lid"}}),
            ("POST", "/api/jobs", {"kind": "project_check", "project": str(POD / "sensor_pod.toml"),
                                   "out": str(POD / "results" / "x.json")}),
            ("POST", "/api/stacks/record", {"path": str(dial)}),
            ("POST", "/api/stacks/save", {"path": str(dial), "model": {}}),
            ("POST", "/api/stacks/new", {"folder": str(dial.parent.parent), "id": "x", "title": "x"}),
            ("POST", "/api/report/bundle", {"project": str(POD / "sensor_pod.toml")}),
        ]
        for method, path, body in cases:
            st, data = self.call(method, path, body)
            self.assertEqual(st, 403, (path, data))
            self.assertEqual(data["error"]["code"], "read_only")
        self.assertEqual(before, {p: p.read_bytes() for p in POD.glob("*.toml")})
        self.assertFalse((POD / "results" / "x.json").exists())
        # a preview (no commit) is still allowed, and the document says it is read-only
        st, doc = self.call("GET", f"/api/authoring/doc?path={POD / 'sensor_pod.toml'}")
        self.assertEqual(st, 200)
        self.assertTrue(doc["read_only"])

    def test_working_copy_is_writable(self):
        st, cp = self.call("POST", "/api/examples/copy", {"id": "sensor_pod"})
        self.assertEqual(st, 200, cp)
        proj = cp["files"]["project"]
        self.assertNotEqual(Path(proj).parent, POD)
        st, doc = self.call("GET", f"/api/authoring/doc?path={proj}")
        self.assertIsNone(doc["read_only"])
        st, r = self.call("POST", "/api/authoring/apply", {"path": proj, "commit": True,
                                                           "action": {"op": "delete", "ref": "requirement:connector_to_lid"}})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["saved"])
        st, pc = self.call("POST", "/api/projects/copy", {"path": str(POD / "sensor_pod.toml")})
        self.assertEqual(st, 200)
        self.assertTrue(Path(pc["project"]).exists())

    def test_stack_compute_route_never_reports_a_verdict(self):
        dial = REPO / "examples" / "phase13" / "field_logger" / "stacks" / "cover_rib_to_c1_worst_case.stack.toml"
        st, d = self.call("GET", f"/api/stacks/doc?path={dial}")
        self.assertEqual(st, 200)
        blob = json.dumps(d)
        self.assertNotIn('"verdict"', blob)                     # J1/J2: an outcome, never a verdict field
        self.assertNotIn('"PASS"', blob)
        self.assertNotIn('"FAIL"', blob)
        self.assertEqual(d["compute"]["result"]["outcome"], "violates")
        self.assertFalse(d["compute"]["authority"]["enabled"])


if __name__ == "__main__":
    unittest.main()
