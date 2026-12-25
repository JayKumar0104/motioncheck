"""Phase 19: what replay compares, read again by somebody who did not write it.

(1) The name of a project stands in the first line of the checker's summary. A name that holds the words of one of the checker's commands
was taken for such a command with another folder: a clean result disagreed. The rule for the lines
of a summary was "not after `basis: `"; it is now the one line that the checker makes for a command. (2) A whole number of more than 300
digits was refused as one that no double holds; 2**1023 (308 digits) is held. (3) Signed zeros, absent keys and keys that are written
twice, at every place where a record can hold them.

Run as tests/test_phase18_replay.py."""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_phase18_replay as R  # noqa: E402

PIN = "`motioncheck project pin /plan/mccore-x/project.toml`"
REBIND = "candidate rebind: motioncheck project rebind /plan/mccore-x/project.toml car --to x"


class Names19(unittest.TestCase):
    """Two parts, one of them the second solid of a component (so that the checker writes its hints), in projects whose names look like
    these hints. (A label cannot: the loader puts `_` for its spaces and slashes.)"""

    @classmethod
    def setUpClass(cls):
        import os
        import shutil
        import tempfile

        import build123d as bd
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p19-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        R.install()
        two = bd.Compound([R.box(3.0), R.box(3.0, 5.0)])
        two.label = "two"
        sha = R.step(cls.d / "a.step", [R.box(label="car"), two])
        cls.recs = []
        for k, name in enumerate((PIN, REBIND, "  " + REBIND + ' --reason "TEXT" --confirm')):
            p = cls.d / f"p{k}.core.toml"
            p.write_text(f'schema = "motioncheck.core/1"\n[project]\nname = {R.text(name)}\nunits = "mm"\n[inputs.a]\nfile = "a.step"\nsha256 = "{sha}"\n' + "".join(
                f'[parts.{a}]\ninput = "a"\nselect = {R.text(s)}\nconfirmed_by = "test"\n' for a, s in (("car", "car"), ("two", "two"), ("other", "two#1"))) +
                f'[[clearance]]\nid = "gap"\nparts = ["car"]\nagainst = ["two", "other"]\nmin_clearance_mm = 0.2\nband_mm = 0.005\nbasis = {R.text(PIN)}\n')
            r = R.Records18.cli("check", p, "--quiet", "--json", cls.d / f"r{k}.json")
            assert r.returncode == 3, r.stdout[-600:] + r.stderr[-600:]                   # the checker does not find "two#1": undecided
            cls.recs.append(cls.d / f"r{k}.json")

    def test_a_clean_result_agrees_whatever_it_is_called(self):
        for f in self.recs:
            rec = json.loads(f.read_text())["checker"]["result"]
            self.assertIn("motioncheck project", rec["summary"]["lines"][0])                                # the name is there ...
            self.assertTrue(any(x.lstrip().startswith("candidate rebind: ") for x in rec["summary"]["lines"][1:]))       # ... and a real command
            for more in ((), ("--recheck",)):
                r = R.Records18.cli("replay", f, *more)
                self.assertEqual(r.returncode, 0, (f.name, more, r.stdout[-700:], r.stderr[-300:]))

    def test_and_an_edited_one_does_not(self):
        j = json.loads(self.recs[0].read_text())
        lines = ("checker", "result", "summary", "lines")
        k = next(i for i, x in enumerate(j["checker"]["result"]["summary"]["lines"]) if x.lstrip().startswith("candidate rebind: "))
        real = j["checker"]["result"]["summary"]["lines"][k]
        folder = real.split("project rebind ", 1)[1].split("/project.toml", 1)[0].lstrip("'")
        for path, new, plain in (((*lines, 0), PIN.replace("/plan/", "/bad/") + ": INCONCLUSIVE (nominal INCONCLUSIVE)", 0),
                                 ((*lines, k), real.replace(folder, "/plan/mccore-x"), 1), ((*lines, k), real + " ", 0)):
            f = self.d / "edited.json"
            f.write_text(json.dumps(R.put(j, path, new)))
            self.assertEqual([R.Records18.cli("replay", f, *more).returncode for more in ((), ("--recheck",))], [plain, 1], new)


class Hints19(unittest.TestCase):
    def test_every_command_names_this_folder(self):
        """A hint with a second command for another folder is not of the form, however it stands beside the first (Phase 18 rule)."""
        from types import SimpleNamespace as N

        from mccore import record
        run, own, plan = N(folder="/tmp/mccore-aa"), "/tmp/mccore-aa/project.toml", "/plan/mccore-x/project.toml"
        pin, rebind = "`motioncheck project pin {}`", 'motioncheck project rebind {} two --to one --reason "TEXT" --confirm'
        for first in (f"record them with {pin.format(own)}.", rebind.format(own)):
            self.assertIsNotNone(record._hint(run, first))
            self.assertIsNotNone(record._hint(run, first + " " + pin.format(own)))
            for gap in ("", " ", "\n", " or ", "x"):
                for other in (pin.format(plan), rebind.format(plan), "motioncheck project pin '/plan/a b/project.toml'"):
                    self.assertIsNone(record._hint(run, first + gap + other), (first, gap, other))
                    self.assertTrue(record._names_a_folder("hint", first + gap + other))              # so it is reported as a wrong folder
        line = "  candidate rebind: " + rebind.format(own)
        self.assertIsNotNone(record._line(run, line))
        self.assertIsNone(record._line(run, line.replace("two", f"two; {rebind.format(plan)}")))


