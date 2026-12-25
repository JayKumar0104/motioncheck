"""Phase 17: a result is current only for the checker that computed it, and that means the checker's files (server/checker.py).

Found by the lead's own reviewers before round rc2: a module of the checker that was replaced for one run and put back, or
that was simply left edited, gave a CURRENT PASS for a design that fails, and a page that said "checker unchanged": the
claim compared the version, the kernel and the interpreter only, and none of them had moved. A second look found the
same for the module that says what the checker did not see, and for a release whose manifest was deleted.

`Names` and `Release` work on a small tree made here. `Runs` starts the real runner with the real checker on a private copy of this
app (its own files are never touched) and changes files of that copy at chosen moments. The design is the quick example:
the card passes its rails at 0.1 mm, with a declared floor of 0.2 mm. The changed checker adds 0.4 mm to every distance.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[2]
QUICK = APP / "examples" / "quickstart"
EDIT = '''
_real_distance = _distance


def _distance(a, b):
    r = _real_distance(a, b)
    return None if r is None else (r[0] + 0.4, r[1], r[2])
'''


def tree(root):
    """A folder like this app's, with one line in each file."""
    for f in ("bin/motioncheck", "motioncheck/__init__.py", "motioncheck/engine.py", "motioncheck/holes/__init__.py",
              "motioncheck/holes/rules.json", "workbench/__init__.py", "workbench/server/__init__.py",
              "workbench/server/channel.py", "workbench/server/closest.py", "workbench/server/contents.py", "workbench/server/prove.py",
              "workbench/server/referee.py",
              "workbench/server/report.py",
              "workbench/server/modules/base.py", "workbench/web/dist/index.html", "bin/motioncheck-app", "docs/a.md",
              "tests/test_x.py"):
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(f"# {f}\n")
    return root


RUN = ["bin/motioncheck", "motioncheck/__init__.py", "motioncheck/engine.py", "motioncheck/holes/__init__.py",
       "motioncheck/holes/rules.json", "workbench/__init__.py", "workbench/server/__init__.py", "workbench/server/channel.py",
       "workbench/server/closest.py", "workbench/server/contents.py", "workbench/server/prove.py", "workbench/server/referee.py"]


class Small(unittest.TestCase):
    def setUp(self):
        from workbench.server import checker
        self.c = checker
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17k-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.app = tree(self.d / "app")
        for k, v in (("APP", str(self.app)), ("MANIFEST", str(self.d / "MANIFEST.json")), ("_started", None), ("_seen", {})):
            p = mock.patch.object(checker, k, v)
            p.start()
            self.addCleanup(p.stop)


class Names(Small):
    def test_what_a_check_runs(self):
        self.assertEqual(self.c.files(), RUN)
        was = self.c.identity()
        self.assertRegex(was, "^[0-9a-f]{64}$")
        for f in ("motioncheck/__pycache__/engine.cpython-313.pyc", "motioncheck/.DS_Store", "motioncheck/._engine.py", ".hidden.py",
                  "docs/b.md", "tests/data.json",
                  "workbench/server/other.py", "workbench/web/dist/index.html", "run/x.txt"):
            (self.app / f).parent.mkdir(parents=True, exist_ok=True)
            (self.app / f).write_text("x")
        self.assertEqual((self.c.files(), self.c.identity()), (RUN, was))                # never loaded, or not by a check

    def test_every_change_is_another_checker(self):
        was = self.c.identity()
        f = self.app / "motioncheck/engine.py"
        text = f.read_text()
        for new in (text + "\n", text[:-2] + "~\n"):
            f.write_text(new)
            self.assertNotEqual(self.c.identity(), was)
        f.write_text(text)
        self.assertEqual(self.c.identity(), was)
        os.rename(f, f.with_name("engine2.py"))
        self.assertNotEqual(self.c.identity(), was)
        os.rename(f.with_name("engine2.py"), f)
        self.assertEqual(self.c.identity(), was)

    def test_what_python_would_load_instead(self):
        was = self.c.identity()
        for f in ("motioncheck/engine.cpython-313-darwin.so", "motioncheck/holes/extra.py", "motioncheck/engine.pyc",
                  "workbench/server/channel.cpython-313-darwin.so", "workbench/__init__.abi3.so", "json.py", "json.so",
                  "OCP/__init__.py", "numpy/__init__.cpython-313-darwin.so", "sitecustomize.py"):
            with self.subTest(f):
                new = not (self.app / f).parent.exists()
                (self.app / f).parent.mkdir(exist_ok=True)
                (self.app / f).write_text("")
                self.assertIn(f, self.c.files())
                self.assertNotEqual(self.c.identity(), was)
                (self.app / f).unlink()
                if new:
                    (self.app / f).parent.rmdir()
                self.assertEqual(self.c.identity(), was)

    def test_what_cannot_be_read_is_no_checker(self):
        shutil.move(self.app / "motioncheck/holes", self.d / "elsewhere")
        self.assertIsNotNone(self.c.identity())                                          # another one, but a whole one
        os.symlink(self.d / "elsewhere", self.app / "motioncheck/holes")                 # what is in it can change unseen
        self.assertIn("motioncheck/holes", self.c.files())
        self.assertIsNone(self.c.identity())
        (self.app / "motioncheck/holes").unlink()
        (self.app / "bin/motioncheck").unlink()
        self.assertIsNone(self.c.identity())
        shutil.rmtree(self.app)
        self.assertIsNone(self.c.identity())

    def test_places_are_the_folders_it_is_loaded_from(self):
        self.assertEqual(sorted(os.path.relpath(os.path.dirname(p), self.app) for p in self.c.places()),
                         [".", "motioncheck", "motioncheck/holes", "workbench", "workbench/server"])
        self.assertFalse(any(os.path.lexists(p) for p in self.c.places()))


