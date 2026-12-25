"""Phase 17 (contract M1-M4, M6-M8, M11, M12) unit tests: evidence only from stations of the declared stroke, a checker
record that must be one of this check, a finished record that must be sound, the same answer in any order.

Run with the qualified interpreter (development mode, as tests/test_core.py):
  MCCORE_PYTHON=<python> MCCORE_CHECKER_ROOT=<core>/vendor <python> -B -m unittest tests/test_phase17_motion.py
MCCORE_TEST_ROOT=<folder> runs the same tests on another core folder (an earlier release): the classes Regression* use only
the calls and the JSON fields that release had, and fail there. Expected values follow from the drawings (boxes)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from fractions import Fraction as Q
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("MCCORE_TEST_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT))
MCCORE = ROOT / "bin" / "mccore"
X = (1.0, 0.0, 0.0)


def q(x):
    return Q(repr(float(x)))


def install():
    if not (ROOT / "MANIFEST.json").exists():
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
    from mccore import bootstrap
    return bootstrap.install()


def box(x=0.0, y=0.0, z=0.0, l=1.0, w=1.0, h=1.0, label=None):      # noqa: E741
    import build123d as bd
    s = bd.Solid(bd.Box(l, w, h, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z))).wrapped)
    if label:
        s.label = label
    return s


def fuse(*parts, label):
    import build123d as bd
    s = parts[0]
    for p in parts[1:]:
        s = s + p
    s = bd.Solid(s.solids()[0].wrapped)
    s.label = label
    return s


def write(folder, name, solids, checks, groups="", files=None, select=None):
    """One STEP (or several: files = {role: solids}) and one motioncheck.core/1 input."""
    import build123d as bd
    L = ['schema = "motioncheck.core/1"', "[project]", f'name = "{name}"', 'units = "mm"']
    for role, kids in (files or {"s": solids}).items():
        root = kids if isinstance(kids, bd.Compound) else bd.Compound(children=kids)
        if not root.label:
            root.label = name
        p = folder / f"{name}_{role}.step"
        assert bd.export_step(root, str(p), timestamp="2026-12-21T00:00:00")
        L += [f"[inputs.{role}]", f'file = "{p.name}"', f'sha256 = "{hashlib.sha256(p.read_bytes()).hexdigest()}"']
    for alias, (role, sel) in (select or {s.label: ("s", s.label) for s in solids}).items():
        L += [f"[parts.{alias}]", f'input = "{role}"', f'select = "{sel}"', 'confirmed_by = "test drawing"']
    t = folder / f"{name}.core.toml"
    t.write_text("\n".join(L) + "\n" + groups + checks)
    return t


def move(i, m, obs, d, s0, s1, F=0.5, b=0.005, skip=()):
    ex = "excluded = { " + ", ".join(f'{k} = "another check"' for k in skip) + " }\n" if skip else ""
    return (f'[[move]]\nid = "{i}"\nmoving = "{m}"\ndirection = {list(d)}\nfrom_mm = {s0!r}\nto_mm = {s1!r}\n'
            f'min_clearance_mm = {F!r}\nband_mm = {b!r}\nobstacles = {json.dumps(list(obs))}\n{ex}basis = "t"\n')


class Folder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-p17-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def run_cli(self, *args):
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=dict(os.environ), timeout=1800)

    def check(self, toml, name=None):
        out = self.d / f"{name or toml.stem}.json"
        r = self.run_cli("check", toml, "--quiet", "--json", out)
        return r, (json.loads(out.read_text()) if out.exists() else None), out


def stations(c):
    """Every station, bracket end and range of a check record."""
    keys = {"s_mm", "bracket_mm", "entry_bracket_mm", "first_interpenetrating_s_mm", "range_mm", "searched_range_mm",
            "separated_to_mm", "analyzed_to_mm", "contact_s_mm", "witness_s_mm", "above_fail_line_to_mm",
            "below_fail_line_s_mm", "no_resolved_interpenetration_before_mm", "violation_interval_mm"}

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in keys:
                    yield from (v if isinstance(v, list) else [v])
                else:
                    yield from walk(v)
        elif isinstance(x, list):
            for v in x:
                yield from walk(v)
    return [v for v in walk(c) if v is not None]


class Regression17(Folder):
    """The reviewer's C1 and the lead's C1b, C4, C5 through the command line, one input with every case. The six-decimal
    station of a stroke that ends at 0.9999996 is 1.0, outside it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        parts = [box(label="a"), box(2.4939998, label="stop0"), box(-2.4939998 + 0.0, 0, 5, label="spare"),
                 box(2.0, 0, 10, label="stop1"), box(0, 0, 10, label="a1"), box(0, 0, 15, label="a2"),
                 box(1.30000004, 0, 15, label="near"), box(0, 0, 20, label="a3"),
                 fuse(box(11, 0, 20, 6, 1, 1), box(16, 0, 19, 2, 18, 3), box(14.8, 16, 19, 3.2, 2, 3), label="hook"),
                 box(0, 0, 40, label="a4"), box(2.4939995, 0, 40, label="late"), box(0, 0, 50, label="a5"),
                 box(0.8, 0, 50, label="cut")]
        names = [p.label for p in parts]
        rest = lambda *own: [n for n in names if n not in own]      # noqa: E731
        checks = (move("stop0", "a", ["stop0"], X, 0.0, 0.9999996, skip=rest("a", "stop0")) +
                  move("back0", "a", ["stop0"], (-1.0, 0.0, 0.0), -0.9999996, 0.0, skip=rest("a", "stop0")) +
                  move("stop1", "a1", ["stop1"], X, 0.0, 0.9999996, F=0.0060003, skip=rest("a1", "stop1")) +
                  move("early", "a2", ["near"], X, 3e-08, 0.10000003, skip=rest("a2", "near")) +
                  move("far", "a3", ["hook"], (0.6, 0.8, 0.0), 0.0, 20.0, skip=rest("a3", "hook")) +
                  move("late", "a4", ["late"], X, 0.0, 0.9999996, skip=rest("a4", "late")) +
                  '[[clearance]]\nid = "cut"\nparts = ["a5"]\nagainst = ["cut"]\nmin_clearance_mm = 0.5\nband_mm = 0.005\n'
                  'basis = "t"\n[[clearance]]\nid = "spare"\nparts = ["spare"]\nagainst = ["a"]\nmin_clearance_mm = 0.5\n'
                  'band_mm = 0.005\nbasis = "t"\n')
        cls.toml = write(cls.d, "reg", parts, checks)
        r = subprocess.run([str(MCCORE), "check", str(cls.toml), "--quiet", "--json", str(cls.d / "reg.json")],
                           capture_output=True, text=True, timeout=1800)
        cls.text = r.stdout
        cls.js = json.loads((cls.d / "reg.json").read_text())
        cls.c = {c["id"]: c for c in cls.js["checks"]}

    def block(self, i):
        return "\n".join(x for x in self.text.split(f"\n{i}  [", 1)[1].split("\n\n", 1)[0].splitlines() if "excluded:" not in x)

    def test_c1_no_failure_from_a_station_outside_the_stroke(self):
        for i, gap, s in (("stop0", 0.4940002, 0.9999996), ("back0", 0.4940002, -0.9999996), ("stop1", 4e-7, 0.9999996)):
            c = self.c[i]
            self.assertEqual(c["decision"], "UNDECIDED", (i, c["reasons"]))
            self.assertEqual([k for k, e in c["events"].items() if e], [], i)
            self.assertIsNone(c["first_event"], i)
            self.assertAlmostEqual(c["measured_mm"], gap, delta=2e-8)
            self.assertEqual(c["limiting_event"]["pose"]["s_mm"], s)

    def test_c1b_a_genuine_failure_lies_in_the_stroke(self):
        for i, lo, hi in (("early", 3e-08, 3e-08), ("late", 0.9999995, 0.9999996)):
            fe = self.c[i]["first_event"]
            self.assertEqual(self.c[i]["decision"], "FAIL", i)
            self.assertTrue(lo <= fe["pose"]["s_mm"] <= hi, (i, fe["pose"]))
            self.assertTrue(fe["established"])
        self.assertEqual(self.c["early"]["first_event"]["pose"]["bracket_mm"], [3e-08, 3e-08])

    def test_every_station_in_the_stroke_in_record_and_text(self):
        for c in self.js["checks"]:
            if c["route"] != "motion.move":
                continue
            s0, s1 = c["stroke_mm"]
            out = [s for s in stations(c) if not s0 <= s <= s1]
            self.assertEqual(out, [], c["id"])
            for a, b in re.findall(r"bracket \[([^,\]]+), ([^\]]+)\]", self.block(c["id"])):
                self.assertTrue(q(s0) <= Q(a) <= Q(b) <= q(s1), (c["id"], a, b))
            for m in re.findall(r"s = (-?\d+(?:\.\d+)?(?:e-?\d+)?)(?:\.\.(-?\d+(?:\.\d+)?))? mm", self.block(c["id"])):
                for s in filter(None, m):
                    self.assertTrue(q(s0) <= Q(s) <= q(s1), (c["id"], s))

    def test_c4_the_limiting_case_is_not_called_the_closest(self):
        c = self.c["far"]
        self.assertEqual(c["decision"], "PASS")
        self.assertLessEqual(c["measured_mm"], 1.8 + 1e-8)                 # the true gap at the end of the stroke
        self.assertNotIn("7.4", self.block("far"))
        self.assertNotIn("exact minimum", self.block("far") + c["measured_basis"])
        self.assertIn("not established", self.block("far"))

    def test_c5_every_printed_volume_names_its_source(self):
        b = self.block("cut")
        vols = [m for m in re.finditer(r"([\d.e-]+) mm3(?! cutoff)", b)]
        self.assertTrue(vols)
        for m in vols:
            self.assertRegex(b[:m.start()], r"(kernel common volume|common volume at least|checker-recorded common volume) $")


