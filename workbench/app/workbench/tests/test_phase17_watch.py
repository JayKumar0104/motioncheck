"""Phase 17: the files of a run stay what they are while it reads them (server/watch.py), or its result is not current.

The checker loads a STEP file in one read and hashes it in another. A passing file that stands at the path only while it
is loaded gave a design that fails a CURRENT PASS with the digest of the failing file; no digest can show that.

- `Kernel`, `Volumes`: what is reported for every kind of change to every part of a path, and what must not be;
- `Runs`: real jobs with a checker double that loads the files, lets the test do something, and then hashes them, as the
  checker does: every kind of swap and restore for every kind of file, then normal runs with equal care;
- `RealChecker`: the shipped checker itself, with a STEP file swapped exactly between its load and its hash;
- `Records`: results of runs that were not watched, of earlier Workbenches, and lock files that change after the run.

Nothing here depends on timing: the swap is made by the process that reads, at the moment between its two reads."""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench.tests import _custody17 as C

ROOT = Path(__file__).resolve().parents[2]
B = b"another content\n"


def descriptors():
    return len(os.listdir("/dev/fd"))


# ---- the ways a file can be another one for a moment: act(path, other content) returns how to put everything back
def by_rename(path, data):
    """Another file is renamed over it; the first one was kept under another name (a second link) and comes back."""
    p = os.path.realpath(path)
    os.link(p, p + ".kept")
    C.replace(p, data)
    return lambda: os.replace(p + ".kept", p)


def by_moving(path, data):
    """It is moved aside, another one is put there, and it is moved back."""
    p = os.path.realpath(path)
    os.rename(p, p + ".aside~")
    Path(p).write_bytes(data)
    return lambda: os.replace(p + ".aside~", p)


def in_place(path, data):
    was = Path(path).read_bytes()
    Path(path).write_bytes(data)
    return lambda: Path(path).write_bytes(was)


def by_link(link, data):
    """The link on its path (the file's own, or its folder's) leads to another place for a while."""
    was, away = os.readlink(link), str(link) + ".elsewhere"
    if os.path.isdir(link):
        shutil.copytree(link, away)
        next(p for p in Path(away).iterdir() if p.suffix == ".step").write_bytes(data)
    else:
        Path(away).write_bytes(data)
    C.link(away, link)
    return lambda: C.link(was, link)


def by_folder(path, data):
    """The folder it is in is moved aside, a copy with the other content stands there, and it is moved back."""
    p = Path(os.path.realpath(path))
    d, aside = p.parent, str(p.parent) + ".aside~"
    os.rename(d, aside)
    shutil.copytree(aside, d, symlinks=True)
    p.write_bytes(data)

    def undo():
        shutil.rmtree(d)
        os.rename(aside, d)
    return undo


def appears(path, data):
    Path(path).write_bytes(data)
    return lambda: os.unlink(path)


ACTS = {f.__name__: f for f in (by_rename, by_moving, in_place, by_link, by_folder, appears)}


def harmless(paths):
    """What must never cost a run: labels, attributes, dates, permissions, reading, and other files in the folders."""
    for p in paths:
        for k, v in (("com.apple.metadata:_kMDItemUserTags", "red"), ("com.example.sync", "1")):
            subprocess.run(["/usr/bin/xattr", "-w", k, v, p], check=True)
        os.utime(p)
        os.chmod(p, 0o600)
        os.chmod(p, 0o644)
        Path(p).read_bytes()
        beside = Path(os.path.realpath(p)).parent
        (beside / "beside~.step").write_bytes(B)
        os.replace(beside / "beside~.step", beside / "beside2~.step")
        os.unlink(beside / "beside2~.step")
        (beside / "folder~").mkdir()
        os.rmdir(beside / "folder~")


def double(argv):
    """The checker double: loads its files, does what the test planned, hashes them, answers with a genuine result."""
    plan = json.loads(os.environ["P17_DOUBLE"])
    if plan.get("flag"):
        Path(plan["flag"]).write_text("running")
        time.sleep(plan["sleep"])
    if plan.get("exit"):
        os.kill(os.getpid(), 9) if plan["exit"] == "killed" else sys.exit(plan["exit"])
    undo = ACTS[plan["act"]](plan["path"], bytes.fromhex(plan["data"])) if plan.get("act") else None
    seen = {n: C.sha(f) if os.path.exists(f) else None for n, f in plan["files"].items()}
    if undo:
        undo()
    if plan.get("harmless"):
        harmless(plan["harmless"])
    print("LOADED " + json.dumps(seen), flush=True)
    doc = json.loads(Path(plan["result"]).read_text())
    if argv[0] == "compare":
        Path(argv[argv.index("--out") + 1]).write_text(json.dumps(doc["comparison"]))
        return 1 if doc["comparison"]["summary"]["new_failures"] else 0
    doc["project"]["sha256"] = C.sha(doc["project"]["file"])
    for i in doc["inputs"]:
        i["sha256"] = C.sha(i["file"])
    doc["lock"] = {"file": plan["files"]["lock"], "present": seen["lock"] is not None}
    doc.update(plan.get("edit") or {})
    Path(argv[argv.index("--out") + 1]).write_text(json.dumps(doc))
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}[doc["verdict"]["overall"]]


DOUBLE = """#!{0}
import sys
sys.path.insert(0, {1!r})
from workbench.tests.test_phase17_watch import double
sys.exit(double(sys.argv[1:]))
"""


