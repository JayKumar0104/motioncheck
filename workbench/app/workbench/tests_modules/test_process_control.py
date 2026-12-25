"""Process control, provenance and pinning. Mocks are used only for process control (a fake slow child with a
grandchild, to test cancel and timeout); every result whose provenance or staleness is tested is a real module run."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

import support as S
from workbench.server.modules import api, base
from workbench.server.modules.base import (Config, Job, JobPlan, ModuleAdapter, ModuleJobRunner, base_env, contains_key,
                                 input_record, make_run_dir, source_digest, verify_module)

FAKE_CHILD = r"""
import os, signal, subprocess, sys, time
ignore = sys.argv[1] == "ignore"
if ignore:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
gc = subprocess.Popen([sys.executable, "-c",
                       "import signal, time\n" + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore else "")
                       + "time.sleep(600)"])
open(sys.argv[2], "w").write(f"{os.getpid()} {gc.pid}\n")
time.sleep(float(sys.argv[3]))
print("finished", flush=True)
"""


class FakeAdapter(ModuleAdapter):
    """A slow child for process-control tests only. It produces no engineering output."""
    name = "fake"
    adapter_version = "test"

    def verify(self, cfg):
        return {"available": True, "reason": None, "root": None, "pinned_source_sha256": None,
                "actual_source_sha256": None}

    def build_job(self, request, run_dir, cfg):
        pids = str(Path(run_dir) / "pids.txt")
        argv = [sys.executable, "-B", "-c", FAKE_CHILD, request.get("mode", "normal"), pids,
                str(request.get("sleep", 30))]
        return JobPlan(argv=argv, cwd=str(run_dir), env=base_env(cfg, run_dir), outputs={"pids": pids},
                       timeout_s=request.get("timeout_s", 60), stop_grace_s=request.get("grace", 1.0),
                       action="fake")

    def classify(self, exit_code, outputs, started_at, job=None):
        if exit_code == 0:
            return {"status": "complete", "reason": None}
        if job.cancel_requested:
            return {"status": "cancelled", "reason": "cancelled"}
        if job.timed_out:
            return {"status": "error", "reason": "timeout"}
        return {"status": "error", "reason": f"exit {exit_code}"}

    def produces_review(self, job):
        return False


def fake_runner():
    cfg = Config.from_env()
    return ModuleJobRunner(FakeAdapter(), cfg), cfg


def fake_job(runner, cfg, **req):
    rd = make_run_dir(cfg.app_home, "fake")
    j = Job("fake", req, rd)
    j.plan = runner.adapter.build_job(req, rd, cfg)
    return runner.submit(j)


def read_pids(job, timeout=60):
    p = Path(job.plan.outputs["pids"])
    t0 = time.time()
    while time.time() - t0 < timeout:
        if p.exists() and p.read_text().strip():
            a, b = p.read_text().split()
            return int(a), int(b)
        time.sleep(0.05)
    raise AssertionError("fake child never started")


class RunDirs(unittest.TestCase):
    def test_same_second_submissions_get_distinct_run_dirs(self):
        cfg = Config.from_env()
        dirs = [make_run_dir(cfg.app_home, "sameSecond") for _ in range(200)]
        self.assertEqual(len(set(dirs)), 200)
        stamps = {d.name.split("-")[0] for d in dirs}
        self.assertLess(len(stamps), 200)                        # many shared the same second
        a = api.submit("autoscan", {"files": [S.PIN_STEP]})
        b = api.submit("autoscan", {"files": [S.PIN_STEP]})
        self.assertNotEqual(a["run_dir"], b["run_dir"])
        self.assertNotEqual(a["job_id"], b["job_id"])
        ja, jb = api.wait(a["job_id"], 300), api.wait(b["job_id"], 300)
        self.assertEqual((ja["status"], jb["status"]), ("complete", "complete"))
        self.assertNotEqual(ja["result"]["path"], jb["result"]["path"])


class CancelAndTimeout(unittest.TestCase):
    def test_cancel_of_a_queued_job(self):
        runner, cfg = fake_runner()
        try:
            a = fake_job(runner, cfg, sleep=60)
            b = fake_job(runner, cfg, sleep=1)
            read_pids(a)
            self.assertEqual(a.status, "running")
            self.assertEqual(b.status, "queued")
            runner.cancel(b)
            self.assertEqual(b.status, "cancelled")
            self.assertIsNone(b.pid)
            self.assertIsNone(b.started_at)
            self.assertFalse(Path(b.plan.outputs["pids"]).exists())   # never started
            self.assertIn("never ran", b.reason)
            runner.cancel(a)
            self.assertTrue(a.done.wait(30))
            self.assertEqual(a.status, "cancelled")
            time.sleep(0.5)
            self.assertFalse(Path(b.plan.outputs["pids"]).exists())   # still never started
        finally:
            runner.shutdown(30)

    def test_cancel_running_kills_the_whole_group(self):
        runner, cfg = fake_runner()
        try:
            a = fake_job(runner, cfg, sleep=60)
            pid, gc = read_pids(a)
            runner.cancel(a)
            self.assertTrue(a.done.wait(30))
            self.assertEqual(a.status, "cancelled")
            self.assertFalse(S.pid_alive(pid))
            self.assertFalse(S.pid_alive(gc), "grandchild survived the cancel")
            self.assertEqual(S.group_members(pid), [])
        finally:
            runner.shutdown(30)

    def test_timeout_kills_the_process_group_no_orphans(self):
        runner, cfg = fake_runner()
        try:
            a = fake_job(runner, cfg, sleep=600, mode="ignore", timeout_s=1.5, grace=1.0)
            pid, gc = read_pids(a)
            self.assertTrue(a.done.wait(30))
            self.assertTrue(a.timed_out)
            self.assertTrue(a.killed, "SIGTERM was ignored: SIGKILL of the group was required")
            self.assertEqual(a.status, "error")
            self.assertEqual(a.reason, "timeout")
            self.assertEqual(a.signal, 9)
            self.assertFalse(S.pid_alive(pid))
            self.assertFalse(S.pid_alive(gc), "grandchild orphaned")
            self.assertEqual(S.group_members(pid), [])
        finally:
            runner.shutdown(30)

    def test_orphan_left_by_a_finished_leader_is_killed(self):
        runner, cfg = fake_runner()
        try:
            a = fake_job(runner, cfg, sleep=0.5, mode="ignore")      # leader exits 0, grandchild keeps sleeping
            pid, gc = read_pids(a)
            self.assertTrue(a.done.wait(30))
            self.assertEqual(a.status, "complete")
            if a.orphans_unknown:                                   # Phase 17 (W6): nobody could count them here
                self.assertIsNone(a.orphans_killed)
            else:
                self.assertGreaterEqual(a.orphans_killed, 1)
            self.assertFalse(S.pid_alive(gc), "orphan grandchild survived its job")
        finally:
            runner.shutdown(30)

    def test_orphan_is_killed_even_when_processes_cannot_be_enumerated(self):
        """review rc2 W-B: with process enumeration denied, the finished leader's group is still signalled."""
        orig = base._count_group
        base._count_group = lambda pgid: None
        runner, cfg = fake_runner()
        try:
            a = fake_job(runner, cfg, sleep=0.5, mode="ignore")      # leader exits 0, grandchild keeps sleeping
            pid, gc = read_pids(a)
            self.assertTrue(a.done.wait(30))
            self.assertEqual(a.status, "complete")
            self.assertTrue(a.orphans_unknown)
            self.assertIsNone(a.orphans_killed)                     # Phase 17 (W6): "not known", never "0"
            self.assertIsNone(a.to_dict()["orphans_killed"])
            for _ in range(1200):
                if not S.pid_alive(gc):
                    break
                time.sleep(0.05)
            self.assertFalse(S.pid_alive(gc), "orphan grandchild survived its job without enumeration")
        finally:
            base._count_group = orig
            runner.shutdown(30)


