"""`motioncheck holes` : six fixture variants through the
motioncheck CLI against hand-derived expected verdicts, plus the setup-error contract.
Reads tests/fixtures/pcbfit; writes only to a temp dir.   bin/py -m unittest discover -s tests"""
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from motioncheck import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "pcbfit")


class HolesIntegrated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mc-holes-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return cli.main(list(argv))

    def test_fixture_variants_match_expected(self):
        codes = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}
        for name in ("nominal", "shifted", "near_threshold", "unpaired", "lifted", "slot"):
            with open(os.path.join(FIX, "expected", f"{name}.json")) as fh:
                want = json.load(fh)
            want_v = want.get("verdict") or want.get("expected", {}).get("verdict")
            out = os.path.join(self.tmp, f"{name}.json")
            code = self.run_cli("holes", "check", os.path.join(FIX, f"{name}.toml"), "--quiet", "--out", out)
            with open(out) as fh:
                got = json.load(fh)
            self.assertEqual(got["verdict"], want_v, name)
            self.assertEqual(code, codes[want_v], name)

    def test_bad_rule_is_inconclusive_with_json(self):
        bad = os.path.join(self.tmp, "bad.toml")
        with open(bad, "w") as fh:
            fh.write("[check]\nkind = 'holes'\n")
        out = os.path.join(self.tmp, "bad.json")
        self.assertEqual(self.run_cli("holes", "check", bad, "--out", out), 3)
        with open(out) as fh:
            self.assertEqual(json.load(fh)["verdict"], "INCONCLUSIVE")


