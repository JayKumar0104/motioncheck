"""Phase 19: a project in a folder with a very long path, and files with very long names: what works, what is refused, and with which sentence.

macOS allows 255 bytes for one name and 1023 for a whole path. A project's own files lie up to 100 bytes behind its folder (a result, its run record,
a report), its STEP files as far as their names reach. A path that has no room for them was an internal error (500, "OSError: [Errno 63]") after half
of the project had been made. (The name of a Unix socket has another limit, 103 bytes: test_phase16_runtime.py, Transport.)"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent)]
from workbench.tests import _custody17 as C                      # noqa: E402

CHECK = '''
[[requirement]]
id = "gap"
kind = "clearance"
parts = ["lid"]
against = ["card"]
min_clearance_mm = 1.0
basis = "test"
'''


class LongPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from workbench.tests import _hosts
        cls.srv = _hosts.handler_server(C.TOKEN)
        cls.addClassCleanup(cls.srv.server_close)
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="p19-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.step = cls.d / ("ä" * 120 + " part.step")                                           # 2 bytes each: a name of 250 bytes
        shutil.copyfile(C.QUICK, cls.step)

    def call(self, method, route, body=None):
        fx = C.Fixture.__new__(C.Fixture)
        fx.srv = self.srv
        st, _h, data = fx.wire(method, route, body)
        return st, json.loads(data)

    def folder(self, length):
        """A folder of exactly this many bytes, of which only the first parts exist."""
        p = self.d / f"at {length}"
        while len(str(p).encode()) < length:
            left = length - len(str(p).encode()) - 1
            p = p / ("n" * (left if left <= 200 else min(200, left - 2)))
        self.assertEqual(len(str(p).encode()), length)
        return p

    def new(self, folder, step=None, name="N" * 300):
        return self.call("POST", "/api/authoring/new", {"folder": str(folder), "name": name, "steps": [str(step or self.step)]})

    def test_the_longest_that_works_and_the_next(self):
        room = 1023 - len("/inputs/") - 255                                                       # (the name of a copy beside another one is cut to 255)
        st, r = self.new(self.folder(room))
        self.assertEqual(st, 200, r)
        self.assertEqual(Path(r["path"]).name, "n" * 48 + ".toml")                                # a long title gives a short file name
        self.assertTrue((Path(r["path"]).parent / "inputs" / self.step.name).is_file())
        folder = self.folder(room + 1)
        st, r = self.new(folder)
        self.assertEqual((st, r["error"]["code"]), (400, "path_too_long"), r)
        for said in ("too long", "1024 bytes", "macOS allows 1023", "Choose a folder with a shorter path", "a shorter name"):
            self.assertIn(said, r["error"]["message"])
        self.assertFalse((self.d / f"at {room + 1}").exists())                                    # nothing was made
        short = self.d / "s.step"
        shutil.copyfile(C.QUICK, short)
        self.assertEqual(self.new(self.folder(923), short)[0], 200)                               # 100 bytes for the project's own files
        self.assertEqual(self.new(self.folder(924), short)[1]["error"]["code"], "path_too_long")

    def test_a_second_file_of_the_same_long_name(self):
        """The copy beside it gets the start of its SHA-256 into its name, which would then have 259 bytes: it is cut."""
        st, r = self.new(self.d / "two")
        self.assertEqual(st, 200, r)
        other = self.d / "other" / self.step.name
        other.parent.mkdir()
        other.write_bytes(self.step.read_bytes() + b"\n")
        st, r2 = self.call("POST", "/api/authoring/apply", {"path": r["path"], "commit": True, "base_sha256": r["sha256"],
                                                            "action": {"op": "set_input", "role": "a", "path": str(other)}})
        self.assertEqual(st, 200, r2)
        names = sorted(p.name for p in (self.d / "two" / "inputs").iterdir())
        self.assertEqual(len(names), 2)
        new = next(n for n in names if n != self.step.name)
        self.assertLessEqual(len(new.encode()), 255)
        self.assertTrue(new.endswith(f".{C.sha(other)[:8]}.step") and new.startswith("ä" * 100), new)
        self.assertEqual(C.sha(self.d / "two" / "inputs" / new), C.sha(other))

    def test_a_check_a_page_and_a_claim(self):
        """At the longest path that is accepted, with the longest name: run, load, export."""
        st, r = self.new(self.folder(1023 - len("/inputs/") - 255 - 1))
        self.assertEqual(st, 200, r)
        p = Path(r["path"])
        p.write_text(p.read_text().replace("[parts]", '[parts]\nlid = { input = "a", select = "lid" }\ncard = { input = "a", select = "card" }') + CHECK)
        for _ in range(3):                                                                         # (a volume that came and went: again)
            st, j = self.call("POST", "/api/jobs", {"kind": "project_check", "project": str(p)})
            self.assertEqual(st, 200, j)
            while j["state"] in ("queued", "running"):
                time.sleep(0.05)
                j = self.call("GET", "/api/jobs/" + j["id"])[1]
            if j["verdict"] != "ERROR":
                break
        self.assertIn(j["verdict"], ("PASS", "FAIL"), j["error_reason"])
        st, e = self.call("POST", "/api/evidence/load", {"path": j["outputs"]["result"], "project": str(p)})
        self.assertEqual((st, e["claim"]["origin"]), (200, "run"), e)
        self.assertNotIn("input_changed", {x["code"] for x in e["claim"]["reasons"]})
        st, rep = self.call("POST", "/api/report/bundle", {"project": str(p), "result": j["outputs"]["result"], "historical": not e["claim"]["current"]})
        self.assertEqual(st, 200, rep)
        self.assertTrue(Path(rep["path"]).is_file())


if __name__ == "__main__":
    unittest.main()
