"""Phase-4 angular placement tolerance (phase4/SPEC.md section 2, motioncheck/tolerance.py).

Synthetic fixtures only, built in memory with build123d: a liner-like plate with a rectangular opening
and a plug box through it, rods passing a post that turns about a far axis (interior worst angles),
boxes for static clearance, the USB fixture of tests/usb_fixtures and a holes context.

Soundness checks: PASS only with a proof over the whole (translation x angle) range, FAIL only with a
realized scenario inside the range, budget exhaustion INCONCLUSIVE with the open angle sub-ranges, the
corner sweep is no proof."""
import contextlib
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import build123d as bd  # noqa: E402

from motioncheck.project_types import ResolvedTolerance, ToleranceBudget, ToleranceDef  # noqa: E402
import motioncheck.tolerance as tolmod  # noqa: E402
from motioncheck.tolerance import analyze  # noqa: E402
from test_tolerance import (assembly, box, codes, holes_ctx, hole_json, item, leaf, motion, placement,  # noqa: E402
                            profile, static, usb_scene, ycyl)

DEG = math.pi / 180


# ---- fixtures ----------------------------------------------------------------------------------

def rotation(tid, asm, parts, rng, point, axis=(0, 1, 0)):
    lo, hi = (rng if isinstance(rng, (list, tuple)) else (-rng, rng))
    n = math.sqrt(sum(c * c for c in axis))
    d = ToleranceDef(id=tid, kind="rotation", parts=list(parts), datum_point=tuple(float(c) for c in point),
                     datum_axis=tuple(c / n for c in axis), angle_deg=(float(lo), float(hi)))
    rt = ResolvedTolerance(defn=d)
    for p in parts:
        for lf in asm.select(p):
            rt.leaf_ids.add(id(lf))
            rt.paths.append(f"@{lf.slot}:{lf.path}")
    return rt


# Liner-like plate in the XZ plane (Y 10..13), 60 x 40, with a 12 x 7 opening centred on the Y axis;
# a plug box (cross-section sx x sz, 20 long) moves +Y through it from y = -25 to y = +15.
OPEN = (12.0, 7.0)
CENTRE = (0.0, 0.0, 0.0)


def liner(opening=OPEN):
    plate = box(60.0, 3.0, 40.0, (0, 10.0, 0)) - box(opening[0], 3.0, opening[1], (0, 10.0, 0))
    return leaf("enclosure/liner", plate)


def plug(sx, sz):
    return leaf("plug/boot", box(sx, 20.0, sz, (0, -25.0, 0)), slot=2)


def liner_case(sx, sz):
    return assembly([liner(), plug(sx, sz)])


@contextlib.contextmanager
def local_radius(on):
    old = tolmod.LOCAL_RADIUS
    tolmod.LOCAL_RADIUS = on
    try:
        yield
    finally:
        tolmod.LOCAL_RADIUS = old


def run_liner(asm, tols, budget=None, T=0.25):
    return motion(asm, tols, moving="plug", start=0.0, travel=40.0, T=T, budget=budget)


# A rod (r 0.1, along Y) passes a post (r 0.1, along Y, at y 5..7). The post turns about an axis
# parallel to Y through c = (cx, *, 0) with cx = rho + dmin, rho the post's distance from the axis. Its
# centre is closest to the rod (centre distance dmin) at the angle th_star, so the worst angle is
# interior when th_star lies strictly inside the range and far from the range ends.
def post_case(rho, dmin, th_star):
    c = (rho + dmin, 0.0, 0.0)
    # rotate the closest pose p* = (dmin, 0) about the axis by -th_star: the nominal post centre
    w = (dmin - c[0], 0.0, 0.0)
    th = -th_star * DEG
    # Rodrigues for a = +Y: x' = x cos + z sin, z' = -x sin + z cos
    px = c[0] + w[0] * math.cos(th)
    pz = -w[0] * math.sin(th)
    rod = leaf("rod", ycyl(0.1, -2.0, 0.0))
    post = leaf("post", ycyl(0.1, 5.0, 7.0, x=px, z=pz))
    return assembly([rod, post]), c


def run_post(asm, tols, budget=None):
    return motion(asm, tols, moving="rod", start=0.0, travel=9.0, budget=budget)


