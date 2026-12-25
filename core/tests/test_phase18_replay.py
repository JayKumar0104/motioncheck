"""Phase 18 (D23, Core P2 and the replayed pose): two records are compared as wholes, and the pose that is measured again is held
against its stroke by itself.

D23 changed `line /plan/mccore-assembly/channel` to `line /bad/mccore-assembly/channel` in the checker's record, and `replay
--recheck` agreed: a pattern took everything that looks like a temporary folder out of every text. The table PLACES below is written
by hand, from what a run has of its own, and not read from the product: a new exception has to be entered here too. Fixtures are
boxes; expected poses follow from exact decimals.

Run with the qualified interpreter (development mode, as tests/test_core.py):
  MCCORE_PYTHON=<python> MCCORE_CHECKER_ROOT=<core>/vendor <python> -B -m unittest tests/test_phase18_replay.py"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from decimal import Decimal as D, localcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("MCCORE_TEST_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT))
MCCORE = ROOT / "bin" / "mccore"
IN, OUT, NOT = "inside", "outside", "cannot be distinguished"

I = r"\[\d+\]"                                                                                                   # noqa: E741
OP = rf"checker\.result\.procedures{I}\.operations{I}\.requirement"
REQ = rf"(checker\.result\.requirements{I}|{OP})"
PLACES = {
    "time": [r"seconds", r"checker\.result\.seconds", REQ + rf"(\.sections{I})?\.seconds", OP + rf"\.result(\.pairs{I})?\.seconds",
             r"checker\.exact\.[a-z][a-z0-9_]*\.probe_seconds"],
    "date": [r"created_at"], "nonce": [r"nonce"],
    "folder": [r"checker\.result\.(project|lock)\.file", rf"checker\.result\.inputs{I}\.file",
               REQ + rf"(\.record\.frame|\.witnesses{I})\.inputs{I}\.file", OP + r"\.result\.(rule|assembly)\.file",
               OP + rf"\.result\.assembly\.(placement_cross_check\.)?files{I}\.file",
               OP + rf"\.result\.selection\.moving{I}\.file", rf"checker\.result\.parts{I}\.next_step", r"checker\.project_text"],
    "digest": [r"checker\.result\.project\.sha256", OP + r"\.result\.rule\.sha256", r"witnesses\.digest"]}
# hints that can have a command for the project file, and mostly have none: then they are compared like all others
HINTS = [REQ + rf"\.reasons{I}\.(next_step|candidate_rebind\.command)", REQ + rf"\.record\.dependencies{I}\.candidate_rebind\.command",
         REQ + rf"\.record\.gate\.blocking{I}\.(next_step|candidate_rebind\.command)", rf"({REQ}|checker\.result)\.summary\.lines{I}"]


def excepted(place):
    return next((rule for rule, pats in PLACES.items() if any(re.fullmatch(p, place) for p in pats)), None)


def install():
    if not (ROOT / "MANIFEST.json").exists():
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
    from mccore import bootstrap
    return bootstrap.install()


def box(x=0.0, y=0.0, z=0.0, label=None):
    import build123d as bd
    s = bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z))).wrapped)
    s.label = label
    return s


def step(path, solids):
    import build123d as bd
    assert bd.export_step(bd.Compound(label="scene", children=solids), str(path), timestamp="2026-12-23T00:00:00")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(s):
    return json.dumps(s, ensure_ascii=False)


def move(name, mover, u, lo, hi, obstacle, F=0.2, basis="test", excluded=()):
    skip = "excluded = { " + ", ".join(f'{k} = "elsewhere"' for k in excluded) + " }\n" if excluded else ""
    return (f'[[move]]\nid = "{name}"\nmoving = "{mover}"\ndirection = {u}\nfrom_mm = {lo}\nto_mm = {hi}\nmin_clearance_mm = {F}\n'
            f'band_mm = 0.005\nobstacles = ["{obstacle}"]\n{skip}basis = {text(basis)}\n')


def leaves(x, path=()):
    if isinstance(x, (dict, list)) and x:
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            yield from leaves(v, (*path, k))
    else:
        yield path, x


def at(j, path):
    for k in path[:-1]:
        j = j[k]
    return j


def put(j, path, value):
    j = copy.deepcopy(j)
    at(j, path)[path[-1]] = value
    return j


def name_of(path):
    return "".join(f"[{k}]" if isinstance(k, int) else f".{k}" for k in path).lstrip(".")


class Records18(unittest.TestCase):
    """One problem with names and notes that look like temporary folders, two STEP files, a group, a static check and two moves:
    checked twice through the command line, in different temporary folders. One of them is named to mislead as well."""
    inputs = []

    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p18-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.build = install()
        like = "/var/folders/x/T/mccore-ab12cd34/project.toml"
        files = {"a": ("Base.STEP", [box(label="car"), box(0, 5, label="arm")]), "b": ("arm é.stp", [box(1.7123588, label="stop")])}
        cls.toml = cls.d / "Plan é.core.toml"
        head = ['schema = "motioncheck.core/1"', "[project]", f'name = {text("line /plan/mccore-assembly/channel, " + like)}', 'units = "mm"']
        for r, (n, solids) in files.items():
            head += [f"[inputs.{r}]", f'file = "{n}"', f'sha256 = "{step(cls.d / n, solids)}"']
        for p, r in (("car", "a"), ("arm", "a"), ("stop", "b")):
            head += [f"[parts.{p}]", f'input = "{r}"', f'select = "{p}"', f'confirmed_by = {text("drawing " + like)}']
        head += ["[groups.sled]", 'members = ["car", "arm"]', 'confirmed_by = "one frame, /plan/mccore-frame/a"', "[[clearance]]",
                 'id = "rest"', 'parts = ["car"]', 'against = ["stop"]', "min_clearance_mm = 0.2", "band_mm = 0.005",
                 f'basis = {text("gap `" + like + "`")}', ""]
        cls.toml.write_text("\n".join(head) +
                            move("early", "sled", [1, 0, 0], -0.3000000006, 0.0, "stop", basis="drawing /plan/mccore-track/axis\nsecond line") +
                            move("late", "sled", [1, 0, 0], 0.0, 0.6, "stop", basis="größer / smaller"))
        cls.runs = []
        for k, tmp in enumerate(("one", "mccore-old/plan/mccore-x1/two + \"2\"")):
            (cls.d / tmp).mkdir(parents=True)
            r = cls.cli("check", cls.toml, "--quiet", "--json", cls.d / f"r{k}.json", tmp=cls.d / tmp)
            assert r.returncode == 1, r.stdout[-600:] + r.stderr[-600:]                      # late: 0.1123588 mm is below the line
            cls.runs.append(json.loads((cls.d / f"r{k}.json").read_text()))
        cls.folder = os.path.dirname(cls.runs[0]["checker"]["result"]["project"]["file"])

    @classmethod
    def cli(cls, *args, tmp=None):
        env = {**os.environ, **({"TMPDIR": str(tmp)} if tmp else {})}
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=env, timeout=1800)

    def compared(self, j, with_=None):
        """The comparison itself, of a record with the second run."""
        from mccore import engine, record, schema
        if not self.inputs:
            self.inputs.extend(schema.parse(str(self.toml)).inputs)
        inputs = self.inputs
        run = [record.Run(x, [i.role for i in inputs], [engine.copy_name(i) for i in inputs]) for x in (j, with_ or self.runs[1])]
        return record.compare(*run), run

    def differ(self, j):
        return [name_of(p) for p, _a, _b in self.compared(j)[0].differ]

    def assertPlace(self, p, seen):
        """The edited place is among those that differ. The folder of a record is read from one place: where that names another folder, all
        the others that name the first one differ."""
        if name_of(p) == "checker.result.project.file":
            self.assertGreater(len(seen), 15)
        else:
            self.assertIn(name_of(p), seen)

    def replayed(self, j, *args, tmp=None):
        p = self.d / "edited.json"
        p.write_text(json.dumps(j))
        rep = self.d / "edited.replay.json"
        rep.unlink(missing_ok=True)
        r = self.cli("replay", p, "--json", rep, *args, tmp=tmp)
        return r, json.loads(rep.read_text()) if rep.exists() else None

    def moved(self, to, places=None, digests=True):
        """The first record as a run in the folder `to` would have written it (or only some places of it)."""
        from mccore import engine
        j, old = copy.deepcopy(self.runs[0]), self.runs[0]
        for p, x in leaves(old):
            if excepted(name_of(p)) == "folder" and (places is None or p in places):
                a, b = (text(self.folder)[1:-1], text(to)[1:-1]) if p[-1] == "project_text" else (self.folder, to)
                self.assertIn(a + "/", x, p)
                at(j, p)[p[-1]] = x.replace(a + "/", b + "/")
        if digests:
            was, now = (hashlib.sha256(r["checker"]["project_text"].encode("utf-8", "surrogatepass")).hexdigest() for r in (old, j))
            for p, x in leaves(old):
                if x == was:
                    at(j, p)[p[-1]] = now
            j["witnesses"]["digest"] = engine.witness_digest(j["checker"]["result"])
        return j

    def test_unchanged_and_what_the_report_says(self):
        """The same problem in two folders agrees; identity, numbers and exceptions are counted apart and together are all values."""
        j = self.runs[0]
        turned = json.loads(json.dumps(j), object_pairs_hook=lambda kv: dict(reversed(kv)))                   # the order of keys is no content
        r, rep = self.replayed(turned, "--recheck", tmp=self.d / "mccore-old/plan/mccore-x1/two + \"2\"")
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-500:])
        c = rep["recheck"]["comparison"]
        self.assertEqual((c["identity"]["differ"], c["numbers"]["differ"], rep["recheck"]["problems"]), (0, 0, []))
        one_sided = [p for p in c["excepted"]["places"] if p["rule"] == "library"]
        values = [p for p, _x in leaves(j)]
        self.assertGreaterEqual(c["identity"]["compared"] + c["numbers"]["compared"] + c["excepted"]["count"], len(values) - 2 * len(one_sided))
        if not one_sided:
            self.assertEqual(c["identity"]["compared"] + c["numbers"]["compared"] + c["excepted"]["count"], len(values))
        self.assertEqual(c["excepted"]["count"], len(c["excepted"]["places"]))
        self.assertEqual({p["place"] for p in c["excepted"]["places"] if p["rule"] != "library"},
                         {name_of(p) for p in values if excepted(name_of(p))})
        self.assertEqual(set(c["excepted"]["rules"]), {p["rule"] for p in c["excepted"]["places"]})
        self.assertEqual(c["run_folder"]["recorded"], self.folder)
        self.assertNotEqual(c["run_folder"]["rerun"], self.folder)
        self.assertEqual(rep["provenance"]["run_folder"], self.folder)
        for said in (f": {c['identity']['compared']} compared, 0 differ", f"numbers: {c['numbers']['compared']} compared, 0 differ",
                     f"{c['excepted']['count']} values, not compared", "checker.result.procedures[*].operations[*].requirement.result.pairs[*].seconds",
                     "project text: checker.project_text"):
            self.assertIn(said, r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("agree"))                               # the verdict is the last word (run_examples.py)

    def test_the_counterexamples_of_the_review(self):
        """Texts of the design that look like temporary folders, one changed at a time: a difference, at its place."""
        j, seen = self.runs[0], 0
        for p, x in leaves(j["checker"]["result"]):
            p = ("checker", "result", *p)
            if isinstance(x, str) and excepted(name_of(p)) is None and "/mccore-" in x:
                for a, b in (("/plan/mccore-", "/bad/mccore-"), ("/T/mccore-ab12cd34/", "/T/mccore-ab12cd35/"), ("/x/", "/y/")):
                    if a in x:
                        seen += 1
                        self.assertEqual(self.differ(put(j, p, x.replace(a, b, 1))), [name_of(p)])
        self.assertGreater(seen, 25)
        e = put(j, ("checker", "result", "project", "name"), j["checker"]["result"]["project"]["name"].replace("/plan/", "/bad/"))
        r, rep = self.replayed(e, "--recheck")
        self.assertEqual((r.returncode, rep["recheck"]["status"]), (1, "disagree"))
        self.assertIn("disagree: re-run: checker.result.project.name is ", r.stdout)
        self.assertIn("compared, 1 differ", r.stdout)
        r, rep = self.replayed(e)                                                 # plain replay does not compare it, and says so
        self.assertEqual((r.returncode, rep["recheck"]["status"]), (0, "not run"))
        self.assertIn("not measured again and not compared: only --recheck compares all of it", r.stdout)

    def test_every_value_counts(self):
        """Every text is edited in each of ten ways, every other value in each of three: every edit is seen, at its own place. The
        places that may differ are edited one at a time, and so is a sample of the others; the rest of one way at once."""
        j, folder = self.runs[0], self.folder
        ways = [lambda s: "/plan/mccore-assembly/" + s, lambda s: s + "/bad/mccore-track/axis", lambda s: folder + "/" + s,
                lambda s: s + "\u0301", lambda s: " " + s, lambda s: s + " ", lambda s: s.swapcase() if s.swapcase() != s else s + "x",
                lambda s: s + s if s else "xx", lambda s: s.replace("/", "/bad/", 1) if "/" in s else s + "/",
                lambda s: s.replace("mccore-", "mccore-x", 1) if "mccore-" in s else s[:-1] or "-"]
        numbers = [str, lambda x: math.nextafter(x, math.inf), lambda x: float(x) if isinstance(x, int) else -x - 1e-9]

        def edited(way, x):
            if isinstance(x, str):
                return ways[way](x)
            return numbers[way % 3](x) if isinstance(x, (int, float)) and not isinstance(x, bool) else [not x, "", 0][way % 3]
        rnd, ran = random.Random(18), 0
        for way in range(10):
            e, places = copy.deepcopy(j), set()
            for p, x in leaves(j):
                if excepted(name_of(p)) is None:
                    at(e, p)[p[-1]] = edited(way, x)
                    places.add(name_of(p))
                elif isinstance(x, str) or way % 3 == 0:                                   # a time that is a text
                    self.assertPlace(p, self.differ(put(j, p, edited(way, x))))
                    ran += 1
            self.assertEqual({q for q in self.differ(e) if excepted(q) is None}, places, way)
            ran += len(places)
            for p, x in rnd.sample([(p, x) for p, x in leaves(j) if excepted(name_of(p)) is None], 12):
                self.assertEqual(self.differ(put(j, p, edited(way, x))), [name_of(p)] + (
                    ["witnesses.digest"] if ".witnesses[" in name_of(p) else []), way)
        self.assertGreater(ran, 20000)

    def test_fields_and_lists(self):
        """A field more, less or renamed, and a list that is longer, shorter or in another order, at every tenth place."""
        j = copy.deepcopy(self.runs[0])

        def nodes(x):
            if isinstance(x, (dict, list)):
                yield x
                for v in x.values() if isinstance(x, dict) else x:
                    yield from nodes(v)
        for n, x in enumerate(list(nodes(j["checker"]))):
            if n % 10:
                continue
            keep = copy.copy(x)
            if isinstance(x, dict):
                edits = [{**keep, "seconds2": 1.0}, {**keep, "note": None}, {**keep, "mccore-x": {}}] + (
                    [dict(list(keep.items())[1:]), {k + ("x" if i == 0 else ""): v for i, (k, v) in enumerate(keep.items())}] if keep else [])
            else:
                edits = [keep + [None], keep[:-1], keep[::-1]]
            for v in edits:
                if v == keep:
                    continue
                x.clear()
                (x.update if isinstance(x, dict) else x.extend)(v)
                self.assertTrue(self.differ(j), (keep, v))
                x.clear()
                (x.update if isinstance(x, dict) else x.extend)(keep)
        self.assertEqual(self.differ(j), [])
        half = put(self.moved("/a/mccore-\ud800"), ("checker", "result", "\ud800"), "\ud800")                 # half a character: seen, and it can be printed
        r, _rep = self.replayed(half, "--recheck")
        self.assertEqual(r.returncode, 1, r.stdout[-400:] + r.stderr[-400:])
        self.assertIn(r"\ud800", r.stdout)

    def test_the_folder_is_known_and_no_wildcard(self):
        j = self.runs[0]
        places = [p for p, _x in leaves(j) if excepted(name_of(p)) == "folder"]
        self.assertGreater(len(places), 15)
        for to in ("/elsewhere/mccore-another", "/var/t \"q\" \\ é/mccore-old/mccore-x_1"):                       # what a run there writes
            self.assertEqual(self.differ(self.moved(to)), [], to)
            self.assertTrue(self.differ(self.moved(to, digests=False)), to)
            for p in places:
                self.assertPlace(p, self.differ(self.moved(to, {p})))
                self.assertTrue(self.differ(self.moved(to, set(places) - {p})))
        for to in ("", "/", "/plan", os.path.dirname(self.folder), "mccore-abc", "x/mccore-abc", "/a/../b/mccore-abc", "/a//mccore-abc",
                   self.folder + "/", self.folder + "/sub", "/a/mccore-"):
            self.assertTrue(set(map(name_of, places)) <= set(self.differ(self.moved(to))), to)
        # one record with parts of the other run's
        other = self.runs[1]
        for f in (("checker", "project_text"), ("checker", "result"), ("witnesses",), ("checker", "result", "inputs"),
                  ("checker", "result", "project", "sha256")):
            e = put(j, f, copy.deepcopy(at(other, f)[f[-1]]))
            self.assertTrue(self.differ(e), f)
        # plain replay holds the places against each other too; the digest of the witnesses is made to fit, as a careful forger would
        for f, said in (({("checker", "project_text")}, "checker.project_text is not the project"),
                        ({("checker", "result", "lock", "file")}, "do not fit the one folder of the recorded run"),
                        ({("checker", "result", "project", "file")}, "do not fit the one folder of the recorded run")):
            r, _rep = self.replayed(self.moved("/elsewhere/mccore-another", f))
            self.assertEqual(r.returncode, 1, r.stdout[-600:])
            self.assertIn(said, r.stdout)
        r, _rep = self.replayed(put(j, ("checker", "project_text"), j["checker"]["project_text"].replace("/plan/mccore-", "/bad/mccore-", 1)))
        self.assertEqual(r.returncode, 1, r.stdout[-600:])
        self.assertIn("checker.project_text is not the project", r.stdout)

    def test_what_every_run_has_of_its_own(self):
        j = self.runs[0]
        e = copy.deepcopy(j)
        for p, _x in list(leaves(e)):
            if excepted(name_of(p)) == "time":
                at(e, p)[p[-1]] = 18
        e.update(created_at="2026-01-02T03:04:05+00:00", nonce="0" * 32)
        self.assertEqual(self.differ(e), [])
        for f, wrong in (("created_at", ("2026-01-02", "2026-02-30T00:00:00+00:00", "2026-01-02T03:04:05+02:00", " 2026-01-02T03:04:05+00:00", 5, None)),
                         ("nonce", ("0" * 31, "G" * 32, "A" * 32, 0)), ("seconds", (-1, True, "1", None, [1]))):
            for v in wrong:
                self.assertEqual(self.differ({**e, f: v}), [f], v)
        libs = j["runtime"]["native_loaded"]
        some = next(k for k in libs if k.split(".")[0] not in ("OCP", "numpy"))
        alone = put(j, ("runtime", "native_loaded", "another"), {"file": "another.so", "sha256": "0" * 64})
        self.assertEqual(self.differ(alone), [])                                                        # what else the process had loaded
        for key, v in ((some, {**libs[some], "sha256": "0" * 64}), ("OCP.other", libs["OCP.OCP"]), ("another", "/plan/mccore-x/y"),
                       ("another", {"file": "x.so", "sha256": "0"}), ("another", {**libs[some], "note": 1}),
                       *(("another", {"file": f, "sha256": h}) for f, h in (("", "0" * 64), ("x.so", None), ("/plan/x.so", "0" * 64), ("a note", "0" * 64),
                                                                            (".so", "0" * 64), (None, "0" * 64), ("x.so", "0" * 63), ("x.so", "A" * 64)))):
            self.assertTrue(self.differ(put(j, ("runtime", "native_loaded", key), v)), (key, v))
        for k in ("python", "machine"):
            self.assertEqual(self.differ(put(j, ("runtime", "observed", k), "3.13.0")), [f"runtime.observed.{k}"])

    def test_a_number_that_no_double_holds_as_written(self):
        """0.100000000000000009 reads as the same double as 0.1, and -1e-999 as -0.0: such a record was compared as if it said the other
        number, and agreed. It is refused before anything is read from it, with --recheck and without."""
        from mccore import replay
        raw = json.dumps(self.runs[0])
        k = next(m for m in re.finditer(r"(?<=[\[ ])0\.\d+(?=[,\]}])", raw))
        for new in (k[0] + "0" * 18 + "9", "-1e-999", "1e-999", "0.1000000000000000055511151231257827", "-0.00", "4.9e-324", "9007199254740993.0", "-0", "9007199254740993", "9" * 350):
            p = self.d / "written.json"
            p.write_text(raw[:k.start()] + new + raw[k.end():])
            for more in ((), ("--recheck",)):
                r = self.cli("replay", p, *more)
                self.assertEqual(r.returncode, 2, (new, more, r.stdout[-300:]))
                self.assertIn("no double holds as it is written", r.stderr)
        for same in ("0.1", "0.10", "1e-1", "-0.0", "5e-324", "1.7976931348623157e+308", "1e22", "123456789012345.6", "0.0", "0e9999999999999999999999999"):
            self.assertEqual(replay._literal(same), float(same))                                        # another spelling of the same number
        for n in (0, 7, -7, 2 ** 53, -2 ** 53, 10 ** 22):
            self.assertEqual(replay._whole(json.dumps(n)), n)
        rnd = random.Random(18)
        for _ in range(20000):
            x = struct.unpack("<d", rnd.randbytes(8))[0]
            if math.isfinite(x):
                self.assertEqual(replay._literal(json.dumps(x)), x)                                     # whatever `check` can write is read

    def test_the_input_file_in_another_spelling(self):
        """macOS opens `PLAN E.CORE.TOML` for `Plan e.core.toml`: the record names the file as its folder does, so another spelling is seen."""
        name = str(self.toml)
        others = [os.path.join(self.d, self.toml.name.upper()), name.replace("é", "e\u0301")]
        for other in others:
            if not os.path.exists(other):
                continue                                                                          # a volume that tells them apart
            r, _rep = self.replayed(put(self.runs[0], ("input", "file"), other), "--recheck")
            self.assertEqual(r.returncode, 1, (other, r.stdout[-500:], r.stderr[-300:]))
            from mccore import schema
            self.assertEqual(schema.parse(other).path, name)

    def test_the_table_is_the_documented_one(self):
        from mccore import record
        doc = (ROOT / "docs" / "DATA_MODEL.md").read_text().split("## 3. Replay", 1)[1].split("## 4. ", 1)[0]
        rows = {m[1] for m in re.finditer(r"^\| ([a-z ]+) \| [`*]", doc, re.M)}
        self.assertEqual(rows, set(record.EXCEPTED))
        for _form, why, places in record.EXCEPTED.values():
            self.assertTrue(why and places)
            for p in places:
                place = name_of(p).replace(str(int), "0")
                place = "".join("[0]" if k is int else ".go" if k is record.NAME else f".{k}" for k in p).lstrip(".")
                self.assertTrue(excepted(place) or place == "runtime.native_loaded.go" or any(re.fullmatch(p, place) for p in HINTS), place)


class Hints18(unittest.TestCase):
    """The checker gives a part one of several hints. Some have a command that names the project file, at the start or further on; the one
    for the second solid of a part has none. Replay took that one for a record with another folder and disagreed with a clean result."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="mccore-p18h-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        install()
        two = bd.Compound([box(3.0), box(3.0, 5.0)])
        two.label = "two"
        sha = step(cls.d / "a.step", [box(label="car"), two])
        cls.toml = cls.d / "two.core.toml"
        cls.toml.write_text('schema = "motioncheck.core/1"\n[project]\nname = "two"\nunits = "mm"\n[inputs.a]\nfile = "a.step"\n' f'sha256 = "{sha}"\n' + "".join(
            f'[parts.{p}]\ninput = "a"\nselect = "{s}"\nconfirmed_by = "test"\n' for p, s in (("car", "car"), ("two", "two"), ("other", "two#1"))) +
            '[[clearance]]\nid = "gap"\nparts = ["car"]\nagainst = ["two", "other"]\nmin_clearance_mm = 0.2\nband_mm = 0.005\nbasis = "test"\n' +
            move("go", "other", [1, 0, 0], 0.0, 1.0, "car", basis="then `motioncheck project pin /plan/mccore-x/project.toml` by hand", excluded=("two",)))
        cls.out = cls.d / "r.json"
        r = Records18.cli("check", cls.toml, "--quiet", "--json", cls.out)
        assert r.returncode == 3, r.stdout[-600:] + r.stderr[-600:]          # the checker itself does not find "two#1": no positive claim
        cls.rec = json.loads(cls.out.read_text())

    def replay(self, j, *more, tmp=None):
        p = self.d / "edited.json"
        p.write_text(json.dumps(j))
        return Records18.cli("replay", p, *more, tmp=tmp).returncode

    def test_a_clean_result_agrees(self):
        hints = [p["next_step"] for p in self.rec["checker"]["result"]["parts"]]
        self.assertTrue(any("motioncheck project pin" not in h for h in hints) and any("motioncheck project pin" in h for h in hints), hints)
        folder = os.path.dirname(self.rec["checker"]["result"]["project"]["file"])
        named = {re.sub(r"\[\d+\]", "[]", name_of(p)) for p, x in leaves(self.rec) if isinstance(x, str) and "project rebind " in x and folder in x}
        self.assertGreaterEqual(len(named), 6, named)                                               # reasons, record, lines
        for tmp in (None, self.d / "it's a/mccore-old folder"):                                     # (a name that a shell needs quoted)
            if tmp:
                tmp.mkdir(parents=True)
            self.assertEqual([self.replay(self.rec, tmp=tmp), self.replay(self.rec, "--recheck", tmp=tmp)], [0, 0], tmp)

    def test_an_edited_hint_does_not(self):
        k = next(i for i, p in enumerate(self.rec["checker"]["result"]["parts"]) if "motioncheck project pin" not in p["next_step"])
        at_ = ("checker", "result", "parts", k, "next_step")
        self.assertEqual(self.replay(put(self.rec, at_, "Pick any of them."), "--recheck"), 1)
        self.assertEqual(self.replay(put(self.rec, at_, "then re-pin with `motioncheck project pin /plan/mccore-other/project.toml`.")), 1)

    def test_every_form_of_the_command(self):
        from types import SimpleNamespace as N
        from mccore import record
        one, other = N(folder="/tmp/mccore-aa"), N(folder="/tmp/mccore-bb")
        pin, rebind = "`motioncheck project pin {0}/project.toml`", "motioncheck project rebind {0}/project.toml two --to one"
        for form in (f"record the parts with {pin}, so that", f"Fix the selector; then re-pin with {pin}. Candidates are listed.", rebind,
                     f"confirm it with `{rebind}`, or re-pin with {pin}."):
            a, b = (form.format(r.folder) for r in (one, other))
            self.assertIsNotNone(record._hint(one, a))
            self.assertEqual(record._hint(one, a), record._hint(other, b))
            self.assertNotEqual(record._hint(one, a), record._hint(other, b + " x"))
            for wrong in (b, a.replace("project.toml", "other.toml"), a.replace("/tmp/", "/tmp//"), a + b, None, 1):
                self.assertIsNone(record._hint(one, wrong), wrong)
        self.assertNotEqual(*(record._hint(one, x.format(one.folder)) for x in (pin, "`" + rebind)))
        for free in ("Pick one.", "basis: motioncheck project pin /plan/project.toml`", "motioncheck project pin \0`", ""):
            self.assertIsNone(record._hint(one, free))
            self.assertEqual(record._commands(free), 0)


