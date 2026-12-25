"""Phase 15 (W2) product checks: the read-only pre-run destination check, launchers without a machine-specific
interpreter, and no leaked private paths in the user-facing files W2 owns.

Run: cd app && HOME=<scratch> MOTIONCHECK_APP_HOME=<scratch> python -B -m unittest workbench.tests.test_phase15_product
"""
import http.client
import json
import os
import re
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from workbench.server import app, preflight

APP = Path(__file__).resolve().parents[2]          # .../app
TOP = APP.parent                                    # .../workbench (the folder holding the launcher)


def _listing(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*"))


class PreflightUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="w2-preflight-"))
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.toml = self.proj / "p.toml"
        self.toml.write_text("# project\n")

    def tearDown(self):
        for dp, dns, fns in os.walk(self.tmp):
            os.chmod(dp, 0o700)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_writable_existing_folder(self):
        (self.proj / "results").mkdir()
        r = preflight.destination(str(self.toml), str(self.proj / "results" / "a.json"))
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["folder_exists"])
        self.assertEqual(r["will_create"], [])
        self.assertEqual(r["schema"], "motioncheck.workbench-preflight/1")

    def test_missing_folder_would_be_created_and_nothing_is_written(self):
        before = _listing(self.tmp)
        r = preflight.destination(str(self.toml), str(self.proj / "results" / "a.json"))
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["folder_exists"])
        self.assertEqual(r["will_create"], [str(self.proj / "results")])
        self.assertEqual(_listing(self.tmp), before, "the preflight must not create anything")

    def test_read_only_folder_is_refused_with_reason(self):
        res = self.proj / "results"
        res.mkdir()
        os.chmod(res, 0o555)
        r = preflight.destination(str(self.toml), str(res / "a.json"))
        self.assertFalse(r["ok"])
        self.assertEqual([x["code"] for x in r["reasons"]], ["not_writable"])
        self.assertIn("cannot write", r["reasons"][0]["message"])

    def test_uncreatable_folder_is_refused(self):
        os.chmod(self.proj, 0o555)
        r = preflight.destination(str(self.toml), str(self.proj / "results" / "a.json"))
        self.assertFalse(r["ok"])
        self.assertIn("cannot be created", r["reasons"][0]["message"])

    def test_existing_file_and_bad_suffix(self):
        (self.proj / "results").mkdir()
        (self.proj / "results" / "a.json").write_text("{}")
        r = preflight.destination(str(self.toml), str(self.proj / "results" / "a.json"))
        self.assertEqual([x["code"] for x in r["reasons"]], ["exists"])
        r = preflight.destination(str(self.toml), str(self.proj / "results" / "a.txt"))
        self.assertIn("bad_suffix", [x["code"] for x in r["reasons"]])

    def test_shipped_example_is_a_read_only_root(self):
        ex = APP / "workbench" / "examples" / "designer" / "designer.toml"
        r = preflight.destination(str(ex), str(ex.parent / "results" / "a.json"))
        self.assertFalse(r["ok"])
        self.assertIn("read_only_root", [x["code"] for x in r["reasons"]])


class PreflightRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from workbench.tests import _hosts
        _hosts.need_loopback()
        cls.srv = app.make_server(port=0, token="t15")
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        app.APP_HOME.mkdir(parents=True, exist_ok=True)       # the scratch may sit under a hidden folder: use the
        cls.tmp = Path(tempfile.mkdtemp(prefix="w2-route-", dir=app.APP_HOME))   # app home, which the policy allows
        (cls.tmp / "p").mkdir()
        cls.toml = cls.tmp / "p" / "p.toml"
        cls.toml.write_text("# project\n")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for dp, dns, fns in os.walk(cls.tmp):
            os.chmod(dp, 0o700)
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("POST", path, body=json.dumps(body).encode(),
                  headers={"X-MC-Token": "t15", "Content-Type": "application/json"})
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw)

    def test_route_answers_and_refusal_still_applies_at_submission(self):
        res = self.tmp / "p" / "results"
        st, body = self.post("/api/preflight/destination", {"project": str(self.toml), "out": str(res / "x.json")})
        self.assertEqual(st, 200, body)
        self.assertTrue(body["ok"])
        self.assertFalse(res.exists(), "the route is read-only")
        res.mkdir()
        os.chmod(res, 0o555)
        st, body = self.post("/api/preflight/destination", {"project": str(self.toml), "out": str(res / "x.json")})
        self.assertEqual(st, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["reasons"][0]["code"], "not_writable")
        # the server still refuses the submission itself, as before (403 read_only, never a job)
        st, body = self.post("/api/jobs", {"kind": "project_check", "project": str(self.toml),
                                           "out": str(res / "x.json")})
        self.assertEqual(st, 403, body)
        self.assertEqual(body["error"]["code"], "read_only")

    def test_route_validates_input(self):
        st, _ = self.post("/api/preflight/destination", {})
        self.assertEqual(st, 400)
        st, _ = self.post("/api/preflight/destination", {"out": "relative/x.json"})
        self.assertEqual(st, 400)
        st, _ = self.post("/api/preflight/destination", {"out": str(Path.home() / ".ssh" / "x.json")})
        self.assertEqual(st, 403)