class Jobs(unittest.TestCase):
    """Jobs of the custody fixture's project, with the double in place of the checker."""

    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()

    def setUp(self):
        from workbench.server import jobs
        self.addCleanup(self.fx.reset)
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17w-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        exe = self.d / "checker"
        exe.write_text(DOUBLE.format(sys.executable, str(ROOT)))
        exe.chmod(0o755)
        self.canned = self.d / "canned.json"               # the genuine PASS of rev B, out of reach of every swap
        self.canned.write_bytes(self.fx.B.read_bytes())
        p = mock.patch.object(jobs, "MOTIONCHECK", exe)
        p.start()
        self.addCleanup(p.stop)
        self.files = {"project": str(self.fx.toml), "input a": str(self.fx.part),
                      "input b": str(self.fx.shared / "plate.step"), "baseline": str(self.fx.A),
                      "lock": str(self.fx.lock)}
        self.n = 0

    def plan(self, **plan):
        return mock.patch.dict(os.environ, {"P17_DOUBLE": json.dumps(dict(
            {"files": self.files, "result": str(self.canned)}, **plan))})

    def request(self, **req):
        self.n += 1
        out = self.fx.results / f"run{self.n}.json"
        return out, dict({"kind": "project_check", "project": str(self.fx.toml), "baseline": str(self.fx.A),
                          "out": str(out)}, **req)

    def job(self, **plan):
        """(the finished job, its claim, what the double loaded)."""
        with self.plan(**plan):
            out, req = self.request()
            j = self.fx.run(req)
        seen = [json.loads(x[7:]) for x in j["log_tail"].splitlines() if x.startswith("LOADED ")]
        return j, self.fx.claim(out), seen[0] if seen else None

    def given_back(self, before):
        t0 = time.time()
        while descriptors() > before and time.time() - t0 < 60:
            time.sleep(0.01)
        self.assertLessEqual(descriptors(), before)


def unpublished(job):
    """Where the raw result of a run is kept whose files did not stay what they were: the job's own folder."""
    return Path(job["run_dir"]) / ("unpublished-" + os.path.basename(job["outputs"]["result"]))


