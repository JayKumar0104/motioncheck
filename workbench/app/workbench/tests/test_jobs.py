"""Job classification (phase11/SPEC.md 0.2) and the job runner, with a fake checker for crashes and mismatches."""
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

from workbench.server import jobs
from workbench.tests._again import again


def _write(path, obj, mtime=None):
    Path(path).write_text(json.dumps(obj) if not isinstance(obj, str) else obj)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


PR = "motioncheck.project_result"


class Classify(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.t0 = time.time() - 5
        self.f = os.path.join(self.d, "r.json")

    def c(self, code, obj=None, kind=PR, mtime=None, path=True):
        if obj is not None:
            _write(self.f, obj, mtime)
        return jobs.classify(code, self.f if path else None, self.t0, kind)

    def test_consistent_project_verdicts(self):
        for v, code in (("PASS", 0), ("FAIL", 1), ("INCONCLUSIVE", 3)):
            r = self.c(code, {"kind": PR, "verdict": {"overall": v}})
            self.assertEqual(r["verdict"], v, r)

    def test_mismatches_are_error(self):
        for v, code in (("PASS", 1), ("PASS", 3), ("FAIL", 0), ("INCONCLUSIVE", 0), ("FAIL", 3)):
            r = self.c(code, {"kind": PR, "verdict": {"overall": v}})
            self.assertEqual(r["verdict"], "ERROR", (v, code, r))

    def test_no_file_is_error_even_exit_1(self):
        r = jobs.classify(1, self.f, self.t0, PR)
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn("crash", r["reason"])
        self.assertEqual(jobs.classify(0, None, self.t0, PR)["verdict"], "ERROR")

    def test_stale_file_is_error(self):
        r = self.c(0, {"kind": PR, "verdict": {"overall": "PASS"}}, mtime=self.t0 - 100)
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn("stale", r["reason"])

    def test_bad_files(self):
        self.assertEqual(self.c(0, "{not json")["verdict"], "ERROR")
        self.assertEqual(self.c(0, "")["verdict"], "ERROR")
        self.assertEqual(self.c(0, [1, 2])["verdict"], "ERROR")
        self.assertEqual(self.c(0, {"kind": "motioncheck.other", "verdict": {"overall": "PASS"}})["verdict"], "ERROR")
        self.assertEqual(self.c(0, {"kind": PR})["verdict"], "ERROR")
        self.assertEqual(self.c(0, {"kind": PR, "verdict": {"overall": "OK"}})["verdict"], "ERROR")
        self.assertEqual(self.c(0, {"kind": PR, "verdict": "PASS"})["verdict"], "ERROR")

    def test_exit_codes(self):
        good = {"kind": PR, "verdict": {"overall": "PASS"}}
        for code in (2, 4, 127, -9, None, True, "0"):
            self.assertEqual(self.c(code, good)["verdict"], "ERROR", code)

    def test_setup_error_stays_inconclusive_never_pass(self):
        r = self.c(3, {"kind": PR, "verdict": {"overall": "INCONCLUSIVE"},
                       "reasons": [{"code": "setup_error", "message": "x"}]})
        self.assertEqual(r["verdict"], "INCONCLUSIVE")

    def test_comparison_rule(self):
        k = "motioncheck.comparison"
        doc = {"kind": k, "summary": {"new_failures": 0, "headline": "h"}, "verdict": {"overall": {"after": "PASS"}}}
        self.assertEqual(self.c(0, doc, kind=k)["verdict"], "PASS")
        self.assertEqual(self.c(1, doc, kind=k)["verdict"], "ERROR")
        doc["summary"]["new_failures"] = 2
        doc["verdict"]["overall"]["after"] = "FAIL"
        self.assertEqual(self.c(1, doc, kind=k)["verdict"], "FAIL")
        self.assertEqual(self.c(0, doc, kind=k)["verdict"], "ERROR")
        self.assertEqual(self.c(0, {"kind": k, "summary": {}}, kind=k)["verdict"], "ERROR")

    def test_replay_rule(self):
        k = "motioncheck.replay"
        doc = {"kind": k, "exit": 0, "summary": {"witnesses": 2, "agree": 2, "disagree": 0, "not_replayable": 0}}
        self.assertEqual(self.c(0, doc, kind=k)["verdict"], "PASS")
        self.assertEqual(self.c(1, doc, kind=k)["verdict"], "ERROR")

    def test_report_rule(self):
        h = os.path.join(self.d, "r.html")
        Path(h).write_text("<html></html>")
        self.assertIsNone(jobs.classify(0, h, self.t0, "report")["verdict"])
        self.assertEqual(jobs.classify(1, h, self.t0, "report")["verdict"], "ERROR")
        os.utime(h, (self.t0 - 50, self.t0 - 50))
        self.assertEqual(jobs.classify(0, h, self.t0, "report")["verdict"], "ERROR")


FAKE = """#!/bin/sh
# fake checker: behaviour from FAKE_MODE; finds --out and writes there
out=""
prev=""
for a in "$@"; do [ "$prev" = "--out" ] && out="$a"; prev="$a"; done
# phase 12 (review12 D2): a project result must name the job's own project file, as the real checker's does
pj="$3"
case "$FAKE_MODE" in
  crash) echo "Traceback (most recent call last): boom" >&2; exit 1 ;;
  pass)  printf '{"kind":"motioncheck.project_result","project":{"file":"%s"},"verdict":{"overall":"PASS"}}' "$pj" > "$out"; exit 0 ;;
  lie)   printf '{"kind":"motioncheck.project_result","project":{"file":"%s"},"verdict":{"overall":"FAIL"}}' "$pj" > "$out"; exit 0 ;;
  setup) printf '{"kind":"motioncheck.project_result","project":{"file":"%s"},"verdict":{"overall":"INCONCLUSIVE"}}' "$pj" > "$out"; exit 3 ;;
  usage) echo "usage" >&2; exit 2 ;;
  foreign) printf '{"kind":"motioncheck.project_result","project":{"file":"/elsewhere/other.toml"},"verdict":{"overall":"PASS"}}' > "$out"; exit 0 ;;
esac
"""


class Runner(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        fake = self.d / "fake_motioncheck"
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self._orig = jobs.MOTIONCHECK
        jobs.MOTIONCHECK = fake
        self.proj = self.d / "p.toml"
        self.proj.write_text("[project]\nname='x'\n")
        self.runner = jobs.JobRunner(runs_root=self.d / "runs")

    def tearDown(self):
        jobs.MOTIONCHECK = self._orig
        os.environ.pop("FAKE_MODE", None)

    def run_mode(self, mode):
        return again(lambda: self._run_mode(mode))

    def _run_mode(self, mode):
        os.environ["FAKE_MODE"] = mode
        j = self.runner.submit({"kind": "project_check", "project": str(self.proj)})
        for _ in range(6000):                                      # two minutes: a PASS is computed twice, and the machine may be busy
            d = self.runner.get(j.id)
            if d["state"] == "done":
                return d
            time.sleep(0.02)
        self.fail("job did not finish")

    def test_modes(self):
        self.assertEqual(self.run_mode("pass")["verdict"], "PASS")
        d = self.run_mode("crash")
        self.assertEqual(d["verdict"], "ERROR")
        self.assertIn("Traceback", d["log_tail"])
        self.assertEqual(self.run_mode("lie")["verdict"], "ERROR")
        self.assertEqual(self.run_mode("setup")["verdict"], "INCONCLUSIVE")
        self.assertEqual(self.run_mode("usage")["verdict"], "ERROR")
        # review12 D2: a fresh, well-formed PASS that names another project is not this job's result
        self.assertEqual(self.run_mode("foreign")["verdict"], "ERROR")

    def test_bad_requests(self):
        for req in ({"kind": "nope"}, {"kind": "project_check"}, {"kind": "project_check", "project": "/nonexistent.toml"},
                    {"kind": "project_check", "project": str(self.proj), "inputs": {"a": "/nonexistent.step"}},
                    {"kind": "project_check", "project": str(self.proj), "out": str(self.proj)}, "x"):
            with self.assertRaises(jobs.JobError, msg=req):
                self.runner.submit(req)


if __name__ == "__main__":
    unittest.main()