class Launchers(unittest.TestCase):
    NAMES = ["py", "motioncheck", "mcdfma", "motioncheck-app", "MotionCheck Workbench.command"]

    def test_executable_bits_and_no_machine_specific_interpreter(self):
        for n in self.NAMES:
            p = APP / "bin" / n
            self.assertTrue(p.is_file(), p)
            self.assertTrue(os.stat(p).st_mode & stat.S_IXUSR, f"{n} is not executable")
            text = p.read_text()
            for bad in ("/Users/", "Documents/", "Developer/"):
                self.assertNotIn(bad, text, f"{n} still names {bad}")

    def test_top_level_launcher(self):
        if not ((TOP / "modules").is_dir() or (TOP / "MODULES_PIN.sha256").is_file()):
            self.skipTest("app/ is not inside a Workbench folder here (integration tree): no top-level launcher")
        top = TOP / "MotionCheck Workbench.command"
        self.assertTrue(top.is_file() and os.stat(top).st_mode & stat.S_IXUSR)
        self.assertFalse((TOP / "MotionCheck Phase14 Workbench.command").exists())
        t = top.read_text()
        self.assertIn(".motioncheck-workbench-preview", t)
        self.assertNotRegex(t, r"(?i)phase ?14")
        for bad in ("/Users/", "Documents/", "Developer/"):
            self.assertNotIn(bad, t)

    def test_without_an_interpreter_the_helpers_stop_with_an_actionable_message(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "PATH": "/usr/bin:/bin", "MOTIONCHECK_APP_HOME": os.path.join(home, "apphome")}
            for n, code in (("py", 3), ("motioncheck", 3), ("mcdfma", 4), ("motioncheck-app", 3)):
                p = subprocess.run([str(APP / "bin" / n), "--version"], env=env, capture_output=True, text=True,
                                   cwd=home, timeout=60)
                self.assertEqual(p.returncode, code, (n, p.stderr))
                self.assertIn("--python", p.stderr, n)
                self.assertIn("MOTIONCHECK_PYTHON" if n != "motioncheck-app" else "Run once", p.stderr, n)

    def test_remembered_interpreter_is_used(self):
        import sys
        with tempfile.TemporaryDirectory() as home:
            ah = Path(home) / "apphome"
            ah.mkdir()
            (ah / "python").write_text(sys.executable + "\n")
            env = {"HOME": home, "PATH": "/usr/bin:/bin", "MOTIONCHECK_APP_HOME": str(ah)}
            p = subprocess.run([str(APP / "bin" / "py"), "-c", "import sys; print(sys.executable)"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(os.path.realpath(p.stdout.strip()), os.path.realpath(sys.executable))


def _account():
    """The login name of the account running the tests (pwd), else the home folder's name."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return os.path.basename(os.path.expanduser("~"))


class NoLeakedPaths(unittest.TestCase):
    """User-facing text W2 owns names no private path, account or internal phase label."""
    FILES = ["docs/WORKBENCH.md", "docs/INSTALL.md", "README.md", "bin"]
    WEB = ["workbench/web/src", "workbench/web/dist", "workbench/web/index.html"]
    # Phase 16 (W2 privacy): the account name is derived at run time, never written into the shipped test
    BAD = [re.compile(r"/Users/"), re.compile(r"~/Developer/")] + [
        re.compile(re.escape(n)) for n in sorted({_account() for _ in (0,)} - {"", "root", "user", "runner"})]

    def _files(self, rel):
        p = APP / rel
        return [p] if p.is_file() else [q for q in p.rglob("*") if q.is_file() and q.suffix not in (".woff2", ".png")]

    def test_docs_launchers_and_web(self):
        hits = []
        for rel in self.FILES + self.WEB:
            for f in self._files(rel):
                text = f.read_text(errors="replace")
                for rx in self.BAD:
                    if rx.search(text):
                        hits.append(f"{f.relative_to(APP)}: {rx.pattern}")
        self.assertEqual(hits, [])

    def test_built_web_app_has_no_internal_phase_label(self):
        hits = [str(f.relative_to(APP)) for f in self._files("workbench/web/dist")
                if re.search(r"(?i)phase ?14", f.read_text(errors="replace"))]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