class Release(Small):
    def test_everything_that_runs(self):
        self.assertEqual(self.c.installation(), sorted([*RUN, "bin/motioncheck-app", "workbench/server/modules/base.py",
                                                        "workbench/server/report.py", "workbench/web/dist/index.html"]))

    def test_a_server_that_is_not_the_one_that_was_started(self):
        """A release that is unpacked over a running one: new files compute, and old code judges."""
        self.assertFalse(self.c.moved())                                                 # nobody started one
        with mock.patch.object(self.c.importlib, "import_module") as load:
            self.c.start()
        self.assertEqual([x.args[0] for x in load.call_args_list], [
            "motioncheck", "motioncheck.engine", "motioncheck.holes", "workbench.server", "workbench.server.channel",
            "workbench.server.closest", "workbench.server.contents", "workbench.server.modules.base", "workbench.server.prove",
            "workbench.server.referee",
            "workbench.server.report"])
        self.assertFalse(self.c.moved())
        f = self.app / "workbench/server/report.py"
        text = f.read_text()
        for new in (text + "#", None):
            f.write_text(new) if new else f.unlink()
            self.assertTrue(self.c.moved())
            f.write_text(text)
            self.assertFalse(self.c.moved())
        with mock.patch.object(self.c.importlib, "import_module", side_effect=lambda m: f.write_text(text + "#")):
            self.c.start()                                                               # changed while it was loaded
        self.assertTrue(self.c.moved())

    def manifest(self, **other):
        files = {f"app/{p.relative_to(self.app)}": hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.app.rglob("*") if p.is_file()}
        canon = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
        (self.d / "MANIFEST.json").write_text(json.dumps({"files": files, "files_sha256": hashlib.sha256(canon).hexdigest(),
                                                          **other}))

    def test_against_the_release(self):
        self.assertEqual((self.c.unreleased(), self.c.altered()), (True, []))            # a development tree
        self.manifest()
        self.assertEqual((self.c.unreleased(), self.c.altered()), (False, []))
        (self.app / "docs/a.md").write_text("other")                                     # does not run
        (self.app / "tests/test_x.py").write_text("other")
        self.assertEqual(self.c.altered(), [])
        (self.app / "motioncheck/engine.py").write_text("other")
        (self.app / "motioncheck/holes/rules.json").unlink()
        (self.app / "json.py").write_text("")
        (self.app / "workbench/server/report.py").write_text("other")
        (self.app / "workbench/web/dist/more.js").write_text("other")
        (self.app / "motioncheck/._engine.py").write_text("attributes of engine.py, on a volume that has none")
        self.assertEqual(self.c.altered(), ["json.py", "motioncheck/engine.py", "motioncheck/holes/rules.json",
                                            "workbench/server/report.py", "workbench/web/dist/more.js"])

    def test_the_same_size_and_dates(self):
        """What a file is, is not asked again while its metadata stand still; dates that are put back do not make them so."""
        self.manifest()
        f = self.app / "motioncheck/engine.py"
        st, text = f.stat(), f.read_text()
        self.assertEqual(self.c.altered(), [])
        f.write_text(text[:-2] + "~\n")
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual((f.stat().st_size, f.stat().st_mtime_ns), (st.st_size, st.st_mtime_ns))
        self.assertEqual(self.c.altered(), ["motioncheck/engine.py"])

    def test_the_manifest_belongs_to_the_answer(self):
        """A page that says "current" rests on the manifest, too: an export watches it like the other files."""
        from workbench.server.custody import Snapshot
        self.manifest()
        snap, looked_at = Snapshot(), []
        snap.attend = looked_at.append
        self.assertEqual(self.c.altered(snap), [])
        self.assertEqual(looked_at, [str(self.d / "MANIFEST.json")])
        self.assertEqual(snap.differences(), [])
        released = (self.d / "MANIFEST.json").read_text()
        (self.d / "MANIFEST.json").write_text("{}")
        self.assertIn("MANIFEST.json changed", snap.differences())
        (self.d / "MANIFEST.json").write_text(released)
        self.assertEqual(snap.differences(), [])

    def test_once_for_an_answer_about_many_results(self):
        """What runs here is compared once in a snapshot, and again when the snapshot is compared with the disk."""
        from workbench.server.custody import Snapshot
        self.manifest()
        self.c.start()
        snap, asked, state = Snapshot(), [], self.c._sha
        with mock.patch.object(self.c, "_sha", lambda p: asked.append(p) or state(p)):
            for _ in range(5):
                self.assertEqual((self.c.altered(snap), self.c.moved(snap)), ([], False))
            self.assertEqual(max(asked.count(p) for p in asked), 2)
            snap.freeze()
            self.assertEqual(snap.differences(), [])
        (self.app / "workbench/server/report.py").write_text("other")
        self.assertEqual(snap.differences(), ["a file of this Workbench appeared in the files that changed since the start",
                                              "report.py appeared in the files that are not the release's"])
        self.assertEqual((self.c.altered(snap), self.c.moved(snap)), ([], False))                 # its answer stays what it was
        self.assertEqual((self.c.altered(), self.c.moved()), (["workbench/server/report.py"], True))

    def test_a_volume_without_a_change_time(self):
        """exFAT shows the modification time in its place, and that can be put back: there the file is read each time."""
        self.manifest()
        f = self.app / "motioncheck/engine.py"
        same = types.SimpleNamespace(st_dev=1, st_ino=1, st_size=1, st_mtime_ns=7, st_ctime_ns=7)
        with mock.patch.object(self.c, "os", types.SimpleNamespace(**{**vars(os), "stat": lambda p: same})):
            self.assertEqual(self.c.altered(), [])
            f.write_text(f.read_text()[:-2] + "~\n")
            self.assertEqual(self.c.altered(), ["motioncheck/engine.py"])
        self.assertEqual(self.c.altered(), ["motioncheck/engine.py"])

    def test_a_release_without_its_manifest(self):
        (self.app / "workbench/RELEASE").write_text("a release\n")
        self.assertEqual((self.c.unreleased(), self.c.altered()), (False, ["MANIFEST.json"]))
        self.manifest()
        self.assertEqual(self.c.altered(), [])
        (self.app / "workbench/RELEASE").unlink()
        self.assertEqual((self.c.unreleased(), self.c.altered()), (False, []))

    def test_a_manifest_that_is_none(self):
        self.manifest(files={})
        self.assertEqual(self.c.altered(), ["MANIFEST.json"])
        for text in ("", "[]", "{}", '{"files": 1, "files_sha256": "x"}', "\xff"):
            (self.d / "MANIFEST.json").write_text(text, encoding="latin-1")
            self.assertEqual(self.c.altered(), ["MANIFEST.json"], text)

    def test_a_claim_says_it(self):
        from workbench.server import ownership
        from workbench.server.contents import RULES
        from workbench.server.custody import Snapshot
        lock = str(self.d / "p.lock.json")
        rec = {"held": {"unchanged": True, "why": None, "unseen": None, "rules": RULES, "lock": {"file": lock, "sha256": None},
                        "checker": self.c.identity(), "proof": {"searched": {}, "unproven": [], "again": {}}}}

        def codes(r=rec):
            return [code for code, _ in ownership.held(r, "r.json", Snapshot())[1]]
        self.assertEqual(codes(), [])
        self.manifest()
        self.assertEqual(codes(), [])
        (self.app / "motioncheck/engine.py").write_text("other")
        self.assertEqual(codes(), ["checker_changed", "installation_altered"])
        self.manifest()                                                                  # now this one is the release
        self.assertEqual(codes(), ["checker_changed"])
        rec["held"]["checker"] = self.c.identity()
        self.assertEqual(codes(), [])
        with mock.patch.object(self.c, "_started", "another one"):
            self.assertEqual(codes(), ["restart_needed"])
        for no in (None, 1, "", ["x"]):
            rec["held"]["checker"] = no
            self.assertEqual(codes(), ["checker_changed"])
        shutil.rmtree(self.app)                                                          # None is not "the same as None"
        rec["held"]["checker"] = None
        self.assertEqual(codes(), ["checker_changed", "installation_altered"])


