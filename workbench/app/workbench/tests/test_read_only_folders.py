"""<app home>/read_only_folders.txt: the folders that a user marks as read-only (workbench/server/workspace.py, ReadOnlyRoots).

    bin/py -m unittest workbench.tests.test_read_only_folders
"""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench.server import workspace as W


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="wb-ro-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = self.dir / "home" / W.READ_ONLY_FILE
        self.file.parent.mkdir()
        self.mine = self.dir / "Bench Project"
        self.mine.mkdir()
        self.roots = W.ReadOnlyRoots([(self.dir / "fixed", "a fixed folder")], self.file)
        p = mock.patch.object(W, "READ_ONLY_ROOTS", self.roots)
        p.start()
        self.addCleanup(p.stop)
        self.n = 0

    def write(self, data):
        self.file.write_bytes(data if isinstance(data, bytes) else data.encode())
        self.n += 1
        os.utime(self.file, ns=(time.time_ns(), time.time_ns() + self.n * 1_000_000))


class Reading(Base):
    def test_no_file_means_only_the_fixed_folders(self):
        self.assertEqual(list(self.roots), [(self.dir / "fixed", "a fixed folder")])
        self.assertEqual((self.roots.problems, self.roots.unreadable), ([], None))
        self.assertIsNone(W.read_only_reason(self.mine / "a.toml"))

    def test_folders_descriptions_comments_and_blank_lines(self):
        other = self.dir / "other"
        self.write(f"# my folders\n\n  {self.mine}  \n{other} | the released design\n")
        self.assertIn("a folder you marked as read-only", W.read_only_reason(self.mine / "sub" / "a.toml"))
        self.assertIn("the released design", W.read_only_reason(other / "a.toml"))         # it need not exist (a disk not mounted yet)
        self.assertIsNone(W.read_only_reason(self.dir / "elsewhere.toml"))
        self.assertIsNone(W.read_only_reason(str(self.mine) + " 2/a.toml"))                  # a name that only begins the same way
        self.assertEqual(self.roots.to_json(), {"file": str(self.file), "folders": 2, "problems": []})

    def test_the_file_is_read_again_when_it_changes(self):
        self.write(f"{self.mine}\n")
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))
        self.write("# nothing now\n")
        self.assertIsNone(W.read_only_reason(self.mine / "a.toml"))
        self.write(f"{self.mine} | back\n")
        self.assertIn("back", W.read_only_reason(self.mine / "a.toml"))
        self.file.unlink()
        self.assertIsNone(W.read_only_reason(self.mine / "a.toml"))

    def test_a_replaced_file_of_the_same_size_and_time_is_read_again(self):
        a, b = self.dir / "aaaa", self.dir / "bbbb"
        self.file.write_text(f"{a}\n")
        t = self.file.stat().st_mtime_ns
        self.assertIsNotNone(W.read_only_reason(a / "x"))
        new = self.file.with_suffix(".new")
        new.write_text(f"{b}\n")
        os.utime(new, ns=(t, t))
        os.replace(new, self.file)
        self.assertIsNotNone(W.read_only_reason(b / "x"))
        self.assertIsNone(W.read_only_reason(a / "x"))

    def test_home_is_the_account_and_the_environment(self):
        with mock.patch.object(W, "_HOMES", [Path("/real/home"), Path("/other/home")]):
            self.write("~/CAD\n")
            for h in ("/real/home", "/other/home"):
                self.assertIsNotNone(W.read_only_reason(f"{h}/CAD/a.step"), h)
        self.assertEqual(self.roots.to_json()["problems"], [])

    def test_a_bar_in_a_folder_name(self):
        odd = self.dir / "rev A | rev B"
        odd.mkdir()
        self.write(f"{odd} | both revisions\n")
        self.assertIn("both revisions", W.read_only_reason(odd / "a.toml"))
        self.write(f"{odd}\n")
        self.assertIsNotNone(W.read_only_reason(odd / "a.toml"))

    def test_byte_order_mark_and_windows_line_ends(self):
        self.write(b"\xef\xbb\xbf" + f"{self.mine}\r\n".encode())
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))
        self.assertEqual(self.roots.problems, [])