READER = r"""
import hashlib, json, os, subprocess, sys
f, act, out = sys.argv[1:4]
first = hashlib.sha256(open(f, "rb").read()).hexdigest()                 # hashed once, as the engines do, and then
if act == "swap":
    os.rename(f, f + "~"); open(f, "wb").write(b"another file")
seen = open(f, "rb").read()                                               # loaded
if act == "swap":
    os.replace(f + "~", f)
if act == "label":
    subprocess.run(["/usr/bin/xattr", "-w", "com.example.label", "red", f], check=True)
    os.utime(f); open(f + ".beside", "w").close(); os.unlink(f + ".beside")
json.dump({"hashed": first, "loaded": hashlib.sha256(seen).hexdigest()}, open(out, "w"))
"""


class ReaderAdapter(FakeAdapter):
    """A child that opens its input twice, as AutoScan, ECAD and the geometry service do with a STEP file."""
    def build_job(self, request, run_dir, cfg):
        out = str(Path(run_dir) / "result.json")
        return JobPlan(argv=[sys.executable, "-B", "-c", READER, request["input"], request["act"], out],
                       cwd=str(run_dir), env=base_env(cfg, run_dir), outputs={"result": out}, timeout_s=60,
                       stop_grace_s=1.0, inputs=[input_record("part", request["input"])], action="fake")