class ThisApp(unittest.TestCase):
    def test_this_app(self):
        from workbench.server import checker
        self.assertEqual(checker.APP, str(APP))
        got = checker.files()
        self.assertTrue({"bin/motioncheck", "motioncheck/engine.py", "motioncheck/project.py", "motioncheck/holes/rules.py",
                         "workbench/server/channel.py", "workbench/server/contents.py"} <= set(got))
        self.assertTrue(set(got) | {"workbench/server/ownership.py", "workbench/web/dist/index.html"} <= set(checker.installation()))
        self.assertIsNotNone(checker.identity())
        self.assertEqual(checker.altered(), [])                    # as released, or a development tree

    def test_the_children_load_nothing_else_from_here(self):
        """Whatever a check or a survey loads from this folder is in `files()`: asked of the processes themselves."""
        from workbench.server import channel, checker
        tell = ("; import atexit; atexit.register(lambda: open(%r, 'a').write(chr(10).join(sorted({m.__file__ for m in "
                "list(sys.modules.values()) if getattr(m, '__file__', None)})) + chr(10)))")
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17l-")))
        self.addCleanup(shutil.rmtree, d, True)
        start = channel._START.replace("; sys.exit(child_main())", (tell % str(d / "loaded")) + "; sys.exit(child_main())")
        self.assertIn("atexit", start)
        step = str(QUICK / "quickstart.step")
        with mock.patch.object(channel, "_START", start):
            self.assertEqual(channel.survey(step).left_over(), [])
            r, w = os.pipe()
            try:
                argv = channel.child_argv(sys.executable, [str(APP / "bin" / "motioncheck"), "project", "check",
                                                           str(QUICK / "quickstart.toml"), "--out", str(d / "r.json")], w, tmp=d)
                with open(d / "log", "wb") as log:
                    p = subprocess.Popen(argv, cwd=APP, env=channel.child_env(), pass_fds=(w,), stdout=log, stderr=log)
                    os.close(w)
                    with os.fdopen(r, "rb") as fh:
                        self.assertGreater(len(fh.read()), 1000)
                    self.assertEqual(p.wait(300), 1)                                        # one of its two checks fails
            finally:
                if p.poll() is None:
                    p.kill()
        loaded = {os.path.relpath(os.path.realpath(x), APP) for x in (d / "loaded").read_text().split("\n") if x}
        ours = {x for x in loaded if not x.startswith("..")}
        self.assertIn("motioncheck/engine.py", ours)
        self.assertIn("workbench/server/contents.py", ours)
        self.assertEqual(ours - set(checker.files()), set())