class RegressionKernel17(Folder):
    """Found by the lane while auditing: what the core made of the checker's record when the kernel failed or raced."""

    def test_a_failed_distance_query_never_leaves_a_pass(self):
        """The mover passes the obstacle at a lateral gap of 0.3 (a FAIL) near s = 15. The checker's sixth distance query
        fails, so its certified bound (1.256 mm) covers only the first poses, up to s = 2. rc3 read it as a bound over the
        whole stroke, skipped its own search and reported PASS."""
        install()
        import motioncheck.engine as E
        from mccore import engine, schema
        from motioncheck.errors import EvaluationError
        t = write(self.d, "partial", [box(label="a"), box(15.0, 1.3, label="b")], move("go", "a", ["b"], X, 0.0, 20.0))
        orig, calls = E.PairSearch.evaluate, []

        def failing(search, s, probe=False):
            calls.append(s)
            if len(calls) == 6:
                raise EvaluationError("distance query failed (test)", pair=("a", "b"), s=s)
            return orig(search, s, probe)
        E.PairSearch.evaluate = failing
        try:
            c = engine.evaluate(schema.parse(str(t)))["checks"][0]
        finally:
            E.PairSearch.evaluate = orig
        self.assertEqual(len(calls), 6)
        self.assertEqual(c["decision"], "FAIL", c["reasons"])
        self.assertIsNone(c["lower_bound_mm"])

    def test_the_points_of_contained_solids_are_reproducible(self):
        """Inside a solid the kernel reads 0 at whichever vertex its threads reach first; `replay --recheck` then disagreed
        at random (rc3: 3 of 6 runs)."""
        install()
        from mccore import engine, schema
        from motioncheck.step_loader import load_steps
        t = write(self.d, "nest", [box(0.3, 0.3, 0.3, 0.2, 0.2, 0.2, label="a"), box(label="b")],
                  '[[clearance]]\nid = "in"\nparts = ["a"]\nagainst = ["b"]\nmin_clearance_mm = 0.005\nband_mm = 0.005\n'
                  'basis = "t"\n')
        core = schema.parse(str(t))
        asm = load_steps(core.inputs[0].file)
        chosen, _ = engine.resolve(core, engine.inventory(asm), ["s"])
        rows = {json.dumps(engine.exact_static(core, chosen, asm)["in"]["a|b"], sort_keys=True) for _ in range(120)}
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows.pop())["distance_mm"], 0.0)

    def test_a_solid_in_a_sub_assembly_is_known_by_its_alias(self):
        """The checker names a solid by its path in the file. rc3 compared these names with the aliases of the input, so for a
        solid in a sub-assembly it used no bound of the checker and listed every interference twice, under two names."""
        import build123d as bd
        sub = bd.Compound(children=[box(label="body"), box(0, 5, label="arm")], label="tool")
        root = bd.Compound(children=[sub, box(3.3, label="x"), box(3.3, 5, label="y"), box(9, 20, label="far")], label="alias")
        sel = {"a": "tool/body", "m": "tool/arm", "p": "x", "q": "y", "far": "far"}
        t = write(self.d, "alias", [], move("go", "g", ["p", "q", "far"], X, 0.0, 2.8), files={"s": root},
                  groups='[groups.g]\nmembers = ["a", "m"]\nconfirmed_by = "t"\n', select={k: ("s", v) for k, v in sel.items()})
        r, js, _ = self.check(t)
        self.assertEqual(r.returncode, 1, r.stderr[-500:])
        c = js["checks"][0]
        self.assertEqual([(e["member_a"], e["member_b"]) for e in c["interference_events"]], [("a", "p"), ("m", "q")])
        self.assertEqual({(p["member_a"], p["member_b"]) for p in c["coverage"]["core_probe"]["pairs"] if p["skipped"]},
                         {("a", "q"), ("a", "far"), ("m", "p"), ("m", "far")})

    def test_an_unfinished_march_never_leaves_an_established_first_entry(self):
        """The checker certifies a/x apart (0.29 mm) but not at the FAIL line, and the budget runs out in its FAIL-line march:
        rc3 did not list a/x as unfinished and, at some budgets, called the later violation of a/y (s = 6.506) the established
        first entry. a/x crosses first, at 4.6 - 1 - sqrt(0.494^2 - 0.3^2) = 3.2075."""
        install()
        from mccore import motion
        c = types.SimpleNamespace(id="go", direction=X, from_mm=0.0, to_mm=10.0, min_clearance_mm=0.5, band_mm=0.005)
        res, kw = {"pairs": [{"moving": "a", "obstacle": "x", "status": "FAIL", "certified_lower_bound_mm": 0.29}]}, {}
        if hasattr(motion, "CheckerRecord"):
            from mccore import policy
            kw["record"] = motion.CheckerRecord()
            kw["record"].delivered = True
            kw["record"].bounds[("a", "x")] = policy.exact(0.29)
        shapes = [("a", box().wrapped)], [("y", box(8.0).wrapped), ("x", box(4.6, 1.3, l=0.04).wrapped)]
        seen = set()
        for n in list(range(2, 74, 3)) + [6000]:
            out = motion.probe_move(c, *shapes, res, 0.494, budgets={"distance": n}, **kw)
            seen.add(out["status"])
            fe = out["first_event"]
            if fe:
                self.assertEqual(fe["member_b"], "x", (n, fe))
                self.assertTrue(fe["bracket_mm"][0] <= 4.6 - 1 - math.sqrt(0.494 ** 2 - 0.09) <= fe["s_mm"], (n, fe))
            elif out["status"] == "budget":
                # either a/x is listed as unfinished, or its violation was seen and is reported as not established
                self.assertTrue(any(u["member_b"] == "x" for u in out["unresolved"]) or
                                out["earliest_event"]["member_b"] == "x", n)
        self.assertEqual(seen, {"ok", "budget"})
        self.assertIsNotNone(fe)


def plain(x):
    """The one TopoDS SOLID of a build123d object, as the STEP loader hands it to the core."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    e = TopExp_Explorer(x.wrapped, TopAbs_SOLID)
    s = e.Current()
    e.Next()
    assert not e.More() and s.ShapeType() == TopAbs_SOLID
    return s


def compound(*solids, kind="compound"):
    """The solids in one TopoDS compound or comp-solid (a shape that is not one plain SOLID)."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound, TopoDS_CompSolid
    b, c = BRep_Builder(), TopoDS_Compound() if kind == "compound" else TopoDS_CompSolid()
    (b.MakeCompound if kind == "compound" else b.MakeCompSolid)(c)
    for x in solids:
        b.Add(c, x)
    return c


def hollow(outer, void):
    return plain(outer - void)


class RegressionInside17(unittest.TestCase):
    """The lead's correction: the kernel measures between boundaries, and looks for a solid inside the other only when the outer
    shape is one plain SOLID and the clearance is above 0.001 mm. rc3 read such a distance as "separated"."""

    @classmethod
    def setUpClass(cls):
        install()
        cls.cube = plain(box(l=10, w=10, h=10))
        cls.peg = plain(box(3, 3, 3, 4, 4, 4))
        cls.shell = hollow(box(l=10, w=10, h=10), box(2, 2, 2, 6, 6, 6))               # material 2 mm thick around a void

    def D(self, a, b):
        from mccore import motion
        d = motion.Probe([("a", a)], [("b", b)], X).D(0.0, 0, 0)
        self.assertAlmostEqual(motion.Probe([("a", b)], [("b", a)], X).D(0.0, 0, 0), d, delta=1e-9)      # either way round
        return d

    def test_the_distance_is_between_solids_not_between_boundaries(self):
        far = plain(box(20))
        for name, a, b, want in (
                ("solid in a solid", self.cube, self.peg, 0),
                ("solid in a compound", compound(self.cube), self.peg, 0),
                ("solid in a comp-solid", compound(self.cube, kind="compsolid"), self.peg, 0),
                ("both compounds", compound(self.cube), compound(self.peg), 0),
                ("two solids, one inside", compound(self.cube), compound(far, self.peg), 0),
                ("inside the second of two", compound(far, self.cube), self.peg, 0),
                ("0.0005 mm inside", self.cube, plain(box(5e-4, 5e-4, 5e-4, 9.999, 9.999, 9.999)), 0),
                ("in the material around a void", compound(self.shell), plain(box(0.5, 0.5, 0.5)), 0),
                ("around the void of the other", compound(self.shell), plain(box(1, 1, 1, 8, 8, 8)), 0),
                ("a void around a void", compound(self.shell),
                 compound(hollow(box(1, 1, 1, 8, 8, 8), box(3, 3, 3, 4, 4, 4))), 0),
                # beside the material, though inside the outer box: these stay apart
                ("in the void", self.shell, plain(box(4, 4, 4, 2, 2, 2)), 2),
                ("in the void of a compound", compound(self.shell), plain(box(4, 4, 4, 2, 2, 2)), 2),
                ("0.0005 mm off the walls of a void", compound(self.shell),
                 plain(box(2.0005, 2.0005, 2.0005, 5.999, 5.999, 5.999)), 5e-4),
                ("two solids, none inside", compound(self.cube), compound(far, plain(box(0, 13, 0))), 3)):
            self.assertAlmostEqual(self.D(a, b), want, delta=1e-9, msg=name)

    def test_a_swept_solid_that_swallows_an_obstacle_excludes_nothing(self):
        from mccore import motion
        cup = hollow(box(l=10, w=10, h=10), box(1, 2, 2, 12, 6, 6))
        tube = hollow(box(l=10, w=10, h=10), box(-1, 2, 2, 12, 6, 6))
        pin = plain(box(20, 4, 4, 4, 2, 2))
        for name, a, b, s0, s1, want in (
                ("peg", self.cube, plain(box(20, 3, 3, 4, 4, 4)), 0.0, 40.0, 0),
                ("peg of two solids", self.cube, compound(plain(box(20, 30, 0)), plain(box(20, 3, 3, 4, 4, 4))),
                 0.0, 40.0, 0),
                ("the mover inside the obstacle", plain(box(4, 4, 4)), compound(self.cube), 0.0, 3.0, 0),
                ("cup, to its back wall", cup, pin, 0.0, 40.0, 0),
                ("cup, over the pin only", cup, pin, 0.0, 16.0, 2),
                ("tunnel", tube, pin, 0.0, 40.0, 2),
                ("a loose part in a void", self.shell, plain(box(4, 4, 4, 2, 2, 2)), 0.0, 1.5, 0.5)):
            p = motion.Probe([("a", a)], [("b", b)], X)
            self.assertAlmostEqual(p.sweep_dist(s0, s1, 0, 0), want, delta=1e-9, msg=name)

    def test_a_swallowed_peg_is_the_first_event_not_the_wall_behind_it(self):
        """By hand: 0.494 mm before the peg at 20 - 10 - 0.494 = 9.506, contact at 10; the wall is met at 50."""
        from mccore import motion
        c = types.SimpleNamespace(id="go", direction=X, from_mm=0.0, to_mm=52.0, min_clearance_mm=0.5, band_mm=0.005)
        for cube in (self.cube, compound(self.cube)):
            out = motion.probe_move(c, [("a", cube)], [("peg", plain(box(20, 3, 3, 4, 4, 4))),
                                                       ("wall", plain(box(60, 0, 0, 5, 10, 10)))], {}, 0.494)
            for k, at in (("distance_threshold", 9.506), ("contact", 10.0), ("volume", 10.0)):
                e = out["events"][k]
                self.assertEqual((e["member_b"], e["established"]), ("peg", True), k)
                self.assertTrue(e["bracket_mm"][0] <= at + 1e-9 and abs(e["s_mm"] - at) < 1e-5, (k, e["bracket_mm"]))
            row = {p["member_b"]: p for p in out["pairs"]}["peg"]
            self.assertLessEqual(row["separated_to_mm"], 10.0)
            self.assertLessEqual(row["above_fail_line_to_mm"], 9.506 + 1e-9)