class InputsDuringTheRun(unittest.TestCase):
    """Phase 17: an input that was another file while the module read it, and is itself again, leaves no digest that
    says so. The same watch as for the checker's jobs (server/watch.py) does."""

    STEP = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\nFILE_NAME('part','2026-01-01T00:00:00',(''),(''),'','','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n#1=CARTESIAN_POINT('',(0.,0.,0.));\n"
            "ENDSEC;\nEND-ISO-10303-21;\n")

    def run_one(self, act, content=STEP):
        d = S.WORK / f"watched-{act}"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        f = d / "part.step"
        f.write_text(content)
        cfg = Config.from_env()
        runner = ModuleJobRunner(ReaderAdapter(), cfg)
        try:
            job = fake_job(runner, cfg, input=str(f), act=act)
            self.assertTrue(job.done.wait(60))
        finally:
            runner.shutdown(30)
        self.assertEqual(f.read_text(), content)
        doc = S.load(job.plan.outputs["result"])
        self.assertEqual(doc["hashed"], job.plan.inputs[0]["sha256"])
        return job, doc["hashed"] == doc["loaded"]

    def test_swapped_and_put_back(self):
        before = len(os.listdir("/dev/fd"))
        job, honest = self.run_one("swap")
        self.assertFalse(honest)                                                # it did read two different files
        self.assertEqual(job.status, "error")
        self.assertIn("input files changed while the module ran (part.step: ", job.reason)
        self.assertIn("run it again", job.reason)
        self.assertFalse(Path(job.plan.outputs["result"] + ".run.json").exists())           # nobody vouches for it
        self.assertFalse(job.to_dict()["held"]["unchanged"])
        self.assertIsNone(job.review)
        self.assertLessEqual(len(os.listdir("/dev/fd")), before)

    def test_labels_and_neighbours_do_not_matter(self):
        for act in ("none", "label"):
            job, honest = self.run_one(act)
            self.assertTrue(honest)
            self.assertEqual((job.status, job.to_dict()["held"]), ("complete", {"unchanged": True, "why": None}))
            self.assertTrue(S.load(job.result["record"])["held"]["unchanged"])

    def test_a_file_that_cannot_be_read_is_of_unknown_freshness(self):
        """What a module saw in a file that is no STEP file cannot be accounted for."""
        job, _ = self.run_one("none", "the part")
        self.assertEqual((job.status, job.held()["unchanged"]), ("complete", False))
        self.assertIn("part.step is not known", job.held()["why"])

    def test_an_assembly_in_several_files_is_of_unknown_freshness(self):
        """The engine reads further files that nobody recorded: what they hold later can be compared with nothing."""
        job, _ = self.run_one("none", "#1 = DOCUMENT_FILE('lid.stp','',$,#2,'',$);")
        self.assertEqual((job.status, job.held()["unchanged"]), ("complete", False))
        self.assertIn("part.step refers to other files (lid.stp)", job.held()["why"])
        st = base.staleness(job.plan.inputs, job.to_dict())
        self.assertIsNone(st["stale"])
        self.assertIn("lid.stp", st["reasons"][0])

    def test_cancelled_and_timed_out_jobs_give_every_descriptor_back(self):
        before = len(os.listdir("/dev/fd"))
        for how in ("cancel", "timeout"):
            runner, cfg = fake_runner()
            try:
                rd = make_run_dir(cfg.app_home, "fake")
                j = Job("fake", {}, rd)
                j.plan = runner.adapter.build_job(dict(sleep=60, timeout_s=1.0 if how == "timeout" else 60), rd, cfg)
                j.plan.inputs.append(input_record("part", S.PIN_STEP))
                runner.submit(j)
                read_pids(j)
                if how == "cancel":
                    self.assertGreater(len(os.listdir("/dev/fd")), before)
                    runner.cancel(j)
                self.assertTrue(j.done.wait(30))
            finally:
                runner.shutdown(30)
            self.assertLessEqual(len(os.listdir("/dev/fd")), before, how)

    def test_a_scan_that_could_not_be_watched_is_of_unknown_freshness(self):
        from unittest import mock
        from workbench.server import watch
        with mock.patch.object(watch, "file_system", lambda fd: ("smbfs", False)):
            job = S.scan(S.PIN_STEP)
        self.assertEqual((job["status"], job["held"]["unchanged"]), ("complete", False))
        st = api.review("autoscan", job["result"]["path"])["stale"]
        self.assertIsNone(st["stale"])
        self.assertIn("smbfs", st["reasons"][0])


