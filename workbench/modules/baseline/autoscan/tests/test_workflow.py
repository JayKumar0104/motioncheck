"""Workflow tests: proposals and explicit confirmation, replay, adapter, CLI exit codes, determinism, read-only."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import unittest

sys.dont_write_bytecode = True

from autoscan import engine  # noqa: E402
from autoscan.adapter import scan_for_workbench  # noqa: E402
from autoscan.proposals import ConfirmError, confirm  # noqa: E402
from autoscan.replay import replay  # noqa: E402
from helpers import TempDir, box, cyl, export, screw, solid  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("AUTOSCAN_MOTIONCHECK_REPO", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "app")))
BIN = os.path.join(ROOT, "bin", "autoscan")


def tree_hash(root, subdirs=("motioncheck", "workbench/server")):
    h = hashlib.sha256()
    for sd in subdirs:
        for dp, dn, fn in sorted(os.walk(os.path.join(root, sd))):
            dn.sort()
            for f in sorted(fn):
                p = os.path.join(dp, f)
                h.update(p.encode())
                h.update(str(os.path.getsize(p)).encode())
                with open(p, "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo_before = tree_hash(REPO)
        cls.tmp = TempDir("workflow")
        tray = box(0, 0, 0, 60, 40, 20) - box(2, 2, 2, 58, 38, 21)
        for x, y in ((10, 10), (50, 10), (10, 30), (50, 30)):
            tray = tray + cyl(x, y, 2, 6, 5.0) - cyl(x, y, 3, 6.5, 2.1)
        pcb = box(4, 4, 6, 56, 36, 7.6)
        for x, y in ((10, 10), (50, 10), (10, 30), (50.3, 30)):          # one hole 0.3 off its boss
            pcb = pcb - cyl(x, y, 5, 9, 2.9)
        parts = [solid(tray, "tray"), solid(pcb, "pcb"),
                 solid(cyl(30, 20, 7.6, 18.0, 6.0), "cap"),
                 solid(box(0, 0, 20, 60, 40, 22) + box(26, 18, 18.15, 34, 22, 20), "cover")]   # rib 0.15 over cap
        parts += [screw(x, y, 3.5, 7.6, 2.5, 4.4, 1.6, f"screw_{i}") for i, (x, y) in
                  enumerate(((10, 10), (50, 10), (10, 30)), 1)]
        cls.step = export(parts, cls.tmp.file("tray.step"))
        cls.res = engine.scan([cls.step], progress_mode="none")
        cls.scan_path = cls.tmp.file("scan.json")
        with open(cls.scan_path, "w") as fh:
            json.dump(cls.res, fh)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_proposals_validate_with_the_checker_loader(self):
        props = [p for p in self.res["proposals"] if p["kind"] != "intent"]
        self.assertTrue(props)
        for p in props:
            self.assertEqual(p["status"], "proposed")
            self.assertFalse(p["authoritative"])
            self.assertTrue(p["validation"]["validated"], (p["id"], p["validation"]))

    def test_confirm_requires_explicit_ids_and_reason(self):
        with self.assertRaises(ConfirmError):
            confirm(self.res, self.scan_path, [], project=self.tmp.file("p.toml"), reason="x")
        pid = next(p["id"] for p in self.res["proposals"] if p["kind"] == "clearance")
        with self.assertRaises(ConfirmError):
            confirm(self.res, self.scan_path, [pid], project=self.tmp.file("p.toml"), reason=" ")
        with self.assertRaises(ConfirmError):
            confirm(self.res, self.scan_path, ["P-0123456789"], project=self.tmp.file("p.toml"), reason="x")

    def test_confirm_refuses_read_only_and_foreign_files(self):
        pid = next(p["id"] for p in self.res["proposals"] if p["kind"] == "clearance")
        with self.assertRaises(ConfirmError):
            confirm(self.res, self.scan_path, [pid], project=os.path.join(REPO, "examples", "autoscan_test.toml"),
                    reason="x")
        foreign = self.tmp.file("foreign.toml")
        with open(foreign, "w") as fh:
            fh.write('[project]\nname = "mine"\nunits = "mm"\n')
        with self.assertRaises(ConfirmError):
            confirm(self.res, self.scan_path, [pid], project=foreign, reason="x")

    def test_confirmed_project_loads_and_records_the_confirmation(self):
        pid = next(p["id"] for p in self.res["proposals"] if p["kind"] == "clearance")
        out = self.tmp.file("confirmed.toml")
        confirm(self.res, self.scan_path, [pid], project=out, reason="unit test", by="tester",
                sets=[f"{pid}.min_clearance_mm=0.4"])
        from motioncheck.project import load_project
        prj = load_project(out)
        self.assertEqual(len(prj.requirements), 1)
        with open(out) as fh:
            text = fh.read()
        self.assertIn("min_clearance_mm = 0.4", text)
        self.assertIn("confirmed by tester", text)
        with open(out + ".autoscan.json") as fh:
            audit = json.load(fh)
        self.assertEqual(audit["confirmed"][0]["id"], pid)
        self.assertTrue(audit["confirmed"][0]["authoritative"])

    def test_partial_scan_cannot_be_confirmed(self):
        part = dict(self.res, run=dict(self.res["run"], complete=False, status="partial"))
        pid = next(p["id"] for p in self.res["proposals"] if p["kind"] == "clearance")
        with self.assertRaises(ConfirmError):
            confirm(part, self.scan_path, [pid], project=self.tmp.file("x.toml"), reason="x")

    def test_replay_agrees(self):
        rep = replay(self.res)
        self.assertIsNone(rep["error"])
        self.assertEqual(rep["disagree"], 0, [r for r in rep["results"] if r["status"] == "disagree"])
        self.assertGreater(rep["agree"], 0)

    def test_replay_refuses_changed_inputs(self):
        changed = json.loads(json.dumps(self.res))
        changed["inputs"][0]["sha256"] = "0" * 64
        self.assertIn("changed", replay(changed)["error"])

    def test_expected_findings(self):
        cls = {(f["check"], f["classification"]) for f in self.res["findings"]}
        self.assertIn(("C08", "hole_offset"), cls)
        self.assertIn(("C05", "below_screening_clearance"), cls)

    def test_deterministic_ids(self):
        again = engine.scan([self.step], progress_mode="none")
        self.assertEqual([f["id"] for f in again["findings"]], [f["id"] for f in self.res["findings"]])
        self.assertEqual([p["id"] for p in again["proposals"]], [p["id"] for p in self.res["proposals"]])

    def test_adapter_block_and_cancel(self):
        events = []
        res = scan_for_workbench([self.step], on_event=events.append)
        self.assertTrue(res["run"]["complete"])
        self.assertTrue(any(e["event"] == "stage_begin" for e in events))
        wb = res["workbench"]
        self.assertEqual(set(wb["findings"]), {f["id"] for f in res["findings"]})
        self.assertNotIn("verdict", json.dumps(wb))
        ev = threading.Event()
        ev.set()
        res2 = scan_for_workbench([self.step], cancel=ev)
        self.assertEqual(res2["run"]["status"], "partial")
        self.assertIn("Workbench", res2["run"]["stopped_because"])

    def test_the_page_names_no_folder(self):
        """A page is made to be mailed: the scanned file by its name alone."""
        import html
        from autoscan.report_html import render
        real = self.res["inputs"][0]["path"]
        self.assertTrue(any(real in (p.get("toml") or "") for p in self.res["proposals"]), "the drafts of this scan name the file, so the page has something to shorten")
        for folder in (os.path.dirname(real), '/Some One/M\u00fcller & "Co"'):      # in a draft the second one is written with escapes
            path = f"{folder}/{os.path.basename(real)}"
            swap = lambda x: x.replace(json.dumps(real)[1:-1], json.dumps(path)[1:-1])
            res = {**self.res, "inputs": [{**i, "path": path if i["path"] == real else i["path"]} for i in self.res["inputs"]],
                   "proposals": [{**p, "toml": swap(p.get("toml") or "")} for p in self.res["proposals"]]}
            page = render(res)
            self.assertIn(os.path.basename(real), page)
            for said in (folder, html.escape(folder), html.escape(json.dumps(folder)[1:-1])):
                self.assertNotIn(said, page)

    def test_the_printed_command_runs_in_a_folder_with_a_space(self):
        import shlex
        folder = self.tmp.file("my designs")
        os.makedirs(folder, exist_ok=True)
        out, pid = os.path.join(folder, "p.toml"), next(p["id"] for p in self.res["proposals"] if (p.get("construct") or {}).get("kind") != "acknowledge")
        p = subprocess.run([BIN, "confirm", self.scan_path, "--accept", pid, "--project", out, "--reason", "own"], capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(p.returncode, 0, p.stderr)
        said = next(x for x in p.stdout.splitlines() if x.startswith("next: ")).split("   (")[0]
        self.assertEqual(shlex.split(said[6:]), ["bin/motioncheck", "project", "check", os.path.realpath(out) if os.path.realpath(out) in said else out])

    def test_cli_exit_codes(self):
        env = dict(os.environ)
        p = subprocess.run([BIN, "scan", self.tmp.file("missing.step")], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 3)
        p = subprocess.run([BIN, "scan", "--no-such-option"], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 2)
        empty = self.tmp.file("empty.step")
        open(empty, "w").close()
        p = subprocess.run([BIN, "scan", empty, "--progress", "none"], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 3, p.stderr)
        # lane Q D11b: a truncated file is named as truncated (not "empty"), and OCCT's parser line is reported by
        # AutoScan on stderr and in the JSON, not printed raw on stdout
        cut = self.tmp.file("cut.step")
        with open(self.step, "rb") as src, open(cut, "wb") as dst:
            dst.write(src.read(3000))
        out = self.tmp.file("cut.json")
        p = subprocess.run([BIN, "scan", cut, "--progress", "none", "--out", out], capture_output=True, text=True,
                           env=env)
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertEqual(p.stdout.strip(), "")
        self.assertIn("truncated", p.stderr)
        self.assertNotIn("empty", p.stderr)
        self.assertIn("STEP reader:", p.stderr)
        with open(out) as fh:
            run = json.load(fh)["run"]
        self.assertEqual(run["status"], "setup_error")
        self.assertTrue(run["kernel_messages"])
        out = self.tmp.file("cli.json")
        p = subprocess.run([BIN, "scan", self.step, "--progress", "none", "--out", out, "--budget-s", "0"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 5, p.stderr)
        self.assertIn("PARTIAL SCAN", p.stdout)
        with open(out) as fh:
            self.assertEqual(json.load(fh)["run"]["status"], "partial")
        p = subprocess.run([BIN, "scan", self.step, "--progress", "none", "--fail-on", "P3"], capture_output=True,
                           text=True, env=env)
        self.assertEqual(p.returncode, 1)

    def test_cancel_inside_the_direction_stage_gives_a_partial_result(self):
        """lane Q D1: a stop during the motion stages must still give a partial result (A6), never a crash."""
        for stage in ("directions", "sequence", "motion_findings"):
            ev = threading.Event()

            def on_event(e, ev=ev, stage=stage):
                if e.get("event") == "stage_begin" and e.get("stage") == stage:
                    ev.set()
            res = scan_for_workbench([self.step], on_event=on_event, cancel=ev)
            self.assertEqual(res["run"]["status"], "partial", stage)
            self.assertFalse(res["coverage"]["complete"])
            self.assertIn(stage, [s["stage"] for s in res["coverage"]["stages"] if s["status"] != "done"])
            json.dumps(res)

    def test_read_only_trees_unchanged(self):
        self.assertEqual(tree_hash(REPO), self.repo_before)


if __name__ == "__main__":
    unittest.main()
