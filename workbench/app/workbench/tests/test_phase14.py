"""Phase 14 P1: the result ownership contract (contracts/RESULT_OWNERSHIP.md; rc6 W1-W3, W5, K1, K3, K4).

Real checker runs of the shipped sensor pod (rev A FAIL; rev B against rev A) through the Workbench job runner, then
claims of exact byte snapshots under every condition the rc6 review reproduced. Lead-owned."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from workbench.tests._again import again

ROOT = Path(__file__).resolve().parents[2]
POD = ROOT / "examples" / "phase12" / "sensor_pod"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Runs(unittest.TestCase):
    """Shared real runs: A (rev A, FAIL) and BB (rev B adopted, baseline A, PASS with 2 fixes)."""

    @classmethod
    def setUpClass(cls):
        from workbench.server import jobs
        cls.d = Path(tempfile.mkdtemp(prefix="wb-p14-"))
        for n in ("sensor_pod.toml", "sensor_pod_revA.step", "sensor_pod_revB.step"):
            shutil.copy(POD / n, cls.d / n)
        (cls.d / "results").mkdir()
        cls.runner = jobs.JobRunner(runs_root=cls.d / "runs")
        cls.proj = str(cls.d / "sensor_pod.toml")
        cls.A = cls.d / "results" / "A.json"
        g = cls.run_job({"kind": "project_check", "project": cls.proj, "out": str(cls.A)})
        assert g["verdict"] == "FAIL", g
        cls.job_a = g
        # adopt rev B in a second project folder with identical requirements, baseline A of the first project
        cls.d2 = cls.d / "adopted"
        cls.d2.mkdir()
        (cls.d2 / "results").mkdir()
        shutil.copy(cls.d / "sensor_pod_revB.step", cls.d2 / "sensor_pod_revB.step")
        cls.proj2 = str(cls.d2 / "sensor_pod.toml")
        Path(cls.proj2).write_text(Path(cls.proj).read_text().replace("sensor_pod_revA.step", "sensor_pod_revB.step"))
        doc = json.loads(cls.A.read_text())
        cls.rt = {"version": doc["tool"]["version"], "kernel": doc["tool"]["kernel"]}

    @classmethod
    def run_job(cls, req):
        return again(lambda: cls._run_job(req))

    @classmethod
    def _run_job(cls, req):
        j = cls.runner.submit(req)
        for _ in range(6000):
            g = cls.runner.get(j.id)
            if g["state"] in ("done", "cancelled"):
                return g
            time.sleep(0.1)
        raise AssertionError("job did not finish")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def claim(self, path, project=None, **kw):
        from workbench.server import ownership
        return ownership.claim(str(path), project=project, runtime=self.rt, **kw)


class Claims(Runs):
    def test_genuine_run_is_current_with_its_digest(self):
        c = self.claim(self.A, self.proj, expect_sha256=_sha(self.A))
        self.assertEqual((c["status"], c["origin"], c["current"], c["credit"]), ("current", "run", True, False))
        self.assertEqual(c["sha256"], _sha(self.A))
        self.assertTrue(c["project"]["match"])
        self.assertTrue(c["runtime"]["match"])

    def test_malformed_run_records_never_raise(self):
        d = self.d / "w1b"
        d.mkdir(exist_ok=True)
        for i, rec in enumerate(["[]", "[1, 2]", "{}", '"x"', "null", "{\"schema\": 1}", "not json", ""]):
            f = d / f"r{i}.json"
            shutil.copy(self.A, f)
            Path(str(f) + ".run.json").write_text(rec)
            c = self.claim(f, self.proj)
            self.assertEqual(c["origin"], "altered", rec)
            self.assertFalse(c["current"] or c["credit"], rec)
            self.assertTrue(any(r["code"].startswith("run_record") for r in c["reasons"]), (rec, c["reasons"]))

    def test_malformed_result_files(self):
        d = self.d / "bad"
        d.mkdir(exist_ok=True)
        for name, content in (("empty.json", b""), ("array.json", b"[]"), ("text.json", b"PASS"),
                              ("bin.json", b"\xff\xfe\x00")):
            (d / name).write_bytes(content)
            c = self.claim(d / name, self.proj)
            self.assertEqual(c["status"], "malformed", name)
            self.assertFalse(c["current"])
        c = self.claim(d / "missing.json", self.proj)
        self.assertEqual(c["status"], "unavailable")

    def test_changed_on_disk_after_restoration(self):
        f = self.d / "results" / "w1a.json"
        shutil.copy(self.A, f)
        shutil.copy(str(self.A) + ".run.json", str(f) + ".run.json")   # record names A.json: altered for w1a.json
        orig = f.read_bytes()
        altered = orig.replace(b'"FAIL"', b'"PASS"')
        f.write_bytes(altered)
        shown = hashlib.sha256(altered).hexdigest()
        f.write_bytes(orig)                                            # restored byte for byte
        c = self.claim(f, self.proj, expect_sha256=shown)
        self.assertEqual(c["status"], "changed_on_disk")
        self.assertFalse(c["current"])
        # and the genuine file restored under its own name: current only for its own digest
        a2 = self.A.read_bytes()
        self.A.write_bytes(a2.replace(b'"FAIL"', b'"PASS"'))
        shown = _sha(self.A)
        self.A.write_bytes(a2)
        self.assertEqual(self.claim(self.A, self.proj, expect_sha256=shown)["status"], "changed_on_disk")
        self.assertTrue(self.claim(self.A, self.proj, expect_sha256=_sha(self.A))["current"])

    def test_copies_edits_and_foreign_projects(self):
        f = self.d / "results" / "copy.json"
        shutil.copy(self.A, f)
        c = self.claim(f, self.proj)
        self.assertEqual((c["status"], c["current"]), ("imported", False))
        e = self.d / "results" / "edit.json"
        shutil.copy(self.A, e)
        shutil.copy(str(self.A) + ".run.json", str(e) + ".run.json")
        self.assertEqual(self.claim(e, self.proj)["origin"], "altered")
        c = self.claim(self.A, self.proj2)                              # another project
        self.assertEqual((c["status"], c["current"]), ("foreign_project", False))
        c = self.claim(self.A, None)                                    # no project named
        self.assertEqual((c["status"], c["current"]), ("unbound", False))

    def test_runtime_and_scope(self):
        from workbench.server import ownership
        c = ownership.claim(str(self.A), project=self.proj, runtime={"version": "0.0.0", "kernel": "OCP 7.8.1.1"})
        self.assertFalse(c["current"])
        self.assertIn("runtime_changed", [r["code"] for r in c["reasons"]])
        c = ownership.claim(str(self.A), project=self.proj, runtime=None)
        self.assertFalse(c["current"])
        t = Path(self.proj).read_text()
        Path(self.proj).write_text(t + "\n# edited\n")
        try:
            c = self.claim(self.A, self.proj)
            self.assertEqual((c["status"], c["current"]), ("stale", False))
            self.assertTrue(c["scope"]["project_changed"])
        finally:
            Path(self.proj).write_text(t)
        self.assertTrue(self.claim(self.A, self.proj)["current"])


class Credit(Runs):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.BB = cls.d2 / "results" / "BB.json"
        g = cls.run_job({"kind": "project_check", "project": cls.proj2, "out": str(cls.BB), "baseline": str(cls.A)})
        assert g["verdict"] == "PASS", g
        cls.REV = cls.d / "results" / "REV.json"                         # a revision run (input override)
        g = cls.run_job({"kind": "project_check", "project": cls.proj, "out": str(cls.REV),
                     "inputs": {"a": str(cls.d / "sensor_pod_revB.step")}, "baseline": str(cls.A)})
        assert g["verdict"] == "PASS", g

    def test_revision_run_is_not_current_and_earns_no_credit(self):
        c = self.claim(self.REV, self.proj)
        self.assertEqual((c["status"], c["current"], c["credit"]), ("revision", False, False))

    def test_owned_baseline_from_another_project_folder_earns_no_credit(self):
        # contract + audit A01: a project in another folder is another project, whatever its text (erratum P1-E1:
        # the sealed CTRL1 expected credit here; the contract written before it requires the same project)
        c = self.claim(self.BB, self.proj2)
        self.assertEqual((c["current"], c["credit"]), (True, False), c["reasons"])
        self.assertEqual(c["comparison"]["credit"], "as_recorded")
        self.assertFalse(c["comparison"]["parents"][0]["same_project"])

    def test_requirement_change_after_the_run_withdraws_credit(self):
        # same project file, adopted: rev B declared, re-run against A
        t = Path(self.proj).read_text()
        f = self.d / "results" / "ADOPT.json"
        try:
            Path(self.proj).write_text(t.replace("sensor_pod_revA.step", "sensor_pod_revB.step"))
            g = self.run_job({"kind": "project_check", "project": self.proj, "out": str(f), "baseline": str(self.A)})
            self.assertEqual(g["verdict"], "PASS")
            c = self.claim(f, self.proj)
            self.assertEqual((c["current"], c["comparison_owned"], c["credit"]), (True, True, False), c["reasons"])     # Phase 18: credit is off
            # rc6 W3: change a requirement after the run: no credit anywhere
            t2 = Path(self.proj).read_text()
            new = re.sub(r"min_clearance_mm = ([0-9.]+)", "min_clearance_mm = 9.9", t2, count=1)
            self.assertNotEqual(new, t2)
            Path(self.proj).write_text(new)
            c = self.claim(f, self.proj)
            self.assertEqual((c["status"], c["current"], c["credit"]), ("stale", False, False))
            Path(self.proj).write_text(t2)
            # the baseline edited after the run: credit withdrawn
            a = self.A.read_bytes()
            self.A.write_bytes(a + b" ")
            c = self.claim(f, self.proj)
            self.assertTrue(c["current"])
            self.assertFalse(c["comparison_owned"])
            self.A.write_bytes(a)
            self.assertTrue(self.claim(f, self.proj)["comparison_owned"])
            # an array sidecar on the revised result: altered, no credit (rc6 W1 case B with an embedded comparison)
            imp = self.d / "results" / "importB.json"
            shutil.copy(f, imp)
            Path(str(imp) + ".run.json").write_text("[1, 2]")
            c = self.claim(imp, self.proj)
            self.assertEqual((c["origin"], c["current"], c["credit"]), ("altered", False, False))
        finally:
            Path(self.proj).write_text(t)

    def test_report_never_presents_another_projects_newer_pass(self):
        from workbench.server import report
        # rc6 W2: the genuine BB result and its record are newest in A's results/
        dst = self.d / "results" / self.BB.name                         # unchanged basename (rc6 W2)
        shutil.copy(self.BB, dst)
        shutil.copy(str(self.BB) + ".run.json", str(dst) + ".run.json")
        try:
            r = report.build(self.proj, [], [], out=str(self.d / "w2.html"), runtime=self.rt)
            html = Path(r["path"]).read_text()
            self.assertEqual(r["claim"]["result"], str(self.A))         # the current owned run of THIS project
            self.assertIn("CURRENT", html)
            self.assertNotIn(dst.name, html)
            # explicitly selecting the foreign file prints no verdict unless it is an explicit historical export
            r = report.build(self.proj, [str(dst)], [], out=str(self.d / "w2b.html"), runtime=self.rt)
            html = Path(r["path"]).read_text()
            self.assertIn("NOT THE CURRENT VERIFICATION", html)
            self.assertFalse(r["claim"]["current"])
            self.assertIsNone(re.search(r'class="v PASS"', html.split("<h2>Evidence files")[0]))
        finally:
            os.remove(dst)
            os.remove(str(dst) + ".run.json")

    def test_no_current_run_means_no_verdict_in_the_report(self):
        from workbench.server import report
        d = self.d / "empty"
        d.mkdir()
        for n in ("sensor_pod.toml", "sensor_pod_revA.step"):
            shutil.copy(self.d / n, d / n)
        (d / "results").mkdir()
        shutil.copy(self.A, d / "results" / "copied.json")             # an import only
        r = report.build(str(d / "sensor_pod.toml"), [], [], out=str(d / "r.html"), runtime=self.rt)
        html = Path(r["path"]).read_text()
        self.assertIn("No current verification", html)
        self.assertIsNone(r["claim"]["result"])


class AuditRound1(Runs):
    """Regressions for the independent audit of rc1 (lanes/audit/RESULTS.md A01-A08, B03, B05)."""

    def test_a01_changed_definition_between_runs_earns_no_credit(self):
        t = Path(self.proj).read_text()
        f = self.d / "results" / "CHANGED.json"
        try:
            t2 = re.sub(r"min_clearance_mm = ([0-9.]+)", "min_clearance_mm = 0.123", t, count=1)
            self.assertNotEqual(t2, t)
            Path(self.proj).write_text(t2.replace("sensor_pod_revA.step", "sensor_pod_revB.step"))
            g = self.run_job({"kind": "project_check", "project": self.proj, "out": str(f), "baseline": str(self.A)})
            self.assertIn(g["verdict"], ("PASS", "FAIL", "INCONCLUSIVE"))
            c = self.claim(f, self.proj)
            self.assertTrue(c["current"], c["reasons"])
            self.assertFalse(c["credit"], c["comparison"])
        finally:
            Path(self.proj).write_text(t)

    def test_a02_an_authentic_copy_elsewhere_is_not_current(self):
        d2 = self.d / "cloned"
        d2.mkdir(exist_ok=True)
        shutil.copy(self.A, d2 / self.A.name)
        shutil.copy(str(self.A) + ".run.json", str(d2 / self.A.name) + ".run.json")
        c = self.claim(d2 / self.A.name, self.proj)
        self.assertEqual((c["origin"], c["current"]), ("imported", False), c["reasons"])
        self.assertTrue(self.claim(self.A, self.proj)["current"])

    def test_a03_identical_bytes_override_is_a_revision_and_interpreter_matters(self):
        alt = self.d / "alt_revA.step"
        shutil.copy(self.d / "sensor_pod_revA.step", alt)
        f = self.d / "results" / "OVR.json"
        g = self.run_job({"kind": "project_check", "project": self.proj, "out": str(f), "inputs": {"a": str(alt)}})
        self.assertIn(g["verdict"], ("FAIL",))
        c = self.claim(f, self.proj)
        self.assertEqual((c["status"], c["current"]), ("revision", False), c["reasons"])
        from workbench.server import ownership
        c = ownership.claim(str(self.A), project=self.proj, runtime=dict(self.rt, python="/other/python"))
        self.assertFalse(c["current"])
        self.assertIn("interpreter_changed", [r["code"] for r in c["reasons"]])
        c = ownership.claim(str(self.A), project=self.proj, runtime=dict(self.rt, python=sys.executable))
        self.assertTrue(c["current"], c["reasons"])

    def test_a04_claims_are_total(self):
        bad = self.d / "results" / "nul.json"
        doc = json.loads(self.A.read_text())
        doc["inputs"][0]["file"] = "/tmp/a\u0000b.step"
        bad.write_text(json.dumps(doc))
        c = self.claim(bad, self.proj)
        self.assertFalse(c["current"])
        self.assertIsInstance(c["status"], str)

    def test_a05_an_explicit_foreign_result_needs_a_historical_export(self):
        from workbench.server import report
        r = report.build(self.proj2, [str(self.A)], [], out=str(self.d / "a05.html"), runtime=self.rt)
        html = Path(r["path"]).read_text()
        self.assertIn("NOT THE CURRENT VERIFICATION", html)
        self.assertIsNone(re.search(r'class="v (PASS|FAIL)"', html.split("<h2>Evidence files")[0]))
        self.assertIsNone(re.search(r"<td>(<s>)?FAIL", html.split("<h2>Evidence files")[0]))
        r = report.build(self.proj2, [str(self.A)], [], out=str(self.d / "a05h.html"), runtime=self.rt, historical=True)
        html = Path(r["path"]).read_text()
        self.assertIn("HISTORICAL EXPORT", html)
        self.assertIn("OTHER PROJECT", html)

    def test_a06_a_served_report_says_when_it_is_no_longer_current(self):
        from workbench.server import provenance, report
        r = report.build(self.proj, [str(self.A)], [], out=str(self.d / "results" / "a06.html"), runtime=self.rt)          # (where a report is served from; elsewhere it is a copy)
        self.addCleanup(lambda: [Path(r["path"] + x).unlink(missing_ok=True) for x in ("", provenance.FILE_SUFFIX)])
        data = Path(r["path"]).read_bytes()
        self.assertTrue(report.is_claim_stamped_bytes(Path(r["path"]), data))
        self.assertNotIn(b"NO LONGER CURRENT", report.with_live_status(data, runtime=self.rt, served_path=r["path"]))
        t = Path(self.proj).read_text()
        try:
            Path(self.proj).write_text(t + "\n# changed after the report\n")
            self.assertIn(b"NO LONGER CURRENT", report.with_live_status(data, runtime=self.rt, served_path=r["path"]))
        finally:
            Path(self.proj).write_text(t)
        self.assertFalse(report.is_claim_stamped_bytes(Path(r["path"]), data + b" "))

    def test_b03_the_results_listing_uses_the_server_runtime(self):
        from workbench.server import report
        lr = report.latest_results(self.proj, runtime=self.rt)
        self.assertTrue(lr["claims"][str(self.A)]["current"])


class StackRecords(unittest.TestCase):
    def test_a08_records_are_signed_and_compared_whole(self):
        from workbench.server.stackcalc import service
        d = Path(tempfile.mkdtemp(prefix="wb-p14r-"))
        try:
            sp = Path(service.new_stack(str(d), "s", "S")["path"])
            # Phase 15: a shipped synthetic stack (the private-hardware dial example is internal-only)
            src = (ROOT / "examples/phase13/field_logger/stacks/cover_rib_to_c1_worst_case.stack.toml").read_text()
            sp.write_text(re.sub(r'^id = "[^"]*"', 'id = "s"', src, count=1, flags=re.M))
            rp = Path(service.record(str(sp))["record"])
            self.assertEqual(service.latest_record(sp)["status"], "matches")
            orig = rp.read_bytes()
            for edit in (lambda r: r.update(kind="other"), lambda r: r.update(nonce="0" * 32),
                         lambda r: r.update(extra=1), lambda r: r["policy"].update(enabled=0),
                         lambda r: r.update(input="text"), lambda r: r.update(calculator="x"),
                         lambda r: r.update(not_claimed=[])):
                rec = json.loads(orig)
                edit(rec)
                rp.write_text(json.dumps(rec, indent=1))
                st = service.latest_record(sp)
                self.assertEqual(st["status"], "FOREIGN", (st, rec.keys()))
            rp.write_bytes(orig)
            self.assertEqual(service.latest_record(sp)["status"], "matches")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_b05_an_unparseable_file_is_never_rewritten_silently(self):
        from workbench.server.stackcalc import service
        d = Path(tempfile.mkdtemp(prefix="wb-p14u-"))
        try:
            sp = Path(service.new_stack(str(d), "s", "S")["path"])
            good = service.doc(str(sp))
            sp.write_text(sp.read_text() + "\napproved = true\nbad=\n")
            sha = hashlib.sha256(sp.read_bytes()).hexdigest()
            with self.assertRaises(service.StackError) as e:
                service.save(str(sp), good["model"], base_sha256=sha)
            self.assertEqual(e.exception.code, "would_drop_keys")
            self.assertIn("bad=", sp.read_text())
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Http(Runs):
    @classmethod
    def setUpClass(cls):
        from workbench.tests import _hosts
        _hosts.need_loopback()
        super().setUpClass()
        from workbench.server import app
        cls.srv = app.make_server(port=0, token="t14")
        cls.srv.tool_info = (cls.rt["version"], cls.rt["kernel"])
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        super().tearDownClass()

    def call(self, method, path, body=None, raw=False):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-MC-Token": "t14", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
                return r.status, (b if raw else json.loads(b))
        except urllib.error.HTTPError as e:
            b = e.read()
            return e.code, (b if raw else json.loads(b or b"{}"))

    def test_evidence_load_carries_the_claim_of_the_same_bytes(self):
        st, d = self.call("POST", "/api/evidence/load", {"path": str(self.A), "project": self.proj, "generation": 7})
        self.assertEqual(st, 200)
        self.assertEqual(d["claim"]["sha256"], _sha(self.A))
        self.assertEqual(d["document"]["source"]["sha256"], _sha(self.A))
        self.assertEqual(d["claim"]["generation"], 7)
        self.assertTrue(d["claim"]["current"])
        # rc6 W4: every motion event comes from one record; incomplete events carry no dimension
        for m in d["document"].get("motions") or []:
            for ev in m.get("events") or []:
                if ev.get("complete"):
                    self.assertEqual(len(ev["points"]), 2)
                    self.assertGreaterEqual(ev["distance_mm"], 0)
                else:
                    self.assertIsNone(ev.get("points"))
                    self.assertIsNone(ev.get("distance_mm"))

    def test_status_routes_never_500_for_file_content(self):
        f = self.d / "results" / "fresh.json"
        shutil.copy(self.A, f)
        Path(str(f) + ".run.json").write_text("[]")
        for route in ("/api/stale", "/api/claim"):
            st, d = self.call("POST", route, {"path": str(f), "project": self.proj})
            self.assertEqual(st, 200, (route, d))
        st, d = self.call("POST", "/api/claim", {"path": str(f), "project": self.proj})
        self.assertEqual((d["origin"], d["current"]), ("altered", False))

    def test_raw_html_is_not_served_and_reports_are(self):
        raw = self.d / "raw.html"
        raw.write_text("<html><body>VERIFIED FIX radio_lid</body></html>")
        st, _ = self.call("GET", f"/api/file?path={urllib.request.quote(str(raw))}", raw=True)
        self.assertEqual(st, 409)
        forged = self.d / "forged.html"
        forged.write_text("<html><head><meta charset='utf-8'><meta name='motioncheck-claim' content='{}'></head></html>")
        st, _ = self.call("GET", f"/api/file?path={urllib.request.quote(str(forged))}", raw=True)
        self.assertEqual(st, 409)
        st, r = self.call("POST", "/api/report/bundle", {"project": self.proj, "result": str(self.A),
                                                         "result_sha256": _sha(self.A)})
        self.assertEqual(st, 200, r)
        st, body = self.call("GET", f"/api/file?path={urllib.request.quote(r['path'])}", raw=True)
        self.assertEqual(st, 200)
        Path(r["path"]).write_text(Path(r["path"]).read_text().replace("CURRENT", "CURRENT!"))
        st, _ = self.call("GET", f"/api/file?path={urllib.request.quote(r['path'])}", raw=True)
        self.assertEqual(st, 409)                                       # an edited report loses its stamp

    def test_report_jobs_and_raw_comparison_pages_are_gone(self):
        st, d = self.call("POST", "/api/jobs", {"kind": "report", "result": str(self.A)})
        self.assertEqual(st, 400)
        from workbench.server import jobs
        argv, _, outputs, _ = jobs.build_command({"kind": "compare", "before": str(self.A), "after": str(self.A)},
                                                 self.d / "runs")
        self.assertNotIn("--html", argv)
        self.assertNotIn("html", outputs)

    def test_runs_use_the_servers_interpreter_and_the_projects_results(self):
        from workbench.server import jobs
        g = self.run_job({"kind": "project_check", "project": self.proj})
        self.assertEqual(g["runtime"]["python"], sys.executable)
        self.assertTrue(g["outputs"]["result"].startswith(str(self.d / "results")), g["outputs"])
        rec = json.loads(Path(g["outputs"]["result"] + ".run.json").read_text())
        self.assertEqual(rec["python"], sys.executable)
        names = {jobs._unique_stamp() for _ in range(200)}
        self.assertEqual(len(names), 200)


class VisualRound1(Http):
    """Independent visual/state review of rc1 (lanes/review_visual/REPORT.md): server-side findings."""

    def test_f4_a_cancel_body_never_poisons_the_next_request_on_the_connection(self):
        import http.client
        for route in (f"/api/jobs/{self.job_a['id']}/cancel", "/api/modules/jobs/nope/cancel", "/api/jobs/x/cancel"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            try:
                c.request("POST", route, body=b"{}", headers={"X-MC-Token": "t14", "Content-Type": "application/json"})
                r1 = c.getresponse()
                r1.read()
                c.request("GET", "/api/jobs", headers={"X-MC-Token": "t14"})
                r2 = c.getresponse()
                r2.read()
                self.assertEqual(r2.status, 200, (route, r1.status, r2.status))
            finally:
                c.close()
        # a refused token with a body is drained too
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request("POST", "/api/claim", body=b'{"path": "x"}', headers={"X-MC-Token": "bad"})
            r1 = c.getresponse()
            r1.read()
            self.assertEqual(r1.status, 403)
            c.request("GET", "/api/jobs", headers={"X-MC-Token": "t14"})
            r2 = c.getresponse()
            r2.read()
            self.assertEqual(r2.status, 200)
        finally:
            c.close()

    def test_f3_a_read_only_results_folder_is_refused_with_its_reason_not_500(self):
        ro = self.d / "ro_project"
        (ro / "results").mkdir(parents=True)
        for n in ("sensor_pod.toml", "sensor_pod_revA.step"):
            shutil.copy(self.d / n, ro / n)
        os.chmod(ro / "results", 0o555)
        try:
            st, d = self.call("POST", "/api/jobs", {"kind": "project_check", "project": str(ro / "sensor_pod.toml")})
            self.assertEqual(st, 403, d)
            self.assertEqual(d["error"]["code"], "read_only")
            self.assertIn("read-only on disk", d["error"]["message"])
        finally:
            os.chmod(ro / "results", 0o755)

    def test_f3_working_copies_of_read_only_examples_are_writable(self):
        from workbench.server import workspace
        src = self.d / "ro_example"
        (src / "sub").mkdir(parents=True)
        (src / "a.toml").write_text("x = 1\n")
        (src / "sub" / "b.step").write_text("ISO-10303-21;\n")
        for q in (src / "sub" / "b.step", src / "a.toml"):
            os.chmod(q, 0o444)
        os.chmod(src / "sub", 0o555)
        os.chmod(src, 0o555)
        dst = self.d / "copy_of_example"
        try:
            workspace._copytree(src, dst)
            for q in (dst, dst / "sub", dst / "a.toml", dst / "sub" / "b.step"):
                self.assertTrue(os.access(q, os.W_OK), q)
        finally:
            os.chmod(src, 0o755)
            os.chmod(src / "sub", 0o755)

    def test_f13_a_missing_declared_input_is_stale_not_a_revision(self):
        step = self.d / "sensor_pod_revA.step"
        away = self.d / "sensor_pod_revA.step.away"
        os.rename(step, away)
        try:
            c = self.claim(self.A, project=self.proj)
        finally:
            os.rename(away, step)
        self.assertEqual(c["status"], "stale", c["reasons"])
        codes = {r["code"] for r in c["reasons"]}
        self.assertIn("declared_input_missing", codes)
        self.assertNotIn("revision_input", codes)
        self.assertFalse(c["current"])
        self.assertEqual(self.claim(self.A, project=self.proj)["status"], "current")

    def test_f14_a_foreign_result_is_described_by_its_own_project(self):
        c = self.claim(self.A, project=self.proj2)
        self.assertEqual(c["status"], "foreign_project")
        self.assertFalse(c["current"])
        codes = {r["code"] for r in c["reasons"]}
        self.assertNotIn("project_changed", codes)
        self.assertNotIn("revision_input", codes)
        msg = next(r["message"] for r in c["reasons"] if r["code"] == "foreign_project")
        self.assertIn("adopted/sensor_pod.toml", msg)
        self.assertIn(f"{self.d.name}/sensor_pod.toml", msg)

    def test_f6_ecad_setup_errors_carry_their_reason(self):
        from workbench.server.modules.ecad import EcadAdapter
        f = self.d / "ecad_setup_error.json"
        f.write_text(json.dumps({"status": "setup_error",
                                 "setup_error": {"message": "unknown top-level keys ['datums', 'envelopes']"}}))
        a = EcadAdapter.__new__(EcadAdapter)
        out = a.classify(3, {"result": str(f)}, 0)
        self.assertEqual(out["status"], "error")
        self.assertIn("unknown top-level keys", out["reason"])

    def test_f2_printability_route_answers_with_the_review_or_a_reason(self):
        st, d = self.call("POST", "/api/modules/printability/review_bundle", {"model_id": "0" * 24, "solid": "x"})
        self.assertNotEqual(st, 200, d)                     # no such model: a reason, never a job envelope as a review
        self.assertNotIn("schema", d.get("error", {}))
        self.assertIn("error", d)


class RecheckRound2(Http):
    """Independent recheck of rc2 (lanes/recheck/RESULTS.md): server-side findings."""

    def test_n02_the_historical_exception_needs_a_literal_true(self):
        from workbench.server import report
        sha = _sha(self.A)
        req = {"project": self.proj2, "result": str(self.A), "result_sha256": sha}
        for bad in ("false", "true", 1, 0, None, [], {}):
            st, d = self.call("POST", "/api/report/bundle", dict(req, historical=bad))
            self.assertEqual(st, 400, (bad, d))
        st, r = self.call("POST", "/api/report/bundle", dict(req, historical=False))
        self.assertEqual(st, 200, r)
        html = Path(r["path"]).read_text()
        self.assertNotIn("HISTORICAL EXPORT", html)
        self.assertIn("verdicts are not printed", html)
        st, r = self.call("POST", "/api/report/bundle", dict(req, historical=True))
        self.assertEqual(st, 200, r)
        self.assertIn("HISTORICAL EXPORT", Path(r["path"]).read_text())
        out = report.build(self.proj2, [str(self.A)], runtime=self.rt, historical="false")
        html = Path(out["path"]).read_text()
        self.assertNotIn("HISTORICAL EXPORT", html)
        self.assertIn("verdicts are not printed", html)


class RecheckRound3(Http):
    """Independent recheck of rc3 (lanes/recheck/RESULTS.md, round 2): N03 and N04."""

    def test_n04_a_supplied_digest_that_is_not_a_sha256_withholds_current_and_credit(self):
        ok = self.claim(self.A, project=self.proj)
        self.assertTrue(ok["current"])
        for bad in ("", 0, False, [], {}, "0" * 63, "Z" * 64, _sha(self.A).upper()):
            c = self.claim(self.A, project=self.proj, expect_sha256=bad)
            self.assertEqual((c["status"], c["current"], c["credit"]), ("changed_on_disk", False, False), repr(bad))
        st, d = self.call("POST", "/api/claim", {"path": str(self.A), "project": self.proj, "sha256": ""})
        self.assertEqual(st, 200, d)
        self.assertFalse(d["current"])
        self.assertTrue(self.claim(self.A, project=self.proj, expect_sha256=_sha(self.A))["current"])
        self.assertTrue(self.claim(self.A, project=self.proj, expect_sha256=None)["current"])

    def test_n03_an_automatic_selection_is_printed_only_if_its_final_bytes_are_current(self):
        from workbench.server import ownership, report
        # a displayed digest that is not the selected file's: no verdict, no historical label
        out = report.build(self.proj, [], runtime=self.rt, expect_sha256="0" * 64)
        html = Path(out["path"]).read_text()
        self.assertIn("NOT THE CURRENT VERIFICATION", html)
        self.assertNotIn("HISTORICAL EXPORT", html)
        self.assertNotIn("(as recorded)", html)
        # the selected file replaced by a PASS between selection and rendering (the auditor's timing). Phase 17
        # adjudication (2026-12-21, contract R1): selection and rendering are one read of the file, so there is no
        # "final read" left to see other bytes. Replaced before that read, the file is not selected (it is no owned run
        # any more) and nothing else is current: the page says so. What must never happen is unchanged: no PASS, no
        # historical label. Before: "NOT THE CURRENT VERIFICATION ... selected as this project's current verification".
        import inspect
        doc = json.loads(self.A.read_text())
        doc["verdict"]["overall"] = "PASS"
        swapped = json.dumps(doc).encode()
        real = ownership.read_snapshot

        orig = self.A.read_bytes()

        def late_swap(path, *snapshot):
            # Phase 16 rc2 (lane report): the replacement is made ON DISK just before build()'s final read (a real late
            # swap). The earlier mock returned bytes the disk never held; the export now re-checks every identity it
            # read against the disk at publication and refuses such a state (inputs_changed). Assertions unchanged.
            if inspect.stack()[1].function == "_newest_current":
                self.A.write_bytes(swapped)
            return real(path, *snapshot)
        try:
            ownership.read_snapshot = late_swap
            out = report.build(self.proj, [], runtime=self.rt)
        finally:
            ownership.read_snapshot = real
            self.A.write_bytes(orig)
        html = Path(out["path"]).read_text()
        self.assertIn("No current verification (at the time of writing)", html)
        self.assertIsNone(out["claim"]["result"])
        self.assertNotIn("WAS CURRENT WHEN WRITTEN", html)
        self.assertNotIn("overall PASS", html)
        self.assertNotIn("HISTORICAL EXPORT", html)
        # unchanged: the current FAIL is printed as the current verification
        html = Path(report.build(self.proj, [], runtime=self.rt)["path"]).read_text()
        self.assertNotIn("NOT THE CURRENT VERIFICATION", html)
        self.assertIn("the current verification of this project", html)


class Calculator(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="wb-p14k-"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_k1_huge_numerals_are_typed_problems(self):
        from workbench.server.stackcalc import service
        src = (ROOT / "examples/phase13/field_logger/stacks/cover_rib_to_c1_worst_case.stack.toml").read_text()
        m = re.search(r'"([0-9]+\.[0-9]+) mm"', src)
        self.assertIsNotNone(m)
        self.assertTrue(service.compute(src)["valid"])                  # control: the shipped stack is valid
        for n in ("1" * 5000, "0." + "1" * 5000, "1" * 31):
            text = src.replace(f'"{m.group(1)} mm"', f'"{n} mm"', 1)
            out = service.compute(text)                                  # never raises (CPython's 4300-digit cap)
            self.assertFalse(out["valid"], n[:10])
            self.assertIn("number_too_long", [p["code"] for p in out["problems"]], out["problems"])
            self.assertIsNone(out.get("result"))

    def test_k4_save_never_drops_unknown_keys_silently(self):
        from workbench.server.stackcalc import service
        p = self.d / "s.stack.toml"
        sp = service.new_stack(str(self.d), "s", "S")
        p = Path(sp["path"])
        text = 'approved = "yes"\n' + p.read_text()                     # a top-level unknown key (rc6 K4)
        p.write_text(text)
        d = service.doc(str(p))
        model = dict(d["model"])
        model["stack"] = dict(model.get("stack") or {}, title="S edited")
        with self.assertRaises(service.StackError) as e:
            service.save(str(p), model, base_sha256=d["sha256"])
        self.assertEqual(e.exception.code, "would_drop_keys")
        self.assertIn("approved", p.read_text())
        service.save(str(p), model, base_sha256=d["sha256"], repair_drop=["approved"])
        self.assertNotIn("approved", p.read_text())


if __name__ == "__main__":
    unittest.main()