def scenario_values(tol):
    scen = [i.get("scenario") for i in tol["items"]] + [s.get("scenario") for s in tol["scenarios"]]
    if tol.get("worst_evaluated"):
        scen.append(tol["worst_evaluated"]["scenario"])
    for it in tol["items"]:
        for u in it.get("unresolved") or []:
            for tid, v in (u.get("per_tolerance") or {}).items():
                if "angle_deg" in v:
                    scen.append({tid: {"angle_deg": v["angle_deg"][0]}})
                    scen.append({tid: {"angle_deg": v["angle_deg"][1]}})
    return scen


def check_in_range(tc, tol, tols):
    """Every reported scenario value (angles included) lies inside its own tolerance's range."""
    rng = {}
    for t in tols:
        d = t.defn
        if d.kind == "placement":
            rng[d.id] = {f"{a}_mm": d.box[i] for i, a in enumerate("xyz")}
        elif d.kind == "profile":
            rng[d.id] = {"offset_mm": (-d.t, d.t)}
        elif d.kind == "rotation":
            rng[d.id] = {"angle_deg": d.angle_deg}
    n_ang = 0
    for sc in scenario_values(tol):
        for tid, vals in (sc or {}).items():
            for k, v in vals.items():
                if k in rng.get(tid, {}):
                    lo, hi = rng[tid][k]
                    tc.assertTrue(lo - 1e-9 <= v <= hi + 1e-9, f"{tid}.{k} = {v} outside [{lo}, {hi}]")
                    n_ang += k == "angle_deg"
    tc.assertGreater(n_ang, 0)


# ---- the liner opening: rotation about the insertion axis ---------------------------------------------