class Runs(Jobs):
    def current(self, j, claim):
        self.assertEqual((j["state"], j["verdict"], j["error_reason"]), ("done", "PASS", None))
        self.assertTrue(claim["current"] and claim["comparison_owned"] and not claim["credit"], claim["reasons"])

    def test_an_ordinary_run_is_current(self):
        before = descriptors()
        for _ in range(3):                                                  # one after another
            j, claim, seen = self.job()
            self.current(j, claim)
            self.assertEqual(seen, {n: C.sha(f) for n, f in self.files.items()})
        self.given_back(before)

    def test_every_file_swapped_and_put_back_in_every_way(self):
        fx = self.fx
        other = {"project": fx.toml.read_bytes() + b"\n# another\n", "input a": (fx.w / "rev/designer_revA.step")
                 .read_bytes(), "input b": (fx.w / "store2/plate.step").read_bytes(), "baseline": fx.B.read_bytes(),
                 "lock": b'{"schema": 1, "inputs": {}, "parts": {}}'}
        on = {("input a", "by_link"): fx.part, ("input b", "by_link"): fx.shared}
        before = descriptors()
        for name, f in self.files.items():
            for act in ("by_rename", "by_moving", "in_place", "by_folder", "by_link"):
                if act == "by_link" and (name, act) not in on:
                    continue
                with self.subTest(name, act=act):
                    was = {n: C.sha(x) for n, x in self.files.items()}
                    j, claim, seen = self.job(act=act, path=str(on.get((name, act), f)), data=other[name].hex())
                    self.assertNotEqual(seen[name], was[name])                   # the checker did load the other file
                    self.assertEqual({n: C.sha(x) for n, x in self.files.items()}, was)       # and nothing shows it
                    self.assertFalse(claim["current"] or claim["comparison_owned"], (name, act, claim["status"]))
                    self.assertEqual(j["verdict"], "ERROR")
                    self.assertIn(os.path.basename(f), j["error_reason"])
                    self.assertIn("Run the check again", j["error_reason"])
                    # (2026-12-21, black-box finding X3: until then the raw result, with the verdict of one file and the
                    # digest of the other, was left in results/ without a run record) It is kept in the job's folder only
                    self.assertEqual((claim["status"], os.path.exists(claim["path"])), ("unavailable", False))
                    kept = unpublished(j)
                    self.assertTrue(kept.is_file())
                    st, rep = self.fx.export(self.fx.request(result=claim["path"], digest=C.sha(kept)))
                    self.assertGreaterEqual(st, 400, rep)
                    fx.reset()
        self.given_back(before)

    def export(self, result):
        st, rep = self.fx.export(self.fx.request(result=result))
        self.assertEqual(st, 200, rep)
        return rep, Path(rep["path"]).read_bytes()

    def test_a_lock_file_that_is_there_only_while_the_checker_reads_it(self):
        os.unlink(self.fx.lock)
        j, claim, seen = self.job(act="appears", path=str(self.fx.lock), data=b"{}".hex())
        self.assertIsNotNone(seen["lock"])
        self.assertFalse(claim["current"], claim["status"])
        self.assertIn("gadget.lock.json: it was there only while the checker read it", j["error_reason"])
        self.assertTrue(self.job()[1]["current"])                             # without one before, during and after

    def test_labels_dates_and_neighbours_do_not_matter(self):
        j, claim, _ = self.job(harmless=list(self.files.values()))
        self.current(j, claim)
        self.assertTrue(self.export(claim["path"])[0]["claim"]["current"])

    def test_a_change_that_stays_is_found_as_before(self):
        for name, act in (("input a", "in_place"), ("project", "by_rename")):
            with self.subTest(name):
                with mock.patch.dict(ACTS):
                    j, claim, _ = self.job(act=act + "_and_leave", path=self.files[name], data=B.hex())
                self.assertEqual((j["verdict"], claim["current"]), ("ERROR", False))
                self.fx.reset()

    def test_a_file_changed_before_its_job_starts(self):
        """While a job waits its files are its submission's: whatever happens then is found when it runs. (A volume that comes and goes on this Mac meanwhile ends any job without a result, by design:
        `watch.UNTOLD`. Another test run that mounts an image does that. Only a run that says so itself is made again, twice at most; every other end is told with the job's own words.)"""
        from workbench.server import watch
        for left in (2, 1, 0):
            flag = self.d / f"flag{left}"
            with self.plan(flag=str(flag), sleep=1.0):
                a = self.fx.runner.submit(self.request()[1])
                out, req = self.request()
                b = self.fx.runner.submit(req)
                while not flag.exists():
                    time.sleep(0.01)
                by_rename(self.fx.part, B)()                                   # swapped and put back before b runs
                state = self.fx.runner.get(b.id)["state"]
                while self.fx.runner.get(b.id)["state"] != "done":
                    time.sleep(0.02)
            end = self.fx.runner.get(b.id)
            if not (left and end["verdict"] == "ERROR" and watch.UNTOLD in str(end.get("error_reason"))):
                break
        self.assertEqual(state, "queued")
        self.assertEqual(self.fx.runner.get(a.id)["verdict"], "ERROR")            # it was running: it cannot be known
        said = {k: end.get(k) for k in ("verdict", "error_reason")}, self.fx.claim(out)["reasons"]
        self.assertTrue(self.fx.claim(out)["current"], said)

    def test_cancelled_crashed_and_killed_runs_give_every_descriptor_back(self):
        before, flag = descriptors(), self.d / "flag"
        with self.plan(flag=str(flag), sleep=60):
            a = self.fx.runner.submit(self.request()[1])
            b = self.fx.runner.submit(self.request()[1])
            while not flag.exists():
                time.sleep(0.01)
            self.assertGreater(descriptors(), before)                           # held while it runs, for one job only
            self.fx.runner.cancel(b.id)
            self.fx.runner.cancel(a.id)
            while self.fx.runner.get(a.id)["state"] != "cancelled":
                time.sleep(0.01)
        self.given_back(before)
        for how in (4, 1, "killed"):
            j, claim, _ = self.job(exit=how)
            self.assertEqual((j["verdict"], claim["current"]), ("ERROR", False), how)
        self.given_back(before)
        self.current(*self.job()[:2])                                           # and the next run is an ordinary one

    def test_without_a_watch_the_result_is_published_and_not_current(self):
        from workbench.server import watch
        for name, how, says in (
                ("a network folder", mock.patch.object(watch, "file_system", lambda fd: ("smbfs", False)),
                 "file system that does not report every change (smbfs)"),
                ("too many files", mock.patch.object(watch.select, "kqueue", side_effect=OSError(24, "many")),
                 "too many files at once"),
                ("another system", mock.patch.object(watch, "select", object()), "does not report changes of files")):
            with self.subTest(name), how:
                j, claim, _ = self.job()
                self.assertEqual((j["state"], j["verdict"]), ("done", "PASS"))
                self.assertIn(says, j["outcome"])
                self.assertEqual((claim["origin"], claim["status"], claim["current"]), ("run", "stale", False))
                self.assertIn(says, claim["reasons"][0]["message"])
                rep, page = self.export(claim["path"])
                self.assertIn(b"NOT THE CURRENT VERIFICATION", page)
                self.assertIn(b"verdict withheld", page)
        self.current(*self.job()[:2])

    def test_an_assembly_saved_as_several_files_is_not_current(self):
        """The STEP reader opens the files it refers to by itself. Nobody hashes them: the result would stay CURRENT
        when one of them is replaced at any time, without any race."""
        step = self.fx.w / "rev/designer_revB.step"
        for ref in (b"#9 = DOCUMENT_FILE('ext_lid.stp','',$,#8,'',$);", b"#9 = DOCUMENT_FILE /**/\n ('ext_lid.stp');"):
            step.write_bytes(step.read_bytes() + ref)
            j, claim, _ = self.job()
            self.assertEqual((j["verdict"], claim["origin"], claim["current"]), ("PASS", "run", False))
            for said in (j["outcome"], claim["reasons"][0]["message"]):
                self.assertIn("part.step refers to other files (ext_lid.stp)", said)
            self.fx.reset()
        self.current(*self.job()[:2])

    def test_a_compared_result_is_watched_too(self):
        for act, verdict, record in ((None, None, True), ("by_rename", "ERROR", False)):
            out = self.fx.results / f"cmp-{act}.json"
            with self.plan(act=act, path=str(self.fx.A), data=B.hex()):
                j = self.fx.run({"kind": "compare", "before": str(self.fx.A), "after": str(self.fx.B), "out": str(out)})
            self.assertEqual((j["verdict"], os.path.exists(str(out) + ".run.json"), out.exists()), (verdict, record, record), j)
        self.assertIn("results this job compares changed while the check ran (A.json", j["error_reason"])


def _and_leave(name):
    return lambda path, data: (ACTS[name](path, data), lambda: None)[1]


ACTS.update({n + "_and_leave": _and_leave(n) for n in ("in_place", "by_rename")})


