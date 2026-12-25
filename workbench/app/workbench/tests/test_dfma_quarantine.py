"""The DFMA quarantine (phase12/SPEC.md P12-E4): the uncertified mcdfma engine can never produce an overall engineering
PASS, a verified fix, a hardware purchasing recommendation or a manufacturing approval in the Workbench.

The inputs are the independent audit's own CLI probes (workbench/tests/fixtures/dfma_audit, see PROVENANCE.md):
genuine mcdfma results, 12 of them PASS where the audit proves the design must not pass (an obstructed stepped bore,
a missing bottom, a selection that inherits an obstruction, a wrong shank identity, ...).

Run from the repository root:  bin/py -m unittest workbench.tests.test_dfma_quarantine -v
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp(prefix="wb-q-home-"))

from workbench.server import dfma, jobs, report  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIX = Path(__file__).resolve().parent / "fixtures" / "dfma_audit"
POD = ROOT / "examples" / "phase12" / "sensor_pod"
CASES = sorted(FIX.glob("*.json"))
FALSE_PASS = ("G1", "G2", "G4", "G8", "L5", "L7", "T3", "U1", "U3", "U4", "U5", "U6")


def _case(p):
    return json.loads(Path(p).read_text())


def _verdict_keys(x, path="$"):
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "verdict":
                yield f"{path}.{k}"
            yield from _verdict_keys(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _verdict_keys(v, f"{path}[{i}]")


class Fixtures(unittest.TestCase):
    def test_the_audit_false_passes_are_present(self):
        """The corpus is what PROVENANCE.md says: the engine says PASS on every audited false-PASS probe."""
        self.assertEqual(len(CASES), 14)
        for cid in FALSE_PASS:
            c = _case(FIX / f"{cid}.json")
            self.assertEqual(c["result"]["verdict"], "PASS", cid)
            self.assertEqual(c["exit"], 0, cid)
            self.assertIn(c["audit_expected"], ("NOPASS", "INCONCLUSIVE"), cid)


class JobVerdicts(unittest.TestCase):
    def test_classification_never_issues_a_verdict(self):
        d = Path(tempfile.mkdtemp(prefix="wb-q-"))
        start = time.time() - 5
        for p in CASES:
            c = _case(p)
            r = d / f"{c['id']}.json"
            r.write_text(json.dumps(c["result"]))
            out = jobs.classify(c["exit"], str(r), start, "mcdfma.result")
            self.assertIsNone(out["verdict"], c["id"])
            self.assertEqual(out["engine_verdict"], c["result"]["verdict"], c["id"])
            self.assertIn("UNCERTIFIED", out["outcome"])
            # a crash or an exit that disagrees with the stated verdict stays ERROR
            self.assertEqual(jobs.classify(4, str(r), start, "mcdfma.result")["verdict"], "ERROR")
        shutil.rmtree(d, ignore_errors=True)

    def test_a_dfma_job_has_no_verdict(self):
        """End to end through the job runner, with a stand-in engine that writes the audit's G1 result (exit 0)."""
        d = Path(tempfile.mkdtemp(prefix="wb-q-run-"))
        g1 = d / "g1.json"
        g1.write_text(json.dumps(_case(FIX / "G1.json")["result"]))
        fake = d / "fake_mcdfma"
        fake.write_text('#!/bin/sh\nout=""; prev=""\nfor a in "$@"; do [ "$prev" = "--out" ] && out="$a"; prev="$a"; done\n'
                        f'cp "{g1}" "$out"; exit 0\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        proj = d / "x.dfma.toml"
        proj.write_text('[project]\nname = "x"\n')
        orig = jobs.MCDFMA
        jobs.MCDFMA = fake
        try:
            runner = jobs.JobRunner(runs_root=d / "runs")
            j = runner.submit({"kind": "dfma_check", "project": str(proj)})
            for _ in range(2400):
                g = runner.get(j.id)
                if g["state"] == "done":
                    break
                time.sleep(0.05)
            self.assertEqual(g["state"], "done")
            self.assertIsNone(g["verdict"])
            self.assertEqual(g["engine_verdict"], "PASS")
            self.assertTrue(g["uncertified"])
        finally:
            jobs.MCDFMA = orig
            shutil.rmtree(d, ignore_errors=True)


class View(unittest.TestCase):
    def test_no_field_named_verdict_leaves_the_adapter(self):
        d = Path(tempfile.mkdtemp(prefix="wb-q-v-"))
        for p in CASES:
            c = _case(p)
            r = d / f"{c['id']}.json"
            r.write_text(json.dumps(c["result"]))
            v = dfma.load_result(str(r))
            left = [k for k in _verdict_keys({k: x for k, x in v.items() if k != "status"})]
            self.assertEqual(left, [], c["id"])
            self.assertTrue(v["quarantined"])
            self.assertFalse(v["certified"])
            self.assertEqual(v["display"], dfma.UNCERTIFIED)
            for j in v["joints"]:
                self.assertEqual(j["display"], dfma.UNCERTIFIED)
                for ch in j["checks"]:
                    self.assertEqual(ch["display"], dfma.UNCERTIFIED)
                for corr in j["corrections"]:
                    self.assertNotIn("verified", corr)
                    self.assertIn("never a verified fix", corr["note"])
        shutil.rmtree(d, ignore_errors=True)

    def test_the_policy_fails_closed(self):
        orig = dfma.STATUS_FILE
        try:
            dfma.STATUS_FILE = Path(tempfile.mkdtemp()) / "missing.json"
            st = dfma.status()
            self.assertTrue(st["quarantined"])
            self.assertTrue(dfma.blocked("select"))
        finally:
            dfma.STATUS_FILE = orig

    def test_the_boundary_can_admit_a_corrected_engine_later(self):
        """Only an explicit CERTIFIED policy lifts the quarantine (the clean boundary for a remediated engine)."""
        orig = dfma.STATUS_FILE
        d = Path(tempfile.mkdtemp())
        try:
            dfma.STATUS_FILE = d / "certified.json"
            dfma.STATUS_FILE.write_text(json.dumps({"integration": "CERTIFIED", "blocked_operations": {}}))
            self.assertFalse(dfma.status()["quarantined"])
            self.assertIsNone(dfma.blocked("select"))
        finally:
            dfma.STATUS_FILE = orig
            shutil.rmtree(d, ignore_errors=True)

    def test_the_shipped_policy_is_the_quarantine(self):
        st = dfma.status()
        self.assertEqual(st["integration"], "QUARANTINED")
        for op in ("select", "compare", "export_mc"):
            self.assertTrue(dfma.blocked(op), op)
        self.assertEqual(st["audit_archive"]["decision"], "HOLD")
        self.assertEqual(st["capabilities"]["selection"]["audit"], "HOLD")
        self.assertEqual(st["capabilities"]["fdm"]["audit"], "CONDITIONAL ACCEPT")


class Selection(unittest.TestCase):
    def test_hardware_comparison_is_blocked(self):
        d = Path(tempfile.mkdtemp(prefix="wb-q-s-"))
        side = d / "x.dfma.toml"
        side.write_text('[project]\nname = "x"\n')
        with self.assertRaises(dfma.DfmaError) as e:
            dfma.write_selection(str(side), {"candidates": []}, commit=True)
        self.assertEqual(e.exception.code, "quarantined")
        self.assertFalse((d / "x.selection.toml").exists())
        with self.assertRaises(jobs.JobError):
            jobs.build_command({"kind": "dfma_select", "project": str(side)}, str(d / "run"))
        shutil.rmtree(d, ignore_errors=True)

    def test_a_selection_result_is_not_a_purchasing_recommendation(self):
        """U3: the engine's selection PASSes although it inherits U2's obstruction."""
        d = Path(tempfile.mkdtemp(prefix="wb-q-u3-"))
        r = d / "u3.json"
        r.write_text(json.dumps(_case(FIX / "U3.json")["result"]))
        v = dfma.load_result(str(r))
        self.assertIsNotNone(v.get("selection"))
        self.assertTrue(v["selection"]["quarantined"])
        self.assertIn("Not a purchasing recommendation", v["selection"]["note"])
        self.assertEqual(v["display"], dfma.UNCERTIFIED)
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