class Opening(unittest.TestCase):
    def check_skewed_opening(self, local):
        """0.5 mm gap all round, +/-0.5 deg about the insertion axis: the plug corner (5.5, 3) comes at
        most 6.3 * 0.0087 = 0.055 mm closer. SPEC radius R (plate corner from the axis) = 36 mm: the
        nominal bound alone (0.5 - 0.31) does not prove it, rotation cells must. The local radius (the
        opening's neighbourhood, about 9 mm) proves it from the nominal bound."""
        asm = liner_case(11.0, 6.0)
        r = rotation("liner_skew", asm, ["liner"], 0.5, CENTRE)
        with local_radius(local):
            res, tol = run_liner(asm, [r])
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "PASS")
        pr = tol["proved"]
        self.assertTrue(pr["complete"])
        self.assertGreaterEqual(pr["margin_lower_bound_mm"], 0.005)
        true_worst = 3.5 - 3.0 * math.cos(0.5 * DEG) - 5.5 * math.sin(0.5 * DEG) - 0.25
        self.assertLessEqual(pr["margin_lower_bound_mm"], true_worst + 1e-6)
        w = tol["worst_evaluated"]
        self.assertGreaterEqual(w["margin_mm"], true_worst - 1e-4)
        self.assertLess(w["margin_mm"], true_worst + 0.01)
        it = item(tol, "liner")
        R = math.sqrt(30 ** 2 + 20 ** 2 + 0 ** 2)
        self.assertAlmostEqual(it["angular_radius_mm"]["liner_skew"], R, delta=0.01)     # SPEC 2.3 R, always
        self.assertEqual(it["angle_range_deg"]["liner_skew"], [-0.5, 0.5])
        self.assertEqual(tol["applied"][0]["range"], {"angle_deg": [-0.5, 0.5]})
        self.assertFalse(it.get("unresolved"))
        check_in_range(self, tol, [r])
        return tol, it

    def test_skewed_opening_passes_with_full_range_proof_spec_radius(self):
        tol, it = self.check_skewed_opening(local=False)
        self.assertIn("lipschitz_cells_with_rotation", tol["proved"]["method"])
        self.assertNotIn("angular_radius_used_mm", it)

    def test_skewed_opening_passes_with_full_range_proof_local_radius(self):
        tol, it = self.check_skewed_opening(local=True)
        used = it["angular_radius_used_mm"]["liner_skew"]
        self.assertLess(used, 12.0)
        self.assertGreater(used, math.hypot(6.0, 3.5))          # covers the opening's corners at least

    def test_fails_at_a_range_end(self):
        """0.35 mm gap, +/-1.5 deg: the corner (5.65, 3.15) reaches 3.5 - 3.15 cos - 5.65 sin = 0.203 mm."""
        asm = liner_case(11.3, 6.3)
        r = rotation("liner_skew", asm, ["liner"], 1.5, CENTRE)
        res, tol = run_liner(asm, [r])
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertIn("fails_within_tolerance", codes(tol))
        w = tol["worst_evaluated"]
        true_worst = 3.5 - 3.15 * math.cos(1.5 * DEG) - 5.65 * math.sin(1.5 * DEG) - 0.25
        self.assertGreaterEqual(w["margin_mm"], true_worst - 1e-4)          # never below the true worst
        self.assertLess(w["margin_mm"], true_worst + 0.005)
        self.assertAlmostEqual(abs(w["scenario"]["liner_skew"]["angle_deg"]), 1.5, places=6)
        self.assertEqual(w["angle_deg"]["liner_skew"], w["scenario"]["liner_skew"]["angle_deg"])
        self.assertLess(tol["naive_sweeps"]["corners_margin_mm"], -0.005)
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], w["margin_mm"] + 1e-9)
        it = item(tol, "liner")
        self.assertEqual(it["status"], "FAIL")
        self.assertIn("narrow liner_skew below its present end, 1.50°", it["correction"])
        self.assertIn("not proven sufficient", it["correction"])
        check_in_range(self, tol, [r])

    def test_rotation_and_placement_fail_only_together(self):
        """0.4 mm gap. Rotation alone: 3.5 - 3.1 cos - 5.6 sin(0.5) = 0.351; placement z +/-0.12 alone:
        0.28; together 0.231 < 0.25: the combination fails, each alone passes."""
        asm = liner_case(11.2, 6.2)
        r = rotation("liner_skew", asm, ["liner"], 0.5, CENTRE)
        p = placement("liner_z", asm, ["liner"], z=0.12)
        res, tol = run_liner(asm, [p, r])
        self.assertEqual(tol["verdict"], "FAIL")
        ns = tol["naive_sweeps"]
        self.assertGreater(ns["one_at_a_time_margin_mm"], 0.005)
        self.assertLess(ns["corners_margin_mm"], -0.005)
        w = tol["worst_evaluated"]
        true_worst = 3.5 - 0.12 - 3.1 * math.cos(0.5 * DEG) - 5.6 * math.sin(0.5 * DEG) - 0.25
        self.assertGreaterEqual(w["margin_mm"], true_worst - 1e-4)
        self.assertLess(w["margin_mm"], true_worst + 0.005)
        self.assertAlmostEqual(abs(w["scenario"]["liner_z"]["z_mm"]), 0.12, places=6)
        self.assertAlmostEqual(abs(w["scenario"]["liner_skew"]["angle_deg"]), 0.5, places=6)
        it = item(tol, "liner")
        self.assertIn("tighten liner_z by", it["correction"])
        self.assertIn("narrow liner_skew below its present end, 0.50°", it["correction"])
        check_in_range(self, tol, [p, r])

    def test_rotation_first_then_placement(self):
        """SPEC 2.2: rotations first (about the datum fixed in the nominal frame), then translations.
        A 30 mm bar above a small block, turned 1 deg about Y through its own centre and translated
        +10 mm X: the evaluated distance equals rotate-then-translate (0.66 mm), not
        translate-then-rotate (0.48 mm)."""
        from motioncheck.engine import _distance
        a = box(2.0, 2.0, 2.0, (0, 0, 0))                       # x -1..1, z -1..1
        b = box(30.0, 2.0, 2.0, (0, 0, 2.5))                    # x -15..15, z 1.5..3.5
        asm = assembly([leaf("a", a), leaf("b", b)])
        c = (0.0, 1.0, 2.5)
        r = rotation("b_turn", asm, ["b"], [1.0, 1.0], c, axis=(0, 1, 0))
        p = placement("b_x", asm, ["b"], x=[10.0, 10.0])
        _, tol = static(asm, [r, p], "a", "b", T=0.25)
        ax = bd.Axis(c, (0, 1, 0))
        rt = b.rotate(ax, 1.0).moved(bd.Location((10.0, 0, 0)))
        tr = b.moved(bd.Location((10.0, 0, 0))).rotate(ax, 1.0)
        d_rt = _distance(a.wrapped, rt.wrapped)[0]
        d_tr = _distance(a.wrapped, tr.wrapped)[0]
        self.assertGreater(abs(d_rt - d_tr), 0.1)
        w = tol["worst_evaluated"]
        self.assertEqual(w["scenario"]["b_turn"]["angle_deg"], 1.0)
        self.assertEqual(w["scenario"]["b_x"]["x_mm"], 10.0)
        self.assertAlmostEqual(w["margin_mm"], d_rt - 0.25, delta=1e-6)