class NoVerdict(unittest.TestCase):
    def test_module_jobs_never_produce_a_verdict_field(self):
        job = S.scan(S.PIN_STEP, key="pin")
        self.assertFalse(contains_key(job, "verdict"))
        self.assertFalse(contains_key(api.get(job["job_id"]), "verdict"))
        self.assertFalse(contains_key(api.status(), "verdict"))
        rd = Path(job["run_dir"])
        self.assertFalse(contains_key(S.load(rd / "job.json"), "verdict"))
        self.assertFalse(contains_key(S.load(rd / "review.json"), "verdict"))
        for rec in (rd / "result.json.run.json", rd / "job.json.run.json"):
            self.assertIsNone(S.load(rec)["verdict"])
        self.assertNotIn("PASS", [f["module_outcome"].get("value") for f in job["review"]["findings"]])


class Provenance(unittest.TestCase):
    def test_edited_result_reads_altered(self):
        job = S.scan(S.PIN_STEP)
        p = Path(job["result"]["path"])
        self.assertEqual(api.review("autoscan", str(p))["provenance"]["origin"], "run")
        doc = S.load(p)
        doc["findings"] = []                                      # "no findings": a tempting edit
        p.write_text(__import__("json").dumps(doc))
        rv = api.review("autoscan", str(p))
        self.assertEqual(rv["provenance"]["origin"], "altered")
        self.assertIn("changed after the run", rv["provenance"]["why"])
        self.assertIsNone(rv["job_id"])                           # the job's words no longer apply

    def test_copied_result_reads_imported(self):
        job = S.scan(S.PIN_STEP, key="pin")
        d = S.WORK / "copies"
        d.mkdir(parents=True, exist_ok=True)
        c1 = d / "result.json"
        shutil.copy2(job["result"]["path"], c1)
        rv = api.review("autoscan", str(c1))
        self.assertEqual(rv["provenance"]["origin"], "imported")
        # a copy with its run record and job record, outside this Workbench's run directories: still imported
        whole = d / "whole_run"
        shutil.rmtree(whole, ignore_errors=True)
        shutil.copytree(job["run_dir"], whole)
        rv2 = api.review("autoscan", str(whole / "result.json"))
        self.assertEqual(rv2["provenance"]["origin"], "imported")
        # either reason is a copy: outside the run directories, or another directory than the run recorded
        self.assertRegex(rv2["provenance"]["why"], "outside|another directory|copied")
        # Phase 14 lead (audit finding): copies INSIDE the owned run root are copies too
        inside = Path(job["run_dir"]).parent / (Path(job["run_dir"]).name + "-copy")
        shutil.rmtree(inside, ignore_errors=True)
        shutil.copytree(job["run_dir"], inside)
        rv3 = api.review("autoscan", str(inside / "result.json"))
        self.assertEqual(rv3["provenance"]["origin"], "imported", rv3["provenance"])
        self.assertRegex(rv3["provenance"]["why"], "another directory|copied")
        other = S.scan(S.VARIANTS_STEP, key="variants")            # another genuine run directory
        moved = Path(other["run_dir"]) / "copied_from_pin.json"
        shutil.copy2(job["result"]["path"], moved)
        shutil.copy2(job["result"]["path"] + ".run.json", str(moved) + ".run.json")
        rv4 = api.review("autoscan", str(moved))
        self.assertNotEqual(rv4["provenance"]["origin"], "run", rv4["provenance"])
        # the genuine result in its own directory stays an owned run
        self.assertEqual(api.review("autoscan", job["result"]["path"])["provenance"]["origin"], "run")
        shutil.rmtree(inside, ignore_errors=True)
        moved.unlink()
        Path(str(moved) + ".run.json").unlink()

    def test_changed_inputs_read_stale(self):
        d = S.WORK / "stale"
        d.mkdir(parents=True, exist_ok=True)
        step = d / "pin_copy.step"
        shutil.copy2(S.PIN_STEP, step)
        job = S.scan(str(step))
        self.assertEqual(job["status"], "complete", job["reason"])
        self.assertFalse(job["review"]["stale"]["stale"])
        with open(step, "a") as fh:
            fh.write("\n")                                        # the file changed after the run
        rv = api.review("autoscan", job["result"]["path"])
        self.assertEqual(rv["provenance"]["origin"], "run")
        self.assertTrue(rv["stale"]["stale"])
        self.assertIn("changed since the run", rv["stale"]["reasons"][0])
        step.unlink()
        rv = api.review("autoscan", job["result"]["path"])
        self.assertTrue(rv["stale"]["stale"])
        self.assertIn("no longer exists", rv["stale"]["reasons"][0])

    def test_stale_or_foreign_review_of_ecad_project_change(self):
        # an ECAD result is stale when its project file changes (requirements are inputs too)
        src = S.ECAD / "examples" / "original_node"
        d = S.WORK / "ecad_stale"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        for n in ("node.toml", "node.kicad_pcb", "enclosure.step"):
            subprocess.run(["cp", "-c", str(src / n), str(d / n)], check=True)
            os.chmod(d / n, 0o600)                               # the clone keeps the baseline's read-only mode
        job = S.ecad_check(d / "node.toml", only="mounting")
        self.assertEqual(job["status"], "complete", job["reason"])
        self.assertFalse(job["review"]["stale"]["stale"])
        t = (d / "node.toml").read_text().replace("min_radial_mm = 0.05", "min_radial_mm = 0.06")
        (d / "node.toml").write_text(t)
        rv = api.review("ecad", job["result"]["path"])
        self.assertTrue(rv["stale"]["stale"])
        self.assertIn("project", rv["stale"]["reasons"][0])