class Inside17(unittest.TestCase):
    """What an inconclusive classification does: nothing is excluded, nothing is claimed."""

    def setUp(self):
        install()
        from mccore import motion
        self.real, motion.lies_in = motion.lies_in, lambda points, shape: None

    def tearDown(self):
        from mccore import motion
        motion.lies_in = self.real

    def test_only_agreeing_points_classify_and_a_failure_does_not(self):
        import OCP.BRepClass3d as K
        from mccore import motion
        cube = plain(box())
        inside, outside, on = (0.5, 0.5, 0.5), (0.5, 0.5, 1.5), (0.5, 0.5, 1.0)
        for pts, want in (([inside], inside), ([inside, (0.2, 0.2, 0.2)], inside), ([inside, outside], False),     # out of the box
                          ([on], None), ([inside, on], None), ([], None)):
            self.assertIs(self.real(pts, cube), want, pts)
        self.assertIsNone(self.real([inside], compound()))                                     # no solid, no answer
        ring = hollow(box(l=3, w=3, h=3), box(1, 1, 1))
        self.assertIsNone(self.real([(0.5, 0.5, 0.5), (1.5, 1.5, 1.5)], ring))                 # points that disagree
        keep, K.BRepClass3d_SolidClassifier = K.BRepClass3d_SolidClassifier, None               # calling it now fails
        try:
            self.assertIsNone(self.real([inside], cube))
        finally:
            K.BRepClass3d_SolidClassifier = keep
        far = motion.boundary_distance
        motion.boundary_distance = lambda a, b, threads=True: (_ for _ in ()).throw(RuntimeError("kernel failure (test)"))
        try:
            with self.assertRaisesRegex(motion.NoReading, "distance query failed"):
                motion.kernel_distance(cube, cube)
        finally:
            motion.boundary_distance = far

    def test_a_swept_solid_is_withheld(self):
        from mccore import motion
        p = motion.Probe([("a", plain(box()))], [("b", plain(box(3.0)))], X)
        with self.assertRaisesRegex(motion.SweepUnsupported, "whether one solid lies inside the other"):
            p.sweep_dist(0.0, 1.0, 0, 0)

    def test_a_move_gets_no_pass_and_a_static_pair_none_either(self):
        from mccore import engine, motion, policy
        c = types.SimpleNamespace(id="go", direction=X, from_mm=0.0, to_mm=1.0, min_clearance_mm=0.5, band_mm=0.005, moving="a",
                                  obstacles=("b",))
        res, line = genuine(c, {("a", "b"): lambda s: 2.0 - s}), policy.Lines(0.5, 0.005).fail
        mx = motion.probe_move(c, [("a", plain(box()))], [("b", plain(box(3.0)))], res, line)
        self.assertEqual((mx["status"], mx["events"]["distance_threshold"]), ("no_reading", None))
        self.assertEqual(motion.record_problems(mx, c, [("a", "b")], line), [])
        d = engine._move_decision(c, {"requirement": {"result": res}}, True, 0.001, mx,
                                  motion.checker_record(c, res, [("a", "b")]))
        self.assertEqual((d["decision"], d["lower_bound_mm"]), ("UNDECIDED", None))
        self.assertIn("probe_no_reading", [r["code"] for r in d["reasons"]])
        s = types.SimpleNamespace(id="t", parts=("a",), against=("b",), min_clearance_mm=0.5, band_mm=0.005)
        for d_r, want in ((0.7, "UNDECIDED"), (0.3, "FAIL")):              # the checker's record can still show a violation
            req = {"result": {"requirement": {"min_clearance_mm": 0.5, "band_mm": 0.005},
                              "pairs": [{"a": "a", "b": "b", "distance_mm": d_r}]}}
            r = engine._clearance_decision(s, req, True, 0.001, {}, {"a|b": {"distance_mm": None, "no_reading": "test"}})
            self.assertEqual((r["decision"], r["lower_bound_mm"], r["measured_source"]), (want, None, "checker"))


class Stroke17(unittest.TestCase):
    """M1, M2: one gate for stations, one mapping of the checker's rounded ones."""

    def test_admit_and_from_record(self):
        from mccore import motion
        st = motion.Stroke(3e-08, 0.9999996)
        self.assertEqual(st.admit(0.5), 0.5)
        for s in (0.0, 1.0, math.nextafter(0.9999996, 2), math.nan, math.inf, None, "0.5", True, 10 ** 400):
            with self.assertRaises(motion.OutOfStroke):
                st.admit(s)
        self.assertEqual(st.from_record(1.0), 0.9999996)
        self.assertEqual(st.from_record(0.0), 3e-08)
        self.assertEqual(st.from_record(0.123457), 0.123457)
        for x in (1.000001, -0.000001, math.nan, None):
            self.assertIsNone(st.from_record(x))
        self.assertEqual(motion.Stroke(0.0, 0.9999995).from_record(1.0), 0.9999995)     # exactly the half step
        self.assertIsNone(motion.Stroke(0.0, 0.9999994).from_record(1.0))
        self.assertTrue(st.ordered([0.1, 0.2]) and not st.ordered([0.2, 0.1]) and not st.ordered([0.1]))
        for a, b in ((1.0, 0.0), (math.nan, 1.0), (0.0, math.inf)):
            with self.assertRaises(ValueError):
                motion.Stroke(a, b)

    def test_enclose_contains_every_station_a_record_can_stand_for(self):
        from mccore import motion
        rnd = random.Random(1)
        for _ in range(2000):
            s0 = round(rnd.uniform(-300, 300), rnd.randint(5, 9))
            st = motion.Stroke(s0, s0 + rnd.choice([1e-7, 1e-3, 1.0, 250.0]))
            t = rnd.choice([st.s0, st.s1, rnd.uniform(st.s0, st.s1)])
            lo, hi = st.enclose(round(t, 6), round(t, 6))
            self.assertTrue(st.s0 <= lo <= t <= hi <= st.s1, (st.ends(), t, lo, hi))
            s = st.from_record(round(t, 6))
            self.assertTrue(st.holds(s) and abs(q(s) - q(t)) <= Q("5e-7") + Q("1e-12"), (st.ends(), t, s))
        self.assertIsNone(motion.Stroke(0.0, 1.0).enclose(1.1, 1.2))

    def test_reach_never_passes_the_certified_station(self):
        from mccore import motion, policy
        rnd = random.Random(2)
        for _ in range(3000):
            s, r = rnd.uniform(-500, 500), rnd.uniform(1e-6, 3)
            t = motion.reach(s, policy.exact(r), s + 2)
            self.assertTrue(s <= t <= s + 2 and Q(t) <= q(s) + q(r))
            self.assertGreaterEqual(t, min(s + 2, s + r - 1e-12))

    def test_every_measuring_function_refuses_a_station_outside(self):
        install()
        from mccore import motion
        a, b = box().wrapped, box(3.0).wrapped
        pr = motion.Probe([("a", a)], [("b", b)], X, stroke=motion.Stroke(0.0, 0.9999996))
        pr.pair(0.9999996, 0, 0)
        for f in (lambda: pr.pair(1.0, 0, 0), lambda: pr.D(-1e-300, 0, 0), lambda: pr.common(1.0, 0, 0),
                  lambda: pr.volume(1.0, 0, 0), lambda: pr.station_lower_bound(1.0, 0, 0), lambda: pr.sweep(0.0, 1.0, 0),
                  lambda: pr.sweep_dist(0.5, 1.0, 0, 0), lambda: pr.sweep_vol(-0.1, 0.5, 0, 0)):
            with self.assertRaises(motion.OutOfStroke):
                f()
        self.assertEqual(sorted(k[0] for k in pr._d), [0.9999996])


# ---------------------------------------------------------------------- a kernel that errs as much as it may
class Slab:
    """A box [x0, x1] x [y0, y1] x [z0, z1] in exact fractions. plain=False: a shape the kernel does not hold as one SOLID."""

    def __init__(self, *b, plain=True):
        self.b, self.plain = tuple(Q(repr(float(v))) for v in b), plain


def true_gap(a, b, u, s):
    """Exact squared distance of box a + s u from box b, as sets of points."""
    d2 = Q(0)
    for i in range(3):
        g = max(Q(0), b.b[i] - (a.b[i + 3] + u[i] * s), (a.b[i] + u[i] * s) - b.b[i + 3])
        d2 += g * g
    return d2


def root_near(v):
    return Q(math.isqrt(int(v * 10 ** 40)), 10 ** 20)


def clearance(inner, outer):
    """How far box `inner` lies inside box `outer` (six sides), or None."""
    c = min(min(inner[i] - outer[i], outer[i + 3] - inner[i + 3]) for i in range(3))
    return c if c > 0 else None


class SimulatedKernel:
    """The kernel functions of motion.py on exact boxes. A swept solid along x is a box as well, and like the real one it is a
    compound. The distance is the one between boundaries, with a reading error `noise(true distance)` within the documented
    uncertainty; a box inside another reads 0 only when the outer one is a plain solid and more than 0.001 mm away on
    every side (measured on the real kernel). `doubt()` true: a classification is not conclusive."""

    def __init__(self, noise, doubt=lambda: False):
        self.noise, self.doubt = noise, doubt

    @staticmethod
    def place(x):
        if isinstance(x, Slab):
            return x.b, x.plain
        kind, a, u, s, t = x
        lo = [min(a.b[i] + u[i] * s, a.b[i] + u[i] * t) for i in range(3)]
        return tuple(lo + [max(a.b[i + 3] + u[i] * s, a.b[i + 3] + u[i] * t) for i in range(3)]), a.plain and kind == "pose"

    def boundary_distance(self, a, b, threads=True):
        from mccore import policy
        (p, p_plain), (o, o_plain) = self.place(a), self.place(b)
        g = root_near(sum(max(Q(0), o[i] - p[i + 3], p[i] - o[i + 3]) ** 2 for i in range(3)))
        for inner, outer, plain in ((p, o, o_plain), (o, p, p_plain)):
            c = clearance(inner, outer)
            if c is not None:
                g = Q(0) if plain and c > Q("0.001") else c
        d = max(0.0, float(g) + self.noise(float(g)))
        assert abs(q(d) - g) <= q(policy.dist_unc(d)) + Q("1e-18"), (d, g)
        return d, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)

    def skin(self, x):
        s = Slab(0, 0, 0, 0, 0, 0, plain=False)
        s.b = tuple(self.place(x)[0])
        return s

    def boundary_pieces(self, x):
        b = [float(v) for v in self.place(x)[0]]
        return [[(b[0], b[1], b[2]), (b[3], b[1], b[5]), (b[0], b[4], b[5])]]

    def lies_in(self, points, x):
        b, _ = self.place(x)
        at = [(i, Q(v)) for p in points for i, v in enumerate(p)]
        if any(v < b[i] or v > b[i + 3] for i, v in at):
            return False                                                       # outside its box: always conclusive
        on = any(min(v - b[i], b[i + 3] - v) <= Q("1e-7") for i, v in at)
        return None if on or self.doubt() else True