# ---- interior worst angles -----------------------------------------------------------------------------

class InteriorAngle(unittest.TestCase):
    def test_interior_angle_fail_found_although_corners_and_nominal_pass(self):
        """The post turns about a far axis (rho 100 mm): centre distance 0.4 mm (gap 0.2) at 0.37 deg,
        0.76 at 0 and > 1.1 at both range ends (+/-1 deg). Only the interior angle fails."""
        asm, c = post_case(100.0, 0.4, 0.37)
        r = rotation("post_turn", asm, ["post"], 1.0, c)
        res, tol = run_post(asm, [r])
        self.assertEqual(res["verdict"], "PASS")
        corners = [s for s in tol["scenarios"] if s["kind"].startswith("corner")]
        self.assertTrue(all(s["margin_mm"] > 0.005 for s in corners))
        self.assertGreater(tol["naive_sweeps"]["corners_margin_mm"], 0.005)
        self.assertGreater(tol["naive_sweeps"]["one_at_a_time_margin_mm"], 0.005)
        self.assertGreater(tol["nominal_margin_mm"], 0.005)
        self.assertEqual(tol["verdict"], "FAIL")
        w = tol["worst_evaluated"]
        self.assertLess(w["margin_mm"], -0.005)
        self.assertGreaterEqual(w["margin_mm"], 0.2 - 0.25 - 1e-4)        # never below the true worst
        th = w["scenario"]["post_turn"]["angle_deg"]
        self.assertTrue(-1.0 + 1e-6 < th < 1.0 - 1e-6, th)                  # strictly inside
        self.assertAlmostEqual(th, 0.37, delta=0.05)
        it = item(tol, "post")
        self.assertIn("|θ| <", it["correction"])
        check_in_range(self, tol, [r])

    def test_interior_worst_that_passes_is_proved(self):
        """rho 10 mm: centre distance 0.5 (gap 0.3, margin 0.05) at the interior angle 0.2 deg of
        [-0.5, 0.5]; PASS needs cells around it."""
        asm, c = post_case(10.0, 0.5, 0.2)
        r = rotation("post_turn", asm, ["post"], 0.5, c)
        res, tol = run_post(asm, [r])
        self.assertEqual(tol["verdict"], "PASS")
        pr = tol["proved"]
        self.assertTrue(pr["complete"])
        self.assertGreaterEqual(pr["margin_lower_bound_mm"], 0.005)
        self.assertLessEqual(pr["margin_lower_bound_mm"], 0.05 + 1e-6)     # the true worst is 0.05
        self.assertIn("lipschitz_cells_with_rotation", pr["method"])
        w = tol["worst_evaluated"]
        self.assertGreaterEqual(w["margin_mm"], 0.05 - 1e-4)
        self.assertLess(w["margin_mm"], 0.07)
        th = w["scenario"]["post_turn"]["angle_deg"]
        self.assertTrue(-0.5 < th < 0.5)
        check_in_range(self, tol, [r])

    def test_budget_exhaustion_is_inconclusive_with_angle_sub_ranges(self):
        asm, c = post_case(10.0, 0.5, 0.2)
        r = rotation("post_turn", asm, ["post"], 0.5, c)
        _, tol = run_post(asm, [r], budget=ToleranceBudget(max_cells_per_pair=1, refine_worst=0))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unproven", codes(tol))
        it = item(tol, "post")
        self.assertTrue(it["unresolved"])
        u = it["unresolved"][0]
        lo, hi = u["angle_deg"]["post_turn"]
        self.assertTrue(-0.5 - 1e-9 <= lo < hi <= 0.5 + 1e-9)
        self.assertEqual(u["per_tolerance"]["post_turn"]["angle_deg"], [lo, hi])
        self.assertTrue(tol["proved"]["unresolved"])
        check_in_range(self, tol, [r])


# ---- static clearance ----------------------------------------------------------------------------------

def lid_case(gap=0.5):
    board = leaf("board", box(40.0, 30.0, 1.6, (0, 0, 0)))
    lid = leaf("lid", box(40.0, 30.0, 1.0, (0, 0, 0.8 + gap + 0.5)))      # lid bottom at z = 0.8 + gap
    return assembly([board, lid]), (0.0, 15.0, 0.8 + gap + 0.5)