class Records(Jobs):
    def rerecord(self, edit):
        """B's record as somebody else would have written it: edited and signed again."""
        from workbench.server import provenance
        p = Path(str(self.fx.B) + ".run.json")
        rec = {k: v for k, v in json.loads(p.read_text()).items() if k != "hmac"}
        edit(rec)
        p.write_text(json.dumps(dict(rec, hmac=provenance._mac(rec)), indent=1))
        return self.fx.claim()

    def test_only_a_record_that_says_so_is_enough(self):
        self.assertTrue(self.rerecord(lambda r: None)["current"])
        for edit, says in ((lambda r: r.pop("held"), "an earlier Workbench wrote it"),
                           (lambda r: r["held"].update(unchanged=False), "it is not known"),
                           (lambda r: r["held"].update(unchanged="true"), "it is not known"),
                           (lambda r: r["held"].update(unchanged=False, why="x is on a network folder"), "network"),
                           (lambda r: r["held"].pop("lock"), "does not name the project's lock file"),
                           (lambda r: r.update(held="yes"), "malformed")):
            self.fx.reset()
            c = self.rerecord(edit)
            self.assertFalse(c["current"] or c["comparison_owned"], says)
            self.assertIn(says, " ".join(r["message"] for r in c["reasons"]))

    def test_a_lock_file_that_changes_after_the_run(self):
        """The checker records no digest of it, so its result cannot tell; the record of the run can."""
        fx = self.fx
        self.assertEqual(fx.claim()["lock"], {"file": str(fx.lock), "recorded": C.sha(fx.lock), "now": C.sha(fx.lock)})
        st, rep = fx.export(fx.request())
        row = next(r for r in C.rows(Path(rep["path"]).read_bytes()) if r[0].startswith("lock file"))
        self.assertEqual(row, ("lock file of the project", "gadget.lock.json", C.sha(fx.lock), C.sha(fx.lock), ""))
        fx.lock.write_text('{"schema": 1, "inputs": {}, "parts": {}}')
        c = fx.claim()
        self.assertEqual((c["status"], c["reasons"][0]["code"]), ("stale", "lock_changed"))
        self.assertIn("gadget.lock.json changed", c["reasons"][0]["message"])
        self.assertIn("not-current", fx.serve(rep["path"])[1]["x-mc-report-live"])
        os.unlink(fx.lock)
        self.assertIn("gadget.lock.json was removed", fx.claim()["reasons"][0]["message"])
        j, claim, _ = self.job()                                               # a run without one, then one is added
        self.assertEqual((claim["current"], claim["lock"]["recorded"]), (True, None))
        fx.lock.write_text("{}")
        c = fx.claim(claim["path"])
        self.assertFalse(c["current"])
        self.assertIn("gadget.lock.json was added", c["reasons"][0]["message"])


class Added(unittest.TestCase):
    """Watch.add(): paths that are taken under watch one after the other, as an export does (report.py)."""

    def setUp(self):
        from workbench.server.watch import Watch
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17a-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        for n in ("a", "b"):
            (self.d / n).mkdir()
            (self.d / n / "x.step").write_bytes(n.encode())
        os.symlink("a", self.d / "way")
        self.w = Watch().open()
        self.addCleanup(self.w.close)
        self.assertIsNone(self.w.why)

    def added(self, *names):
        for n in names:
            self.w.add(str(self.d / n))
        self.assertIsNone(self.w.why)
        self.assertEqual(self.w.changes(), {})

    def said(self):
        return {os.path.relpath(f, self.d): what for f, what in self.w.changes().items()}

    def test_only_what_happens_after_a_path_was_added(self):
        self.added("a/x.step")
        (self.d / "b" / "x.step").write_bytes(b"before it was added")
        self.added("b/x.step")
        (self.d / "b" / "x.step").write_bytes(b"after")
        self.assertEqual(self.said(), {"b/x.step": "it was written to"})

    def test_the_way_to_it_and_back(self):
        self.added("way/x.step", "b/x.step")
        C.link("b", self.d / "way")
        C.link("a", self.d / "way")
        self.assertEqual(self.said(), {"way/x.step": "the link way on its path was renamed, replaced or deleted"})

    def test_a_file_that_is_missing(self):
        self.added("a/x.step", "a/none.json", "c/deep/none.json")
        (self.d / "a" / "other.txt").write_text("a neighbour of the missing file")
        self.assertEqual(self.said(), {"a/none.json": "it is missing, and something was written into the folder a where it would be"})
        (self.d / "a" / "none.json").write_text("{}")
        self.assertEqual(self.said(), {"a/none.json": "it appeared"})
        (self.d / "c").mkdir()
        self.assertEqual(set(self.said()), {"a/none.json", "c/deep/none.json"})

    def test_a_missing_file_in_the_folder_the_export_writes_into(self):
        self.added("a/none.json")
        self.w.ours.add(str(self.d / "a"))
        (self.d / "a" / "report.html").write_text("ours")
        self.assertEqual(self.said(), {})
        (self.d / "a" / "none.json").write_text("{}")
        self.assertEqual(self.said(), {"a/none.json": "it appeared"})

    def test_a_link_that_leads_nowhere_has_not_appeared(self):
        os.symlink("nowhere.step", self.d / "a" / "dangling.step")
        self.added("a/dangling.step")
        (self.d / "a" / "neighbour").write_text("x")
        self.assertIn("something was written into the folder a", self.said()["a/dangling.step"])
        (self.d / "a" / "nowhere.step").write_text("x")
        self.assertEqual(self.said(), {"a/dangling.step": "it appeared"})

    def test_a_folder_that_was_written_into_and_then_replaced(self):
        """Both are said: the first matters to the file that is missing there, the second to every file below."""
        self.added("a/x.step", "a/none.json")
        (self.d / "a" / "other.txt").write_text("x")
        self.w.look()
        os.rename(self.d / "a", self.d / "aside")
        shutil.copytree(self.d / "aside", self.d / "a")
        self.assertEqual(set(self.said()), {"a/x.step", "a/none.json"})
        self.assertIn("the folder a on its path was renamed", self.said()["a/x.step"])

    def test_another_one_at_its_place_is_never_lost(self):
        """Without a note of the kernel (a volume mounted over a folder leaves none for it): found by following the path."""
        self.added("a/x.step", "a/none.json")
        (self.d / "a" / "other.txt").write_text("x")
        self.w.look()
        for walk in self.w._start.values():
            dev, _, kind = walk[str(self.d / "a")]
            walk[str(self.d / "a")] = (dev, 1, kind)                       # the one held was another one
        self.assertIn("a/x.step", self.said())

    def test_a_path_that_does_not_matter_after_all(self):
        self.added("a/x.step", "b/x.step")
        self.w.drop(str(self.d / "b/x.step"))
        (self.d / "b" / "x.step").write_bytes(b"x")
        self.assertEqual(self.said(), {})

    def test_nothing_is_known_once_one_cannot_be_watched(self):
        from workbench.server import watch
        before = descriptors()
        self.added("a/x.step")
        with mock.patch.object(watch, "components", side_effect=PermissionError(13, "Permission denied", "/secret")):
            self.w.add(str(self.d / "b/x.step"))
        self.assertIn("secret cannot be opened (Permission denied)", self.w.why)
        self.assertLessEqual(descriptors(), before)