class Poses18(unittest.TestCase):
    """A recorded translation stands for all within 5e-10 mm of each coordinate. d, a, b, t, expected."""
    HALF = "0.70710678118654752440 0.70710678118654752440 0"
    THIRD, END = "0.33333333333333 0.66666666666667 0.66666666666667", "0.333333333 0.666666667 0.666666667"
    TABLE = [
        ("1 0 0", "0", "1", "1 0 0", IN), ("1 0 0", "0", "0.99999999951", "1 0 0", NOT), ("1 0 0", "0", "0.9999999994", "1 0 0", OUT),
        ("1 0 0", "0", "0.9999999995", "1 0 0", NOT), ("1 0 0", "0", "0.99999951", "1 0 0", OUT),
        ("1 0 0", "-0.3000000006", "0", "-0.300000001 0 0", NOT), ("1 0 0", "-0.2999996", "0", "-0.2999996 0 0", IN),
        ("1 0 0", "-0.2999999994", "0", "-0.299999999 0 0", IN), ("-1 0 0", "0", "0.2999999999", "-0.3 0 0", NOT),
        ("-1 0 0", "0", "0.3", "-0.3 0 0", IN), ("-1 0 0", "0", "0.2999996", "-0.3 0 0", OUT), ("-1 0 0", "0", "2", "0 0 0", IN),
        ("-1 0 0", "4.9e-10", "2", "0 0 0", NOT), ("1 0 0", "0", "1", "-0.5 0 0", OUT), ("1 0 0", "0", "1", "0.5 0.000000001 0", OUT),
        ("0 0 -1", "-40", "-0.5", "0 0 0.5", IN), ("0 0 -1", "-40", "-0.5000000004", "0 0 0.5", NOT),
        ("0 0 -1", "-40", "-0.5000000006", "0 0 0.5", OUT), ("0.6 0.8 0", "0", "1", "0.6 0.8 0", IN),
        ("0.6 0.8 0", "0", "0.99999999951", "0.6 0.8 0", NOT), ("0.6 0.8 0", "0", "1", "0.300000001 0.4 0", OUT),
        ("0.6 0.8 0", "0", "1", "0.8 0.6 0", OUT), (HALF, "0", "1", "0.707106781 0.707106781 0", IN),
        (HALF, "0", "1", "0.707106782 0.707106781 0", OUT), (HALF, "0", "0.999999", "0.707106781 0.707106781 0", OUT),
        (THIRD, "0", "1", END, NOT), (THIRD, "0", "1.000001", END, IN), (THIRD, "0", "0.9999999996", END, OUT)]

    @classmethod
    def setUpClass(cls):
        install()

    @staticmethod
    def station(d, a, b, t, **pose):
        from mccore import replay
        c = types.SimpleNamespace(id="go", from_mm=float(a), to_mm=float(b), direction=tuple(map(float, d.split())),
                                  direction_declared=tuple(map(D, d.split())))
        return replay._witness_station(types.SimpleNamespace(checks=[c]), {
            "rule": "core/go", "pose": {"travel_mm": 0.0, "mover_translation_mm": [float(x) for x in t.split()], **pose}})

    def test_table(self):
        for d, a, b, t, want in self.TABLE:
            with self.subTest(d=d, a=a, b=b, t=t):
                at = self.station(d, a, b, t)
                self.assertEqual(at["replayed_pose_in_stroke"], want, at)
                beyond = max(D(a) - D(repr(at["replayed_station_mm"])), D(repr(at["replayed_station_mm"])) - D(b), D(0))
                self.assertAlmostEqual(at["replayed_beyond_mm"], float(beyond), delta=1e-15)
                self.assertFalse(want == IN and at["replayed_beyond_mm"], at)

    def test_poses_that_are_no_translation_of_the_stroke(self):
        go = ("1 0 0", "0", "1", "0.5 0 0")
        self.assertEqual(self.station(*go, rotations=[], solid_offsets_mm={})["replayed_pose_in_stroke"], IN)
        self.assertEqual(self.station(*go, rotations=[{"angle_deg": 0.1}])["replayed_pose_in_stroke"], OUT)
        self.assertEqual(self.station(*go, solid_offsets_mm={"@1:a": [0, 0, 1e-9]})["replayed_pose_in_stroke"], OUT)
        for t in (None, [], [0.5, 0], [0.5, 0, None], [0.5, 0, "0"], [True, 0, 0], "0.5", {}):
            at = self.station(*go, mover_translation_mm=t)
            self.assertEqual((at["replayed_pose_in_stroke"], at["replayed_station_mm"]), (NOT, None), t)
        self.assertIs(self.station(*go, travel_mm=None)["in_stroke"], False)
        self.assertIs(self.station(*go, travel_mm=True)["in_stroke"], False)

    def test_against_another_method(self):
        """Random strokes, directions and roundings, against 60-digit decimals and the rounding of actual stations."""
        rnd, seen = random.Random(18), set()
        for _ in range(1500):
            d = rnd.choice(["1 0 0", "0 -1 0", "0.6 0.8 0", "0.28 0 -0.96", self.HALF, self.THIRD])
            a = D(rnd.choice(["0", "-0.3000000006", "4.9e-10", "-12.5"]))
            b = a + D(rnd.choice(["1", "0.99999999951", "0.4", "37.2500003"]))
            with localcontext() as ctx:
                ctx.prec = 60
                v = [D(x) for x in d.split()]
                size = sum(x * x for x in v).sqrt()
                u = [x / size for x in v]
                s = rnd.choice([a, b, (a + b) / 2]) + D(rnd.choice(["0", "4.9e-10", "-4.9e-10", "9e-10", "-9e-10", "3e-7", "0.01"]))
                t = [(s * x).quantize(D("1e-9")) for x in u]                    # the translation of the station s, as it is recorded
                got = self.station(d, a, b, " ".join(map(str, t)))["replayed_pose_in_stroke"]
                seen.add(got)
                if a <= s <= b:                                                      # a pose of the stroke is never said to be none
                    self.assertNotEqual(got, OUT, (d, a, b, s, t))
                elif got == IN:                                                      # one beyond only when its recorded pose is in
                    k = sum(x * y for x, y in zip(t, u))
                    self.assertTrue(a - D("1e-50") <= k <= b + D("1e-50"), (d, a, b, s, t))
                if min(abs(s - a), abs(s - b)) > D("2e-9"):                          # far from both ends nothing is in doubt
                    self.assertEqual(got, IN if a < s < b else OUT, (d, a, b, s, t))
        self.assertEqual(seen, {IN, OUT, NOT})

    def test_command_line_and_json_say_the_same(self):
        """D23's ends: the recorded station and the replayed translation lie on different sides of an end, one way and the other."""
        cases = {"both": (-0.3, IN, True), "replayed_beyond": (-0.3000000006, NOT, True), "recorded_beyond": (-0.2999996, IN, False),
                 "neither": (-0.2999999999, NOT, False)}
        with tempfile.TemporaryDirectory(prefix="mccore-p18-") as d:
            d = Path(d)
            sha = step(d / "ends.step", [box(label="car"), box(-1.7123588, label="stop"), box(0, 2.1, label="up")])
            (d / "ends.toml").write_text(
                'schema = "motioncheck.core/1"\n[project]\nname = "ends"\nunits = "mm"\n' + f'[inputs.a]\nfile = "ends.step"\nsha256 = "{sha}"\n' +
                "".join(f'[parts.{p}]\ninput = "a"\nselect = "{p}"\nconfirmed_by = "t"\n' for p in ("car", "stop", "up")) +
                "".join(move(k, "car", [1, 0, 0], lo, 0, "stop", excluded=["up"]) for k, (lo, _w, _r) in cases.items()) +
                move("skew", "car", [0.6, 0.8, 0], 0, 1, "up", excluded=["stop"]))
            r = subprocess.run([str(MCCORE), "check", d / "ends.toml", "--quiet", "--json", d / "r.json"], capture_output=True, text=True)
            self.assertIn(r.returncode, (0, 1, 3), r.stderr[-500:])
            r = subprocess.run([str(MCCORE), "replay", d / "r.json", "--json", d / "p.json"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout[-800:])
            rep = json.loads((d / "p.json").read_text())
        counts, seen = {IN: 0, OUT: 0, NOT: 0, "static": 0}, set()
        for w in rep["witnesses"]:
            name, st = w["id"].split("/")[1], w["station"]
            where = st["replayed_pose_in_stroke"]
            counts[where] += 1
            line = next(x for x in r.stdout.splitlines() if f" {w['id']}: " in x)
            self.assertEqual("NOT A POSE OF THE CHECK" in line, not st["in_stroke"], line)
            self.assertEqual("REPLAYED POSE NOT DECIDED" in line, where == NOT, line)
            self.assertEqual("REPLAYED POSE OUTSIDE" in line, where == OUT, line)
            self.assertEqual("not claimed to be a pose of the check" in line, where != IN, line)
            if name in cases and w["id"].endswith("/limiting"):
                self.assertEqual((where, st["in_stroke"]), cases[name][1:], st)
                seen.add(name)
            elif name == "skew":
                self.assertEqual(where, IN, st)
        self.assertEqual(seen, set(cases))
        self.assertEqual(rep["poses"], counts)
        self.assertIn(f"replayed poses against their strokes: {counts[IN]} inside, {counts[OUT]} outside, {counts[NOT]} cannot be "
                      "distinguished at the recorded precision (no claim); 0 static", r.stdout)


if __name__ == "__main__":
    unittest.main()