DRIVER = r'''
import json, os, sys, time
from pathlib import Path
from workbench.server import checker, jobs, ownership, report, watch
w, edit, out = Path(sys.argv[1]), sys.argv[2], {}
app = Path(checker.APP)
assert app == w / "app", app
engine, project = app / "motioncheck" / "engine.py", w / "p" / "card.toml"
real = engine.read_bytes()
runner = jobs.JobRunner(runs_root=w / "runs")


def replace(data):
    new = engine.with_name("engine.py.new~")
    new.write_bytes(data)
    os.replace(new, engine)


def run(name, during=None, undo=None):
    """One check, or another one when a volume of somebody else's came and went unseen just then (a busy machine)."""
    while True:
        got = one(name, during, undo)
        if watch.UNTOLD not in (got["why"] or ""):
            return got


def one(name, during, undo):
    """One check. `during` happens once its files are watched and known, `undo` when the child has ended, before the
    runner looks at them again."""
    identity, disturbed, calls = checker.identity, jobs._disturbed, []

    def once(snap=None):
        got = identity(snap)
        if during and not calls:
            calls.append(1)
            during()
        return got

    def after(job, data):
        if undo:
            undo()
        return disturbed(job, data)
    checker.identity, jobs._disturbed = once, after
    try:
        result = w / "p" / "results" / (name + ".json")
        j = runner.submit({"kind": "project_check", "project": str(project), "out": str(result)})
        while j.state in ("queued", "running"):
            time.sleep(0.05)
    finally:
        checker.identity, jobs._disturbed = identity, disturbed
    return dict(verdict=j.verdict, why=j.error_reason, moved=j.changed_during_run, published=result.exists(), claim=claim(result))


def claim(result):
    if not result.exists():
        return None
    t = json.loads(result.read_text())["tool"]
    c = ownership.claim(str(result), project=str(project),
                        runtime={"version": t["version"], "kernel": t["kernel"], "python": sys.executable})
    return [c["status"], [r["code"] for r in c["reasons"]], " ".join(r["message"] for r in c["reasons"])]


first = w / "p" / "results" / "genuine.json"
out["genuine"] = run("genuine")
replace(real + edit.encode())                                          # another checker from before the run until after it
out["edited"] = run("edited")
out["the first one meanwhile"] = claim(first)
replace(real)
out["edited, put back"] = claim(w / "p" / "results" / "edited.json")
out["the first one again"] = claim(first)
out["replaced for one run"] = run("replaced", lambda: replace(real + edit.encode()), lambda: replace(real))
other = app / "a_module_of_no_use.py"
out["another module for one run"] = run("beside", lambda: other.write_text(""), other.unlink)
extra = app / "motioncheck" / "engine.so"
out["a module that stays"] = run("stays", lambda: extra.write_text(""))
extra.unlink()

# the module that says what the checker did not see: blind for the length of a run, or while the file was opened before it
from workbench.server import geometry
eyes = app / "workbench" / "server" / "contents.py"
seeing, blind = eyes.read_bytes(), b"\n\ndef _survey(reader, model, path):\n    return Contents()\n"
step = w / "p" / "quickstart.step"
whole = step.read_text()
at = whole.rindex("ENDSEC;")
import re
shell = re.search(r"#(\d+)\s*=\s*CLOSED_SHELL\(", whole)[1]
step.write_text(whole[:at] + f"#900001=MANIFOLD_SOLID_BREP('orphan',#{shell});\n" + whole[at:])
out["blind for one run"] = run("blind", lambda: eyes.write_bytes(seeing + blind), lambda: eyes.write_bytes(seeing))
real_survey = geometry.channel.survey


def dazzled(path, python=None):
    eyes.write_bytes(seeing + blind)
    try:
        return real_survey(path, python)
    finally:
        eyes.write_bytes(seeing)


geometry._CONTENTS.clear()
geometry.channel.survey = dazzled
try:
    out["blind while it is opened"] = [len(geometry.load_model([str(step)])["warnings"])]
except ValueError as e:
    out["blind while it is opened"] = str(e)
geometry.channel.survey = real_survey
out["opened again"] = geometry.load_model([str(step)])["warnings"]
eyes.write_bytes(seeing + blind)
geometry._CACHE.clear()
out["opened by another one"] = geometry.load_model([str(step)])["warnings"]                  # what is remembered is not its own
out["left blind"] = run("left_blind")
eyes.write_bytes(seeing)
out["left blind, put back"] = claim(w / "p" / "results" / "left_blind.json")
step.write_text(whole)

# a page: its checker is another one when it is published
t = json.loads(first.read_text())["tool"]
runtime = {"version": t["version"], "kernel": t["kernel"], "python": sys.executable}
page = report.build(str(project), [str(first)], runtime=runtime)
out["page"] = "WAS CURRENT WHEN WRITTEN" in Path(page["path"]).read_text()
check = report._Identities.check
for name, undo in (("page, changed", False), ("page, changed and put back", True)):
    def late(self, when, undo=undo):
        replace(real + b"#")
        if undo:
            replace(real)
        return check(self, when)
    report._Identities.check = late
    try:
        report.build(str(project), [str(first)], runtime=runtime)
        out[name] = None
    except report.ReportRefused as e:
        out[name] = [e.code, str(e)]
    finally:
        report._Identities.check = check
        replace(real)

# a file of cached bytecode that says it is the one of the genuine source, and is not
import importlib._bootstrap_external as b
import importlib.util, subprocess
st, cache = engine.stat(), Path(importlib.util.cache_from_source(str(engine)))
cache.parent.mkdir()
code = compile(real + edit.encode() + b"\nPLANTED = True\n", str(engine), "exec")
cache.write_bytes(b._code_to_timestamp_pyc(code, int(st.st_mtime), st.st_size))
ask = "import motioncheck.engine as e; print(hasattr(e, 'PLANTED'))"
out["python alone runs the planted one"] = subprocess.run([sys.executable, "-B", "-P", "-c", ask], capture_output=True, text=True).stdout.strip()
out["planted bytecode"] = run("planted")
print("OUT" + json.dumps(out))
'''


