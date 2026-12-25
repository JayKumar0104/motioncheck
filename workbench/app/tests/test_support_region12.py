"""phase12/SPEC.md P12-E1: declared planar support regions for lift-off (support = "region").

Synthetic fixtures (declared test geometry, generated here):
- `split`: a block whose underside is two coplanar faces (a groove across it) rests on one pad that spans both. Only
  one pair is declared. Face rule: the second face is an undeclared area contact (FAIL). Region rule: PASS.
- `two_pads`: the same block on two separate pads; only pad A is declared. The second face rests on pad B, a base face
  outside the region: FAIL under both rules.
- `nub`: the split block with a 0.01 mm nub sinking into the pad: never PASS under the region rule.
- `side_wall`: the block also touches the pad's side wall (an adjacent, undeclared base face): FAIL under both rules.
- `semantic`: switching a requirement to support = "region" is a changed requirement: never counted as resolved.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MC = os.path.join(ROOT, "bin", "motioncheck")


def _box(bd, x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def _solid(bd, shape, label):
    s = bd.Solid(shape.solids()[0].wrapped)
    s.label = label
    return s


def make(kind, path):
    import build123d as bd
    block = _box(bd, 0, 0, 10, 40, 20, 20) - _box(bd, 18, -1, 9, 22, 21, 11)          # groove X 18..22: two undersides
    if kind == "nub":
        block = block + _box(bd, 30, 9, 9.99, 32, 11, 10)
    if kind == "two_pads":
        base = _box(bd, -10, -10, 0, 60, 30, 2) + _box(bd, -2, 2, 2, 16, 18, 10) + _box(bd, 24, 2, 2, 42, 18, 10)
    elif kind == "side_wall":
        base = _box(bd, -10, -10, 0, 60, 30, 2) + _box(bd, -2, 2, 2, 42, 18, 10) + _box(bd, 40, -5, 2, 45, 25, 15)
    else:
        base = _box(bd, -10, -10, 0, 60, 30, 2) + _box(bd, -2, 2, 2, 42, 18, 10)          # one pad under both faces
    root = bd.Compound(children=[_solid(bd, base, "base"), _solid(bd, block, "block")])
    root.label = kind
    assert bd.export_step(root, path, timestamp="2026-12-13T00:00:00")


PROJECT = """[project]
name = "P12-E1 {kind} ({support})"
units = "mm"
[inputs]
a = "{step}"
[parts]
base = {{ input = "a", select = "base" }}
block = {{ input = "a", select = "block" }}
[seats.rest]
moving = "block"
base = "base"
normal = [0, 0, 1]
{support_line}basis = "declared test geometry: the block rests on the pad top (Z 10)"
[[seats.rest.pair]]
name = "left"
moving_near_mm = [8, 10, 10]
base_near_mm = [8, 10, 10]
[[state]]
id = "s"
present = "*"
[[procedure]]
id = "p"
basis = "lift the block"
[[procedure.operation]]
id = "lift"
state = "s"
kind = "lift_off"
seat = "rest"
to_mm = 12
min_clearance_mm = 0.2
near_seat_mm = 0.5
near_seat_floor_mm = 0.05
obstacles = "*"
basis = "declared test values"
"""


class SupportRegion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="mc-p12e1-")
        cls.steps = {}
        for k in ("split", "two_pads", "nub", "side_wall"):
            p = os.path.join(cls.dir, f"{k}.step")
            make(k, p)
            cls.steps[k] = p

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_case(self, kind, support, baseline=None):
        line = f'support = "{support}"\n' if support else ""
        p = os.path.join(self.dir, f"{kind}_{support or 'faces'}.toml")
        with open(p, "w") as fh:
            fh.write(PROJECT.format(kind=kind, support=support or "faces", step=self.steps[kind], support_line=line))
        out = p.replace(".toml", ".json")
        argv = [MC, "project", "check", p, "--out", out] + (["--baseline", baseline] if baseline else [])
        rc = subprocess.run(argv, capture_output=True, text=True, timeout=600).returncode
        with open(out) as fh:
            res = json.load(fh)
        op = res["procedures"][0]["operations"][0]
        return rc, op["verdict"], op, out, res

    @staticmethod
    def codes(op):
        return [r.get("code") for r in op["requirement"]["reasons"]]

    def test_split_underside(self):
        rc, v, op, _, _ = self.run_case("split", None)
        self.assertEqual(v, "FAIL")
        self.assertIn("undeclared_contact", self.codes(op))
        rc, v, op, _, _ = self.run_case("split", "region")
        self.assertEqual(v, "PASS", self.codes(op))
        contacts = op["requirement"]["result"]["seated"]["contacts"]
        self.assertTrue(any(c.get("support_region") for c in contacts))

    def test_undeclared_second_pad_fails(self):
        for support in (None, "region"):
            rc, v, op, _, _ = self.run_case("two_pads", support)
            self.assertEqual(v, "FAIL", (support, self.codes(op)))
            self.assertIn("undeclared_contact", self.codes(op))

    def test_penetrating_nub_never_passes(self):
        rc, v, op, _, _ = self.run_case("nub", "region")
        self.assertNotEqual(v, "PASS", self.codes(op))
        self.assertEqual(v, "FAIL", self.codes(op))

    def test_adjacent_side_wall_fails(self):
        for support in (None, "region"):
            rc, v, op, _, _ = self.run_case("side_wall", support)
            self.assertEqual(v, "FAIL", (support, self.codes(op)))

    def test_switch_to_region_is_a_changed_requirement(self):
        _, v0, _, before, _ = self.run_case("split", None)
        self.assertEqual(v0, "FAIL")
        _, v1, _, after, res = self.run_case("split", "region", baseline=before)
        self.assertEqual(v1, "PASS")
        text = json.dumps(res["comparison"])
        self.assertNotIn('"verified_fix"', text)
        self.assertEqual((res["comparison"]["summary"]["fail_to_pass"], res["comparison"]["summary"]["fail_before_pass_after_count"]), ([], 0))
        self.assertIn("requirement_changed", text)

    def test_setup_errors(self):
        p = os.path.join(self.dir, "bad.toml")
        with open(p, "w") as fh:
            fh.write(PROJECT.format(kind="split", support="bogus", step=self.steps["split"],
                                    support_line='support = "everywhere"\n'))
        r = subprocess.run([MC, "project", "check", p, "--out", p + ".json"], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual(r.returncode, 3)
        with open(p + ".json") as fh:
            self.assertIn("support must be", json.dumps(json.load(fh)))


if __name__ == "__main__":
    unittest.main()