def simulated():
    """motion.Probe on the boxes of SimulatedKernel, with exact overlaps and the kernel's behaviour of resolving no common
    volume below 5e-7 mm of penetration."""
    from mccore import motion

    class Kernel(motion.Probe):
        def _moved(self, shape, s):
            return ("pose", shape, [Q(x) for x in self.u], q(s), q(s))

        def _build_sweep(self, a, b, i, faces):
            return ("swept", self.movers[i][1], [Q(x) for x in self.u], q(a), q(b))

        def front_faces(self, i):
            return []

        def _common(self, m, o):
            (p, _), (r, _) = SimulatedKernel.place(m), SimulatedKernel.place(o)
            w = [min(p[i + 3], r[i + 3]) - max(p[i], r[i]) for i in range(3)]
            if min(w) <= 0 or min(w) < Q("5e-7"):
                return 0.0, None
            return float(w[0] * w[1] * w[2]), [0.0, 0.0, 0.0]

        def zero_check(self, x, obstacle, what):
            self._spend(what)
            return None
    return Kernel


class Simulated17(unittest.TestCase):
    """The marches against exact geometry with an adversarial kernel error: whatever the error within the uncertainty, no
    claim is false and no station leaves the stroke; and with slope-one crossings no violation is missed. The obstacles are
    as wide as the mover, beside it, narrower (the swept solid swallows them), 0.0004 mm narrower, or wider."""

    def run_case(self, rnd, noise, budgets=None, record=False, doubt=lambda: False, blind=False, inside=False, plain=0.8):
        from mccore import motion, policy
        F = rnd.choice([0.5, 0.1, 0.0061, 0.0060003, 0.004, 5.0])
        line = q(F) - q(0.005) - Q("0.001")
        s0 = round(rnd.uniform(-3, 3), rnd.randint(6, 9))
        s1 = round(s0 + rnd.choice([1e-7, 4e-7, 0.01, 1.0, 3.0] if not inside else [1.0, 3.0]), 9)
        sign = rnd.choice([1, -1])
        obstacles = []
        for k in range(rnd.randint(1, 3)):
            end = rnd.choice([0.0, 1e-7, -0.05, -2.0, 0.3, float(max(line, 0)) + rnd.choice([1e-7, -1e-7, 1e-8, -1e-8, -0.01, 0.01])])
            beside = 1.0 + rnd.choice([0.001, 0.35, 0.6])
            y0, y1, z0, z1 = rnd.choice([(0, 1, 0, 1), (0, 1, 0, 1), (beside, beside + 1, 0, 1), (0.31, 0.62, 0.23, 0.71),
                                         (0.31, 0.62, 0.23, 0.71), (0.0004, 0.9996, 0.0004, 0.9996), (-1, 2, -1.5, 2)][
                                             4 if inside else 0:])
            size = rnd.choice([1.0, 1.0, 0.05, 0.4, 2.5] if not inside else [0.05, 0.4])
            end = rnd.choice([-0.5, -1.3, -2.0]) if inside else end            # passed, whole, inside the stroke
            # face at distance `end` past the mover at one end of the stroke
            if rnd.random() < 0.5:                                    # ahead: closest at the end of the stroke
                lo = 1 + s1 + end if sign > 0 else -s1 - end - size
            else:                                                     # behind: closest at the start
                lo = s0 - end - size if sign > 0 else 1 - s0 + end
            obstacles.append((f"b{k}", Slab(lo, y0, z0, lo + size, y1, z1, plain=rnd.random() < plain)))
        a = Slab(0, 0, 0, 1, 1, 1, plain=rnd.random() < plain)
        c = types.SimpleNamespace(direction=(float(sign), 0.0, 0.0), from_mm=s0, to_mm=s1, min_clearance_mm=F, band_mm=0.005)
        res = {}
        if record:                      # as the checker writes it: its own readings (they err too), six decimals
            u = [Q(x) for x in c.direction]

            def reading(o):
                def f(s):
                    g = float(root_near(true_gap(a, o, u, q(s))))
                    return max(0.0, g + noise(g))
                return f
            res = genuine(c, {("a", n): reading(o) for n, o in obstacles})
        k = SimulatedKernel(noise, doubt)
        new = {"Probe": simulated(), "boundary_distance": k.boundary_distance, "boundary_pieces": k.boundary_pieces,
               "lies_in": k.lies_in, "closest": types.SimpleNamespace(pair=lambda *a: None, skin=k.skin),     # flat faces only
               **({"shared_point": lambda x, y: None} if blind else {})}
        old = {n: getattr(motion, n) for n in new}
        try:
            for n, f in new.items():
                setattr(motion, n, f)
            out = motion.probe_move(c, [("a", a)], obstacles, res, policy.Lines(F, 0.005).fail, budgets=budgets)
            res = dict(res, pairs=res.get("pairs", [])[::-1])
            again = motion.probe_move(c, [("a", a)], obstacles[::-1], res, policy.Lines(F, 0.005).fail, budgets=budgets)
        finally:
            for n, f in old.items():
                setattr(motion, n, f)
        for o in (out, again):
            o.pop("probe_seconds")
        return c, line, a, dict(obstacles), out, again

    def verify(self, c, line, a, obs, out, noise_name):
        from mccore import motion, policy
        why = (noise_name, c, out["note"])
        self.assertIn(out["status"], ("ok", "budget", "no_reading"), why)
        want = [("a", n) for n in obs]
        self.assertEqual(motion.record_problems(out, c, want, policy.Lines(c.min_clearance_mm, 0.005).fail), [], why)
        u = [Q(x) for x in c.direction]
        gap = lambda n, s: root_near(true_gap(a, obs[n], u, q(s)))      # noqa: E731
        ev = out["events"]
        s0, s1 = q(c.from_mm), q(c.to_mm)
        grid = [s0 + (s1 - s0) * Q(k, 64) for k in range(65)]
        for o in obs.values():                                          # where the mover and the obstacle are concentric
            grid.append(min(max(((o.b[0] + o.b[3]) - (a.b[0] + a.b[3])) / (2 * u[0]), s0), s1))
        th = ev["distance_threshold"]
        if th:
            self.assertLess(gap(th["member_b"], th["s_mm"]), line, why)                    # a true violation
            for t in th["tied_pairs"]:
                if t["s_mm"] is not None:
                    self.assertLess(gap(t["member_b"], t["s_mm"]), line, why)
        elif line > Q("1e-6") and out["status"] == "ok":
            for n in obs:                                                                  # nothing decidable was missed
                for s in (c.from_mm, c.to_mm):
                    self.assertGreaterEqual(gap(n, s) + 2 * Q("1e-8"), line, why)
        for e in [x for x in (th, ev["contact"], ev["volume"]) if x]:
            lo = q(e["bracket_mm"][0])
            for s in [x for x in grid if x < lo] + [lo - Q("1e-15")] if lo > s0 else []:
                for n in obs:                                                              # nothing before the bracket
                    g = root_near(true_gap(a, obs[n], u, s))
                    self.assertGreaterEqual(g + Q("1e-14"), {"distance_threshold": line, "contact": Q("2e-7"),
                                                               "volume": Q(0)}[e["kind"]], (why, e["kind"], n, float(s)))
        if ev["contact"]:
            self.assertLessEqual(gap(ev["contact"]["member_b"], ev["contact"]["s_mm"]), Q("4e-7"), why)
        if ev["volume"]:
            self.assertEqual(gap(ev["volume"]["member_b"], ev["volume"]["s_mm"]), 0, why)
        # every pair: apart (above the line) as far as the record says so, and what is neither is listed or found
        for p in out["pairs"]:
            n = p["member_b"]
            open_ = {t: [u_["range_mm"] for u_ in out["unresolved"] if u_["member_b"] == n and u_["analysis"] == t]
                     for t in ("contact", "fail_line")}
            for s in grid:
                g = root_near(true_gap(a, obs[n], u, s))
                if p["separated_to_mm"] is not None and s < q(p["separated_to_mm"]):
                    self.assertGreater(g, 0, (why, n, float(s), p))
                if p["above_fail_line_to_mm"] is not None and line > 0 and s < q(p["above_fail_line_to_mm"]):
                    self.assertGreaterEqual(g + Q("1e-14"), line, (why, n, float(s), p))
                if g == 0 and p["witness_s_mm"] is None:
                    self.assertTrue(any(q(x) <= s <= q(y) for x, y in open_["contact"]), (why, n, float(s), p))
                if g + Q("1e-14") < line and p["below_fail_line_s_mm"] is None:
                    self.assertTrue(any(q(x) <= s <= q(y) for x, y in open_["fail_line"]), (why, n, float(s), p))
        lim = out["limiting"]
        if lim:
            self.assertLessEqual(abs(gap(lim["member_b"], lim["s_mm"]) - q(lim["distance_mm"])), Q("2e-7") + Q("1e-14"), why)
            if out["status"] != "no_reading":
                for n in obs:                                                              # both ends were measured (M8)
                    for s in (c.from_mm, c.to_mm):
                        self.assertLessEqual(q(lim["distance_mm"]), gap(n, s) + Q("4e-7"), why)
        for r in out["unresolved"] + out["searched"]:
            self.assertTrue(c.from_mm <= r["range_mm"][0] <= r["range_mm"][1] <= c.to_mm, why)

    @staticmethod
    def noises(rnd):
        def low(g):
            return -min(g, 2e-7) if g < 1e-6 else -9.9e-9

        def high(g):
            return 1.9e-7 if g < 0.8e-6 else 9.9e-9

        def mixed(g):
            return rnd.choice([low, high, lambda _: 0.0])(g)
        return ("none", lambda g: 0.0), ("low", low), ("high", high), ("mixed", mixed)

    def test_no_claim_is_false_whatever_the_error(self):
        install()
        rnd = random.Random(1717)
        n = {"events": 0, "tied": 0, "hints": 0, "volume": 0}
        for name, noise in self.noises(rnd):
            for k in range(400):
                c, line, a, obs, out, again = self.run_case(rnd, noise, record=k % 2 == 1, inside=k % 4 > 1)
                if k % 2:                                                                  # a genuine record always conforms
                    self.assertEqual(out["checker_record"]["problems"], [], (name, c))
                    n["hints"] += len(out["consistency"])
                self.verify(c, line, a, obs, out, name)
                n["events"] += sum(1 for e in out["events"].values() if e)
                n["volume"] += bool(out["events"]["volume"])
                n["tied"] += sum(len(e["tied_pairs"]) for e in out["events"].values() if e)
                if name != "mixed":                                                        # M7: the order changes nothing
                    self.assertEqual(json.dumps(out, sort_keys=True), json.dumps(again, sort_keys=True), (name, c))
        self.assertGreater(n["events"], 1000, n)
        self.assertGreater(n["volume"], 200, n)
        self.assertGreater(n["tied"], 50, n)
        self.assertGreater(n["hints"], 1500, n)

    def test_an_inconclusive_classification_withholds_and_never_claims(self):
        install()
        rnd = random.Random(1719)
        seen = {"ok": 0, "no_reading": 0}
        for k in range(500):
            c, line, a, obs, out, _ = self.run_case(rnd, lambda g: 0.0, doubt=lambda: rnd.random() < 0.3, inside=k % 2 == 1,
                                                    plain=0.3)
            self.verify(c, line, a, obs, out, "doubt")
            seen[out["status"]] += 1
            if out["status"] == "no_reading":
                self.assertTrue(out["unresolved"] or out["earliest_event"], out["note"])
        self.assertTrue(all(v > 20 for v in seen.values()), seen)

    def test_the_simulation_sees_a_distance_between_boundaries(self):
        """Without the test for contained shapes (as in rc3) the same cases do produce false claims."""
        install()
        rnd = random.Random(1717)
        caught = 0
        for _ in range(300):
            c, line, a, obs, out, _ = self.run_case(rnd, lambda g: 0.0, blind=True, inside=True)
            try:
                self.verify(c, line, a, obs, out, "blind")
            except AssertionError:
                caught += 1
        self.assertGreater(caught, 20)

    def test_budgets_never_turn_into_claims(self):
        install()
        rnd = random.Random(1718)
        hit = 0
        for _ in range(300):
            b = rnd.choice([{"distance": 1}, {"distance": 4}, {"sweep": 1}, {"volume": 1}, {"distance": 9, "sweep": 3}])
            c, line, a, obs, out, _ = self.run_case(rnd, lambda g: 0.0, budgets=b)
            self.verify(c, line, a, obs, out, f"budget {b}")
            if out["status"] == "budget":
                hit += 1
                self.assertTrue(out["unresolved"] or out["first_event_note"] or out["first_event"], b)
        self.assertGreater(hit, 100)