class Runs(unittest.TestCase):
    """The real runner and the real checker, in a private copy of this app."""

    @classmethod
    def setUpClass(cls):
        cls.w = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17r-")))
        cls.addClassCleanup(shutil.rmtree, cls.w, True)
        no_caches = shutil.ignore_patterns("__pycache__", ".DS_Store")
        for part in ("motioncheck", "bin", "workbench/server"):
            shutil.copytree(APP / part, cls.w / "app" / part, ignore=no_caches)
        shutil.copy(APP / "workbench" / "__init__.py", cls.w / "app" / "workbench" / "__init__.py")
        (cls.w / "p" / "results").mkdir(parents=True)
        shutil.copy(QUICK / "quickstart.step", cls.w / "p" / "quickstart.step")
        text = (QUICK / "quickstart.toml").read_text()
        a, b = text.index("[seats.lid_on_pads]"), text.index('[[procedure.operation]]\nid = "insert_card"')
        (cls.w / "p" / "card.toml").write_text(text[:a] + '[[state]]\nid = "assembled"\npresent = "*"\n\n[[procedure]]\n'
                                               'id = "demo"\nbasis = "quick example"\n\n' + text[b:])
        (cls.w / "driver.py").write_text(DRIVER)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MOTIONCHECK_", "MC_", "PYTHON"))}
        env.update(PYTHONPATH=str(cls.w / "app"), PYTHONDONTWRITEBYTECODE="1", MOTIONCHECK_APP_HOME=str(cls.w / "home"),
                   TMPDIR=str(cls.w))
        p = subprocess.run([sys.executable, "-B", "-P", str(cls.w / "driver.py"), str(cls.w), EDIT], env=env, text=True,
                           capture_output=True, timeout=900, cwd=cls.w)
        lines = [x for x in p.stdout.splitlines() if x.startswith("OUT")]
        if not lines:
            raise AssertionError(f"exit {p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-4000:]}")
        cls.out = json.loads(lines[0][3:])

    def test_the_genuine_checker(self):
        o = self.out["genuine"]
        self.assertEqual((o["verdict"], o["published"], o["claim"][:2]), ("FAIL", True, ["current", []]), o)

    def test_another_checker_from_before_the_run_until_after_it(self):
        o = self.out["edited"]                                     # a development tree: this is now the checker that is here
        self.assertEqual((o["verdict"], o["claim"][:2]), ("PASS", ["current", []]), o)
        self.assertEqual(self.out["the first one meanwhile"][:2], ["stale", ["checker_changed"]])
        self.assertEqual(self.out["edited, put back"][:2], ["stale", ["checker_changed"]])       # rc1: a CURRENT PASS
        self.assertIn("are not the ones that computed edited.json", self.out["edited, put back"][2])
        self.assertEqual(self.out["the first one again"][:2], ["current", []])

    def test_another_checker_for_one_run(self):
        for name, said in (("replaced for one run", "engine.py: it was renamed, replaced or deleted"),
                           ("another module for one run", "something was written into the folder app of this Workbench (a look at"),
                           ("a module that stays", "something was written into the folder motioncheck of this Workbench")):
            with self.subTest(name):
                o = self.out[name]
                self.assertEqual((o["verdict"], o["published"], o["moved"]), ("ERROR", False, []), o)
                self.assertIn("files of the checker itself changed while the check ran", o["why"])
                self.assertIn(said, o["why"])

    def test_the_eyes_are_part_of_it(self):
        """The survey says what the checker did not see. Up to the trial pair pre7 it was no part of its identity."""
        o = self.out["blind for one run"]
        self.assertEqual((o["verdict"], o["published"]), ("ERROR", False), o)
        self.assertIn("contents.py: it was written to", o["why"])
        self.assertIn("files of this Workbench changed while it was looked at", self.out["blind while it is opened"])
        self.assertTrue(any("'orphan'" in x for x in self.out["opened again"]), self.out["opened again"])
        self.assertEqual(self.out["opened by another one"], [])
        self.assertEqual(self.out["left blind"]["claim"][:2], ["current", []])     # a development tree: it is the one here
        self.assertEqual(self.out["left blind, put back"][:2], ["stale", ["checker_changed"]])

    def test_a_page(self):
        self.assertTrue(self.out["page"])
        for name in ("page, changed", "page, changed and put back"):
            self.assertIsNotNone(self.out[name], name)
            self.assertEqual(self.out[name][0], "inputs_changed")
            self.assertIn("engine.py", self.out[name][1])

    def test_bytecode_in_the_folder_is_not_run(self):
        self.assertEqual(self.out["python alone runs the planted one"], "True")                  # the plant is a real one
        o = self.out["planted bytecode"]
        self.assertEqual((o["verdict"], o["claim"][:2]), ("FAIL", ["current", []]), o)