class Static(unittest.TestCase):
    def test_static_rotation_fails_at_a_range_end(self):
        """The lid tilts about Y through its centre: its edge drops 20 sin(1 deg) = 0.349 mm."""
        asm, c = lid_case(0.5)
        r = rotation("lid_tilt", asm, ["lid"], 1.0, c, axis=(0, 1, 0))
        _, tol = static(asm, [r], "board", "lid", T=0.25)
        self.assertEqual(tol["verdict"], "FAIL")
        w = tol["worst_evaluated"]
        # lowest lid corner: x = 20, z_bottom 1.3 relative to the axis at z 1.8: (20, -0.5) turned 1 deg
        zc = 1.8 - 0.5 * math.cos(DEG) - 20 * math.sin(DEG)
        expect = zc - 0.8 - 0.25
        self.assertLessEqual(w["margin_mm"], expect + 0.01)
        self.assertGreaterEqual(w["margin_mm"], expect - 0.01)
        self.assertAlmostEqual(abs(w["scenario"]["lid_tilt"]["angle_deg"]), 1.0, places=6)
        check_in_range(self, tol, [r])

    def test_static_rotation_pass_proved(self):
        asm, c = lid_case(0.5)
        r = rotation("lid_tilt", asm, ["lid"], 0.4, c, axis=(0, 1, 0))
        p = placement("lid_z", asm, ["lid"], z=0.05)
        _, tol = static(asm, [r, p], "board", "lid", T=0.25)
        self.assertEqual(tol["verdict"], "PASS")
        self.assertTrue(tol["proved"]["complete"])
        self.assertGreaterEqual(tol["proved"]["margin_lower_bound_mm"], 0.005)
        true_worst = 0.5 - 0.05 - (20 * math.sin(0.4 * DEG) - 0.5 * (1 - math.cos(0.4 * DEG))) - 0.25
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], true_worst + 1e-6)
        check_in_range(self, tol, [r, p])

    def test_same_rotation_on_both_sides_of_a_static_pair_cancels(self):
        asm, c = lid_case(0.5)
        r = rotation("both_tilt", asm, ["lid", "board"], 1.0, c, axis=(0, 1, 0))
        pairs, tol = static(asm, [r], "board", "lid", T=0.25)
        self.assertEqual(tol["verdict"], "PASS")
        it = item(tol, "lid")
        self.assertEqual(it["rotation_cancelled"], ["both_tilt"])
        self.assertTrue(it.get("unchanged_by_tolerances"))
        self.assertAlmostEqual(tol["proved"]["margin_lower_bound_mm"], 0.5 - 0.25, delta=1e-6)

    def test_same_rotation_on_both_sides_with_relative_translation(self):
        """Both turned, the lid also translated: the pair sees D turned; R = |D|max."""
        asm, c = lid_case(0.5)
        r = rotation("both_tilt", asm, ["lid", "board"], 1.0, c, axis=(0, 1, 0))
        p = placement("lid_z", asm, ["lid"], z=0.1)
        _, tol = static(asm, [r, p], "board", "lid", T=0.25)
        self.assertEqual(tol["verdict"], "PASS")
        it = item(tol, "lid")
        self.assertAlmostEqual(it["angular_radius_mm"]["both_tilt"], 0.1, delta=0.01)
        self.assertGreaterEqual(tol["proved"]["margin_lower_bound_mm"], 0.005)
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], 0.5 - 0.1 - 0.25 + 1e-6)


# ---- unsupported cases ---------------------------------------------------------------------------------