# ---------------------------------------------------------------------- records
def genuine(c, gaps, u=X, names=None):
    """A checker record of move c in the vendored checker's format, from exact gap functions {(a, b): f(s)}: 9 poses, six
    decimals, as check.py writes them."""
    from mccore import engine, motion
    end = c.from_mm + (c.to_mm - c.from_mm)
    pairs = []
    for (a, b), f in gaps.items():
        at = [c.from_mm + (end - c.from_mm) * k / 8 for k in range(9)]
        d = [0.0 if f(s) <= 1e-4 else f(s) for s in at]             # at most the contact tolerance: written as 0
        cap = c.min_clearance_mm + engine.sweep_band(c.band_mm) + 1.0
        lb = min((min(x, cap) + min(y, cap) - (t - s)) / 2 for x, y, s, t in zip(d, d[1:], at, at[1:]))
        low = [n for n in range(9) if d[n] < c.min_clearance_mm - engine.sweep_band(c.band_mm)]
        runs = [{"kind": "below minimum clearance", "s_from": round(at[low[0]], 6), "s_to": round(at[low[-1]], 6),
                 "bracket_from": [round(at[max(0, low[0] - 1)], 6), round(at[low[0]], 6)], "overlap_max": 0.0,
                 "witness": {"travel_mm": round(at[max(0, low[0] - 1)], 6),
                             "distance_mm": round(d[max(0, low[0] - 1)], 6)}}] if low else []
        k = min(range(9), key=lambda n: (d[n], at[n]))
        pairs.append({"moving": a, "obstacle": b, "status": "PASS", "allowed_contact": None,
                      "closest": {"distance_mm": round(d[k], 6), "travel_mm": round(at[k], 6), "overlap_mm3": None},
                      "certified_lower_bound_mm": round(max(0.0, min(lb, *d)), 6), "violations": runs, "contact_intervals": [],
                      "allowed_contacts": [], "coverage": {"could_hide_violation_mm": [], "not_proven_above_band_mm": []},
                      "profile": [[round(s, 6), round(x, 6)] for s, x in zip(at, d)]})
    return {"motion": {"direction": motion.checker_direction(c.direction), "travel_mm": [c.from_mm, end]},
            "stroke": {"start_travel_mm": c.from_mm, "end_travel_mm": end},
            "requirement": {"min_clearance_mm": c.min_clearance_mm, "band_mm": engine.sweep_band(c.band_mm)},
            "settings": {"margin": 1.0}, "coverage": {"pairs_pruned": 0, "unproven_intervals": 0, "poses_evaluated": 9},
            "closest_approach": None, "first_violation": None, "contact_intervals": [], "pairs": pairs}


def told(p, distances):
    """Pair p of a record (floor 0.5, band 0.005) with other distances at its poses, and with the bound and the closest approach
    that follow from them."""
    from mccore import engine
    cap = 0.5 + engine.sweep_band(0.005) + 1.0
    p["profile"] = [[s, round(x, 6)] for (s, _), x in zip(p["profile"], distances)]
    lows = [(min(x, cap) + min(y, cap) - (t - s)) / 2 for (s, x), (t, y) in zip(p["profile"], p["profile"][1:])]
    p["certified_lower_bound_mm"] = round(max(0.0, min(*lows, *(x for _s, x in p["profile"]))), 6)
    s, x = min(p["profile"], key=lambda r: (r[1], r[0]))
    p["closest"].update(distance_mm=x, travel_mm=s)


