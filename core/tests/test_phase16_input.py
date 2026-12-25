"""Phase 16 C1 (lead): numeric input is validated as the declared decimal before any binary rounding; one direction
policy (|d| within 1e-9 of 1, exactly; the unit vector is the direction everywhere); the stroke span is the exact
difference of the declared stations; every member's moved corners are bounded exactly with an outward allowance.

Parsing and domain only: no kernel call and no STEP file is read (the domain tests use synthetic boxes). Run with the
qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "src" if (ROOT / "src" / "mccore").is_dir() else ROOT
sys.path.insert(0, str(SRC))

from mccore import engine, schema  # noqa: E402
from mccore.errors import InputRefused  # noqa: E402

HEAD = '''schema="motioncheck.core/1"
[project]
name="gauge"
units="mm"
[inputs.x]
file="gauge.step"
sha256="''' + "0" * 64 + '''"
[parts.a]
input="x"
select="a"
confirmed_by="gauge drawing"
[parts.b]
input="x"
select="b"
confirmed_by="gauge drawing"
'''
MOVE = '''[[move]]
id="m"
moving="{mv}"
obstacles=["b"]
direction={d}
from_mm={f0}
to_mm={f1}
min_clearance_mm={fl}
band_mm={bd}
basis="gauge"
'''


class C1(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mccore-c1-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def parse(self, d="[1, 0, 0]", f0="0", f1="500", fl="0.5", bd="0.005", group=False):
        text = HEAD
        if group:
            text += '[parts.c]\ninput="x"\nselect="c"\nconfirmed_by="gauge drawing"\n'
            text += '[groups.car]\nmembers=["a","c"]\nconfirmed_by="gauge drawing"\n'
        text += MOVE.format(mv="car" if group else "a", d=d, f0=f0, f1=f1, fl=fl, bd=bd)
        p = self.tmp / "in.core.toml"
        p.write_text(text)
        return schema.parse(p)

    def codes(self, **kw):
        with self.assertRaises(InputRefused) as cm:
            self.parse(**kw)
        return {r["code"] for r in cm.exception.reasons}

    @staticmethod
    def domain(core, boxes):
        chosen = {k: {"slot": "x", "path": k, "bbox": bb, "thickness_mm": 1.0} for k, bb in boxes.items()}
        return engine.domain_check(core, chosen)

    # ---- stroke span: exact declared decimals
    def test_tiny_negative_excursion_is_outside(self):
        core = self.parse(f0="-1e-14", f1="500")
        m = core.checks[0]
        self.assertEqual(m.from_dec, Decimal("-1E-14"))
        self.assertEqual(500.0 - (-1e-14), 500.0)                      # the binary subtraction loses the excursion
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("stroke above 500.0 mm" in x and "500.00000000000001" in x for x in r), r)

    def test_tiny_positive_excursion_is_inside(self):
        core = self.parse(f0="1e-14", f1="500")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertFalse(any("stroke" in x for x in r), r)

    def test_scientific_notation_is_exact(self):
        for f0, f1 in (("-1E-14", "5E2"), ("-1e-14", "5.0e2"), ("-0.00000000000001", "500.0")):
            core = self.parse(f0=f0, f1=f1)
            r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
            self.assertTrue(any("stroke above" in x for x in r), (f0, f1, r))

    def test_cancellation_legal_exact_limit(self):
        # 581.7195119 - 81.7195119 is exactly 500 as declared, but 500.00000000000006 in binary: legal, never refused
        self.assertGreater(581.7195119 - 81.7195119, 500.0)
        core = self.parse(f0="81.7195119", f1="581.7195119")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertFalse(any("stroke" in x for x in r), r)

    def test_cancellation_illegal_by_one_digit(self):
        core = self.parse(f0="0.1", f1="500.1000000001")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("stroke above" in x for x in r), r)

    def test_legal_exact_limits(self):
        core = self.parse(f0="0", f1="500", fl="50", bd="0.005")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertEqual(r, [])
        core = self.parse(fl="50.000000000001")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("floor above" in x for x in r), r)
        self.assertIn("band_too_small", self.codes(bd="0.004999999999999999"))

    # ---- one direction policy
    def test_direction_is_normalized_once(self):
        self.assertEqual(self.parse(d="[0.9999999991, 0, 0]").checks[0].direction, (1.0, 0.0, 0.0))
        self.assertEqual(self.parse(d="[1.0000000009, 0, 0]").checks[0].direction, (1.0, 0.0, 0.0))
        self.assertEqual(self.parse(d="[0.6, 0.8, 0]").checks[0].direction, (0.6, 0.8, 0.0))
        u = self.parse(d="[0, 0, -1]").checks[0].direction
        self.assertEqual(u, (0.0, 0.0, -1.0))
        u = self.parse(d="[-0.0, 1, 0]").checks[0].direction
        self.assertEqual(str(u[0]), "0.0")                                 # never a negative zero
        m = self.parse(d="[0.9999999991, 0, 0]").checks[0]
        self.assertEqual(m.direction_declared, (Decimal("0.9999999991"), Decimal(0), Decimal(0)))

    def test_non_unit_direction_refused(self):
        for d in ("[0.999999998, 0, 0]", "[3, 4, 0]", "[0, 0, 0]", "[1.000000002, 0, 0]"):
            self.assertIn("not_unit", self.codes(d=d), d)

    def test_raw_vs_normalized_direction_bounds(self):
        # coord1 (review rc3 C1): unit travel ends at 2000.0000002; the raw vector would end at 1999.99999975
        core = self.parse(d="[0.9999999991, 0, 0]", f0="0", f1="500")
        r = self.domain(core, {"a": [[1499.0000002, 0, 0], [1500.0000002, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("a at s = 500" in x and "beyond" in x for x in r), r)

    # ---- negative stations, reverse direction, every member
    def test_negative_strokes(self):
        core = self.parse(d="[-1, 0, 0]", f0="-500", f1="0")
        r = self.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertEqual(r, [])
        self.assertIn("unordered", self.codes(f0="0", f1="-1"))
        core = self.parse(d="[-1, 0, 0]", f0="0", f1="500")
        r = self.domain(core, {"a": [[-1500.0000002, 0, 0], [-1499.0000002, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("a at s = 500" in x for x in r), r)

    def test_exact_coordinate_limit_is_withheld_conservatively(self):
        # a box reaching exactly 2000 mm is withheld (real boxes also carry the kernel's tolerance padding);
        # one ending at 1999.9 is inside
        core = self.parse(f0="0", f1="500")
        r = self.domain(core, {"a": [[1499, 0, 0], [1500, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertTrue(any("beyond" in x for x in r), r)
        r = self.domain(core, {"a": [[1498.9, 0, 0], [1499.9, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})
        self.assertEqual(r, [])

    def test_every_group_member_both_ends(self):
        core = self.parse(group=True, f0="-10", f1="490")
        boxes = {"a": [[0, 0, 0], [1, 1, 1]], "c": [[1509.0000002, 0, 0], [1510.0000002, 1, 1]],
                 "b": [[-100, 0, 0], [-99, 1, 1]]}
        r = self.domain(core, boxes)
        self.assertTrue(any("c at s = 490" in x for x in r), r)
        self.assertFalse(any(" a at s" in x for x in r), r)
        boxes["c"] = [[1509.0000002 - 1000, 0, 0], [1510.0000002 - 1000, 1, 1]]
        boxes["a"] = [[-1990.0000002, 0, 0], [-1989.0000002, 1, 1]]          # at s = -10 a reaches -2000.0000002
        r = self.domain(core, boxes)
        self.assertTrue(any("a at s = -10" in x for x in r), r)


if __name__ == "__main__":
    unittest.main()


class C4Constants(unittest.TestCase):
    """Phase 16 C4: the validator accepts exactly the record tools/build_release.py writes."""

    def test_builder_and_validator_agree(self):
        import importlib.util
        from mccore import bootstrap
        spec = importlib.util.spec_from_file_location("build_release_for_test", ROOT / "tools" / "build_release.py")
        br = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(br)
        self.assertEqual(br.STATUS, bootstrap.MANIFEST_STATUS)
        self.assertEqual(br.NAME, bootstrap.MANIFEST_NAME)
        self.assertEqual(br.TARGET, bootstrap.EXPECTED_TARGET)
        self.assertEqual(br.ROUTES, bootstrap.EXPECTED_ROUTES)
        self.assertEqual(sorted(br.EXECUTABLES), sorted(bootstrap.EXPECTED_EXECUTABLES))
        man = br.manifest({"a.txt": b"x", "vendor/motioncheck/__init__.py": b"y"}, "9.9", ["motioncheck"],
                          {"motioncheck/__init__.py": __import__("hashlib").sha256(b"y").hexdigest()})
        self.assertEqual(set(man), set(bootstrap.MANIFEST_KEYS))


@unittest.skipUnless((ROOT / "MANIFEST.json").is_file(), "needs a built distribution (MANIFEST.json): run in the "
                     "built tree, as tools/ci_local.sh and the release regression do")
class C4Manifest(unittest.TestCase):
    """Phase 16 C4 (review rc3 C4): every malformed manifest is refused with exit 5, one line and no traceback, by
    every entry point; the genuine manifest still runs."""

    @classmethod
    def setUpClass(cls):
        import json as _json
        cls.tmp = Path(tempfile.mkdtemp(prefix="mccore-c4-"))
        cls.dist = cls.tmp / "pkg"
        shutil.copytree(ROOT, cls.dist, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        cls.original = (cls.dist / "MANIFEST.json").read_bytes()
        cls.man = _json.loads(cls.original)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_cli(self, argv, module=False):
        import os
        import subprocess
        env = {k: v for k, v in os.environ.items() if k not in ("MCCORE_CHECKER_ROOT", "PYTHONPATH")}
        env["MCCORE_PYTHON"] = sys.executable
        cmd = [sys.executable, "-B", "-m", "mccore", *argv] if module else [str(self.dist / "bin" / "mccore"), *argv]
        return subprocess.run(cmd, cwd=self.dist if module else self.tmp, env=env, capture_output=True, text=True,
                              timeout=300)

    def test_malformed_manifests_refused_by_every_entry_point(self):
        import json as _json
        m = self.man
        cases = {"absent": None, "empty object": {}, "empty build_id": dict(m, build_id=""),
                 "build_id not derived": dict(m, build_id="0" * 16), "files_sha256 x": dict(m, files_sha256="x"),
                 "checker_modules [{}]": dict(m, checker_modules=[{}]), "version next": dict(m, version="next"),
                 "extra field": dict(m, extra=1), "missing routes": {k: v for k, v in m.items() if k != "routes"},
                 "files not a map": dict(m, files=[]), "status changed": dict(m, status="RELEASED"),
                 "pins type": dict(m, checker_source_pins=[]), "target changed": dict(m, target={}),
                 "not an object": [m],
                 # Phase 16 rc2 (review rc1 C4): the derived executables list exactly, and unambiguous keys
                 "executables empty": dict(m, executables=[]),
                 "executables missing bin/mccore": dict(m, executables=[e for e in m["executables"]
                                                                        if e != "bin/mccore"]),
                 "duplicate key": '{"version": false, ' + self.original.decode()[1:]}
        mp = self.dist / "MANIFEST.json"
        try:
            for name, data in cases.items():
                if data is None:
                    mp.unlink()
                elif isinstance(data, str):
                    mp.write_text(data)
                else:
                    mp.write_text(_json.dumps(data))
                for argv, module in ((["help"], False), (["version"], False), (["--help"], False), (["-h"], False),
                                     ([], False), (["selftest"], False), (["check", "x.core.toml"], False),
                                     (["--help"], True)):
                    r = self.run_cli(argv, module)
                    out = r.stdout + r.stderr
                    with self.subTest(case=name, argv=argv, module=module):
                        self.assertEqual(r.returncode, 5, out[-400:])
                        self.assertNotIn("Traceback", out)
                        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
                mp.write_bytes(self.original)
        finally:
            mp.write_bytes(self.original)

    def test_genuine_manifest_runs(self):
        r = self.run_cli(["version"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_cli(["--help"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Rc2Precision(unittest.TestCase):
    """Phase 16 rc2 (review rc1 C2, C5): range and norm decisions keep every accepted exponent; an unreadable number
    is refused per field (exit 2), never a traceback."""

    def setUp(self):
        self.c1 = C1()
        self.c1.tmp = Path(tempfile.mkdtemp(prefix="mccore-rc2-"))

    def tearDown(self):
        shutil.rmtree(self.c1.tmp, ignore_errors=True)

    def dom(self, **kw):
        core = self.c1.parse(**kw)
        return C1.domain(core, {"a": [[100, 0, 0], [101, 1, 1]], "b": [[0, 0, 0], [1, 1, 1]]})

    def test_extreme_exponents_stay_outside(self):
        for f0, f1 in (("-1e-90", "500"), ("-500", "1e-90"), ("-1e-300", "500")):
            r = self.dom(f0=f0, f1=f1)
            self.assertTrue(any("stroke above" in x for x in r), (f0, f1, r))
        self.assertEqual(self.dom(f0="0", f1="500"), [])
        self.assertEqual(self.dom(f0="1e-90", f1="500"), [])

    def test_norm_exactly_at_and_beyond_the_tolerance(self):
        self.assertEqual(self.c1.parse(d="[1.000000001, 0, 0]").checks[0].direction, (1.0, 0.0, 0.0))  # |d| = 1+1e-9
        with self.assertRaises(InputRefused) as cm:
            self.c1.parse(d="[1.000000001, 1e-40, 0]")                       # |d|^2 exceeds (1+1e-9)^2 by 1e-80
        self.assertIn("not_unit", {r["code"] for r in cm.exception.reasons})
        with self.assertRaises(InputRefused):
            self.c1.parse(d="[0.9999999989, 0, 0]")                            # |d| = 1 - 1.1e-9

    def test_unreadable_exponent_is_a_field_refusal(self):
        with self.assertRaises(InputRefused) as cm:
            self.c1.parse(f0="1e999999999999999999999999999")
        reasons = cm.exception.reasons
        self.assertTrue(any(r["code"] == "number_out_of_range" and r["path"] == "move[0].from_mm" for r in reasons),
                        reasons)


class Rc3Exactness(unittest.TestCase):
    """Phase 16 rc3 (review rc2 C1, C5): decision lines and advice are exact for every accepted exponent; a replayed
    result with a repeated key is refused."""

    def test_extreme_floor_is_not_dropped(self):
        from mccore import policy
        self.assertEqual(policy.decide(floor=1e-100, band=0.005, lower_bound=0.00601)[0], "UNDECIDED")
        self.assertEqual(policy.decide(floor=1e-100, band=0.005, lower_bound=0.006011)[0], "PASS")
        self.assertEqual(policy.decide(floor=0.5, band=0.005, lower_bound=0.50601)[0], "PASS")
        self.assertEqual(policy.decide(floor=0.5, band=0.005, measured=0.4939999, lower_bound=0.4939999)[0], "FAIL")

    def test_duplicate_key_result_is_refused(self):
        from mccore import replay
        tmp = Path(tempfile.mkdtemp(prefix="mccore-rc3-"))
        try:
            p = tmp / "r.json"
            p.write_text('{"overall": "PASS", "schema": "motioncheck.core.result/1", "overall": "FAIL"}')
            orig = replay.runtime.qualify
            replay.runtime.qualify = lambda: None
            try:
                with self.assertRaises(InputRefused) as cm:
                    replay.replay(p)
            finally:
                replay.runtime.qualify = orig
            self.assertEqual(cm.exception.code, "ambiguous_result")
            p.write_text('{"schema": "motioncheck.core.result/1", "checks": [{"id": "a", "id": "b"}]}')
            replay.runtime.qualify = lambda: None
            try:
                with self.assertRaises(InputRefused):
                    replay.replay(p)
            finally:
                replay.runtime.qualify = orig
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