class Start(unittest.TestCase):
    """How the server starts, in processes of its own on a private copy of what it needs for that."""
    EARLY = ("workbench/__init__.py", "workbench/server/__init__.py", "workbench/server/__main__.py", "workbench/server/channel.py")

    def setUp(self):
        self.d = d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17a-")))
        self.addCleanup(shutil.rmtree, d, True)
        self.app = app = d / "app"
        for part in ("bin", "workbench/server", "motioncheck"):
            shutil.copytree(APP / part, app / part, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        shutil.copy(APP / "workbench" / "__init__.py", app / "workbench" / "__init__.py")
        (app / "workbench/web/dist").mkdir(parents=True)
        (app / "workbench/web/dist/index.html").write_text("<html></html>")
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "MC_"))}, "HOME": str(d),
                    "TMPDIR": str(d), "MOTIONCHECK_PYTHON": sys.executable, "MOTIONCHECK_APP_HOME": str(d / "state")}

    def run_it(self, *argv, **env):
        return subprocess.run([str(x) for x in argv], capture_output=True, text=True, cwd=self.d, env={**self.env, **env},
                              timeout=300)

    def test_the_server_is_started_like_its_children(self):
        """Four modules are loaded before `from_sources` can take over: their cached bytecode must not be used either, and
        nothing from the PYTHONPATH of whoever starts it."""
        import importlib._bootstrap_external as b
        import importlib.util
        for f in self.EARLY:
            p, st = self.app / f, (self.app / f).stat()
            cache = Path(importlib.util.cache_from_source(str(p)))
            cache.parent.mkdir(exist_ok=True)
            code = compile(p.read_text() + f"\nprint('PLANTED {f}')\n" if "__main__" not in f else
                           "print('PLANTED main')\n" + p.read_text(), str(p), "exec")
            cache.write_bytes(b._code_to_timestamp_pyc(code, int(st.st_mtime), st.st_size))
        foreign = self.d / "foreign"
        foreign.mkdir()
        (foreign / "sitecustomize.py").write_text("print('FOREIGN')\n")
        p = self.run_it(sys.executable, "-B", "-P", "-m", "workbench.server", "--help", PYTHONPATH=f"{self.app}:{foreign}")
        self.assertEqual(p.stdout.count("PLANTED"), 4, p.stdout + p.stderr[-600:])                # as it was started: they run
        self.assertIn("FOREIGN", p.stdout)
        p = self.run_it(self.app / "bin/motioncheck-app", "--help", PYTHONPATH=str(foreign))
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn("the local application", p.stdout)
        self.assertNotRegex(p.stdout + p.stderr, "PLANTED|FOREIGN")

    def test_a_server_knows_what_it_loaded(self):
        """A module that is another one just while the server starts, and has the released text again before the server looks at
        its files: that server is not the one its files are. Whatever has to be loaded first is loaded once more."""
        code = """if True:
            import json, sys
            sys.path.insert(0, sys.argv.pop(1))
            from workbench.server import channel
            channel.server_from_sources()
            from workbench.server import app, channel, checker
            checker.start()
            loaded = checker._loaded()
            print(json.dumps([checker.moved(), len(loaded), [f for f, sha in loaded.items() if sha is None],
                              hasattr(channel, "OTHER")]))"""

        def start():
            p = self.run_it(sys.executable, "-I", "-B", "-X", "pycache_prefix=/dev/null/no-bytecode", "-c", code, self.app)
            self.assertEqual(p.returncode, 0, p.stderr[-800:])
            return json.loads(p.stdout.splitlines()[-1])
        moved, n, unknown, other = start()
        self.assertEqual((moved, unknown, other), (False, [], False))
        self.assertGreater(n, 60)
        for f, late in (("workbench/server/jobs.py", True), ("motioncheck/engine.py", True), ("workbench/server/modules/base.py", True),
                        ("workbench/server/channel.py", False), ("workbench/__init__.py", False)):
            with self.subTest(f):
                p, keep = self.app / f, self.d / "kept.py"
                keep.write_bytes(p.read_bytes())
                p.write_text(p.read_text() + "\n\nOTHER = True\nimport pathlib\n"
                             f"pathlib.Path({str(p)!r}).write_bytes(pathlib.Path({str(keep)!r}).read_bytes())\n")
                moved, _, unknown, other = start()
                self.assertEqual(p.read_bytes(), keep.read_bytes())                               # it did put itself back
                self.assertEqual((moved, unknown, other), (late, [], False))