HOOK = """
import importlib.abc, importlib.util, os, sys


class Hook(importlib.abc.MetaPathFinder):
    # the checker's own loader, unchanged, except that a passing file stands at the path while the STEP reader opens it
    def find_spec(self, name, path, target=None):
        if name != "motioncheck.step_loader":
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        run = spec.loader.exec_module

        def exec_module(module):
            run(module)
            real, bd = module.bd.import_step, module.bd

            def import_step(path, *a, **k):
                if os.path.basename(path) != "part.step":
                    return real(path, *a, **k)
                from workbench.tests.test_phase17_watch import ACTS
                undo = ACTS[os.environ["P17_ACT"]](os.environ["P17_PATH"], open(os.environ["P17_OTHER"], "rb").read())
                try:
                    return real(path, *a, **k)
                finally:
                    undo()
                    print("SWAPPED", flush=True)
            bd.import_step = import_step
        spec.loader.exec_module = exec_module
        return spec


if os.environ.get("P17_ACT"):
    sys.meta_path.insert(0, Hook())
"""


class SeveralFiles(unittest.TestCase):
    def test_the_shipped_reader_opens_files_nobody_records(self):
        """Why `other_files` is needed: the same main file, the same digest, another part."""
        from motioncheck import step_loader
        from workbench.server.watch import other_files
        d = Path(tempfile.mkdtemp(prefix="wb-p17x-"))
        self.addCleanup(shutil.rmtree, d, True)
        found = []
        for name, height in (("now", 5.0), ("later", 8.0)):
            (d / name).mkdir()
            write_in_several_files(d / name, height)
            shutil.copy(d / name / "ext_lid.stp", d / "ext_lid.stp")
            if name == "now":
                for n in ("main.step", "ext_base.stp"):
                    shutil.copy(d / name / n, d / n)
            a = step_loader.load_step(str(d / "main.step"))
            found.append((a.sha256, [round(x) for x in step_loader.bbox_tuple(a.leaves[1].shape)[3:]]))
        self.assertEqual([x for _, x in found], [[10, 10, 25], [10, 10, 28]])
        self.assertEqual(found[0][0], found[1][0])
        self.assertEqual(other_files([str(d / "main.step")]), "main.step refers to other files (ext_base.stp"
                         ", ext_lid.stp), which no result records, and a part may be in one of them: export it as one STEP "
                         "file, without references to other files or documents")
        self.assertIsNone(other_files([str(p) for p in (C.DESIGNER / "designer_revB.step", C.QUICK, d / "ext_lid.stp",
                                                        d / "none.step")]))
        (d / "late.step").write_bytes(b" " * ((1 << 20) - 5) + b"DOCUMENT_FILE('x.stp')")         # across two reads
        self.assertIn("(x.stp)", other_files([str(d / "late.step")]))


