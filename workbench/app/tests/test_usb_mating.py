"""USB mating mode (phase2/SPEC.md): lead-side tests on fixtures built in tests/usb_fixtures.
The independent reviewer's held-out cases live in lanes/review2 and are graded separately."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, "usb_fixtures"))

from make_usb_case import make_case, rule  # noqa: E402
from motioncheck.check import run_rule  # noqa: E402
from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.rules import load_rule  # noqa: E402

MC = os.path.join(ROOT, "bin", "motioncheck")
TMP = tempfile.mkdtemp(prefix="usb-tests-")


def run(name, case=None, **rule_kw):
    d = os.path.join(TMP, name)
    if not os.path.exists(os.path.join(d, "plug.step")):
        make_case(d, **(case or {}))
    return run_rule(load_rule(rule(d, name=name, **rule_kw)), progress=lambda *_: None)


def codes(res):
    return {r["code"] for r in res["reasons"]}


def mating(res, solid="shell"):
    return next(p["mating"] for p in res["pairs"] if p.get("mating") is not None and p["moving"].endswith(solid))


class CleanFits(unittest.TestCase):
    def test_sliding_fit_passes_with_sections_certificate(self):
        res = run("clean")
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(res["mode"], "usb")
        m = mating(res)
        self.assertEqual(m["certificate"], "sections")
        self.assertAlmostEqual(m["engagement_mm"], 5.0, places=4)
        self.assertAlmostEqual(m["lateral_fit_mm"], 0.05, places=4)
        self.assertIsNone(m["sliding_contact"])
        self.assertEqual(mating(res, "boot")["certificate"], "separated")
        self.assertTrue(res["usb"]["seat"]["reached"])
        self.assertTrue(res["usb"]["approach"]["outside"])
        self.assertEqual(res["requirement"]["basis"], "test threshold")
        self.assertIn("requirement 0.25 mm: test threshold", res["summary"]["lines"])
        self.assertIsNone(res["summary"]["dimension"])

    def test_line_to_line_fit_passes_and_reports_sliding_contact(self):
        res = run("zero_fit", dict(plug_kw=dict(shell=(6.9, 1.9))))
        self.assertEqual(res["verdict"], "PASS")
        m = mating(res)
        self.assertAlmostEqual(m["lateral_fit_mm"], 0.0, places=6)
        self.assertEqual(m["sliding_contact"], [25.0, 30.0])

    def test_lead_in_chamfer_inside_the_outline_still_certifies(self):
        res = run("lead_chamfer", dict(plug_kw=dict(lead_chamfer=0.1)))
        self.assertEqual(res["verdict"], "PASS")
        m = mating(res)
        self.assertEqual(m["certificate"], "sections")
        self.assertTrue(m["non_prismatic_faces"])

    def test_mouth_chamfer_outside_the_shell_certifies(self):
        res = run("mouth_chamfer", dict(rec=dict(chamfer_mouth=0.2)))
        self.assertEqual(res["verdict"], "PASS")


class Blocked(unittest.TestCase):
    def test_lateral_offset_hits_the_mouth_with_a_mating_dimension(self):
        res = run("offset_z", dict(plug_kw=dict(offset=(0.0, 0.1))))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("blocked_before_seat", codes(res))
        self.assertAlmostEqual(res["first_violation"]["stroke_mm"], 25.0, delta=0.01)
        d = res["summary"]["dimension"]
        self.assertEqual((d["kind"], d["axis"], d["direction"]), ("mating", "Z", "+Z"))
        self.assertAlmostEqual(d["overlap_mm"], 0.05, places=4)
        self.assertAlmostEqual(d["change_mm"], 0.05, places=4)
        self.assertAlmostEqual(d["receptacle_feature"], 0.0, places=4)
        self.assertEqual(d["receptacle_feature_axis"], "Y")
        self.assertIsNotNone(res["summary"]["inspect"])

    def test_shell_too_tall_overlaps_both_sides(self):
        res = run("too_tall", dict(plug_kw=dict(shell=(6.8, 2.0))))
        self.assertEqual(res["verdict"], "FAIL")
        d = res["summary"]["dimension"]
        self.assertEqual(d["axis"], "Z")
        self.assertIn(d["direction"], ("+Z", "-Z"))
        self.assertEqual(sorted(d["sides"]), ["+Z", "-Z"])
        self.assertAlmostEqual(d["overlap_mm"], 0.05, places=4)

    def test_tongue_too_thick_is_found_at_the_tongue_tip(self):
        res = run("tongue_thick", dict(rec=dict(tongue=(4.0, 1.5))))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertAlmostEqual(res["first_violation"]["stroke_mm"], 26.0, delta=0.01)
        d = res["summary"]["dimension"]
        self.assertAlmostEqual(d["receptacle_feature"], 1.0, places=4)
        self.assertAlmostEqual(d["overlap_mm"], 0.1, places=4)

    def test_boot_reaching_the_face_before_the_shell_seats(self):
        res = run("boot_hits", dict(plug_kw=dict(length=4.5)))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertTrue(res["first_violation"]["moving"].endswith("boot"))
        self.assertAlmostEqual(res["first_violation"]["stroke_mm"], 29.5, delta=0.01)
        self.assertIsNone(res["summary"]["dimension"]["axis"])     # blocked across the whole section

    def test_thin_rib_deeper_than_the_band_fails_even_below_the_volume_threshold(self):
        # rib 0.5 x 0.05 mm reaching 0.03 mm into the shell's path: 7.5e-4 mm^3 < 1e-3, but 6 x delta deep
        res = run("rib_deep", dict(rec=dict(rib=(0.5, 0.05, 0.08))))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("blocked_before_seat", codes(res))
        self.assertEqual(mating(res)["interference_by"], "depth")
        self.assertAlmostEqual(res["summary"]["dimension"]["overlap_mm"], 0.03, places=3)

    def test_rib_within_the_band_is_contact(self):
        # 0.003 mm into the path: within delta, permitted in a mating pair (VERDICT_POLICY allowed contact)
        res = run("rib_band", dict(rec=dict(rib=(0.5, 0.05, 0.053))))
        self.assertEqual(res["verdict"], "PASS")
        self.assertLessEqual(mating(res)["max_overlap_thickness_mm"], 0.005)

    def test_non_prismatic_latch_bump_fails_by_witness(self):
        res = run("bump", dict(rec=dict(bump=(0.5, 3.0, 0.1))))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("blocked_before_seat", codes(res))
        # first touch where the bump circle reaches the shell top (Z 0.9): y = 3 - sqrt(0.25 - 0.45^2)
        first_touch = 30.0 - (5.0 - (3.0 - math.sqrt(0.25 - 0.45 ** 2)))
        self.assertGreaterEqual(res["first_violation"]["stroke_mm"], first_touch - 1e-3)
        self.assertLess(res["first_violation"]["stroke_mm"], first_touch + 0.1)

    def test_reasons_are_listed_in_the_order_they_happen(self):
        res = run("reversed", direction="[0, -1, 0]")
        fails = [r for r in res["reasons"] if r["status"] == "FAIL"]
        self.assertEqual(fails[0]["moving"], res["first_violation"]["moving"])

    def test_ordinary_pair_failure_with_lateral_dimension(self):
        res = run("port_tight", dict(wall_kw=dict(opening=(13.0, 8.3))))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertTrue(res["first_violation"]["obstacle"].endswith("enclosure_wall"))
        d = res["summary"]["dimension"]
        self.assertEqual((d["kind"], d["axis"]), ("lateral", "Z"))
        self.assertAlmostEqual(d["overlap_mm"], -0.15, places=3)
        self.assertAlmostEqual(d["change_mm"], 0.10, places=3)
        self.assertEqual(mating(res)["certificate"], "sections")

    def test_head_on_change_is_measured_where_the_intrusion_is_deepest(self):
        # The opening's lower edge is ramped (chamfered) on the approach side: first contact is on the
        # ramp, a sliver. The change must cover the full intrusion (0.3 mm).
        res = run("port_ramp", dict(wall_kw=dict(offset=(0.0, 0.8), ramp=0.6)))
        self.assertEqual(res["verdict"], "FAIL")
        d = res["summary"]["dimension"]
        self.assertEqual((d["kind"], d["axis"], d["direction"]), ("head-on", "Z", "-Z"))
        self.assertAlmostEqual(d["overlap_mm"], 0.3, places=3)
        self.assertAlmostEqual(d["change_mm"], 0.55, places=3)

    def test_ordinary_pair_head_on_dimension(self):
        res = run("port_offset", dict(wall_kw=dict(offset=(0.0, 0.8))))   # opening 0.8 high: boot bottom hits
        self.assertEqual(res["verdict"], "FAIL")
        d = res["summary"]["dimension"]
        self.assertEqual((d["kind"], d["axis"], d["direction"]), ("head-on", "Z", "-Z"))
        self.assertAlmostEqual(d["overlap_mm"], 0.3, places=3)     # 0.5 clearance - 0.8 offset
        self.assertAlmostEqual(d["change_mm"], 0.55, places=3)


class Inconclusive(unittest.TestCase):
    def test_plug_drawn_short_of_the_seat(self):
        res = run("short", dict(draw_shift=-0.3))
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_not_reached", codes(res))
        self.assertAlmostEqual(res["usb"]["seat"]["short_by_mm"], 0.3, places=4)
        self.assertFalse(res["usb"]["seat"]["reached"])

    def test_approach_starting_inside_names_the_parts_and_a_start(self):
        res = run("inside", start=-3.0, travel=3.0)
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(res), {"approach_starts_inside"})
        self.assertEqual(res["pairs"], [])
        self.assertFalse(res["usb"]["approach"]["outside"])
        step = res["reasons"][0]["next_step"]
        start = float(step.split("start = ")[1].split(",")[0])
        self.assertLess(start + 5.0, -3.0 + 1e-9)       # moved back far enough to clear the wall (Y -3..-1)
        res2 = run("inside", start=start, travel=-start)
        self.assertNotIn("approach_starts_inside", codes(res2))

    def test_non_axis_aligned_approach_is_never_certified_by_sections(self):
        a = math.radians(20.0)
        res = run("rotated", dict(rotate_z=20.0), direction=f"[{-math.sin(a)!r}, {math.cos(a)!r}, 0]")
        self.assertNotEqual(res["verdict"], "PASS")
        self.assertIn("mating_unverified", codes(res))

    def test_reversed_direction_is_not_a_pass(self):
        res = run("reversed", direction="[0, -1, 0]")
        self.assertNotEqual(res["verdict"], "PASS")


class Setup(unittest.TestCase):
    def setUp(self):
        self.d = os.path.join(TMP, "setup")
        if not os.path.exists(os.path.join(self.d, "plug.step")):
            make_case(self.d)

    def err(self, **kw):
        with self.assertRaises(SetupError) as cm:
            load_rule(rule(self.d, name="bad", **kw))
        return cm.exception.reason_code

    def test_usb_setup_errors(self):
        self.assertEqual(self.err(start=None), "usb_start_missing")
        self.assertEqual(self.err(travel=29.0), "usb_seat_mismatch_rule")
        self.assertEqual(self.err(extra='\n[[allowed_contact]]\nparts = ["usb_receptacle"]\n'), "usb_allowed_contact")
        p = rule(self.d, name="noseat")
        with open(p) as fh:
            txt = fh.read().replace("seated_at = 0.0\n", "")
        with open(p, "w") as fh:
            fh.write(txt)
        with self.assertRaises(SetupError) as cm:
            load_rule(p)
        self.assertEqual(cm.exception.reason_code, "usb_seat_missing")

    def test_cli_writes_json_and_exits_3_for_a_usb_setup_error(self):
        p = rule(self.d, name="cli_bad", start=None)
        out = os.path.join(self.d, "cli_bad.json")
        r = subprocess.run([MC, "check", p, "--out", out, "--quiet"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 3)
        res = json.load(open(out))
        self.assertEqual(res["reasons"][0]["code"], "usb_start_missing")
        self.assertEqual(res["mode"], None)

    def test_cli_exit_codes_and_labels(self):
        d = os.path.join(TMP, "clean")
        if not os.path.exists(os.path.join(d, "plug.step")):
            make_case(d)
        p = rule(d, name="cli_clean")
        r = subprocess.run([MC, "check", p, "--quiet"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[mating]", r.stdout)
        self.assertIn("receptacle usb_receptacle", r.stdout)

    def test_receptacle_cannot_be_the_plug(self):
        p = rule(self.d, name="rec_is_plug")
        with open(p) as fh:
            txt = fh.read().replace('receptacle = ["usb_receptacle"]', 'receptacle = ["usb_plug"]')
        with open(p, "w") as fh:
            fh.write(txt)
        res = run_rule(load_rule(p), progress=lambda *_: None)
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertIn("plug itself", res["reasons"][0]["message"])


class GeneralModeUnchanged(unittest.TestCase):
    def test_rule_without_usb_section_is_a_general_rule(self):
        d = os.path.join(TMP, "general")
        make_case(d)
        p = rule(d, name="general_short", start=-2.0, travel=1.0, seated_at=-1.0, drop_usb=True)
        res = run_rule(load_rule(p), progress=lambda *_: None)
        self.assertEqual(res["mode"], "general")
        self.assertNotIn("usb", res)
        # a 1 mm stroke from inside the wall: allowed in general mode, checked as written
        self.assertEqual(res["stroke"]["length_mm"], 1.0)


if __name__ == "__main__":
    unittest.main()


class InitUsb(unittest.TestCase):
    """`motioncheck init --usb`: drafts only rules it can stand behind; never guesses a seat."""

    def init(self, d, *args):
        return subprocess.run([MC, "init", *args], capture_output=True, text=True, cwd=d)

    def test_seated_plug_drafts_a_usb_rule_that_passes(self):
        d = os.path.join(TMP, "init_seated")
        make_case(d)
        r = self.init(d, "--usb", "enclosure.step", "plug.step", "--floor", "0.25", "--basis", "demo", "--out", "u.toml")
        self.assertEqual(r.returncode, 0, r.stderr)
        rule_ = load_rule(os.path.join(d, "u.toml"))
        self.assertEqual((rule_.mode, rule_.moving, rule_.receptacle, rule_.seated_at, rule_.basis),
                         ("usb", ["usb_plug"], ["usb_receptacle"], 0.0, "demo"))
        res = run_rule(rule_, progress=lambda *_: None)
        self.assertEqual(res["verdict"], "PASS")
        self.assertTrue(res["usb"]["approach"]["outside"])

    def test_parked_plug_needs_the_seat_and_then_passes(self):
        d = os.path.join(TMP, "init_parked")
        make_case(d, draw_shift=-10.0)
        r = self.init(d, "--usb", "enclosure.step", "plug.step", "--floor", "0.25", "--out", "u.toml")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--seat", r.stderr)
        r = self.init(d, "--usb", "enclosure.step", "plug.step", "--floor", "0.25", "--seat", "10", "--out", "u.toml")
        self.assertEqual(r.returncode, 0, r.stderr)
        res = run_rule(load_rule(os.path.join(d, "u.toml")), progress=lambda *_: None)
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(res["usb"]["seated_at"], 10.0)

    def test_wrong_seat_for_a_parked_plug_is_not_a_pass(self):
        d = os.path.join(TMP, "init_parked_wrong")
        make_case(d, draw_shift=-10.0)
        r = self.init(d, "--usb", "enclosure.step", "plug.step", "--floor", "0.25", "--seat", "6", "--out", "u.toml")
        self.assertEqual(r.returncode, 0, r.stderr)
        res = run_rule(load_rule(os.path.join(d, "u.toml")), progress=lambda *_: None)
        self.assertEqual(res["verdict"], "INCONCLUSIVE")
        self.assertIn("seat_not_reached", codes(res))
        self.assertAlmostEqual(res["usb"]["seat"]["short_by_mm"], 4.0, places=3)

    def test_general_init_refuses_a_multi_solid_plug(self):
        d = os.path.join(TMP, "init_general")
        make_case(d)
        r = self.init(d, "enclosure.step", "plug.step", "--floor", "0.25", "--out", "g.toml")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--usb", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(d, "g.toml")))


class InitUsbOneFile(unittest.TestCase):
    def test_one_combined_export_with_a_two_body_plug(self):
        import build123d as bd
        src = os.path.join(TMP, "init_onefile_src")
        make_case(src)
        d = os.path.join(TMP, "init_onefile")
        os.makedirs(d, exist_ok=True)
        kids = list(bd.import_step(os.path.join(src, "enclosure.step")).children) + \
            list(bd.import_step(os.path.join(src, "plug.step")).children)
        c = bd.Compound(children=kids)
        c.label = "design"
        bd.export_step(c, os.path.join(d, "design.step"), timestamp="2026-01-01T00:00:00")
        r = subprocess.run([MC, "init", "--usb", "design.step", "--mover", "usb_plug", "--floor", "0.25",
                            "--out", "u.toml"], capture_output=True, text=True, cwd=d)
        self.assertEqual(r.returncode, 0, r.stderr)
        rule_ = load_rule(os.path.join(d, "u.toml"))
        self.assertEqual(rule_.moving, ["usb_plug"])
        res = run_rule(rule_, progress=lambda *_: None)
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(len(res["selection"]["moving"]), 2)
