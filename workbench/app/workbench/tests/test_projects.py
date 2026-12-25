"""Tests for workbench/server/projects.py (phase11/SPEC.md 3.6). Lane E.

    bin/py -m unittest discover -s workbench/tests -p 'test_projects.py'      (from the repository root)
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest

from workbench.server import projects

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPEC_KEYS = {"path", "name", "inputs", "parts", "requirements", "procedures", "tolerances", "raw_errors"}


class ExampleProjectsTest(unittest.TestCase):

    def test_quickstart(self):
        p = os.path.join(ROOT, "examples/quickstart/quickstart.toml")
        s = projects.summarize(p)
        self.assertLessEqual(SPEC_KEYS, set(s))
        self.assertEqual(s["raw_errors"], [])
        self.assertEqual(s["path"], p)
        self.assertEqual(s["name"], "MotionCheck quick example: lid and card")
        self.assertEqual(s["inputs"], [{"role": "a", "file": os.path.join(ROOT, "examples/quickstart/quickstart.step"),
                                        "declared": "quickstart.step", "exists": True}])
        self.assertEqual([(x["alias"], x["input"], x["select"]) for x in s["parts"]],
                         [("base", "a", ["base"]), ("lid", "a", ["lid"]), ("card", "a", ["card"])])
        self.assertEqual(s["requirements"], [])
        self.assertEqual(s["tolerances"], [])
        self.assertEqual([(p["id"], [(o["id"], o["kind"], o["state"]) for o in p["operations"]])
                          for p in s["procedures"]],
                         [("demo", [("lift_lid", "lift_off", "assembled"), ("insert_card", "move", "assembled")])])
        with open(p, "rb") as fh:
            self.assertEqual(s["sha256"], hashlib.sha256(fh.read()).hexdigest())

    def test_phase10_enclosure(self):
        s = projects.summarize(os.path.join(ROOT, "examples/phase10/enclosure/enclosure.toml"))
        self.assertEqual(s["raw_errors"], [])
        self.assertTrue(s["inputs"][0]["exists"])
        self.assertTrue(s["inputs"][0]["file"].endswith("examples/phase10/enclosure/enclosure_source.step"))
        self.assertEqual([(o["id"], o["kind"], o["state"]) for o in s["procedures"][0]["operations"]],
                         [("swing_door", "swing", "closed"), ("reach_earth_screw", "tool_approach", "door_open")])
        self.assertEqual(s["groups"], [{"name": "frame", "members": ["enclosure", "hinge_pin"]}])
        self.assertEqual([st["id"] for st in s["states"]], ["closed", "door_open"])
        self.assertIn("door", [x["alias"] for x in s["parts"]])

class BrokenProjectsTest(unittest.TestCase):

    def write(self, td, text, name="p.toml"):
        p = os.path.join(td, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def test_invalid_toml_goes_to_raw_errors(self):
        with tempfile.TemporaryDirectory() as td:
            s = projects.summarize(self.write(td, "[project\nname = 'x'\n"))
            self.assertEqual(len(s["raw_errors"]), 1)
            self.assertIn("not valid TOML", s["raw_errors"][0])
            self.assertEqual((s["inputs"], s["parts"], s["requirements"], s["procedures"]), ([], [], [], []))

    def test_wrong_shapes_and_missing_inputs_never_raise(self):
        with tempfile.TemporaryDirectory() as td:
            text = ('requirement = "not an array"\n'
                    '[project]\nname = "odd"\nunits = "mm"\n[inputs]\na = "missing.step"\nb = 3\n'
                    '[parts]\nx = "not a table"\ny = { input = "a", select = "y" }\n'
                    '[[procedure]]\nid = "p"\noperation = "nope"\n')
            s = projects.summarize(self.write(td, text))
            self.assertEqual(s["name"], "odd")
            ins = {x["role"]: x for x in s["inputs"]}
            self.assertEqual(ins["a"]["file"], os.path.join(td, "missing.step"))
            self.assertFalse(ins["a"]["exists"])
            self.assertFalse(ins["b"]["exists"])
            self.assertEqual([(x["alias"], x["select"]) for x in s["parts"]], [("x", []), ("y", ["y"])])
            joined = "\n".join(s["raw_errors"])
            for frag in ("[inputs] b", "[parts] x", "[[requirement]]", "[[procedure.operation]]"):
                self.assertIn(frag, joined)
            self.assertEqual(s["procedures"], [{"id": "p", "operations": []}])

    def test_home_relative_input(self):
        home = os.path.expanduser("~")
        with tempfile.TemporaryDirectory() as td:
            s = projects.summarize(self.write(td, '[project]\nname = "h"\nunits = "mm"\n[inputs]\na = "~/x.step"\n'))
            self.assertEqual(s["inputs"][0]["file"], os.path.join(home, "x.step"))

    def test_not_utf8_goes_to_raw_errors(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "bad.toml")
            with open(p, "wb") as fh:
                fh.write(b"\xff\xfe name = 1")
            s = projects.summarize(p)
            self.assertTrue(s["raw_errors"])

    def test_unreadable_path_raises(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(OSError):
                projects.summarize(os.path.join(td, "missing.toml"))
            with self.assertRaises(OSError):
                projects.summarize(td)                      # a folder is not a file


if __name__ == "__main__":
    unittest.main(argv=sys.argv)