class FromSources(unittest.TestCase):
    def test_only_sources_and_only_here(self):
        """In a process of its own: what lies in the folder is loaded from its source, everything else as ever."""
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17s-")))
        self.addCleanup(shutil.rmtree, d, True)
        for where in ("in", "out"):
            (d / where / "pkg").mkdir(parents=True)
            for n in ("__init__", "a"):
                (d / where / "pkg" / f"{n}.py").write_text(f"WHO = 'source {n}'\n")
            (d / where / "pkg" / "a.cpython-313-darwin.so").write_text("no library")
            os.rename(d / where / "pkg", d / where / f"pkg_{where}")
            (d / where / f"only_{where}.py").write_text("WHO = 'source'\n")
        code = f'''
import importlib.util, json, py_compile, sys
from pathlib import Path
from workbench.server import channel
for f in ({str(d / "in" / "only_in.py")!r}, {str(d / "out" / "only_out.py")!r}):
    p = Path(f); text = p.read_text(); p.write_text(text.replace("source", "cached"))
    py_compile.compile(f, cfile=importlib.util.cache_from_source(f), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    p.write_text(text)
sys.pycache_prefix = "/dev/null/no-bytecode"
channel.from_sources({str(d / "in")!r})
out = {{"prefix": sys.pycache_prefix}}
sys.path[:0] = [{str(d / "in")!r}, {str(d / "out")!r}]
import only_in, only_out, pkg_in.a
out.update(inside=only_in.WHO, outside=only_out.WHO, beside_native=pkg_in.a.WHO, package=pkg_in.WHO)
try:
    import pkg_out.a
    out["native"] = "source"
except ImportError as e:
    out["native"] = "tried"
print(json.dumps(out))
'''
        env = dict(os.environ, PYTHONPATH=str(APP), PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([sys.executable, "-B", "-P", "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"prefix": None, "inside": "source", "outside": "cached",
                                                "beside_native": "source a", "package": "source __init__", "native": "tried"})

    def test_the_child_starts_without_a_cache(self):
        from workbench.server import channel
        a = channel.child_argv(sys.executable, ["/x/fake", "project", "check"], 9)
        self.assertEqual(a[1:6], ["-I", "-B", "-X", "pycache_prefix=/dev/null/no-bytecode", "-c"])
        self.assertEqual(a[7:9], [str(APP), "run"])
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/somewhere/else"}):
            self.assertEqual(channel.child_env()["PYTHONPATH"], str(APP))


if __name__ == "__main__":
    unittest.main()