class Amounts(unittest.TestCase):
    """The advice for a hole is all that it needs for a PASS, and no more than that: one hole of the fixture board is given an offset and a size, the board (or
    the screw) is made as the sentence says it, and the check runs on the new file. PASS takes c = r_hole - r_screw - e >= min + band and e <= max - band.
    (Before, a hole that is off its axis was enlarged as if it were centred: offset 0.10, hole 3.2, min 0.10 gave 3.21, that is c = 0.005; and of an offset and
    a size that both fail only the offset was named.)"""

    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, FIX)
        cls.addClassCleanup(sys.path.remove, FIX)
        import make_fixtures
        cls.make, cls.n = make_fixtures, 0
        cls.tmp = tempfile.mkdtemp(prefix="mc-amounts-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)

    def check(self, d, dx, dy, lift=0.0, screw=3.0, least=0.05, most=0.25, top=6.0):
        """Hole 1 has the diameter d and stands off by (dx, dy); the others are nominal, with a hole that is wide enough."""
        from build123d import Align, Compound, Cylinder, Location, Pos, export_step
        M = self.make
        type(self).n += 1
        base = M.enclosure(M.HOLES)
        base.label = "enclosure_base"
        pcb = M.board([])
        for k, (x, y) in enumerate(M.HOLES):
            pcb = pcb - Pos(x + dx * (k == 0), y + dy * (k == 0), 0) * Cylinder(d / 2 if k == 0 else 2.0, M.BOARD_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
        pcb.label = "pcb"
        board = Compound(children=[pcb], label="board_assy")
        board.location = Location((0, 0, M.BOSS_TOP + lift))
        step = os.path.join(self.tmp, f"{self.n}.step")
        export_step(Compound(children=[base, board], label="scene"), step)
        rule = M.RULE.format(name="scene", step=step).replace("diameter = 3.0", f"diameter = {screw}").replace("min_radial_clearance = 0.05", f"min_radial_clearance = {least}")
        rule = rule.replace("max_offset = 0.25", f"max_offset = {most}").replace("[2.4, 6.0]", f"[2.4, {top}]")
        with open(step + ".toml", "w") as fh:
            fh.write(rule)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            cli.main(["holes", "check", step + ".toml", "--quiet", "--out", step + ".json"])
        with open(step + ".json") as fh:
            got = json.load(fh)
        one = [h for h in got["holes"] if h["center_seat_xyz"][0] > 0 and h["center_seat_xyz"][1] > 0]
        self.assertEqual(len(one), 1)
        return one[0]

    def told(self, h):
        import re
        text = h["advice"]["change"]
        move = {a: float(x) for x, a in re.findall(r"([+-]\d+\.\d+) mm in ([XY])", text.split("or move the board hole by")[1])} if "move the board hole by" in text else {}
        wide, screw = re.search(r"enlarge the .* board hole from d [\d.]+ to at least (\d+\.\d+) mm", text), re.search(r"screw of at most d (\d+\.\d+) mm", text)
        lift = re.search(r"lower the board by (\d+\.\d+) mm \(at least (\d+\.\d+) mm\)", text)
        return text, move, wide and float(wide[1]), screw and float(screw[1]), lift and (float(lift[1]), float(lift[2]))

    def test_a_hole_that_is_off_its_axis_and_too_small(self):
        h = self.check(3.2, 0.1, 0.0, least=0.10, most=0.15)
        text, move, wide, screw, _ = self.told(h)
        self.assertEqual((h["status"], move, wide, screw), ("FAIL", {}, 3.411, 2.789), text)                     # 3.410 and 2.790, and a hair
        for d, sc, want in ((wide, 3.0, "PASS"), (wide - 0.002, 3.0, "INCONCLUSIVE"), (3.2, screw, "PASS"), (3.2, screw + 0.002, "INCONCLUSIVE")):
            self.assertEqual(self.check(d, 0.1, 0.0, screw=sc, least=0.10, most=0.15)["status"], want, (d, sc))

    def test_both_wrong_and_other_scenes(self):
        import random
        rnd, seen = random.Random(48), set()
        scenes = [(3.05, 0.3, 0.0, 0.0, 0.10, 0.15), (3.08, 0.05, 0.0, 0.0, 0.05, 0.25), (3.2, 0.5, -0.37, 0.0, 0.05, 0.25), (3.3, 0.0, 0.0, 0.3, 0.05, 0.25), (3.04, 0.6, 0.2, 0.25, 0.05, 0.25)]
        for _ in range(9):
            scenes.append((round(rnd.uniform(3.02, 3.6), 3), rnd.uniform(-0.6, 0.6) * rnd.randrange(2), rnd.uniform(-0.6, 0.6), rnd.choice((0.0, 0.0, 0.2)), round(rnd.uniform(0.02, 0.2), 3), 0.2))
        for d, dx, dy, lift, least, most in scenes:
            h = self.check(d, dx, dy, lift, least=least, most=most)
            if h["status"] == "PASS":
                continue
            text, move, wide, _, down = self.told(h)
            after = (wide or d, dx + move.get("X", 0.0), dy + move.get("Y", 0.0), lift - (down[0] if down else 0.0))
            again = self.check(*after, least=least, most=most)
            self.assertEqual(again["status"], "PASS", (text, again.get("reasons"), after))
            if wide:
                self.assertNotEqual(self.check(wide - 0.002, *after[1:], least=least, most=most)["status"], "PASS", text)
            if down:
                self.assertEqual([self.check(*after[:3], lift - down[1] + x, least=least, most=most)["status"] == "PASS" for x in (0.0, 0.002)], [True, False], text)
            seen.add((bool(move), bool(wide), bool(down)))
        self.assertTrue({(True, True, False), (True, False, False), (False, True, False), (False, False, True), (True, True, True)} <= seen, seen)

    def test_a_hole_out_of_the_range_of_the_rule(self):
        from motioncheck.holes import advice
        from types import SimpleNamespace as N
        h = self.check(3.05, 0.0, 0.0, least=0.1)
        rule = N(band=0.005, min_clearance=0.1, max_offset=0.25, max_gap=0.1, max_angle_deg=0.5, hole_range=(2.4, 3.1), search_radius=1.5)
        self.assertIn("hole_diameter_range ends at 3.10 mm and has to include it", advice.hole_advice(h, rule)["change"])
        self.assertNotIn("hole_diameter_range", h["advice"]["change"])

    def test_a_tilted_axis(self):
        """The mount is moved at the seat; the far face keeps what the tilt adds. Worked out from the record alone."""
        import math
        import random
        from types import SimpleNamespace as N
        from motioncheck.holes import advice
        rnd, some = random.Random(9), 0
        for _ in range(3000):
            seat, tilt = [rnd.uniform(-0.6, 0.6), rnd.uniform(-0.6, 0.6)], [rnd.uniform(-0.05, 0.05), rnd.uniform(-0.05, 0.05)]
            far = [a + b for a, b in zip(seat, tilt)]
            e, rb, least = max(math.hypot(*seat), math.hypot(*far)), rnd.uniform(1.5, 1.9), 0.05
            c = rb - 1.5 - e
            tests = {"offset": "clear" if e <= 0.195 else "violation", "clearance": "clear" if c >= least + 0.005 else "violation"}
            h = {"name": "H", "id": "H", "tests": tests, "offset_mm": round(e, 6), "clearance_mm": round(c, 6), "board_hole": {"axis": [0, 0, 1], "radius": rb}, "board_part": "pcb",
                 "offset_vector_seat_xyz": [round(x, 6) for x in seat] + [0.0], "offset_vector_far_xyz": [round(x, 6) for x in far] + [0.0], "center_seat_xyz": [0, 0, 0]}
            rule = N(band=0.005, min_clearance=least, max_offset=0.2, max_gap=0.1, max_angle_deg=0.5, hole_range=(2.4, 9.0), search_radius=1.5)
            h["offset_in_plane"] = advice._offset(h, rule)
            text, move, wide, _, _ = self.told({"advice": advice.hole_advice(h, rule)}) if "violation" in tests.values() else ("", {}, None, None, None)
            if not text:
                continue
            some += 1
            left = [x - move.get(a, 0.0) for x, a in zip(seat, "XY")]
            e2 = max(math.hypot(*left), math.hypot(*(a + b for a, b in zip(left, tilt))))
            self.assertGreaterEqual((wide / 2 if wide else rb) - 1.5 - e2, least + 0.005, text)
            if wide:
                self.assertLess(wide / 2 - 0.001 - 1.5 - e2, least + 0.005, text)
        self.assertGreater(some, 1000)


if __name__ == "__main__":
    unittest.main()
