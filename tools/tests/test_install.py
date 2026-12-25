"""install.sh and uninstall.sh of both products, without a network: small synthetic wheels stand for the real packages. macOS on arm64 only.

What is not tested here: the download of the real packages from pypi.org.
"""
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = {"core": ("motioncheck-core", ".motioncheck-core", "requirements-lock.txt"),
            "workbench": ("motioncheck-workbench", ".motioncheck-workbench-preview", "app/requirements-lock.txt")}
MARK = "# ---- the same in both products from here on"
HERE_OK = platform.system() == "Darwin" and platform.machine() == "arm64" and sys.version_info[:2] == (3, 13)


def wheel(folder, name, version, module, body=""):
    """A pure Python wheel, as small as pip accepts it; returns its line for the lock."""
    dist, w = f"{name.replace('-', '_')}-{version}.dist-info", folder / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    files = {f"{module}/__init__.py": body, f"{dist}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
             f"{dist}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    files[f"{dist}/RECORD"] = "".join(f"{k},,\n" for k in [*files, f"{dist}/RECORD"])
    with zipfile.ZipFile(w, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return f"{name}=={version} \\\n    --hash=sha256:{hashlib.sha256(w.read_bytes()).hexdigest()}\n"


class SameBody(unittest.TestCase):
    def test_the_scripts_of_both_products_differ_only_in_their_heads(self):
        for f in ("install.sh", "uninstall.sh"):
            a, b = ((ROOT / p / f).read_text() for p in PRODUCTS)
            self.assertIn(MARK, a)
            self.assertEqual(a[a.index(MARK):], b[b.index(MARK):], f)


@unittest.skipUnless(HERE_OK, "needs macOS on arm64 and CPython 3.13 (this Python makes the test environments)")
class Install(unittest.TestCase):
    PRODUCT = "workbench"

    def setUp(self):
        self.name, self.folder, self.lock = PRODUCTS[self.PRODUCT]
        self.dir = Path(tempfile.mkdtemp(prefix="mc install ")).resolve()         # a space in every path
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.home = self.dir / "home"
        self.home.mkdir()
        self.app = self.dir / "The Program"
        (self.app / self.lock).parent.mkdir(parents=True)
        for f in ("install.sh", "uninstall.sh"):
            shutil.copy(ROOT / self.PRODUCT / f, self.app / f)
        self.wheels = self.dir / "wheels"
        self.wheels.mkdir()
        (self.app / self.lock).write_text(wheel(self.wheels, "build123d", "0.13.0", "build123d") + wheel(self.wheels, "ocp-stand-in", "8.0.1", "OCP"))
        self.prefix = self.home / self.folder
        self.env = self.prefix / "venv"
        self.python = self.env / "bin" / "python"

    def run_sh(self, script, *args, path="/usr/bin:/bin:/usr/sbin:/sbin", **env):
        return subprocess.run(["sh", str(self.app / script), *map(str, args)], capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd="/",
                              env={"HOME": str(self.home), "PATH": path, "TMPDIR": str(self.dir) + "/", **env})

    def install(self, *args, **env):
        return self.run_sh("install.sh", "--python", sys.executable, "--wheels", self.wheels, *args, **env)

    def test_check_creates_nothing(self):
        r = self.run_sh("install.sh", "--check", "--python", sys.executable)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("suitable; nothing is installed yet", r.stdout)
        self.assertEqual(os.listdir(self.home), [])

    def test_install_again_repair_and_uninstall(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.python.exists())
        self.finished()
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [self.folder])
        # again: kept, nothing is made anew
        before = os.stat(self.python, follow_symlinks=False).st_ino
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("complete: kept as it is", r.stdout)
        self.assertEqual(os.stat(self.python, follow_symlinks=False).st_ino, before)
        # damaged: made anew
        shutil.rmtree(next(self.env.glob("lib/python3.13/site-packages/build123d-*")))
        r = self.run_sh("install.sh", "--check", "--python", sys.executable)
        self.assertIn("build123d missing instead of 0.13.0", r.stdout)
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("is not complete: it is made anew", r.stdout)
        self.assertEqual([p.name for p in self.prefix.iterdir() if p.name.startswith("venv")], ["venv"])
        # work that has to survive
        for rel in ("projects/mine/a.toml", "imports/b.step", "runs/r/result.json", "read_only_folders.txt"):
            (self.prefix / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.prefix / rel).write_text("mine")
        listing = lambda: sorted(p.relative_to(self.prefix).as_posix() for p in self.prefix.rglob("*") if self.env not in p.parents)  # noqa: E731
        all_of_it = listing()
        r = self.run_sh("uninstall.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Nothing was removed.", r.stdout)
        self.assertEqual(listing(), all_of_it)
        r = self.run_sh("uninstall.sh", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.env.exists())
        left = [p.relative_to(self.prefix).as_posix() for p in self.prefix.rglob("*") if p.is_file()]
        self.assertEqual(sorted(left), ["imports/b.step", "projects/mine/a.toml", "read_only_folders.txt", "runs/r/result.json"])
        r = self.run_sh("uninstall.sh", "--yes")
        self.assertEqual((r.returncode, "nothing to remove" in r.stdout), (0, True))

    def finished(self):
        self.assertEqual((self.prefix / "python").read_text(), f"{self.python}\n")

    def test_a_wrong_hash_changes_nothing(self):
        self.assertEqual(self.install().returncode, 0)
        good = (self.app / self.lock).read_text()
        text = good.splitlines()
        text[1] = "    --hash=sha256:" + "0" * 64
        (self.app / self.lock).write_text("\n".join(text) + "\n")
        shutil.rmtree(next(self.env.glob("lib/python3.13/site-packages/OCP")))
        (self.env / "stays").write_text("before")
        r = self.install()
        self.assertEqual(r.returncode, 4)
        self.assertIn("DO NOT MATCH THE HASHES", r.stdout + r.stderr)
        self.assertEqual((self.env / "stays").read_text(), "before")                    # what was there before is still there
        self.assertEqual([p.name for p in self.prefix.iterdir() if p.name.startswith("venv")], ["venv"])

    def test_in_a_window_the_uninstaller_asks_and_only_yes_removes(self):
        import pty
        self.assertEqual(self.install().returncode, 0)
        for answer, gone in (("\n", False), ("y\n", False), ("yes\n", True)):
            master, slave = pty.openpty()
            os.write(master, answer.encode())
            r = subprocess.run(["sh", str(self.app / "uninstall.sh")], stdin=slave, capture_output=True, text=True, timeout=60,
                               env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"})
            os.close(slave)
            os.close(master)
            self.assertEqual((r.returncode, self.env.exists()), (0, not gone), (answer, r.stdout, r.stderr))

    def test_an_environment_of_someone_else_is_left_alone(self):
        self.env.mkdir(parents=True)
        (self.env / "theirs").write_text("x")
        r = self.install()
        self.assertEqual(r.returncode, 4)
        self.assertIn("was not made by this installer", r.stderr)
        r = self.run_sh("uninstall.sh", "--yes")
        self.assertIn("Left alone", r.stdout)
        self.assertEqual((self.env / "theirs").read_text(), "x")

    def test_unsuitable_pythons_and_macs(self):
        fake = self.dir / "bin"
        fake.mkdir()
        for name, body in (("old", "exec /usr/bin/python3 \"$@\""), ("none", "exit 1")):
            (fake / name).write_text(f"#!/bin/sh\n{body}\n")
            (fake / name).chmod(0o755)
        r = self.run_sh("install.sh", "--python", fake / "none")
        self.assertEqual((r.returncode, "not a Python that starts" in r.stderr), (3, True), r.stderr)
        r = self.run_sh("install.sh", "--python", self.dir / "nowhere")
        self.assertEqual((r.returncode, "is not a program" in r.stderr), (3, True), r.stderr)
        for tool, answer, words in (("uname", 'case "$1" in -s) echo Linux;; *) echo x86_64;; esac', "this is Linux"),
                                    ("uname", 'case "$1" in -s) echo Darwin;; *) echo x86_64;; esac', "runs as x86_64")):
            (fake / tool).write_text(f"#!/bin/sh\n{answer}\n")
            (fake / tool).chmod(0o755)
            r = self.run_sh("install.sh", "--python", sys.executable, path=f"{fake}:/usr/bin:/bin:/usr/sbin:/sbin")
            self.assertEqual((r.returncode, words in r.stderr), (3, True), r.stderr)
        self.assertEqual(os.listdir(self.home), [])

    def test_nothing_from_the_callers_python_settings_gets_in(self):
        bad = self.dir / "bad"
        (bad / "build123d").mkdir(parents=True)
        (bad / "build123d" / "__init__.py").write_text("raise SystemExit('the wrong one')")
        (bad / "pip.conf").write_text("[global]\nindex-url = https://example.invalid/simple\n")
        r = self.install(PYTHONPATH=str(bad), PIP_CONFIG_FILE=str(bad / "pip.conf"), PIP_INDEX_URL="https://example.invalid/", PIP_TARGET=str(bad))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_usage(self):
        for s in ("install.sh", "uninstall.sh"):
            self.assertEqual(self.run_sh(s, "--nonsense").returncode, 2)
            r = self.run_sh(s, "--help")
            self.assertEqual((r.returncode, "Exit:" in r.stdout, "# ----" in r.stdout), (0, True, False))


class InstallCore(Install):
    PRODUCT = "core"

    def finished(self):
        self.assertEqual((self.prefix / "env.sh").read_text(), f'export MCCORE_PYTHON="{self.python}"\n')


if __name__ == "__main__":
    unittest.main()