class Pinning(unittest.TestCase):
    def test_source_digest_mismatch_is_unavailable(self):
        root = S.WORK / "modules_mismatch"
        shutil.rmtree(root, ignore_errors=True)
        (root).mkdir(parents=True)
        subprocess.run(["cp", "-c", "-R", str(S.AUTOSCAN), str(root / "autoscan")], check=True)
        for dp, dns, fns in os.walk(root):
            os.chmod(dp, 0o700)
            for fn in fns:
                os.chmod(os.path.join(dp, fn), 0o600)
        cfg = Config.from_env(dict(os.environ, MC_MODULES_ROOT=str(root),
                                   MC_MODULES_PIN=str(S.MODULES_ROOT.parent.parent / "MODULES_PIN.sha256")))
        ok = verify_module(cfg, "autoscan")
        self.assertTrue(ok["available"], ok["reason"])          # an identical clone verifies
        self.assertEqual(ok["actual_source_sha256"], source_digest(S.AUTOSCAN))
        f = root / "autoscan" / "autoscan" / "profiles" / "screening.toml"
        f.write_text(f.read_text().replace("static_clearance_mm = 0.30", "static_clearance_mm = 0.31"))
        bad = verify_module(cfg, "autoscan")
        self.assertFalse(bad["available"])
        self.assertIn("differs from the pin", bad["reason"])
        self.assertEqual(bad["changed"], ["autoscan/profiles/screening.toml"])
        extra = root / "autoscan" / "autoscan" / "sneaky.py"
        f.write_text(f.read_text().replace("static_clearance_mm = 0.31", "static_clearance_mm = 0.30"))
        extra.write_text("print('x')\n")
        bad2 = verify_module(cfg, "autoscan")
        self.assertFalse(bad2["available"])
        self.assertEqual(bad2["added"], ["autoscan/sneaky.py"])
        reg = api.Registry(cfg)
        try:
            api_reg, api._REG = api._REG, reg
            try:
                j = api.submit("autoscan", {"files": [S.PIN_STEP]})
                self.assertEqual(j["status"], "unavailable")
                self.assertIn("differs from the pin", j["reason"])
                self.assertIsNone(j["exit_code"])
                st = api.status()["modules"]["autoscan"]
                self.assertFalse(st["available"])
                self.assertNotEqual(st["pinned_source_sha256"], st["actual_source_sha256"])
            finally:
                api._REG = api_reg
        finally:
            reg.shutdown()

    def test_configuration_is_explicit(self):
        cfg = Config.from_env({"MOTIONCHECK_APP_HOME": str(S.APP_HOME)})
        text = " ".join(cfg.problems)
        self.assertIn("MC_MODULES_ROOT", text)
        self.assertIn("MOTIONCHECK_PYTHON", text)
        self.assertFalse(verify_module(cfg, "autoscan")["available"])

    def test_status_reports_pins_and_runtime(self):
        st = api.status()
        for name in ("autoscan", "ecad", "printability"):
            m = st["modules"][name]
            self.assertTrue(m["available"], m["reason"])
            self.assertEqual(m["pinned_source_sha256"], m["actual_source_sha256"])
            self.assertEqual(m["runtime"]["python"], S.CAD_PY)
            self.assertEqual(m["runtime"]["packages"]["build123d"], "0.13.0")
            self.assertEqual(m["runtime"]["packages"]["cadquery-ocp-novtk"], "8.0.1.1.0")
            self.assertTrue(m["runtime"]["ocp_importable"])


if __name__ == "__main__":
    unittest.main()