class Numbers19(unittest.TestCase):
    def setUp(self):
        R.install()

    def test_whole_numbers(self):
        """A double has 53 bits: 2**53 + 1 lies between two of them, 2**53 + 2 is one. The largest is (2**53 - 1) * 2**971, with 309 digits."""
        from mccore import replay
        for n in (0, 1, 2 ** 53, 2 ** 53 + 2, 2 ** 54 + 4, 10 ** 22, 2 ** 1000, 2 ** 1023, (2 ** 53 - 1) * 2 ** 971):
            for x in (n, -n) if n else (n,):
                self.assertEqual(replay._whole(str(x)), x)
        for text in ("-0", str(2 ** 53 + 1), str(-2 ** 53 - 1), str(2 ** 54 + 2), str(10 ** 23), str(2 ** 1023 + 1), str(2 ** 1024), "9" * 309, "9" * 5000):
            with self.assertRaises(replay._NotAsWritten, msg=text[:30]):
                replay._whole(text)

    def test_zeros(self):
        """JSON holds four: 0, -0 (refused), 0.0 and -0.0. Each is another value of a record; a duration is held to its form alone."""
        from mccore import record, replay
        for text, held in (("0", 0), ("0.0", 0.0), ("-0.0", -0.0), ("0e0", 0.0), ("0.000", 0.0)):
            x = json.loads(text, parse_float=replay._literal, parse_int=replay._whole)
            self.assertEqual((type(x), math.copysign(1, x)), (type(held), math.copysign(1, held)), text)
        for text in ("-0", "-0.00", "-0e0", "-0E5", "-0e99999999999999999999"):
            with self.assertRaises(replay._NotAsWritten, msg=text):
                json.loads(f"[{text}]", parse_float=replay._literal, parse_int=replay._whole)
        zeros = (0, 0.0, -0.0)
        for a in zeros:
            for b in zeros:
                run = [record.Run({"x": {"y": [v]}}, [], []) for v in (a, b)]
                self.assertEqual(bool(record.compare(*run).differ), not (type(a) is type(b) and str(a) == str(b)), (a, b))


class Everywhere19(unittest.TestCase):
    """At every place of a real record (test_phase18_replay.Records18): the sign of a zero, a key that is gone, null for a value, a key twice."""

    @classmethod
    def setUpClass(cls):
        R.Records18.setUpClass()
        cls.addClassCleanup(R.Records18.doClassCleanups)
        cls.r = R.Records18()

    def test_the_sign_of_every_zero(self):
        j, n = self.r.runs[0], 0
        for p, x in R.leaves(j):
            if isinstance(x, (int, float)) and not isinstance(x, bool) and x == 0:
                others = [v for v in (0, 0.0, -0.0) if repr(v) != repr(x)]
                for v in others:
                    n += 1
                    seen = self.r.differ(R.put(j, p, v))
                    self.assertEqual(R.name_of(p) in seen, R.excepted(R.name_of(p)) != "time", (R.name_of(p), x, v))
        self.assertGreater(n, 100)

    def test_a_key_that_is_gone_is_not_null(self):
        j, n = self.r.runs[0], 0
        for p, _x in list(R.leaves(j))[::7]:
            if isinstance(p[-1], str) and p[:2] != ("runtime", "native_loaded"):
                gone = R.put(j, p, None)
                if _x is not None:
                    self.assertIn(R.name_of(p), self.r.differ(gone))
                del R.at(gone, p)[p[-1]]
                self.assertTrue(self.r.differ(gone), R.name_of(p))
                n += 1
        self.assertGreater(n, 200)

    def test_a_key_twice(self):
        """Also when both say the same, and when one of them is spelled with an escape."""
        raw = json.dumps(self.r.runs[0])
        for key in ("seconds", "verdict", "distance_mm", "from_mm", "sha256"):
            k = raw.rindex(f'"{key}": ')
            for twin in (f'"{key}": 0, ', f'"\\u{ord(key[0]):04x}{key[1:]}": 0, '):
                f = self.r.d / "twice.json"
                f.write_text(raw[:k] + twin + raw[k:])
                r = self.r.cli("replay", f)
                self.assertEqual(r.returncode, 2, (twin, r.stdout[-300:]))
                self.assertIn(f"the key '{key}' appears twice", r.stderr)


if __name__ == "__main__":
    unittest.main()
