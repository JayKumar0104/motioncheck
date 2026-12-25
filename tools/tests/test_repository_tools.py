"""tools/scan_public.py, public_files.py and the builds: do they find what they are for? (standard library only)"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def tool(root, name, *args):
    r = subprocess.run([sys.executable, "-I", "-B", str(root / "tools" / name), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


class Scan(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mcscan-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def found(self, name, data, *args):
        d = self.dir / "tree"
        shutil.rmtree(d, ignore_errors=True)
        (d / name).parent.mkdir(parents=True)
        (d / name).write_bytes(data if isinstance(data, bytes) else data.encode())
        rc, text = tool(ROOT, "scan_public.py", d, *args)
        kinds = sorted({ln.split()[0] for ln in text.splitlines()[:-1]})
        self.assertEqual(rc, 1 if kinds else 0, text)
        return kinds

    def test_each_kind_is_found(self):
        user, at = "/Us" + "ers/ann", "@"
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0" * 13)
        for name, data, want in (
                ("a.md", f"see {user}/x", ["home-path"]), ("a.md", "C:" + "\\Users\\ann", ["home-path"]), ("a.sh", 'x="$HOME' + '/Documents/plan"', ["home-path"]),
                ("a.json", "/private" + "/var/folders/ab/cd/T/x", ["temp-path"]), ("a.json", "/private" + "/tmp/session-1/x", ["temp-path"]),
                ("a.txt", f"ann{at}company.io", ["email"]), ("a.txt", "-----BEGIN RSA PRIVATE" + " KEY-----", ["key"]), ("a.py", "t = 'gh" + "p_" + "a" * 36 + "'", ["key"]),
                ("a.png", png + chunk(b"tEXt", b"Author\0Ann"), ["image-data"]), ("a.png", png + chunk(b"eXIf", b"MM"), ["image-data"]),
                ("a.jpg", b"\xff\xd8\xff\xe1\x00\x08Exif\0\0", ["image-data"]), ("a.zip", b"PK\x03\x04", ["archive"]), ("a.bin", b"\x1f\x8b\x08", ["archive"]),
                ("x/.DS_Store", b"x", ["local-file"]), ("node_modules/a.js", "", ["local-file"]),
                ("a.md", "x\n" + "<" * 7 + " mine\ny\n", ["conflict"]),
                ("a.step", "HEADER;\nFILE_NAME('part','2026-01-01',('Ann Smith'),('Open CASCADE'),'','','');", ["step-author"]),
                ("a.step", "HEADER;\nFILE_NAME('/home" + "/ann/part','2026-01-01',('Author'),(''),'','','');", ["home-path", "step-author"])):
            self.assertEqual(self.found(name, data), want, (name, data))

    def test_what_is_no_finding(self):
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0" * 13) + chunk(b"IDAT", b"") + chunk(b"IEND", b"")
        for name, data in (("a.md", "someone@example.com, /Users/Shared/x, /usr/local/bin, ~/.motioncheck-core"), ("a.png", png), ("a.py", "x = a@b"),
                           ("a.step", "FILE_NAME('part','2026-01-01',('Author'),('Open CASCADE'),'','','');")):
            self.assertEqual(self.found(name, data), [], (name, data))

    def test_your_own_terms(self):
        (self.dir / "terms.txt").write_text("# private\n\\bzephyr\\b\n")
        self.assertEqual(self.found("a.md", "the Zephyr project", "--terms", self.dir / "terms.txt"), ["term"])
        self.assertEqual(self.found("zephyr/a.md", "", "--terms", self.dir / "terms.txt"), ["term"])
        self.assertEqual(self.found("a.md", "zephyrs", "--terms", self.dir / "terms.txt"), [])

    def test_links(self):
        d = self.dir / "links"
        d.mkdir()
        os.symlink("/etc/hosts", d / "x")
        self.assertEqual(tool(ROOT, "scan_public.py", d)[0], 1)

    def test_every_exception_of_the_repository_is_still_needed(self):
        rc, text = tool(ROOT, "scan_public.py")
        m = re.search(r"(\d+) findings, (\d+) of (\d+) accepted", text)
        self.assertEqual((rc, m[1], m[2]), (0, "0", m[3]), text[-2000:])


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mcfiles-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "tools").mkdir()
        shutil.copy(ROOT / "tools/public_files.py", self.dir / "tools")
        (self.dir / "a.txt").write_text("a")
        self.assertEqual(tool(self.dir, "public_files.py", "write")[0], 0)

    def test_clean(self):
        self.assertEqual(tool(self.dir, "public_files.py", "check")[0], 0)

    def test_every_difference_is_named(self):
        for change, undo, words in (
                (lambda: (self.dir / "b.txt").write_text(""), lambda: (self.dir / "b.txt").unlink(), "not listed: b.txt"),
                (lambda: (self.dir / "a.txt").rename(self.dir / "c"), lambda: (self.dir / "c").rename(self.dir / "a.txt"), "missing: a.txt"),
                (lambda: (self.dir / "a.txt").chmod(0o755), lambda: (self.dir / "a.txt").chmod(0o644), "mode: a.txt")):
            change()
            rc, text = tool(self.dir, "public_files.py", "check")
            self.assertEqual((rc, words in text), (1, True), text)
            undo()
            self.assertEqual(tool(self.dir, "public_files.py", "check")[0], 0)


class Builds(unittest.TestCase):
    def test_a_changed_module_or_checker_stops_the_build(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d).resolve()
            tree = d / "tree"
            shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
            f = tree / "workbench/modules/baseline/autoscan/autoscan/spatial.py"
            f.write_text(f.read_text() + "\n")
            rc, text = tool(tree, "build_workbench.py", d / "out")
            self.assertEqual((rc, "update_pins.py" in text), (1, True), text)
            self.assertEqual(tool(tree, "update_pins.py", "--check")[0], 1)
            self.assertEqual(tool(tree, "update_pins.py")[0], 0)
            self.assertEqual(tool(tree, "build_workbench.py", d / "out")[0], 0)
            g = tree / "core/vendor/motioncheck/engine.py"
            g.write_text(g.read_text() + "\n")
            rc, text = tool(tree, "update_pins.py")
            self.assertEqual((rc, "is not the pinned one" in text and "differs from core/vendor" in text), (1, True), text)
            rc, text = tool(tree, "build_all.py", d / "all")
            self.assertEqual((rc, (d / "all").exists()), (1, False), text)


if __name__ == "__main__":
    unittest.main()