class Unsupported(unittest.TestCase):
    def test_same_rotation_on_both_sides_of_a_motion_pair(self):
        asm, c = post_case(10.0, 0.5, 0.2)
        r = rotation("both_turn", asm, ["post", "rod"], 0.5, c)
        _, tol = run_post(asm, [r])
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        it = item(tol, "post")
        self.assertEqual(it["status"], "INCONCLUSIVE")
        self.assertEqual(it["reason"]["code"], "tolerance_unsupported")
        self.assertIn("tolerance_unsupported", codes(tol))
        self.assertFalse(tol["proved"]["complete"])

    def test_usb_receptacle_rotation_is_inconclusive_without_fail(self):
        """rec_x alone would FAIL (the boot meets the wall opening); with a rotation of the receptacle
        the whole requirement is INCONCLUSIVE and nothing is reported as FAIL."""
        asm = usb_scene()
        rx = placement("rec_x", asm, ["usb_receptacle"], x=0.3)
        r = rotation("rec_turn", asm, ["usb_receptacle"], 0.5, (0, 0, 0))
        res, tol = motion(asm, [rx, r], moving="usb_plug", start=-30.0, travel=30.0, usb_receptacle="usb_receptacle")
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(tol), {"tolerance_unsupported"})
        self.assertTrue(all(r["status"] != "FAIL" for r in tol["reasons"]))
        self.assertTrue(all(i["status"] != "FAIL" for i in tol["items"]))
        self.assertIsNone(tol["worst_evaluated"])
        self.assertIn("unresolved mating geometry", tol["reasons"][0]["message"])

    def test_usb_plug_rotation_is_inconclusive(self):
        asm = usb_scene()
        r = rotation("plug_turn", asm, ["usb_plug"], 0.5, (0, 0, 0))
        _, tol = motion(asm, [r], moving="usb_plug", start=-30.0, travel=30.0, usb_receptacle="usb_receptacle")
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unsupported", codes(tol))

    def test_usb_wall_rotation_is_evaluated(self):
        """A rotation of another part (the wall) is evaluated as an ordinary pair; the mating pairs stay."""
        asm = usb_scene()
        r = rotation("wall_turn", asm, ["enclosure_wall"], 0.5, (0, -3.0, 0))
        _, tol = motion(asm, [r], moving="usb_plug", start=-30.0, travel=30.0, usb_receptacle="usb_receptacle")
        self.assertNotIn("tolerance_unsupported", codes(tol))
        self.assertIn(tol["verdict"], ("PASS", "FAIL"))
        wall = [i for i in tol["items"] if "enclosure_wall" in i["key"]]
        self.assertTrue(wall and all("wall_turn" in i["angular_radius_mm"] for i in wall))
        mating = [i for i in tol["items"] if i["kind"] == "mating_pair"]
        self.assertTrue(mating and all(i["status"] == "PASS" for i in mating))
        self.assertNotIn("approach_starts_inside", codes(tol))

    def test_approach_start_grown_by_rotation_sweep(self):
        """At the start the shell's front (y = -25) is 22 mm before the wall's approach face (y = -3).
        Turning the wall 10 deg about Z through (100, -3, 0) sweeps its far corner (x = -20, 120 mm from
        the axis) by about 21 mm along Y; the SPEC box adds R max|theta| = 21 mm more."""
        asm = usb_scene()
        r = rotation("wall_turn", asm, ["enclosure_wall"], 10.0, (100.0, -3.0, 0), axis=(0, 0, 1))
        _, tol = motion(asm, [r], moving="usb_plug", start=-30.0, travel=30.0, usb_receptacle="usb_receptacle",
                        budget=ToleranceBudget(max_cells_per_pair=2, refine_worst=0))
        self.assertIn("approach_starts_inside", codes(tol))
        self.assertNotEqual(tol["verdict"], "PASS")

    def test_pcb_mounting_rotation_is_inconclusive(self):
        rot = ToleranceDef(id="pcb_turn", kind="rotation", parts=["pcb"], datum_point=(0.0, 0.0, 0.0),
                           datum_axis=(0.0, 0.0, 1.0), angle_deg=(-0.5, 0.5))
        tol = analyze(holes_ctx([hole_json()], [rot]))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertEqual(codes(tol), {"tolerance_unsupported"})
        self.assertIsNone(tol["proved"]["margin_lower_bound_mm"])

    def test_stop_turned_by_rotation_is_unsupported(self):
        pin = leaf("pin", box(2.0, 4.0, 2.0, (0, 0, 0)))
        stop = leaf("stop", box(6.0, 1.0, 6.0, (0, 14.0, 0)))
        asm = assembly([pin, stop])
        r = rotation("stop_turn", asm, ["stop"], 0.5, (0, 14.5, 0), axis=(0, 0, 1))
        _, tol = motion(asm, [r], moving="pin", obstacles=("stop",), stop="stop", travel=10.0)
        it = item(tol, "stop")
        self.assertEqual(it["reason"]["code"], "tolerance_unsupported")
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")