class Record17(unittest.TestCase):
    """M2, M4, M8: what the checker's record must be before anything in it is used."""

    @classmethod
    def setUpClass(cls):
        install()
        cls.c = types.SimpleNamespace(id="go", direction=X, from_mm=0.0, to_mm=0.9999996, min_clearance_mm=0.5, band_mm=0.005,
                                      moving="a", obstacles=("b", "k"))
        cls.want = [("a", "b"), ("a", "k")]
        cls.shapes = {"b": box(2.8), "k": box(3.0, 0.5)}

    def record(self):
        return genuine(self.c, {("a", "b"): lambda s: 1.8 - s, ("a", "k"): lambda s: 2.0 - s})

    def probe(self, res):
        from mccore import motion, policy
        return motion.probe_move(self.c, [("a", box().wrapped)], [(n, s.wrapped) for n, s in self.shapes.items()], res,
                                 policy.Lines(0.5, 0.005).fail)

    def decide(self, res, mx=None):
        from mccore import engine, motion, policy
        op = {"requirement": {"result": res}}
        mx = mx if mx is not None else self.probe(res)
        rec = motion.checker_record(self.c, res, self.want)
        bad = motion.record_problems(mx, self.c, self.want, policy.Lines(0.5, 0.005).fail)
        return engine._move_decision(self.c, op, True, 0.001, mx, rec, bad)

    def test_a_genuine_record_passes_and_its_rounded_end_is_measured_in_the_stroke(self):
        res = self.record()
        self.assertEqual(res["pairs"][0]["closest"]["travel_mm"], 1.0)              # outside the stroke, as the checker writes it
        mx = self.probe(res)
        self.assertEqual((mx["status"], mx["checker_record"]["problems"]), ("ok", []), mx["note"])
        self.assertEqual([r["s_mm"] for r in mx["consistency"]], [0.9999996, 0.9999996])
        self.assertTrue(all(r["agrees"] for r in mx["consistency"]))
        d = self.decide(res, mx)
        self.assertEqual(d["decision"], "PASS", d["reasons"])
        self.assertAlmostEqual(d["measured_mm"], 0.8000004, delta=1e-9)
        self.assertEqual(d["limiting_event"]["pose"]["s_mm"], 0.9999996)

    def test_nonconforming_records_give_no_positive_claim(self):
        def edit(f):
            r = self.record()
            f(r)
            return r
        cases = {
            "missing pair": lambda r: r["pairs"].pop(),
            "duplicate instead of a pair": lambda r: r["pairs"].__setitem__(1, r["pairs"][0]),
            "duplicate beside the pairs": lambda r: r["pairs"].append(r["pairs"][0]),
            "a pair of another check": lambda r: r["pairs"][1].__setitem__("obstacle", "z"),
            "swapped pair": lambda r: r["pairs"][1].update(moving="k", obstacle="a"),
            "direction": lambda r: r["motion"].__setitem__("direction", [-1.0, 0.0, 0.0]),
            "direction, last place": lambda r: r["motion"].__setitem__("direction", [math.nextafter(1.0, 0), 0.0, 0.0]),
            "stroke": lambda r: r["motion"].__setitem__("travel_mm", [0.0, 1.0]),
            "stroke, last place": lambda r: r["stroke"].__setitem__("end_travel_mm", math.nextafter(0.9999996, 0)),
            "requirement": lambda r: r["requirement"].__setitem__("min_clearance_mm", 0.4),
            "not finite": lambda r: r["pairs"][0].__setitem__("certified_lower_bound_mm", math.inf),
            "nan": lambda r: r["pairs"][0]["closest"].__setitem__("distance_mm", math.nan),
            "station outside": lambda r: r["pairs"][0]["closest"].__setitem__("travel_mm", 1.000001),
            "profile outside": lambda r: r["pairs"][0]["profile"].append([1.2, 0.7]),
        }
        for what, f in cases.items():
            res = edit(f)
            d = self.decide(res)
            self.assertEqual(d["decision"], "UNDECIDED", what)
            self.assertIn("record_not_conforming", [x["code"] for x in d["reasons"]], what)
            self.assertIsNone(d["lower_bound_mm"], what)
            self.assertEqual(d["coverage"]["core_probe"]["status"], "ok", what)     # the core's own march still ran
            self.assertTrue(all(p["skipped"] is None for p in d["coverage"]["core_probe"]["pairs"]), what)
        self.assertEqual(self.decide({})["decision"], "UNDECIDED")

    def test_a_bound_over_a_part_of_the_stroke_is_no_bound(self):
        """The checker stops a pair whose distance query fails: its bound then covers only the poses before it."""
        for f in (lambda p: p.__setitem__("profile", p["profile"][:4]), lambda p: p.__setitem__("profile", []),
                  lambda p: p.__setitem__("reasons", [{"code": "evaluation_failure", "status": "INCONCLUSIVE"}])):
            res = self.record()
            f(res["pairs"][0])
            d = self.decide(res)
            self.assertEqual(d["decision"], "UNDECIDED")
            self.assertIsNone(d["lower_bound_mm"])

    def test_a_pair_without_a_bound_is_not_covered_by_the_bound_of_the_pruned_pairs(self):
        """One pair was pruned by its boxes (2.5 mm) and an evaluated one has no bound of its own: the common bound of the
        pruned pairs says nothing about it."""
        def pruned(p):
            for k in ("closest", "profile", "certified_lower_bound_mm", "violations", "contact_intervals", "coverage"):
                p.pop(k, None)
            p["pruned"] = {"bounding_box_lower_bound_mm": 1.0}
        for f, lb in ((lambda p: None, 0.7999994), (lambda p: p.__setitem__("certified_lower_bound_mm", None), None),
                      (lambda p: p.__setitem__("profile", p["profile"][:4]), None)):
            res = self.record()
            pruned(res["pairs"][1])
            res["coverage"].update(pairs_pruned=1, pruned_pairs_lower_bound_mm=1.0)
            f(res["pairs"][0])
            d = self.decide(res)
            self.assertEqual(d["decision"], "PASS" if lb else "UNDECIDED", d["reasons"])
            self.assertEqual(d["lower_bound_mm"] is None, lb is None, d["lower_bound_mm"])
        # a common bound above what the core measured for a pruned pair contradicts it
        keep, self.shapes = self.shapes, dict(self.shapes, b=box(8.0))
        try:
            res = genuine(self.c, {("a", "b"): lambda s: 7.0 - s, ("a", "k"): lambda s: 2.0 - s})
            pruned(res["pairs"][1])
            res["pairs"][1]["pruned"] = {}
            res["coverage"].update(pairs_pruned=1, pruned_pairs_lower_bound_mm=1.0)
            self.assertEqual(self.decide(res)["decision"], "PASS")
            res["coverage"].update(pruned_pairs_lower_bound_mm=1.2)
            d = self.decide(res)
        finally:
            self.shapes = keep
        self.assertEqual([r["code"] for r in d["reasons"]], ["evidence_inconsistent"])
        self.assertEqual((d["decision"], d["lower_bound_mm"], d["measured_mm"]), ("UNDECIDED", None, None))

    def test_less_evidence_never_says_more(self):
        """Every entry of the checker's record in turn is removed, or set to null: the decision never becomes a PASS that the
        whole record did not give, and the lower bound never rises."""
        def paths(x, p=()):
            for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                yield p + (k,)
                yield from paths(v, p + (k,))

        def pruned(p, v):
            for k in ("closest", "profile", "certified_lower_bound_mm", "violations", "contact_intervals", "coverage"):
                p.pop(k, None)
            p["pruned"] = {"bounding_box_lower_bound_mm": v}
        rank, runs = {"FAIL": 0, "UNDECIDED": 1, "PASS": 2}, 0
        keep = self.shapes
        try:
            for near, prune in ((2.8, False), (2.8, True), (2.5, True), (2.4, False)):       # PASS, PASS, in the band, FAIL
                self.shapes = dict(keep, b=box(near))
                res = genuine(self.c, {("a", "b"): lambda s: near - 1 - s, ("a", "k"): lambda s: 2.0 - s})       # noqa: B023
                res["coverage"].update(pairs_pruned=0, pruned_pairs_lower_bound_mm=None)
                if prune:
                    pruned(res["pairs"][1], 1.0)
                    res["coverage"].update(pairs_pruned=1, pruned_pairs_lower_bound_mm=1.0)
                whole = self.decide(res)
                for path in list(paths(res)):
                    if path[-1] in range(1, 8) and "profile" in path:
                        continue                                                             # one row in the middle: not used
                    for null in (False, True):
                        less = copy.deepcopy(res)
                        at = less
                        for k in path[:-1]:
                            at = at[k]
                        if null:
                            at[path[-1]] = None
                        else:
                            del at[path[-1]]
                        d = self.decide(less)
                        runs += 1
                        self.assertLessEqual(rank[d["decision"]], max(rank[whole["decision"]], 1), (near, path, null))
                        if d["lower_bound_mm"] is not None:
                            self.assertIsNotNone(whole["lower_bound_mm"], (near, path, null))
                            self.assertLessEqual(d["lower_bound_mm"], whole["lower_bound_mm"], (near, path, null))
                        if whole["decision"] == "FAIL":                                      # the core's own reading stands
                            self.assertEqual(d["decision"], "FAIL", (near, path, null))
        finally:
            self.shapes = keep
        self.assertGreater(runs, 300)

    def test_disagreement_beyond_the_rounding_decides_nothing(self):
        # the core reads 0.8000004 at the end of the stroke; 5e-7 + 5e-7 + 2e-8 is the largest honest difference
        for wrong, ok in ((0.8, True), (0.800001, True), (0.799999, False), (0.800002, False), (0.7, False), (0.0, False)):
            res = self.record()
            told(res["pairs"][0], [*(d for _s, d in res["pairs"][0]["profile"][:-1]), wrong])
            if ok:                                       # rounded up, the distance; the bound of the same pose need not be
                res["pairs"][0]["certified_lower_bound_mm"] = 0.8
            mx = self.probe(res)
            self.assertEqual(mx["status"], "ok" if ok else "inconsistent", wrong)
            d = self.decide(res, mx)
            self.assertEqual(d["decision"], "PASS" if ok else "UNDECIDED", wrong)
            if not ok:
                self.assertEqual([x["code"] for x in d["reasons"]], ["probe_inconsistent"])
                self.assertEqual([e for e in d["events"].values() if e], [])
        res = self.record()                                                        # a bound the core's reading contradicts
        told(res["pairs"][0], [d + 0.2 for _s, d in res["pairs"][0]["profile"]])
        self.assertGreater(res["pairs"][0]["certified_lower_bound_mm"], 0.9)
        self.assertEqual(self.probe(res)["status"], "inconsistent")
        self.shapes = dict(self.shapes, k=box(4.5, 0.5))                           # 3.5 mm away, above the search distance:
        res = self.record()                                                        # what the checker writes is an upper bound,
        told(res["pairs"][1], [1.9] + [4.0] * 8)
        self.assertEqual(self.probe(res)["status"], "inconsistent")                # but never below the true distance
        told(res["pairs"][1], [3.7] + [4.0] * 8)
        self.assertEqual(self.probe(res)["status"], "ok")
        del self.shapes
        for f in (lambda p: p["closest"].update(distance_mm=0.7), lambda p: p.update(certified_lower_bound_mm=0.9)):
            res = self.record()                                                    # one of them alone: a record that contradicts itself
            f(res["pairs"][0])
            d = self.decide(res)
            self.assertEqual(d["decision"], "UNDECIDED")
            self.assertIn("record_not_conforming", [x["code"] for x in d["reasons"]])

    def test_names_shared_by_two_files_are_not_a_missing_pair(self):
        from mccore import motion
        res = genuine(self.c, {("a", "x"): lambda s: 1.8 - s})
        res["pairs"].append(genuine(self.c, {("a", "x"): lambda s: 2.0 - s})["pairs"][0])
        rec = motion.checker_record(self.c, res, self.want, {"b": "x", "k": "x"})
        self.assertEqual(rec.problems, [])
        self.assertEqual(rec.bounds[("a", "b")], rec.bounds[("a", "k")])            # the smaller bound serves both
        self.assertEqual(motion.checker_record(self.c, genuine(self.c, {("a", "x"): lambda s: 1.8 - s}), self.want,
                                               {"b": "x", "k": "x"}).problems[0][:15], "pair(s) missing")

    def test_a_checker_volume_counts_only_when_the_core_measures_one(self):
        run = {"kind": "interference", "s_from": 1.0, "s_to": 1.0, "bracket_from": [0.999, 1.0], "bracket_to": [1.0, 1.0],
               "overlap_max": 0.25}
        res = self.record()
        res["pairs"][0]["contact_intervals"] = [run]
        d = self.decide(res)
        self.assertEqual(d["decision"], "UNDECIDED")
        self.assertEqual(d["interference_events"], [])
        u = [x for x in d["unresolved_intervals"] if x["why"] == "checker_volume_not_confirmed"]
        self.assertTrue(u and 0.0 <= u[0]["range_mm"][0] <= u[0]["range_mm"][1] <= 0.9999996, u)
        # a genuine one at the end of the stroke is measured there
        keep, self.shapes = self.shapes, dict(self.shapes, b=box(1.9))
        try:
            res = genuine(self.c, {("a", "b"): lambda s: max(0.0, 0.9 - s), ("a", "k"): lambda s: 2.0 - s})
            res["pairs"][0]["contact_intervals"] = [dict(run, s_from=0.9)]
            d = self.decide(res)
        finally:
            self.shapes = keep
        self.assertEqual(d["decision"], "FAIL")
        self.assertTrue(all(0.9 <= e["first_interpenetrating_s_mm"] <= 0.9999996 and e["volume_source"] == "kernel"
                            for e in d["interference_events"]))

    def test_without_a_probe_the_checkers_own_record_shows_a_range_never_a_pose(self):
        mx = {"kind": "move_probe", "status": "error", "note": "the kernel failed"}
        res = genuine(self.c, {("a", "b"): lambda s: 1.3 - s, ("a", "k"): lambda s: 2.0 - s})
        d = self.decide(res, mx)
        th = d["events"]["distance_threshold"]
        self.assertEqual((d["decision"], th["source"], d["measured_source"]), ("FAIL", "checker", "checker"))
        self.assertIsNone(th["pose"]["s_mm"])
        lo, hi = th["pose"]["station_range_mm"]
        self.assertTrue(0.9999994 < lo <= hi == 0.9999996, th)
        self.assertIsNone(d["first_event"])
        res["pairs"][0]["contact_intervals"] = [{"kind": "interference", "s_from": 0.5, "s_to": 1.0, "overlap_max": 0.25}]
        d = self.decide(res, mx)
        e = d["interference_events"][0]
        self.assertEqual((d["decision"], e["volume_source"]), ("FAIL", "checker"))
        self.assertTrue(all(0.0 <= s <= 0.9999996 for s in e["violation_interval_mm"]))
        res["pairs"].pop()                                                       # not a record of this check: no evidence
        self.assertEqual(self.decide(res, mx)["decision"], "UNDECIDED")
        # a clear record without a probe is still no PASS
        self.assertEqual(self.decide(self.record(), mx)["decision"], "UNDECIDED")

    def test_an_unsound_probe_record_is_never_used(self):
        """M1, M4, M11: the finished record is checked again, in check and in replay, by one function."""
        res = self.record()
        keep, self.shapes = self.shapes, dict(self.shapes, b=box(2.3))
        try:
            res = genuine(self.c, {("a", "b"): lambda s: 1.3 - s, ("a", "k"): lambda s: 2.0 - s})
            good = self.probe(res)
        finally:
            self.shapes = keep
        self.assertEqual(self.decide(res, good)["decision"], "FAIL")
        th = lambda m: m["events"]["distance_threshold"]                          # noqa: E731
        cases = {
            "station outside": lambda m: th(m).update(s_mm=1.0, bracket_mm=[th(m)["bracket_mm"][0], 1.0]),
            "reversed bracket": lambda m: th(m)["bracket_mm"].reverse(),
            "bracket outside": lambda m: th(m)["bracket_mm"].__setitem__(0, -0.1),
            "bracket that does not end at its witness": lambda m: th(m)["bracket_mm"].__setitem__(1, 0.95),
            "nan": lambda m: m["limiting"].__setitem__("distance_mm", math.nan),
            "infinite station": lambda m: m["limiting"].__setitem__("s_mm", math.inf),
            "limiting outside": lambda m: m["limiting"].__setitem__("s_mm", 1.0),
            "stroke": lambda m: m.__setitem__("stroke_mm", [0.0, 1.0]),
            "direction": lambda m: m.__setitem__("direction", [0.0, 1.0, 0.0]),
            "FAIL line": lambda m: m.__setitem__("fail_line_exact_mm", "0.4"),
            "missing pair": lambda m: m["pairs"].pop(),
            "duplicate pair": lambda m: m["pairs"].__setitem__(1, m["pairs"][0]),
            "event removed": lambda m: m["events"].__setitem__("distance_threshold", None),
            "event above the line": lambda m: th(m).__setitem__("distance_mm", 0.494),
            "event of another pair": lambda m: th(m).__setitem__("member_b", "z"),
            "searched range outside": lambda m: m["searched"].append({"member_a": "a", "member_b": "b", "range_mm": [0, 2],
                                                                      "why": "x", "found": False}),
            "unresolved range reversed": lambda m: m["unresolved"].append({
                "member_a": "a", "member_b": "b", "range_mm": [0.9, 0.1], "why": "x", "analysis": "contact", "note": ""}),
            "text for a number": lambda m: th(m).__setitem__("s_mm", "0.9"),
            "unknown status": lambda m: m.__setitem__("status", "fine"),
            "no record": lambda m: m.clear(),
        }
        for what, f in cases.items():
            m = copy.deepcopy(good)
            f(m)
            d = self.decide(res, m)
            self.assertEqual(d["decision"], "UNDECIDED", what)
            self.assertEqual([x["code"] for x in d["reasons"]], ["invalid_evidence_record"], what)
            self.assertEqual([e for e in d["events"].values() if e], [], what)
            self.assertIsNone(d["first_event"], what)
            self.assertIsNone(d["limiting_event"], what)


