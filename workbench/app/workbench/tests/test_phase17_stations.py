"""Phase 17: strokes whose ends have more than six decimals. The checker writes stations to 6 decimals, so the poses it
evaluated at such ends are recorded just outside the stroke. The evidence document must not place anything there.

    bin/py -m unittest workbench.tests.test_phase17_stations            (from the repository root)

Real checker runs on two boxes; the distance is 3 - s, so every expected number is written out here.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from workbench.server import evidence as E

LO, HI = 0.1234564, 1.2345676            # recorded as 0.123456 and 1.234568: both outside
RULE = """[check]
name = "off-grid ends"
assembly = "gap.step"
[motion]
moving = ["slider"]
direction = [%d, 0, 0]
start = %r
travel = %r
[clearance]
min = %r
band = 0.005
obstacles = ["*"]
"""


def stations(m):
    """(where, value) of every station of a motion document."""
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                here = f"{path}.{k}"
                if k in ("value", "s_mm", "lo", "hi") and isinstance(v, (int, float)):
                    out.append((here, v))
                elif k in ("bracket", "bracket_mm", "interval", "covers") and isinstance(v, list):
                    out.extend((here, y) for y in v)
                elif k in ("envelope", "points") and isinstance(v, list) and v and isinstance(v[0], list) and len(v[0]) == 2:
                    out.extend((here, p[0]) for p in v)
                else:
                    walk(v, here)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
    walk({k: v for k, v in m.items() if k not in ("param", "translation")}, "motion")
    return out


class OffGridEnds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import build123d as bd
        from motioncheck.cli import main
        cls.dir = tempfile.mkdtemp(prefix="mc-p17-ends-")
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)

        def box(label, x):
            s = bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, 0, 0))).solids()[0].wrapped)
            s.label = label
            return s
        # both blocks are 3 mm away from the slider at s = 0
        bd.export_step(bd.Compound(label="a", children=[box("slider", 0), box("ahead", 4), box("behind", -4)]),
                       os.path.join(cls.dir, "gap.step"))
        cls.run_ = {}
        for name, sign, floor in (("pass", 1, 1.5), ("fail", 1, 2.5), ("mirror", -1, 2.5)):
            rule, res = os.path.join(cls.dir, name + ".toml"), os.path.join(cls.dir, name + ".json")
            with open(rule, "w") as fh:
                fh.write(RULE % (sign, LO, HI - LO, floor))
            log = io.StringIO()
            with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log), contextlib.suppress(SystemExit):
                main(["check", rule, "--out", res])
            with open(res) as fh:
                cls.run_[name] = json.load(fh)

    def test_the_raw_record_really_leaves_the_stroke(self):
        ca = self.run_["pass"]["closest_approach"]
        self.assertEqual(ca["travel_mm"], 1.234568)
        self.assertGreater(ca["travel_mm"], self.run_["pass"]["motion"]["travel_mm"][1])

    def test_nothing_is_shown_outside_the_stroke(self):
        for name, r in self.run_.items():
            m = E.build_evidence(r, "/r.json", origin="run")["motions"][0]
            lo, hi = m["param"]["min"], m["param"]["max"]
            got = stations(m)
            self.assertGreater(len(got), 10)
            self.assertEqual([x for x in got if not lo <= x[1] <= hi], [], name)

    def test_the_end_poses_keep_their_recorded_distance(self):
        m = E.build_evidence(self.run_["pass"], "/r.json", origin="run")["motions"][0]
        hi = m["param"]["max"]
        self.assertEqual(m["worst"]["value"], hi)
        self.assertAlmostEqual(m["worst"]["distance_mm"], 3 - hi, delta=1e-6)
        self.assertEqual(m["events"][-1]["pose"]["s_mm"], hi)
        self.assertEqual(m["events"][-1]["distance_mm"], self.run_["pass"]["closest_approach"]["distance_mm"])
        self.assertEqual(m["tracks"]["envelope"][-1][0], hi)

    def test_a_failure_inside_the_stroke_is_not_moved(self):
        for name in ("fail", "mirror"):
            r = self.run_[name]
            m = E.build_evidence(r, "/r.json", origin="run")["motions"][0]
            self.assertEqual(m["first_failure"]["value"], r["first_violation"]["travel_mm"], name)
            self.assertAlmostEqual(m["first_failure"]["value"], 3 - 2.495, delta=0.003)

    def test_a_station_far_outside_stays_as_recorded(self):
        r = json.loads(json.dumps(self.run_["pass"]))
        r["closest_approach"]["travel_mm"] = r["pairs"][0]["closest"]["travel_mm"] = 1.2346
        m = E.build_evidence(r, "/r.json", origin="run")["motions"][0]
        self.assertEqual(m["worst"]["value"], 1.2346)          # not a rounding of an end: never dressed up as one


if __name__ == "__main__":
    unittest.main()
