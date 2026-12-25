"""Phase 17: what was verified is what runs (mccore/bootstrap.py _Pinned).

The files of the build are compared with its manifest before anything runs, and most modules are loaded after that, some of
them only when a STEP file has been read. Up to round rc1 a module that was replaced in between ran unverified, and its
result named the build (found by the lead's own second review for round rc2, in the Workbench, where the checker's files were
not compared at all). A copy of the built folder is changed here at that moment; nothing of this one is touched.

Run with the qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

CODE = """import importlib, json, os, sys
root, act, name = sys.argv[1:4]
sys.path.insert(0, root)
from mccore import bootstrap
build = bootstrap.install()
from mccore.errors import RuntimeRefused
path = os.path.join(root, *name.split(".")) if name.startswith("mccore") else os.path.join(root, "vendor", *name.split("."))
path += ".py" if os.path.isfile(path + ".py") else "/__init__.py"
text = open(path).read() if os.path.isfile(path) else ""
if act in ("changed", "put back"):
    open(path, "w").write(text + "\\nPLANTED = True\\n")
if act == "put back":
    open(path, "w").write(text)
if act == "gone":
    os.unlink(path)
if act == "beside":                                      # what Python prefers to the source, or would use for it
    open(path[:-3] + ".cpython-313-darwin.so", "w").write("no library")
    os.makedirs(os.path.join(os.path.dirname(path), "__pycache__"), exist_ok=True)
    import importlib.util, py_compile
    open(path, "w").write(text + "\\nPLANTED = True\\n")
    py_compile.compile(path, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    open(path, "w").write(text)
try:
    m = importlib.import_module(name)
    print(json.dumps(["ran", hasattr(m, "PLANTED"), m.__file__ == path, type(m.__loader__).__name__]))
except RuntimeRefused as e:
    print(json.dumps(["refused", e.exit, e.message]))
except Exception as e:
    print(json.dumps([type(e).__name__, str(e)]))
"""


@unittest.skipUnless((ROOT / "MANIFEST.json").is_file(), "needs a built distribution (MANIFEST.json): run in the extracted "
                                                          "release")
class Pinned(unittest.TestCase):
    def setUp(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-pin-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.rel = self.d / "rel"
        shutil.copytree(ROOT, self.rel, ignore=shutil.ignore_patterns("__pycache__"))
        self.env = {k: v for k, v in os.environ.items() if k != "MCCORE_CHECKER_ROOT"}

    def run_(self, act, name):
        p = subprocess.run([sys.executable, "-B", "-P", "-c", CODE, str(self.rel), act, name], capture_output=True, text=True,
                           env=self.env, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        return json.loads(p.stdout.splitlines()[-1])

    def test_a_module_that_changes_after_the_folder_was_verified_does_not_run(self):
        for name in ("motioncheck.check", "mccore.schema", "motioncheck"):
            with self.subTest(name):
                self.assertEqual(self.run_("as it is", name), ["ran", False, True, "_Pinned"])
                self.assertEqual(self.run_("put back", name), ["ran", False, True, "_Pinned"])
                self.assertEqual(self.run_("beside", name), ["ran", False, True, "_Pinned"])
                shutil.rmtree(self.rel)
                shutil.copytree(ROOT, self.rel, ignore=shutil.ignore_patterns("__pycache__"))
                got = self.run_("changed", name)
                self.assertEqual(got[:2], ["refused", 5], got)
                self.assertIn("changed after the installed files were verified", got[2])
                shutil.rmtree(self.rel)
                shutil.copytree(ROOT, self.rel, ignore=shutil.ignore_patterns("__pycache__"))
                self.assertEqual(self.run_("gone", name)[0], "FileNotFoundError")
                shutil.rmtree(self.rel)
                shutil.copytree(ROOT, self.rel, ignore=shutil.ignore_patterns("__pycache__"))

    def test_a_module_that_is_not_of_this_build(self):
        got = self.run_("as it is", "motioncheck.cli")                                       # exists, but does not ship
        self.assertEqual(got[0], "ImportError", got)
        self.assertIn("not part of the motioncheck-core build allowlist", got[1])
        (self.rel / "mccore" / "schema.py").rename(self.d / "schema.py")                      # then nothing starts at all
        p = subprocess.run([str(self.rel / "bin" / "mccore"), "version"], capture_output=True, text=True,
                           env=dict(self.env, MCCORE_PYTHON=sys.executable), timeout=300)
        self.assertEqual(p.returncode, 5, p.stdout + p.stderr)

    def test_no_file_that_is_put_there_later_is_found(self):
        """The command takes its folder off the path once its own modules are found another way; and what macOS keeps beside
        the files on a volume without attributes is no extra file."""
        for f in ("README.md", "vendor/motioncheck/check.py", "mccore/cli.py"):
            p = self.rel / f
            p.with_name("._" + p.name).write_bytes(b"\0\5\x16\7 attributes")
        code = """import os, sys
root = sys.argv[1]
sys.path.insert(0, root)
from mccore import bootstrap
bootstrap.install(alone=True)
for where in (root, os.path.join(root, "vendor")):
    open(os.path.join(where, "tomllib.py"), "w").write("PLANTED = True")
sys.modules.pop("tomllib", None)
import tomllib
from mccore import engine
from motioncheck import check
print(hasattr(tomllib, "PLANTED"), engine.__loader__.__class__.__name__, check.__loader__.__class__.__name__)
"""
        p = subprocess.run([sys.executable, "-B", "-P", "-c", code, str(self.rel)], capture_output=True, text=True, env=self.env,
                           timeout=300)
        self.assertEqual(p.stdout.split(), ["False", "_Pinned", "_Pinned"], p.stderr[-600:])

    def test_a_check_stops(self):
        """Through the real command: a module of the checker is another one once the STEP file has been looked at."""
        quick = self.rel / "examples" / "quickstart" / "quickstart.core.toml"
        hook = f"""import sys
sys.path.insert(0, {str(self.rel)!r})
from mccore import contents
real = contents.survey
def survey(*a):
    out = real(*a)
    p = {str(self.rel / 'vendor' / 'motioncheck' / 'project.py')!r}
    open(p, "a").write("# another one\\n")
    return out
contents.survey = survey
from mccore.cli import main
sys.exit(main(["check", {str(quick)!r}, "--json", {str(self.d / 'r.json')!r}, "--quiet"]))
"""
        p = subprocess.run([sys.executable, "-B", "-P", "-c", hook], capture_output=True, text=True, env=self.env, timeout=300)
        self.assertEqual(p.returncode, 5, p.stdout[-400:] + p.stderr[-400:])
        self.assertIn("vendor/motioncheck/project.py changed after the installed files were verified", p.stderr)
        self.assertFalse((self.d / "r.json").exists())


if __name__ == "__main__":
    unittest.main()