class LocalRadius(unittest.TestCase):
    """The far end of a 52 mm bar swings toward the rod's path when the bar turns about Y through its
    other end (50 mm away): the closest points are far from the axis. Both radius modes must agree and
    never prove more than the true worst."""

    def bar_case(self, A):
        rod = leaf("rod", ycyl(0.1, -2.0, 0.0))
        bar = leaf("bar", box(52.0, 2.0, 1.0, (24.0, 5.0, 1.1)))          # x -2..50, z 0.6..1.6
        asm = assembly([rod, bar])
        r = rotation("bar_turn", asm, ["bar"], A, (50.0, 0.0, 1.1))
        return asm, r

    def true_worst(self, A):
        # the bar's lower face at x in [-0.1, 0.1] drops by about 50 sin(A) (the near end at x = -2)
        th = A * DEG
        z = 1.1 - 0.5 * math.cos(th) - 50.1 * math.sin(th)
        return z - 0.1 - 0.25

    def test_pass_proved_in_both_modes(self):
        A = 0.2
        for local in (False, True):
            asm, r = self.bar_case(A)
            with local_radius(local):
                _, tol = run_post(asm, [r])
            self.assertEqual(tol["verdict"], "PASS", local)
            self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], self.true_worst(A) + 2e-3, local)
            self.assertGreaterEqual(tol["worst_evaluated"]["margin_mm"], self.true_worst(A) - 2e-3, local)
            it = item(tol, "bar")
            if local and "angular_radius_used_mm" in it:
                self.assertGreater(it["angular_radius_used_mm"]["bar_turn"], 50.0)

    def test_fail_in_both_modes(self):
        A = 0.5
        for local in (False, True):
            asm, r = self.bar_case(A)
            with local_radius(local):
                _, tol = run_post(asm, [r])
            self.assertEqual(tol["verdict"], "FAIL", local)
            self.assertGreaterEqual(tol["worst_evaluated"]["margin_mm"], self.true_worst(A) - 2e-3, local)
            self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], tol["worst_evaluated"]["margin_mm"] + 1e-9)


class Guards(unittest.TestCase):
    def test_witness_contradicting_a_proved_bound_is_fail_and_flagged(self):
        """Sanity guard (lead fix): with a deliberately wrong (too small) angular radius the nominal
        bound 'proves' the range-end case; the checked corner still realizes the violation: FAIL, and
        the message says the bound is contradicted."""
        orig = tolmod._Rel.setup_rot

        def broken(rel, *a, **k):
            orig(rel, *a, **k)
            rel.R = [1e-3 for _ in rel.R]
            rel.R_spec = [1e-3 for _ in rel.R_spec]
            rel.local = False

        asm = liner_case(11.3, 6.3)
        r = rotation("liner_skew", asm, ["liner"], 1.5, CENTRE)
        tolmod._Rel.setup_rot = broken
        try:
            _, tol = run_liner(asm, [r])
        finally:
            tolmod._Rel.setup_rot = orig
        self.assertEqual(tol["verdict"], "FAIL")
        it = item(tol, "liner")
        self.assertEqual(it["status"], "FAIL")
        self.assertIn("contradicts the proved bound", it["reason"]["message"])
        self.assertIsNone(it["proved_margin_mm"])

    def test_no_rotation_output_unchanged(self):
        """Requirements without a rotation tolerance get no rotation fields."""
        asm = liner_case(11.0, 6.0)
        p = placement("liner_z", asm, ["liner"], z=0.1)
        _, tol = run_liner(asm, [p])
        self.assertTrue(all("angular_radius_mm" not in i for i in tol["items"]))
        self.assertNotIn("lipschitz_cells_with_rotation", tol["proved"]["method"])

    def test_profile_with_rotation(self):
        """Profiles stack with rotation exactly (Minkowski): 0.5 mm gap, profile 0.1 on the plug,
        +/-0.5 deg: true worst 0.445 - 0.1 - 0.25 = 0.095; PASS proven."""
        asm = liner_case(11.0, 6.0)
        r = rotation("liner_skew", asm, ["liner"], 0.5, CENTRE)
        pf = profile("boot_profile", asm, ["boot"], 0.1)
        _, tol = run_liner(asm, [r, pf])
        self.assertEqual(tol["verdict"], "PASS")
        true_worst = 3.5 - 3.0 * math.cos(0.5 * DEG) - 5.5 * math.sin(0.5 * DEG) - 0.1 - 0.25
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], true_worst + 1e-6)
        self.assertGreaterEqual(tol["worst_evaluated"]["margin_mm"], true_worst - 1e-4)


if __name__ == "__main__":
    unittest.main()
