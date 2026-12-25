"""Phase 15 integrity regressions (lead-owned): portable copies on a second root never inherit current status;
comparison bindings follow a relocated result; one destination is never written by two jobs.

Real checker runs of the shipped sensor pod through the Workbench job runner (the Phase 14 `Runs` fixtures)."""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from workbench.tests.test_phase14 import Runs, _sha

ROOT = Path(__file__).resolve().parents[2]
WB_DESIGNER = ROOT / "workbench" / "examples" / "designer"


def _copy_root(src: Path, dst: Path):
    """Copy a project folder (project, STEP files, results with their signed sidecars) to a second root."""
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file():
            shutil.copy(f, dst / f.name)
    (dst / "results").mkdir(exist_ok=True)
    for f in (src / "results").iterdir():
        if f.is_file():
            shutil.copy(f, dst / "results" / f.name)


class Http15(Runs):
    @classmethod
    def setUpClass(cls):
        from workbench.tests import _hosts
        _hosts.need_loopback()
        super().setUpClass()
        from workbench.server import app
        cls.srv = app.make_server(port=0, token="t15")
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
                                     headers={"X-MC-Token": "t15", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                b = r.read()
                return r.status, (b if raw else json.loads(b))
        except urllib.error.HTTPError as e:
            b = e.read()
            return e.code, (b if raw else json.loads(b or b"{}"))

    def test_a_project_folder_copied_to_a_second_root_is_never_current(self):
        root2 = Path(tempfile.mkdtemp(prefix="wb-p15-root2-")) / "copied project"
        try:
            _copy_root(self.d, root2)
            a2 = root2 / "results" / "A.json"
            c = self.claim(a2, str(root2 / "sensor_pod.toml"), expect_sha256=_sha(a2))
            self.assertFalse(c["current"], c["reasons"])
            self.assertFalse(c["credit"])
            self.assertNotEqual(c["origin"], "run")
            # the original is untouched and stays current at its own root
            c0 = self.claim(self.A, self.proj, expect_sha256=_sha(self.A))
            self.assertTrue(c0["current"], c0["reasons"])
            # over HTTP, the copied project's listing never offers the copy as current
            st, d = self.call("GET", "/api/authoring/results?path=" + urllib.request.quote(str(root2 / "sensor_pod.toml")))
            self.assertEqual(st, 200, d)
            self.assertFalse(any(v["current"] for v in d["claims"].values()), d["claims"])
        finally:
            shutil.rmtree(root2.parent, ignore_errors=True)

    def _page(self, p):
        """Phase 16: (status, body, live header) of the file route."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/file?path=" + urllib.request.quote(str(p)),
                                     headers={"X-MC-Token": "t15"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, r.read(), r.headers.get("X-MC-Report-Live") or ""
        except urllib.error.HTTPError as e:
            return e.code, e.read(), ""

    def test_an_exported_report_reopened_on_a_second_root_never_inherits_current(self):
        # Phase 16 (review rc3 W1/W2, lane report): the route serves exactly the recorded bytes, which are a dated
        # snapshot ("WAS CURRENT WHEN WRITTEN (<UTC>)", never "CURRENT."); what is true at serve time travels in the
        # dated X-MC-Report-Live header. Phase 15 asserted a "NO LONGER CURRENT" banner inserted into the served page;
        # that insertion made the served digest differ from the record and is gone (expectation change, REPORT.md).
        st, rep = self.call("POST", "/api/report/bundle", {"project": self.proj, "result": str(self.A)})
        self.assertEqual(st, 200, rep)
        p1 = Path(rep["path"])
        st, page1, live1 = self._page(p1)
        self.assertEqual(st, 200)
        self.assertTrue(live1.startswith("verified-current-at="), live1)  # at its own place it is current (dated)
        self.assertNotIn(b"CURRENT.", page1)
        root2 = Path(tempfile.mkdtemp(prefix="wb-p15-root2-")) / "exported copy"
        try:
            _copy_root(self.d, root2)
            p2 = root2 / "results" / p1.name
            self.assertTrue(p2.is_file())
            st, page2, live2 = self._page(p2)
            self.assertEqual(st, 200, page2[:300])                          # it re-opens on the second root ...
            self.assertEqual(page2, page1)                                   # ... as the same dated snapshot ...
            self.assertTrue(live2.startswith("not-current"), live2)          # ... and never as current
            self.assertIn("copied_or_moved", live2)
            # a copy outside any results folder of the stamped project (e.g. Downloads) is not current either
            loose = root2 / p1.name
            shutil.copy(p2, loose)
            if Path(str(p2) + ".claim.json").exists():
                shutil.copy(str(p2) + ".claim.json", str(loose) + ".claim.json")
            st, page3, live3 = self._page(loose)
            if st == 200:
                self.assertTrue(live3.startswith("not-current"), live3)
            # the original report is still served as current: the copies changed nothing at the first root
            st, again, live4 = self._page(p1)
            self.assertEqual(st, 200)
            self.assertTrue(live4.startswith("verified-current-at="), live4)
        finally:
            shutil.rmtree(root2.parent, ignore_errors=True)


class Bindings(unittest.TestCase):
    """A comparison copied to another root binds the result beside it, not the path recorded on the writer's
    machine; a changed copy beside it is refused by the input check."""

    def test_relocated_comparison_binds_the_result_beside_it(self):
        from workbench.server import evidence
        td = Path(tempfile.mkdtemp(prefix="wb-p15-bind-")) / "designer copy"
        try:
            shutil.copytree(WB_DESIGNER, td)
            d = evidence.load_evidence(str(td / "revB.json"))
            src = d["comparison"]["binding_sources"]["before"]
            self.assertEqual(src["status"], "ok", src)
            self.assertEqual(src["path"], str(td / "revA.json"))
            recorded = json.loads((td / "revB.json").read_text())["comparison"]["before"]["file"]
            if os.path.normpath(recorded) != os.path.normpath(str(td / "revA.json")):
                self.assertEqual(src.get("recorded_path"), recorded)
            # a revA beside it whose inputs differ from what the comparison recorded is not used
            a = json.loads((td / "revA.json").read_text())
            bad = copy.deepcopy(a)
            for i in bad.get("inputs") or []:
                i["sha256"] = "0" * 64
            (td / "revA.json").write_text(json.dumps(bad))
            d = evidence.load_evidence(str(td / "revB.json"))
            src = d["comparison"]["binding_sources"]["before"]
            self.assertEqual(src["status"], "changed", src)
            self.assertTrue(all(p["nodes_before"] == [] for p in d["comparison"]["parts"]))
        finally:
            shutil.rmtree(td.parent, ignore_errors=True)


class SharedDestination(Runs):
    """Two jobs never write one file: a second submission aimed at a destination a queued or running job will write
    is refused; once written, the file is never overwritten."""

    def test_a_destination_is_reserved_until_its_job_ends(self):
        from workbench.server import jobs
        out = self.d / "results" / "shared.json"
        j1 = self.runner.submit({"kind": "project_check", "project": self.proj, "out": str(out)})
        with self.assertRaises(jobs.JobError) as e:
            self.runner.submit({"kind": "project_check", "project": self.proj, "out": str(out)})
        self.assertIn("has not finished", str(e.exception))
        for _ in range(6000):
            g = self.runner.get(j1.id)
            if g["state"] in ("done", "cancelled"):
                break
            time.sleep(0.1)
        self.assertEqual(g["verdict"], "FAIL", g)
        with self.assertRaises(jobs.JobError) as e:                       # now it exists: never overwritten
            self.runner.submit({"kind": "project_check", "project": self.proj, "out": str(out)})
        self.assertIn("exists", str(e.exception))
        c = self.claim(out, self.proj, expect_sha256=_sha(out))
        self.assertTrue(c["current"], c["reasons"])                        # exactly one run wrote it

    def test_a_cancelled_queued_job_releases_its_destination(self):
        from workbench.server import jobs
        out = self.d / "results" / "released.json"
        blocker = self.runner.submit({"kind": "project_check", "project": self.proj,
                                      "out": str(self.d / "results" / "blocker.json")})
        j = self.runner.submit({"kind": "project_check", "project": self.proj, "out": str(out)})
        self.runner.cancel(j.id)
        j2 = self.runner.submit({"kind": "project_check", "project": self.proj, "out": str(out)})
        self.runner.cancel(j2.id)
        self.runner.cancel(blocker.id)
        self.assertIsNotNone(j2)
        self.assertNotIn(os.path.realpath(out), set(self.runner.reserved))



class OneSnapshot(Runs):
    """review rc1 W1: the checker output, its classification, the project validation and the run record bind one byte
    snapshot; a file edited after classification (verdict unchanged, an engineering value changed) is never current."""

    def test_an_edit_between_classification_and_record_is_never_current(self):
        from workbench.server import jobs
        out = self.d / "results" / "snapshot.json"
        orig = jobs.classify

        def racing(exit_code, result_path, started_at, expected_kind, data=None):
            c = orig(exit_code, result_path, started_at, expected_kind, data=data)
            if result_path and str(result_path) == str(out):
                doc = json.loads(Path(result_path).read_text())
                doc["edited_measurement_mm"] = 4.321          # the verdict stays; an engineering field changes
                Path(result_path).write_text(json.dumps(doc))
            return c
        jobs.classify = racing
        try:
            g = self.run_job({"kind": "project_check", "project": self.proj, "out": str(out)})
        finally:
            jobs.classify = orig
        self.assertEqual(g["verdict"], "ERROR", g)
        self.assertIn("changed after the run finished", g.get("error_reason") or "")
        c = self.claim(out, self.proj, expect_sha256=_sha(out))
        self.assertFalse(c["current"], c["reasons"])
        self.assertFalse(c["credit"])
        rec = json.loads(Path(str(out) + ".run.json").read_text()) if Path(str(out) + ".run.json").exists() else {}
        self.assertNotEqual(rec.get("result_sha256"), _sha(out))      # the record never vouches for the edit


class ChildBytes(Runs):
    """review rc2 W-A: the checker writes into a pipe the server holds; the server publishes exactly those bytes (exclusive
    create). An ordinary edit at the destination right after the child exits (before publication) is never current, on
    FAIL, PASS and comparison jobs; clean runs stay current."""

    def _race(self, edit):
        """Run with jobs._publish patched so `edit(dest, data)` happens after the child exited, before publication."""
        from workbench.server import jobs
        orig = jobs._publish

        def racing(dest, data):
            edit(dest, data)
            return orig(dest, data)
        jobs._publish = racing
        return orig, jobs

    @staticmethod
    def _edited(data):
        doc = json.loads(data)
        doc["edited_measurement_mm"] = 4.321                    # verdict unchanged, an engineering value changed
        return json.dumps(doc).encode()

    def test_edit_before_publication_is_never_current_fail_and_pass(self):
        b_ok = self.d2 / "results" / "B_ok.json"
        g = self.run_job({"kind": "project_check", "project": self.proj2, "out": str(b_ok), "baseline": str(self.A)})
        self.assertEqual(g["verdict"], "PASS", g)                # clean control: current, published by the server
        self.assertTrue(self.claim(b_ok, self.proj2, expect_sha256=_sha(b_ok))["current"])
        for proj, name, extra in ((self.proj, "fail_race.json", {}),
                                  (self.proj2, "pass_race.json", {"baseline": str(self.A)})):
            out = Path(proj).parent / "results" / name
            orig, jobs = self._race(lambda dest, data: Path(dest).write_bytes(self._edited(data)))
            try:
                g = self.run_job(dict({"kind": "project_check", "project": proj, "out": str(out)}, **extra))
            finally:
                jobs._publish = orig
            self.assertEqual(g["verdict"], "ERROR", g)
            self.assertIn("appeared at the result destination", g.get("error_reason") or "")
            c = self.claim(out, proj, expect_sha256=_sha(out))
            self.assertFalse(c["current"], c["reasons"])
            self.assertFalse(c["credit"])
            self.assertIn("edited_measurement_mm", out.read_text())     # the edit was not overwritten either

    def test_comparison_edit_before_publication_is_never_current(self):
        b = self.d2 / "results" / "B_for_cmp.json"
        g = self.run_job({"kind": "project_check", "project": self.proj2, "out": str(b), "baseline": str(self.A)})
        self.assertEqual(g["verdict"], "PASS", g)
        out = self.d2 / "results" / "cmp_race.json"
        orig, jobs = self._race(lambda dest, data: Path(dest).write_bytes(data.replace(b"FAIL", b"PASS")))
        try:
            g = self.run_job({"kind": "compare", "before": str(self.A), "after": str(b), "out": str(out)})
        finally:
            jobs._publish = orig
        self.assertEqual(g["verdict"], "ERROR", g)
        c = self.claim(out)
        self.assertFalse(c["current"], c["reasons"])
        self.assertFalse(c["credit"])

    def test_the_log_states_the_pipe_and_the_record_binds_the_published_bytes(self):
        out = self.d / "results" / "piped.json"
        g = self.run_job({"kind": "project_check", "project": self.proj, "out": str(out)})
        self.assertEqual(g["verdict"], "FAIL", g)
        log = Path(g["outputs"]["log"]).read_text()
        self.assertIn(str(out), log.splitlines()[0])                       # the logical command names the destination
        self.assertIn("pipe held by the Workbench", log)
        rec = json.loads(Path(str(out) + ".run.json").read_text())
        self.assertEqual(rec.get("result_sha256") or json.loads(rec.get("body", "{}") or "{}").get("result_sha256"),
                         _sha(out))

if __name__ == "__main__":
    unittest.main()