class NeverInSilence(Base):
    def test_a_line_that_is_no_folder_is_reported_and_the_others_count(self):
        self.write(f"Documents/CAD\n{self.mine}\n~someone/CAD\n")
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))
        problems = self.roots.problems
        self.assertEqual(len(problems), 2)
        self.assertIn("line 1", problems[0])
        self.assertIn("Documents/CAD", problems[0])
        self.assertIn("line 3", problems[1])
        self.assertEqual(self.roots.to_json()["problems"], problems)

    def test_a_file_that_is_no_text_stops_every_write(self):
        self.write(f"{self.mine}\n")
        self.write(b"\xff\xfe\x00/")
        for p in (self.mine / "a.toml", self.dir / "anywhere.toml", self.file.parent / "projects" / "x.toml"):
            self.assertIn("cannot be read", W.read_only_reason(p))
            self.assertIn(str(self.file), W.read_only_reason(p))
        self.assertTrue(any(str(r) == "/" for r, _w in self.roots))                            # every other user of the list stops, too
        self.assertEqual(len(self.roots.problems), 1)
        self.write(f"{self.mine}\n")
        self.assertIsNone(W.read_only_reason(self.dir / "anywhere.toml"))
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_file_without_permission_stops_every_write_until_it_can_be_read(self):
        self.write(f"{self.mine}\n")
        os.chmod(self.file, 0)
        self.assertIn("cannot be read", W.read_only_reason(self.dir / "anywhere.toml"))
        os.chmod(self.file, 0o600)                                     # only the permission changed
        self.assertIsNone(W.read_only_reason(self.dir / "anywhere.toml"))
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))

    def test_a_link_that_leads_nowhere_stops_every_write(self):
        self.file.symlink_to(self.dir / "not mounted" / "list.txt")
        self.assertIn("leads nowhere", W.read_only_reason(self.dir / "anywhere.toml"))
        (self.dir / "not mounted").mkdir()
        (self.dir / "not mounted" / "list.txt").write_text(f"{self.mine}\n")
        self.assertIsNone(W.read_only_reason(self.dir / "anywhere.toml"))
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))

    def test_a_folder_in_the_place_of_the_file_stops_every_write(self):
        self.file.mkdir()
        self.assertIn("cannot be read", W.read_only_reason(self.dir / "anywhere.toml"))


class SameFolder(Base):
    def test_links_and_other_spellings(self):
        self.write(f"{self.mine}\n")
        link = self.dir / "link"
        link.symlink_to(self.mine)
        self.assertIsNotNone(W.read_only_reason(link / "a.toml"))
        other = Path(str(self.mine).replace("Bench Project", "bench project"))
        if other.exists():                                                 # a volume that ignores upper and lower case
            self.assertIsNotNone(W.read_only_reason(other / "a.toml"))
        self.write(f"{link}\n")
        self.assertIsNotNone(W.read_only_reason(self.mine / "a.toml"))


class Environment(unittest.TestCase):
    def test_the_variable_is_kept_and_the_programs_folders_are_fixed(self):
        import subprocess
        import sys
        app = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            code = ("from workbench.server import workspace as W; import sys; print(all(W.read_only_reason(p) for p in sys.argv[1:]), "
                    "W.read_only_reason('/nonexistent/x'), W.READ_ONLY_ROOTS.path)")
            r = subprocess.run([sys.executable, "-B", "-c", code, f"{d}/one/x", f"{d}/two/x", str(app / "examples" / "x"), str(app / "motioncheck" / "x")],
                               env={**os.environ, "MC_READONLY_ROOTS": f"{d}/one{os.pathsep}{d}/two", "MOTIONCHECK_APP_HOME": f"{d}/apphome",
                                    "PYTHONPATH": str(app)}, capture_output=True, text=True)
            self.assertEqual(r.stdout.split(), ["True", "None", f"{d}/apphome/read_only_folders.txt"], r.stderr)


if __name__ == "__main__":
    unittest.main()