class KernelFailure17(Folder):
    """M3: the core's probe fails (the kernel raises); the checker's own record of a violation stands, its stations printed as
    ranges of the stroke, and a clear record is still no PASS. The whole report is written and printed."""

    def test_report_without_a_probe(self):
        build = install()
        from mccore import VERSION, cli, engine, motion, schema
        t = write(self.d, "kf", [box(label="a"), box(2.3, label="near"), box(1.5, 5, label="cut"), box(0, 5, label="m"),
                                 box(9, 9, 9, label="far")],
                  move("near", "a", ["near"], X, 0.0, 0.9999996, skip=["cut", "m", "far"]) +
                  move("cut", "m", ["cut"], X, 0.0, 0.9999996, skip=["a", "near", "far"]) +
                  move("clear", "a", ["far"], X, 0.0, 0.9999996, skip=["near", "cut", "m"]))
        core = schema.parse(str(t))
        real = motion.kernel_distance
        motion.kernel_distance = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("kernel failure (test)"))
        try:
            r = engine.evaluate(core, build={"version": VERSION, **build})
        finally:
            motion.kernel_distance = real
        text = cli.text_report(r)
        json.dumps(r, allow_nan=False)
        c = {k["id"]: k for k in r["checks"]}
        self.assertEqual({k: v["decision"] for k, v in c.items()}, {"near": "FAIL", "cut": "FAIL", "clear": "UNDECIDED"})
        self.assertIn("probe_error", [x["code"] for x in c["clear"]["reasons"]])
        for k in ("near", "cut"):
            b = text.split(f"\n{k}  [", 1)[1].split("\n\n", 1)[0]
            self.assertNotRegex(b, r" at s = -?\d")                                 # no pose is claimed
            for lo, hi in re.findall(r"within s = (-?[\d.]+?)\.\.(-?[\d.]+) mm", b):
                self.assertTrue(0 <= Q(lo) <= Q(hi) <= q(0.9999996), (k, lo, hi))
            self.assertIn("rounded record", b)
        self.assertIn("checker-recorded common volume", text)
        self.assertEqual(c["near"]["events"]["distance_threshold"]["source"], "checker")
        self.assertIsNone(c["cut"]["events"]["volume"])