def write_in_several_files(folder, height):
    """base and lid, an assembly in main.step and its parts in ext_base.stp and ext_lid.stp (OCCT's own writer)."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString as Text
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(Text("x"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    asm = shapes.NewShape()
    TDataStd_Name.Set_s(asm, Text("asm"))
    for i, (name, z) in enumerate((("base", 5.0), ("lid", height))):
        part = shapes.AddShape(BRepPrimAPI_MakeBox(10.0, 10.0, z).Shape(), False)
        TDataStd_Name.Set_s(part, Text(name))
        at = gp_Trsf()
        at.SetTranslation(gp_Vec(0, 0, 20.0 * i))
        shapes.AddComponent(asm, part, TopLoc_Location(at))
    shapes.UpdateAssemblies()
    w, here = STEPCAFControl_Writer(), os.getcwd()
    try:
        os.chdir(folder)
        assert w.Transfer(doc, STEPControl_AsIs, "ext_")
        w.Write("main.step")
    finally:
        os.chdir(here)


class RealChecker(unittest.TestCase):
    def test_a_design_that_fails_never_passes_for_a_moment_s_file(self):
        """The design at rest is rev A, which fails. Rev B, which passes, stands there only while it is loaded."""
        fx = C.Fixture.get()
        self.addCleanup(fx.reset)
        d = Path(tempfile.mkdtemp(prefix="wb-p17h-"))
        self.addCleanup(shutil.rmtree, d, True)
        (d / "hook.py").write_text(textwrap.dedent(HOOK))
        from workbench.server import channel
        start = f"exec(open({str(d / 'hook.py')!r}).read(), {{'__name__': 'hook'}}); {channel._START}"
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(d)}):                  # the way in that there was: not any more
            (d / "sitecustomize.py").write_text("raise SystemExit('PYTHONPATH')")
            self.assertTrue(channel.probe()["qualified"])
        C.link("../rev/designer_revA.step", fx.part)
        revA, revB = C.sha(fx.w / "rev/designer_revA.step"), fx.w / "rev/designer_revB.step"
        for act in ("by_rename", "by_link"):
            with self.subTest(act):
                out = fx.results / f"{act}.json"
                with mock.patch.dict(os.environ, {"P17_ACT": act, "P17_PATH": str(fx.part), "P17_OTHER": str(revB)}), \
                        mock.patch.object(channel, "_START", start):
                    j = fx.run({"kind": "project_check", "project": str(fx.toml), "out": str(out)})
                self.assertIn("SWAPPED", j["log_tail"])
                doc = json.loads(unpublished(j).read_text())        # the contradiction itself: not in results/
                self.assertEqual((doc["verdict"]["overall"], doc["inputs"][0]["sha256"]), ("PASS", revA))
                self.assertFalse(out.exists())
                c = fx.claim(out)
                self.assertFalse(c["current"] or c["comparison_owned"], (c["status"], "a failing design is CURRENT PASS"))
                self.assertEqual(j["verdict"], "ERROR")
                self.assertIn("part.step", j["error_reason"])


class Kernel(unittest.TestCase):
    """watch.Watch by itself: what counts and what does not, for each part of a path."""

    def setUp(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17k-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "top/mid").mkdir(parents=True)
        self.f = self.d / "top/mid/part.step"
        self.f.write_bytes(b"A" * 5000)
        os.symlink("mid", self.d / "top/alias")
        os.symlink("alias/part.step", self.d / "top/part.step")
        self.path = str(self.d / "top/part.step")                  # a link, to a path through a link, to the file

    def seen(self, act, files=None):
        from workbench.server.watch import Watch
        before = descriptors()
        with Watch(files or [self.path]) as w:
            self.assertIsNone(w.why)
            act()
            out = w.changes()
        self.assertEqual(descriptors(), before)
        return out

    def test_what_a_path_consists_of(self):
        from workbench.server.watch import components
        self.assertEqual([os.path.relpath(p, self.d) for p in list(components(self.path))
                          if p.startswith(str(self.d) + "/")],
                         ["top", "top/part.step", "top/alias", "top/mid", "top/mid/part.step"])
        kinds = [k for _, _, k in components(str(self.d / "top/alias/../mid/part.step")).values()]
        self.assertEqual((kinds.count("link"), kinds[-1]), (1, "file"))
        self.assertEqual(components("/")["/"][2], "folder")
        with self.assertRaises(OSError):
            components(str(self.d / "top/none/part.step"))
        os.symlink("loop", self.d / "loop")
        with self.assertRaises(OSError):
            components(str(self.d / "loop"))

    def test_nothing_happens(self):
        self.assertEqual(self.seen(lambda: None), {})
        self.assertEqual(self.seen(lambda: self.f.read_bytes()), {})

    def test_what_does_not_matter(self):
        self.assertEqual(self.seen(lambda: harmless([self.path])), {})
        self.assertEqual(self.seen(lambda: os.chflags(self.f, 0x8000)), {})                # hidden
        self.assertEqual(self.seen(lambda: subprocess.run(["/bin/cp", "-c", self.f, self.d / "clone"], check=True)), {})
        self.assertEqual(self.seen(lambda: os.link(self.f, self.d / "hard")), {})        # another name for it, made

    def test_what_happened_before_does_not_matter(self):
        self.f.write_bytes(b"new")
        by_rename(self.f, B)()
        self.assertEqual(self.seen(lambda: None), {})

    def test_every_swap_that_is_put_back(self):
        mid, top = self.d / "top/mid", self.d / "top"

        def there_and_back(a):
            os.rename(a, self.d / "away")
            os.rename(self.d / "away", a)

        def relink(p, to):
            was = os.readlink(p)
            C.link(to, p)
            C.link(was, p)

        def exchange(a, b):
            swap = ctypes.CDLL(None, use_errno=True).renamex_np
            for _ in range(2):
                self.assertEqual(swap(os.fsencode(str(a)), os.fsencode(str(b)), 0x2), 0)                 # RENAME_SWAP

        def truncated():
            was = self.f.read_bytes()
            os.truncate(self.f, 10)
            self.f.write_bytes(was)

        def saved_like_an_editor():
            (mid / "part.step.tmp").write_bytes(self.f.read_bytes())
            os.replace(mid / "part.step.tmp", self.f)
        (self.d / "other").mkdir()
        (self.d / "other/part.step").write_bytes(B)
        for name, act, says in (
                ("a file renamed over it", lambda: by_rename(self.f, B)(), "it was renamed, replaced or deleted"),
                ("moved away and back", lambda: there_and_back(self.f), "it was renamed, replaced or deleted"),
                ("written in place", lambda: in_place(self.f, B)(), "it was written to"),
                ("written with the same bytes", lambda: in_place(self.f, self.f.read_bytes())(), "it was written to"),
                ("cut and written again", truncated, "it was written to"),
                ("saved again as a new file", saved_like_an_editor, "it was renamed, replaced or deleted"),
                ("exchanged in one step", lambda: exchange(self.f, self.d / "other/part.step"), "it was renamed"),
                ("its name in capitals", lambda: (os.rename(self.f, mid / "PART.STEP"), os.rename(
                    mid / "PART.STEP", self.f)), "it was renamed"),
                ("its link", lambda: relink(self.path, "../other/part.step"), "the link part.step on its path"),
                ("a link on the way", lambda: relink(top / "alias", "../other"), "the link alias on its path"),
                ("its folder", lambda: by_folder(self.f, B)(), "the folder mid on its path"),
                ("its folder exchanged", lambda: exchange(mid, self.d / "other"), "the folder mid on its path"),
                ("a folder further up", lambda: there_and_back(top), "the folder top on its path")):
            with self.subTest(name):
                out = self.seen(act)
                self.assertEqual(list(out), [self.path])
                self.assertIn(says, out[self.path])
                self.assertTrue(self.f.read_bytes() == b"A" * 5000)                           # nothing else shows it

    def test_hard_links(self):
        os.link(self.f, self.d / "hard")
        self.assertIn("written to", self.seen(lambda: in_place(self.d / "hard", B)())[self.path])
        self.assertEqual(self.seen(lambda: os.link(self.f, self.d / "third")), {})
        # the kernel says of the file that a name of it went, not which one: conservative
        self.assertEqual(list(self.seen(lambda: os.unlink(self.d / "hard"))), [self.path])

    def test_only_the_file_that_changed_is_named(self):
        for n in ("b.step", "c.step"):
            (self.d / "top" / n).write_bytes(b"1")
        files = [str(self.d / "top" / n) for n in ("b.step", "c.step")] + [self.path]
        self.assertEqual(list(self.seen(lambda: in_place(files[1], B)(), files)), [files[1]])
        self.assertEqual(sorted(self.seen(lambda: os.rename(self.d / "top", self.d / "t"), files)), sorted(files))

    def test_many_files_and_few_descriptors(self):
        import resource
        d = self.d / "many"
        d.mkdir()
        files = [str(d / f"{i}.step") for i in range(300)]
        for f in files:
            Path(f).write_bytes(b"1")
        limits = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, limits)
        resource.setrlimit(resource.RLIMIT_NOFILE, (descriptors() + 60, limits[1]))
        self.assertEqual(list(self.seen(lambda: in_place(files[277], B)(), files)), [files[277]])
        resource.setrlimit(resource.RLIMIT_NOFILE, (descriptors() + 60, limits[1]))
        from workbench.server.watch import Watch
        with mock.patch.object(resource, "setrlimit", side_effect=ValueError):              # not allowed to have more
            before = descriptors()
            with Watch(files) as w:
                self.assertIn("too many files at once (300)", w.why)
                self.assertEqual((w.changes(), descriptors()), ({}, before))

    def test_moved_while_the_watch_is_set_up(self):
        """Another file at the path just while it is opened: that one must not be the one that is watched."""
        from workbench.server import watch
        real, turns = os.open, []

        def opened(p, *a, **k):
            if str(p) != str(self.f) or turns:
                return real(p, *a, **k)
            turns.append(p)
            undo = by_moving(self.f, B)
            try:
                return real(p, *a, **k)
            finally:
                undo()
        with mock.patch.object(watch.os, "open", opened), watch.Watch([self.path]) as w:
            self.assertEqual((w.why, len(turns)), (None, 1))
            in_place(self.f, B)()
            self.assertIn("written to", w.changes()[self.path])
        with mock.patch.object(watch.os, "open", lambda p, *a, **k: (turns.clear(), opened(p, *a, **k))[1]):
            with watch.Watch([self.path]) as w:                                           # every time: given up
                self.assertIn("kept changing", w.why)

    def test_reports_that_cannot_be_read(self):
        from workbench.server.watch import Watch
        with Watch([self.path]) as w:
            kq, w._kq = w._kq, mock.Mock(control=mock.Mock(side_effect=OSError(5, "I/O")))
            w.look()                                                                          # never raises
            self.assertIn("could not be read", w.why)
            w._kq = kq

    def test_what_cannot_be_watched_is_said(self):
        from workbench.server.watch import Watch
        self.assertEqual(Watch(["/x"]).why, "they were not watched")                               # never entered
        with Watch([str(self.d / "none.step")]) as w:
            self.assertIn("none.step cannot be opened", w.why)
        os.chmod(self.f.parent, 0o111)                                                 # may be passed, not read
        self.addCleanup(os.chmod, self.f.parent, 0o755)
        with Watch([self.path]) as w:
            self.assertIn("mid cannot be opened", w.why)
            self.assertEqual(w.changes(), {})


class Volumes(unittest.TestCase):
    """Small disk images, mounted inside a temporary folder only."""

    def setUp(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17v-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.at = self.d / "proj/cad"
        self.at.mkdir(parents=True)

    def attach(self, fs):
        img = self.d / "v.dmg"

        def hdiutil(*args):
            try:
                return subprocess.run(["/usr/bin/hdiutil", *args], capture_output=True).returncode
            except OSError:                                     # a host that does not let it start
                return -1
        if not img.exists() and hdiutil("create", "-quiet", "-size", "8m", "-fs", fs, "-volname", "WBP17", str(img)):
            self.skipTest("classified: disk images cannot be made on this host")
        if hdiutil("attach", "-quiet", "-nobrowse", "-mountpoint", str(self.at), str(img)):
            self.skipTest("classified: disk images cannot be mounted on this host")
        self.addCleanup(self.detach)

    def detach(self):
        return subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(self.at)],
                              capture_output=True).returncode

    def test_a_volume_that_is_unmounted(self):
        from workbench.server.watch import Watch
        self.attach("APFS")
        (self.at / "part.step").write_bytes(b"A")
        with Watch([str(self.at / "part.step")]) as w:
            self.assertIsNone(w.why)
            self.assertEqual(self.detach(), 0)                                       # a watch never keeps it mounted
            self.assertEqual(list(w.changes().values()), ["its volume was unmounted"])

    def test_a_volume_mounted_over_a_folder_of_the_path(self):
        """Nothing is reported for the folder itself: `look()` finds it."""
        from workbench.server.watch import UNTOLD, Watch
        f = self.at / "part.step"
        f.write_bytes(b"A")
        with Watch([str(f)]) as w:
            self.attach("APFS")
            w.look()                                                              # as a run is, several times a second
            self.assertEqual(self.detach(), 0)
            self.assertEqual(f.read_bytes(), b"A")
            self.assertIn("cad on its path", w.changes()[str(f)])
        for writes in (None, "before", "after"):                                      # not looked at meanwhile
            with self.subTest(writes=writes), Watch([str(f)]) as w:
                if writes == "before":
                    (f.parent.parent / "notes.txt").write_bytes(b"1")
                self.attach("APFS")
                self.detach()
                if writes == "after":                          # an editor, a sync client: the folder's time moves, too
                    (f.parent.parent / "notes.txt").unlink()
                self.assertEqual(w.changes(), {str(f): UNTOLD})

    def test_what_nobody_can_tell_is_said_once(self):
        """Not known is not "changed", and it is one sentence for all of the files; what is known goes first."""
        from types import SimpleNamespace as N
        from workbench.server import jobs, report
        from workbench.server.watch import UNTOLD, Watch
        a, b = self.d / "a.step", self.d / "b.step"
        a.write_bytes(b"A")
        b.write_bytes(b"B")
        with Watch([str(a), str(b)]) as w:
            w._seen[None] = 0                                      # as after a volume that came and went unseen
            self.assertEqual(w.changes(), {str(a): UNTOLD})
            b.write_bytes(b"C")
            self.assertEqual(w.changes(), {str(b): "it was written to"})
        said = jobs._err_moved(N(basis=[], inputs_sha={str(a): "0"}, lock_file=None), {str(a): UNTOLD})
        self.assertEqual((said["verdict"], said["reason"].count("volume"), "changed" in said["reason"]), ("ERROR", 1, False))
        ids = report.new_snapshot()
        self.addCleanup(ids.close)
        ids.file(str(a))
        ids.freeze()
        ids.check("now")
        ids.watch._seen[None] = 0
        with self.assertRaises(report.ReportRefused) as e:
            ids.check("now")
        self.assertEqual((e.exception.code, str(e.exception).count("volume")), ("files_not_watched", 1))

    def test_a_volume_ends_the_wait(self):
        """However short it is there: it is looked for at once, not at the next look."""
        from workbench.server.watch import Watch
        f, went = self.at / "part.step", []
        f.write_bytes(b"A")
        with Watch([str(f)]) as w:
            t = threading.Thread(target=lambda: (w.wait(60), went.append(dict(w._seen))))
            t.start()
            self.attach("APFS")
            t.join(30)
            self.assertFalse(t.is_alive())
            self.assertEqual(self.detach(), 0)
            self.assertIn(str(self.at), went[0])                                      # found while it was there
            self.assertIn("cad on its path", w.changes()[str(f)])
            t0 = time.time()
            w.wait(0.02)
            self.assertLess(time.time() - t0, 5)
        w.wait(0.01)                                                                  # closed: nothing but the time

    def test_other_volumes_do_not_matter(self):
        """macOS mounts and unmounts its own assets in the background, also between two looks, and files come and go in
        the folders of the project meanwhile (found when that cost a run of this suite its result). What came and went
        unseen is only then a change when something was written where a volume could have been. (That can be anybody on a
        busy machine: one quiet try of ten will do.)"""
        from workbench.server.watch import UNTOLD, Watch
        f = self.at / "part.step"
        f.write_bytes(b"A")
        far = Path(tempfile.mkdtemp(prefix="wb-p17v-")) / "at"
        self.addCleanup(shutil.rmtree, far.parent, True)
        every = (f.parent, f.parent.parent, self.d)
        for at, looked_at, written in ((far, True, every), (self.d / "beside", True, every),      # one beside the project
                                       (far, False, [f.parent])):                  # in this folder is no other of the path
            at.mkdir(exist_ok=True)
            self.at = at
            with self.subTest(at.name, looked_at=looked_at):
                for _ in range(10):
                    with Watch([str(f)]) as w:
                        self.attach("APFS")
                        for folder in written:
                            (folder / "neighbour").write_bytes(b"1")
                            (folder / "neighbour").unlink()
                        if looked_at:
                            w.wait(0)
                        self.detach()
                        said = w.changes()
                    if said != {str(f): UNTOLD}:
                        break
                self.assertEqual(said, {})

    def test_a_report_is_published_on_a_memory_stick(self):
        """exFAT has no hard links, and numbers a file only when it has content. rc3 answered 500 there."""
        from workbench.server import report
        self.attach("ExFAT")
        (self.at / "p.toml").write_text('[project]\nname = "stick"\n')
        r = report.build(str(self.at / "p.toml"))
        page = Path(r["path"]).read_bytes()
        self.assertIn(b"<h1>stick</h1>", page)
        self.assertTrue(report.is_claim_stamped_bytes(r["path"], page))
        names = sorted(p.name for p in (self.at / "results").iterdir() if not p.name.startswith("._"))
        self.assertRegex(names[0], r"\d{4}-\d\d-\d\d \d{4}\.html$")                     # the page and its record, and nothing else
        self.assertEqual(names[1:], [names[0] + ".claim.json"])

    def test_contents_exchanged_on_an_old_file_system(self):
        """HFS+ can exchange the contents of two files and reports only an attribute: there an attribute counts."""
        from workbench.server.watch import Watch
        self.attach("HFS+")
        a, b = self.at / "part.step", self.at / "other.step"
        a.write_bytes(b"A")
        b.write_bytes(b"B")
        swap = ctypes.CDLL(None, use_errno=True).exchangedata
        with Watch([str(a)]) as w:
            if swap(os.fsencode(str(a)), os.fsencode(str(b)), 0):
                self.skipTest("exchangedata is not there any more")
            self.assertEqual(a.read_bytes(), b"B")
            swap(os.fsencode(str(a)), os.fsencode(str(b)), 0)
            self.assertIn("can hide other content", w.changes()[str(a)])


if __name__ == "__main__":
    unittest.main()
