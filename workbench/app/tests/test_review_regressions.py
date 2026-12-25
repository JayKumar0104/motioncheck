"""Regression tests of the straight-motion check.

Run from the project root:   bin/py -m unittest discover -s tests -v
Every fixture is generated inside a temporary directory; nothing in the workspace is written.
"""
import io
import json
import math
import os
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

import build123d as bd

from motioncheck import cli, engine
from motioncheck.check import run_rule
from motioncheck.errors import SetupError
from motioncheck.rules import load_rule
from motioncheck.step_loader import bbox_tuple, load_step, load_steps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def box(name, x, y, z, dx, dy, dz):
    p = bd.Box(dx, dy, dz, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z)))
    p.label = name
    return p


def export(path, children, label="scene"):
    c = bd.Compound(children=children)
    c.label = label
    assert bd.export_step(c, path)
    return path


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mc-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def p(self, name):
        return os.path.join(self.tmp, name)

    def rule(self, name, text):
        path = self.p(name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def check(self, rule_path, *extra):
        """Run the CLI like a user; return (exit code, result JSON, console text)."""
        out = rule_path + ".json"
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            code = cli.main(["check", rule_path, "--quiet", "--out", out, *extra])
        with open(out) as fh:
            return code, json.load(fh), buf.getvalue()

    def assertNotPass(self, res):
        self.assertNotEqual(res["verdict"], "PASS", json.dumps(res.get("reasons"), indent=1)[:2000])


def slider_stop_scene(path, stop_x=40.0, lip=False):
    """Slider 10 mm long at x 0..10 between rails (0.8 mm gaps); a hard stop whose face is at x = stop_x."""
    kids = [box("slider", 0, 0, 0, 10, 8, 5), box("rail_left", -5, -3, 0, 50, 2.2, 5),
            box("rail_right", -5, 8.8, 0, 50, 2.2, 5), box("hard_stop", stop_x, -0.5, 0, 5, 9, 5)]
    return export(path, kids, "stop_scene")


STOP_RULE = """
[check]
name = "{name}"
assembly = "{step}"
[motion]
moving = ["slider"]
direction = {direction}
travel = {travel}
[clearance]
min = 0.5
obstacles = ["*"]
{allowed}
"""
ALLOWED = '[[allowed_contact]]\nparts = ["hard_stop"]\nscope = "end_of_travel"\n'


# ---------------------------------------------------------------- milestone 1: fail closed
class HeldOutLip(Case):
    """Plan section 'Held-out false PASS reproduction': a lip fused into the declared stop
    overlaps the plug for 0.10 < s < 0.30 while the plug also slides along the stop's rail."""

    def scene(self):
        plug = box("plug", 0, 0, 0, .10, 1, 1)
        stop = box("rail", 0, 1, 0, 2.2, 1, 1).fuse(box("lip", .20, .70, 0, .10, .40, 1))
        stop.label = "stop"
        return export(self.p("hidden.step"), [plug, stop], "hidden_overlap")

    def text(self, probe):
        return (f'[check]\nassembly = "hidden.step"\n[motion]\nmoving = ["plug"]\ndirection = [1, 0, 0]\n'
                f'travel = 2\n[clearance]\nmin = 0.25\nobstacles = ["*"]\n[[allowed_contact]]\nparts = ["stop"]\n'
                f'scope = "end_of_travel"\n' + ("[report]\nprobe_travel = [0.2]\n" if probe else ""))

    def test_with_probe_fails_adaptive_and_fixed(self):
        self.scene()
        r = self.rule("hidden.toml", self.text(True))
        for extra in ((), ("--uniform-step", "0.5")):
            code, res, _ = self.check(r, *extra)
            self.assertEqual(res["verdict"], "FAIL", extra)
            self.assertEqual(code, 1)
            pr = [x for x in res["pairs"][0]["probes"] if abs(x["travel_mm"] - 0.2) < 1e-9][0]
            self.assertAlmostEqual(pr["overlap_mm3"], 0.030, places=4)   # analytic 0.10 x 0.30 x 1

    def test_without_probe_never_passes(self):
        self.scene()
        code, res, _ = self.check(self.rule("hidden.toml", self.text(False)))
        self.assertNotPass(res)
        if res["verdict"] == "INCONCLUSIVE":
            self.assertTrue(any(x["code"] == "stop_uncertified" and x.get("interval") for x in res["reasons"]))
        else:
            inter = [c for c in res["contact_intervals"] if c["kind"] == "interference"]
            self.assertTrue(inter)
            self.assertTrue(0.10 - 0.05 <= inter[0]["s_from"] <= 0.30, inter[0])
            # the touching stretch along the rail is not relabelled as interference
            self.assertTrue(all(c["s_to"] <= 0.30 + 0.05 for c in inter))


class StopHandling(Case):
    def run_stop(self, travel, direction="[1, 0, 0]", allowed=True, stop_x=40.0):
        step = slider_stop_scene(self.p("s.step"), stop_x=stop_x)
        r = self.rule("s.toml", STOP_RULE.format(name="stop", step=os.path.basename(step), direction=direction,
                                                  travel=travel, allowed=ALLOWED if allowed else ""))
        return self.check(r)

    def test_clean_hard_stop_passes_with_certificate(self):
        code, res, _ = self.run_stop(30)
        self.assertEqual((code, res["verdict"]), (0, "PASS"))
        stop = [p for p in res["pairs"] if p["allowed_contact"]][0]
        self.assertTrue(stop["stop_certificate"]["certificate"].startswith("separated"))
        self.assertAlmostEqual(stop["end_of_travel_window"]["window_mm"][0], 29.495, delta=0.003)
        self.assertAlmostEqual(res["closest_approach"]["distance_mm"], 0.8, places=6)

    def test_same_stop_without_exemption_fails(self):
        code, res, _ = self.run_stop(30, allowed=False)
        self.assertEqual((code, res["verdict"]), (1, "FAIL"))
        self.assertFalse([c for c in res["contact_intervals"] if c["kind"] == "interference"])

    def test_overtravel_into_stop_fails(self):
        code, res, _ = self.run_stop(30.5)
        self.assertEqual(res["verdict"], "FAIL")
        self.assertTrue(any(c["kind"] == "interference" for c in res["contact_intervals"]))

    def test_short_stroke_is_inconclusive(self):
        code, res, _ = self.run_stop(29.0)
        self.assertEqual((code, res["verdict"]), (3, "INCONCLUSIVE"))
        self.assertTrue(any(x["code"] == "stop_not_reached" for x in res["reasons"]))

    def test_reversed_stroke_is_inconclusive(self):
        code, res, _ = self.run_stop(30, direction="[-1, 0, 0]")
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertTrue(any(x["code"] == "stop_not_reached" for x in res["reasons"]))

    def test_stop_that_cannot_be_certified_shows_its_interval(self):
        """The stop body also runs back alongside the path (sliding contact, no overlap): the
        seat cannot be certified by axial separation, so the stretch is reported unresolved."""
        kids = [box("slider", 0, 0, 0, 10, 8, 5), box("rail_left", -5, -3, 0, 50, 2.2, 5)]
        stop = box("face", 40, -0.5, 0, 5, 9, 5).fuse(box("arm", 0, 8, 0, 45, 1, 5))
        stop.label = "hard_stop"
        export(self.p("arm.step"), kids + [stop])
        r = self.rule("arm.toml", STOP_RULE.format(name="arm", step="arm.step", direction="[1, 0, 0]",
                                                    travel=30, allowed=ALLOWED))
        code, res, text = self.check(r)
        self.assertEqual((code, res["verdict"]), (3, "INCONCLUSIVE"))
        rs = [x for x in res["reasons"] if x["code"] == "stop_uncertified"]
        self.assertTrue(rs and rs[0]["interval"][1] == 30.0, res["reasons"])
        self.assertIn("stop_uncertified", text)

    def test_uncertified_stop_touching_only_by_tolerance_never_passes(self):
        """Seat 'reached' within contact tolerance while the boxes never meet, and the stop's
        extent reaches back past the mover's lead: no certificate, so never PASS."""
        kids = [box("slider", 0, 0, 0, 10, 8, 5)]
        # the stop sits beside the path, 0.00005 mm off the slider's side, reaching back along it
        stop = box("hard_stop", 0, 8.00005, 0, 45, 2, 5)
        kids.append(stop)
        export(self.p("side.step"), kids)
        r = self.rule("side.toml", STOP_RULE.format(name="side", step="side.step", direction="[1, 0, 0]",
                                                     travel=30, allowed=ALLOWED))
        code, res, _ = self.check(r)
        self.assertNotPass(res)

    def test_boolean_failure_at_stop_is_inconclusive(self):
        saved = engine._common_volume
        engine._common_volume = lambda *_: None
        try:
            code, res, _ = self.run_stop(30)
        finally:
            engine._common_volume = saved
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertTrue(any(x["code"] == "overlap_unknown" for x in res["reasons"]))

    def test_distance_failure_is_inconclusive_and_keeps_other_fail(self):
        """A failed distance query makes its pair INCONCLUSIVE; a definite FAIL elsewhere stands."""
        kids = [box("slider", 0, 0, 0, 10, 8, 5), box("blocker", 15, 0, 0, 1, 8, 5), box("odd", 0, 20, 0, 50, 2, 5)]
        export(self.p("e.step"), kids)
        r = self.rule("e.toml", '[check]\nassembly = "e.step"\n[motion]\nmoving = ["slider"]\n'
                                'direction = [1, 0, 0]\ntravel = 20\n[clearance]\nmin = 0.5\nobstacles = ["*"]\n'
                                '[search]\nmargin = 15\n')
        saved = engine._distance
        calls = {"n": 0}

        def flaky(a, b):
            calls["n"] += 1
            r_ = saved(a, b)
            if r_ is not None and abs(r_[2][1] - 20.0) < 1e-6:   # any query landing on "odd"
                return None
            return r_
        engine._distance = flaky
        try:
            code, res, _ = self.check(r)
        finally:
            engine._distance = saved
        self.assertEqual(res["verdict"], "FAIL")
        st = {p["obstacle"]: p["status"] for p in res["pairs"]}
        self.assertEqual(st["blocker"], "FAIL")
        self.assertEqual(st["odd"], "INCONCLUSIVE")


class MultiSolidMover(Case):
    def test_group_seats_as_a_whole(self):
        """A mover node with two solids (body + cable): only the body touches the stop. The run
        must PASS, with the cable judged against the stop as an ordinary pair."""
        body = box("body", 0, 0, 0, 10, 8, 5)
        cable = box("cable", -20, 3, 1, 20, 2, 2)
        plug = bd.Compound(children=[body, cable])
        plug.label = "plug"
        kids = [plug, box("rail_left", -30, -3, 0, 75, 2.2, 5), box("hard_stop", 40, -0.5, 0, 5, 9, 5)]
        export(self.p("g.step"), kids)
        r = self.rule("g.toml", '[check]\nassembly = "g.step"\n[motion]\nmoving = ["plug"]\n'
                                'direction = [1, 0, 0]\ntravel = 30\n[clearance]\nmin = 0.5\nobstacles = ["*"]\n'
                                '[[allowed_contact]]\nparts = ["hard_stop"]\n')
        code, res, _ = self.check(r)
        self.assertEqual(res["verdict"], "PASS", res["reasons"])
        cable_stop = [p for p in res["pairs"] if p["moving"].endswith("cable") and p["obstacle"] == "hard_stop"]
        self.assertTrue(cable_stop and cable_stop[0]["allowed_contact"] is None)


class SetupErrors(Case):
    def base_rule(self, extra_clearance="", extra="", obstacles='["*"]', travel="20", tmin="0.5", moving="slider"):
        slider_stop_scene(self.p("s.step"))
        return self.rule("r.toml", f'[check]\nassembly = "s.step"\n[motion]\nmoving = ["{moving}"]\n'
                                   f'direction = [1, 0, 0]\ntravel = {travel}\n[clearance]\nmin = {tmin}\n'
                                   f'obstacles = {obstacles}\n{extra_clearance}\n{extra}')

    def assertSetup(self, rule_path, pattern):
        code, res, _ = self.check(rule_path)
        self.assertEqual((code, res["verdict"]), (3, "INCONCLUSIVE"))
        self.assertRegex(res["reasons"][0]["message"], pattern)
        return res

    def test_empty_selection(self):
        self.assertSetup(self.base_rule(obstacles='["slider"]'), "no obstacle is left")

    def test_negative_margin(self):
        self.assertSetup(self.base_rule(extra="[search]\nmargin = -1.0\n"), r"margin must be >= 0")

    def test_zero_threshold_zero_band(self):
        self.assertSetup(self.base_rule(extra_clearance="band = 0\n", tmin="0"), r"band must be > 0")

    def test_zero_threshold_tiny_band_cannot_certify_contact(self):
        self.assertSetup(self.base_rule(extra_clearance="band = 0.00005\n", tmin="0"), r"must exceed contact_tol")

    def test_non_finite(self):
        self.assertSetup(self.base_rule(travel="nan"), r"must be finite")
        self.assertSetup(self.base_rule(travel="inf"), r"must be finite")

    def test_unknown_key(self):
        self.assertSetup(self.base_rule(extra="[search]\nmargn = 1.0\n"), r"unknown key")

    def test_missing_part_writes_json(self):
        res = self.assertSetup(self.base_rule(moving="nope"), r"matches no solid")
        self.assertIn("next_step", res["reasons"][0])

    def test_stop_is_mover_or_excluded(self):
        self.assertSetup(self.base_rule(extra='[[allowed_contact]]\nparts = ["slider"]\n'), r"moving part itself")
        self.assertSetup(self.base_rule(extra_clearance='exclude = ["hard_stop"]\n',
                                        extra='[[allowed_contact]]\nparts = ["hard_stop"]\n'), r"exclude removes")

    def test_probes_outside_stroke_do_not_change_verdict(self):
        r = self.base_rule(extra="[report]\nprobe_travel = [-50, 100]\n", travel="5")
        code, res, _ = self.check(r)
        self.assertEqual(res["verdict"], "PASS")
        rails = [p for p in res["pairs"] if p["obstacle"] == "rail_left"][0]
        self.assertEqual(len(rails["probes"]), 2)


class ExitCodesAndKnownResults(Case):
    def test_exit_codes(self):
        slider_stop_scene(self.p("s.step"))
        mk = lambda t, a: self.rule(f"x{t}{bool(a)}.toml", STOP_RULE.format(  # noqa: E731
            name="x", step="s.step", direction="[1, 0, 0]", travel=t, allowed=ALLOWED if a else ""))
        self.assertEqual(self.check(mk(30, True))[0], 0)
        self.assertEqual(self.check(mk(30, False))[0], 1)
        self.assertEqual(self.check(mk(29, True))[0], 3)

    def test_frozen_near_contact_stays_inconclusive(self):
        for v in ("near_contact__a", "near_contact__b"):
            src = os.path.join(ROOT, "tests", "fixtures", "near_contact", v + ".toml")
            dst = self.p(v + ".toml")
            with open(src) as fh:
                txt = fh.read().replace('"near_contact.step"', '"' + os.path.join(os.path.dirname(src), "near_contact.step") + '"')
            with open(dst, "w") as fh:
                fh.write(txt)
            code, res, _ = self.check(dst)
            self.assertEqual(res["verdict"], "INCONCLUSIVE", v)


# ---------------------------------------------------------------- milestone 2: selectors
class Selectors(Case):
    def twins(self):
        return export(self.p("twins.step"), [box("plug", 0, 0, 0, 1, 1, 1), box("plug", 5, 0, 0, 1, 1, 1),
                                              box("wall", 0, 3, 0, 10, 1, 1)])

    def test_exact_selector_for_second_twin(self):
        asm = load_step(self.twins())
        sels = sorted(asm.selector_for(lf.slot, lf.node_path) for lf in asm.leaves)
        self.assertEqual(sels, ["plug[1]", "plug[2]", "wall"])
        got = asm.select(["plug[2]"], single=True)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(bbox_tuple(got[0].shape)[0], 5.0, places=4)

    def test_bare_ambiguous_mover_is_a_setup_error_with_candidates(self):
        asm = load_step(self.twins())
        with self.assertRaises(SetupError) as cm:
            asm.select(["plug"], what="moving part", single=True)
        self.assertIn("ambiguous", cm.exception.message)
        self.assertEqual(sorted(c["selector"] for c in cm.exception.candidates), ["plug[1]", "plug[2]"])
        self.assertEqual(len(asm.select(["plug"])), 2)          # obstacles may still expand

    def test_same_path_in_two_files_by_slot(self):
        a = export(self.p("a.step"), [box("usb_boot", 0, 0, 0, 1, 1, 1)])
        b = export(self.p("b.step"), [box("usb_boot", 4, 0, 0, 1, 1, 1)])
        asm = load_steps([a, b])
        self.assertEqual(asm.selector_for(2, "usb_boot"), "@2:usb_boot")
        got = asm.select(["@2:usb_boot"], single=True)
        self.assertEqual((len(got), got[0].slot), (1, 2))
        with self.assertRaises(SetupError):
            asm.select(["usb_boot"], single=True)
        with self.assertRaises(SetupError):
            asm.select(["@3:usb_boot"])

    def test_rotated_nested_placement(self):
        """Plan: a 1x2x3 box at local (2,3,4) under a parent rotated +90 deg about Z and
        translated (10,20,30) reads back at (5,22,34)..(7,23,37)."""
        child = box("child", 2, 3, 4, 1, 2, 3)
        parent = bd.Compound(children=[child])
        parent.label = "parent"
        parent.location = bd.Location((10, 20, 30), (0, 0, 90))
        export(self.p("rot.step"), [parent], "root")
        asm = load_step(self.p("rot.step"))
        self.assertTrue(asm.load_check["ok"], asm.load_check)
        lf = asm.select(["child"], single=True)[0]
        for got, want in zip(bbox_tuple(lf.shape), (5, 22, 34, 7, 23, 37)):
            self.assertAlmostEqual(got, want, places=3)

    def test_centimetre_step_reads_in_mm(self):
        export(self.p("mm.step"), [box("b", 0, 0, 0, 1, 2, 3)])
        txt = open(self.p("mm.step")).read()
        self.assertIn(".MILLI.", txt)
        with open(self.p("cm.step"), "w") as fh:
            fh.write(txt.replace(".MILLI.", ".CENTI."))
        lf = load_step(self.p("cm.step")).leaves[0]
        b = bbox_tuple(lf.shape)
        self.assertEqual([round(b[i + 3] - b[i], 3) for i in range(3)], [10.0, 20.0, 30.0])


if __name__ == "__main__":
    unittest.main()