class CommandLine17(Folder):
    """Through the shipped launcher: replay of impossible records, order independence, names that differ from the solids'
    paths, two STEP files that share a solid name, and the positive controls."""

    def forged(self, js, f, name, raw=None):
        j = copy.deepcopy(js)
        f(j)
        p = self.d / f"{name}.json"
        p.write_text(raw(json.dumps(j)) if raw else json.dumps(j))
        return self.run_cli("replay", p)

    def test_replay_never_agrees_with_an_impossible_record(self):
        t = write(self.d, "imp", [box(label="a"), box(2.3, label="b"), box(0, 0, 9, label="k")],
                  move("go", "a", ["b", "k"], X, 0.0, 0.9999996))
        r, js, out = self.check(t)
        self.assertEqual(r.returncode, 1, r.stdout[-800:] + r.stderr[-400:])
        r = self.run_cli("replay", out)
        self.assertEqual(r.returncode, 0, r.stdout[-800:])
        self.assertIn("NOT A POSE OF THE CHECK", r.stdout)                       # the checker's witness at the rounded end
        for name, text in (("nan", "NaN"), ("inf", "Infinity"), ("ninf", "-Infinity"), ("huge", "1e999")):
            r = self.forged(js, lambda j: j["checks"][0].__setitem__("measured_mm", "@"), name,
                            lambda s, text=text: s.replace('"@"', text))
            self.assertEqual(r.returncode, 2, (name, r.stdout[-300:], r.stderr[-300:]))
            self.assertIn("not finite", r.stderr)

        def everywhere(j, f):
            """The same edit in the probe record and in the public check, as a careful forger would make it."""
            f(j["checker"]["exact"]["go"]["events"]["distance_threshold"])
            c = j["checks"][0]
            e = {"s_mm": c["events"]["distance_threshold"]["pose"]["s_mm"],
                 "bracket_mm": c["events"]["distance_threshold"]["pose"]["bracket_mm"]}
            f(e)
            c["events"]["distance_threshold"]["pose"] = e
        cases = {
            "outside": lambda j: everywhere(j, lambda e: e.update(s_mm=1.0, bracket_mm=[e["bracket_mm"][0], 1.0])),
            "reversed": lambda j: everywhere(j, lambda e: e["bracket_mm"].reverse()),
            "pair": lambda j: j["checker"]["exact"]["go"]["pairs"].pop(),
            "stroke": lambda j: j["checker"]["exact"]["go"].__setitem__("stroke_mm", [0.0, 1.0]),
            "raw_stroke": lambda j: j["checker"]["result"]["procedures"][0]["operations"][0]["requirement"]["result"][
                "motion"].__setitem__("travel_mm", [0.0, 1.0]),
            "raw_pair": lambda j: j["checker"]["result"]["procedures"][0]["operations"][0]["requirement"]["result"][
                "pairs"].pop(),
        }
        for name, f in cases.items():
            r = self.forged(js, f, name)
            self.assertEqual(r.returncode, 1, (name, r.stdout[-600:], r.stderr[-300:]))
            self.assertTrue("not sound" in r.stdout or "not one of this check" in r.stdout, (name, r.stdout[-600:]))

    def test_the_checkers_record_is_held_against_itself(self):
        """review rc2, C-R: four unit cubes, a and b move 12 mm along x past c (never near) and d (0.1 mm aside at x = 9). A profile with
        a distance of 0, or with nothing but its two ends, stood beside the unchanged bound of 0.084 mm, and replay agreed, also
        with --recheck."""
        cubes = [box(label="a"), box(0, 0, 6, label="b"), box(4, 1.25, 0, label="c"), box(9, 1.1, 0, label="d")]
        r, js, out = self.check(write(self.d, "four", cubes, move("go", "g", ["c", "d"], X, 0.0, 12.0, F=0.05),
                                      groups='[groups.g]\nmembers = ["a", "b"]\nconfirmed_by = "test drawing"\n'))
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-400:])

        def pair(j, obstacle="d"):
            rows = j["checker"]["result"]["procedures"][0]["operations"][0]["requirement"]["result"]["pairs"]
            return next(p for p in rows if (p["moving"], p["obstacle"]) == ("a", obstacle))
        p = pair(js)
        self.assertEqual((len(p["profile"]) > 20, p["certified_lower_bound_mm"]), (True, 0.084375))
        self.assertGreater(p["profile"][1][1], 7.0)
        itself = {"zero": lambda q: q["profile"][1].__setitem__(1, 0.0), "ends only": lambda q: q["profile"].__setitem__(slice(1, -1), []),
                  "no profile": lambda q: q.pop("profile"), "another bound": lambda q: q.update(certified_lower_bound_mm=0.09),
                  "a lower bound": lambda q: q.update(certified_lower_bound_mm=0.05),
                  "a pose out of order": lambda q: q["profile"].insert(1, q["profile"].pop(5)),
                  "a pose left out": lambda q: q["profile"].pop(len(q["profile"]) * 8 // 12),
                  "a closest approach that is none": lambda q: q["closest"].update(distance_mm=0.2),
                  "a text for a distance": lambda q: q["profile"][1].__setitem__(1, "7.5")}
        for name, f in itself.items():
            with self.subTest(name):
                r = self.forged(js, lambda j, f=f: f(pair(j)), "raw")
                self.assertEqual(r.returncode, 1, r.stdout[-600:])
                self.assertIn("is not one of this check: pair a / d: ", r.stdout)
        whole = {"a distance above the search radius": lambda j: pair(j)["profile"][1].__setitem__(1, 7.4),
                 "a pose more": lambda j: pair(j)["profile"].insert(1, [0.25, 7.75]),
                 "another pair": lambda j: pair(j, "c")["closest"].update(travel_mm=pair(j, "c")["closest"]["travel_mm"] + 1e-6),
                 "a word": lambda j: j["checker"]["result"]["procedures"][0].update(basis="another"),
                 "the core's own search": lambda j: j["checker"]["exact"]["go"].update(note="another")}
        for name, f in whole.items():
            with self.subTest(name):
                r = self.forged(js, f, "raw")
                r = self.run_cli("replay", self.d / "raw.json", "--recheck")
                self.assertEqual(r.returncode, 1, r.stdout[-600:])
                self.assertRegex(r.stdout, r"disagree: re-run: checker\.|is not one of this check|differs")
        for f in (lambda j: None, lambda j: pair(j).update(seconds=99.0)):                                  # what every run has of its own
            self.forged(js, f, "raw")
            r = self.run_cli("replay", self.d / "raw.json", "--recheck")
            self.assertEqual(r.returncode, 0, r.stdout[-600:])
            self.assertIn("the checker's whole record", r.stdout)

    def test_recheck_lets_nothing_go_but_times_and_folders(self):
        """review rc3, C1: a field with the text "<absent>", the word that stood for a missing one, and an object in place of a time were
        not seen. Every key counts; a time is a number, and only where the checker writes one; and no text of a record stands
        for what may differ from run to run."""
        install()                                   # the digests are worked out here, with the checker's own functions
        r, js, out = self.check(write(self.d, "times", [box(label="a"), box(2.3, label="b"), box(0, 0, 9, label="k")],
                                      move("go", "a", ["b", "k"], X, 0.0, 0.5)))
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-400:])
        req = lambda j: j["checker"]["result"]["procedures"][0]["operations"][0]["requirement"]
        res = lambda j: req(j)["result"]
        seen = {"the word for a missing field": lambda j: res(j).update(uncalibrated="<absent>"),
                "an object for a time": lambda j: res(j)["pairs"][0].update(seconds={"distance_mm": 0}),
                "a time where none belongs": lambda j: res(j)["pairs"][0]["closest"].update(seconds=1.0)}
        for name, f in seen.items():
            with self.subTest(name):
                self.forged(js, f, "raw")
                r = self.run_cli("replay", self.d / "raw.json", "--recheck")
                self.assertEqual(r.returncode, 1, r.stdout[-600:])
                # (Phase 20: all three are no form of the checker's table, so replay sees them before it runs anything again)
                self.assertIn("disagree: re-derivation: the checker's record of move go is not one of this check: ", r.stdout)
        # the rest on the comparison itself, against the same record (Phase 18: record.py, which compares the whole result)
        from mccore import engine, record, schema
        inputs = schema.parse(js["input"]["file"]).inputs
        run = lambda j: record.Run(j, [i.role for i in inputs], [engine.copy_name(i) for i in inputs])
        differ = lambda j: record.compare(run(j), run(js)).differ
        for name, f in seen.items():
            c = copy.deepcopy(js)
            f(c)
            self.assertEqual([p[:7] for p, _a, _b in differ(c)], [("checker", "result", "procedures", 0, "operations", 0, "requirement")], name)
        text, times = js["checker"]["project_text"], []

        def walk(x, path=()):
            for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
                times.extend([(*path, k)] if k in ("seconds", "probe_seconds") else [])
                walk(v, (*path, k))
        walk(js)
        kinds = {tuple(int if isinstance(k, int) else k for k in t) for t in times}
        self.assertEqual(kinds, {tuple("go" if k is record.NAME else k for k in t) for t in record.EXCEPTED["time"][2]
                                 if "requirements" not in t})

        def at(c, path):
            for k in path[:-1]:
                c = c[k]
            return c
        for t in times:
            for new, same in ((99.5, True), (3, True), (0, True), (-1.0, False), (True, False), (None, False), ("0.1", False), ([], False)):
                c = copy.deepcopy(js)
                at(c, t)[t[-1]] = new
                self.assertEqual([p for p, _a, _b in differ(c)], [] if same else [t], (t, new))
            c = copy.deepcopy(js)
            del at(c, t)[t[-1]]
            self.assertEqual([(p, a) for p, a, _b in differ(c)], [(t, record.Gone)], t)
        folder = record.run_folder(js) + "/"
        c = json.loads(json.dumps(js).replace(json.dumps(folder)[1:-1], "/elsewhere/mccore-another/"))          # another run's folder,
        digest, c_digest = (record.text_digest(x["checker"]["project_text"]) for x in (js, c))                 # and the digests
        self.assertNotEqual(c["checker"]["project_text"], text)
        self.assertIn(digest, json.dumps(js["checker"]["result"]))
        c = json.loads(json.dumps(c).replace(digest, c_digest))
        c["witnesses"]["digest"] = engine.witness_digest(c["checker"]["result"])
        self.assertEqual(differ(c), [])
        for word, old in (("<tmp>/", folder), ("", folder), ("<digest of the project text>", digest), ("0" * 64, digest)):
            c = copy.deepcopy(js)
            c["checker"]["result"] = json.loads(json.dumps(c["checker"]["result"]).replace(json.dumps(old)[1:-1], word))
            self.assertTrue(differ(c), word)

    def test_a_pose_just_outside_the_stroke_is_none_of_the_check(self):
        """review rc3, C2: the stroke ends at 0.99999999951, the checker rounds the station to 1.0, and replay called it a pose of the stroke;
        and its warning in other cases named an end that was rounded as well. At either end, in any direction."""
        T, back, skew = 0.99999999951, [-1.0, 0.0, 0.0], [0.6, 0.8, 0.0]
        others = {"right": box(2.25, label="right"), "left": box(-2.25, label="left"), "near": box(1.25, label="near"),
                  "behind": box(-1.25, label="behind"), "above": box(-5.0, 2.05, 0.0, 12.0, label="above")}
        cases = {"end": ("right", X, 0.0, T, False), "end_reflected": ("left", back, 0.0, T, False),
                 "start": ("near", back, 4.9e-10, 2.0, False), "start_reflected": ("behind", X, 4.9e-10, 2.0, False),
                 "end_skew": ("above", skew, 0.0, T, False), "exact_end_skew": ("above", skew, 0.0, 1.0, True),
                 "farther": ("right", X, 0.0, 0.99999951, False), "exact_end": ("right", X, 0.0, 1.0, True),
                 "exact_start": ("near", back, 0.0, 2.0, True), "seven_decimals": ("right", X, 0.0, 1.0000004, None)}
        r, js, out = self.check(write(self.d, "ends", [box(label="a"), *others.values()], "".join(
            move(name, "a", [x], u, lo, hi, F=0.2560003, skip=[k for k in others if k != x])
            for name, (x, u, lo, hi, _inside) in cases.items())))
        self.assertEqual(r.returncode, 1, r.stdout[-800:] + r.stderr[-400:])
        self.assertEqual([c["id"] for c in js["checks"] if c["decision"] != "FAIL"], ["farther"])
        rep = self.d / "ends.replay.json"
        r = self.run_cli("replay", out, "--recheck", "--json", rep)
        self.assertEqual(r.returncode, 0, r.stdout[-600:])
        seen = set()
        for w in json.loads(rep.read_text())["witnesses"]:
            name = w["id"].split("/")[1]
            (_x, _u, lo, hi, inside), at = cases[name], w["station"]
            with self.subTest(w["id"]):
                s = q(at["recorded_station_mm"])
                self.assertEqual(at["stroke_mm"], [lo, hi])
                self.assertEqual(at["in_stroke"], q(lo) <= s <= q(hi), at)
                self.assertLessEqual(abs(q(at["replayed_station_mm"]) - s), q(1e-6))
                line = next(x for x in r.stdout.splitlines() if f" {w['id']}: " in x)
                told = re.search(r"NOT A POSE OF THE CHECK: .* lies outside the stroke \[(\S+), (\S+)\] mm", line)
                self.assertEqual(bool(told), not at["in_stroke"], line)
                if told:
                    self.assertEqual((Q(told[1]), Q(told[2])), (q(lo), q(hi)), line)
                if w["id"].endswith("/limiting") and inside is not None:                   # the closest pose is that end
                    self.assertEqual(at["in_stroke"], inside, at)
                    seen.add(name)
        self.assertEqual(seen, set(cases) - {"seven_decimals"})

    def test_order_names_and_files(self):
        import build123d as bd
        # obstacles p and q are the same solid name "x" in two files; the mover sits in a sub-assembly; the member m ties
        sub = bd.Compound(children=[box(label="body"), box(0, 5, label="arm")], label="tool")
        files = {"f1": bd.Compound(children=[sub, box(3.3, label="x")], label="one"),
                 "f2": bd.Compound(children=[box(3.3, 5, label="x"), box(9, 20, label="y")], label="two")}
        select = {"a": ("f1", "tool/body"), "m": ("f1", "tool/arm"), "p": ("f1", "x"), "q": ("f2", "x"), "far": ("f2", "y")}
        got = []
        for k, (mem, obs) in enumerate(((["a", "m"], ["p", "q", "far"]), (["m", "a"], ["far", "q", "p"]))):
            sel = dict(select if k == 0 else reversed(list(select.items())))
            t = write(self.d, f"order{k}", [], move("go", "g", obs, X, 0.0000004, 1.9999996),
                      groups=f'[groups.g]\nmembers = {json.dumps(mem)}\nconfirmed_by = "t"\n', files=files, select=sel)
            r, js, out = self.check(t)
            self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-500:])
            self.assertEqual(self.run_cli("replay", out, "--recheck").returncode, 0)
            c = js["checks"][0]
            self.assertEqual(c["coverage"]["core_probe"]["checker_record"]["problems"], [])
            got.append({f: c[f] for f in ("decision", "events", "first_event", "earliest_event", "limiting_event", "measured_mm",
                                          "unresolved_intervals", "interference_events", "reasons", "action")})
        self.assertEqual(got[0], got[1])
        fe = got[0]["first_event"]
        self.assertAlmostEqual(fe["pose"]["s_mm"], 1.806, delta=1e-5)           # 3.3 - 1 - 0.494
        pairs = {(fe["member_a"], fe["member_b"])} | {(t["member_a"], t["member_b"]) for t in fe["tied_pairs"]}
        self.assertEqual(pairs, {("a", "p"), ("m", "q")})
        self.assertEqual((fe["member_a"], fe["member_b"]), ("a", "p"))
        # a skipped pair carries its reason: the checker's record was understood although no name equals its path
        self.assertTrue(any(p["skipped"] for p in c["coverage"]["core_probe"]["pairs"]))

    def test_positive_controls_keep_their_power(self):
        parts = [box(label="a"), box(2.5060114, label="pass_end"), box(0, 0, 5, label="a1"), box(4, 0, 5, label="hit"),
                 box(0, 0, 10, 0.04, 1, 1, label="pin"), box(37.173, 0, 10, 0.04, 1, 1, label="post"),
                 box(5, 5, 20, label="core_"), box(0, 0, 15, 20, 20, 20, label="block")]
        parts[6].label = "inner"
        names = [p.label for p in parts]
        rest = lambda *own: [n for n in names if n not in own]                    # noqa: E731
        t = write(self.d, "pos", parts,
                  move("clear", "a", ["pass_end"], X, 0.0, 0.9999996, skip=rest("a", "pass_end")) +
                  move("hit", "a1", ["hit"], X, 0.0000004, 9.0, skip=rest("a1", "hit")) +
                  move("needle", "pin", ["post"], X, 0.0, 100.0, F=0.002, skip=rest("pin", "post")) +
                  move("inside", "inner", ["block"], X, 0.0, 3.0, skip=rest("inner", "block")))
        r, js, out = self.check(t)
        self.assertEqual(r.returncode, 1, r.stderr[-500:])
        c = {k["id"]: k for k in js["checks"]}
        self.assertEqual({k: v["decision"] for k, v in c.items()},
                         {"clear": "PASS", "hit": "FAIL", "needle": "FAIL", "inside": "FAIL"})
        self.assertGreaterEqual(c["clear"]["lower_bound_mm"], 0.50601)
        for i, kind, at in (("hit", "first_below_fail_line", 2.506), ("needle", "first_interference", 37.133),
                            ("inside", "first_below_fail_line", 0.0)):
            fe = c[i]["first_event"]
            self.assertTrue(fe and fe["kind"] == kind and fe["established"], (i, c[i]["first_event_note"]))
            lo, hi = fe["pose"]["bracket_mm"]
            self.assertTrue(lo <= at + 1e-9 and at <= hi + 1e-9 and hi - lo <= 1e-5, (i, fe["pose"]))
        self.assertEqual(self.run_cli("replay", out, "--recheck").returncode, 0)


if __name__ == "__main__":
    unittest.main()
