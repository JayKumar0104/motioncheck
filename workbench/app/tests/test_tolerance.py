"""Phase-3 tolerance verification (phase3/SPEC.md section 4, motioncheck/tolerance.py).

Synthetic fixtures only, built in memory with build123d (no STEP round trip), plus the pcbfit
holes fixture.

Soundness checks: PASS only with a proof over the whole range, FAIL only with a realized
scenario inside the range, budget exhaustion INCONCLUSIVE; a corner sweep is not a proof."""
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests", "usb_fixtures"))

import build123d as bd  # noqa: E402

from motioncheck.check import run_rule  # noqa: E402
from motioncheck.engine import Settings  # noqa: E402
from motioncheck.project_types import (HolesContext, MotionContext, ResolvedTolerance,  # noqa: E402
                                       ToleranceBudget, ToleranceDef)
from motioncheck.rules import Rule  # noqa: E402
from motioncheck.step_loader import Assembly, Leaf  # noqa: E402
from motioncheck.tolerance import analyze  # noqa: E402

C = (bd.Align.CENTER, bd.Align.MIN, bd.Align.CENTER)
QUIET = lambda *a, **k: None  # noqa: E731


# ---- fixtures ----------------------------------------------------------------------------------

def box(x, y, z, at=(0, 0, 0), align=C):
    return bd.Box(x, y, z, align=align).moved(bd.Location(at))


def ycyl(r, y0, y1, x=0.0, z=0.0):
    """Cylinder of radius r along +Y from y0 to y1, axis at (x, z)."""
    c = bd.Cylinder(r, y1 - y0, rotation=(-90, 0, 0), align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return c.moved(bd.Location((x, y0, z)))


def leaf(path, shape, slot=1):
    segs = path.split("/")
    return Leaf(path=path, label=segs[-1], ancestors=tuple(segs[:-1]), shape=shape.wrapped, slot=slot, file="mem",
                node=path)


def assembly(leaves):
    return Assembly(source="memory", sha256="0" * 64, root_label="root", leaves=leaves,
                    load_check={"ok": True, "files": ["memory"]}, files=[(1, "memory", "0" * 64)])


def placement(tid, asm, parts, x=0.0, y=0.0, z=0.0):
    def rng(v):
        return tuple(v) if isinstance(v, (list, tuple)) else (-v, v)
    d = ToleranceDef(id=tid, kind="placement", parts=list(parts), box=(rng(x), rng(y), rng(z)))
    return _resolve(d, asm, parts)


def profile(tid, asm, parts, t):
    return _resolve(ToleranceDef(id=tid, kind="profile", parts=list(parts), t=t), asm, parts)


def _resolve(d, asm, parts):
    rt = ResolvedTolerance(defn=d)
    for p in parts:
        for lf in asm.select(p):
            rt.leaf_ids.add(id(lf))
            rt.paths.append(f"@{lf.slot}:{lf.path}")
    return rt


def motion(asm, tols, *, moving, obstacles=("*",), direction=(0, 1, 0), start=0.0, travel=10.0, T=0.25,
           stop=None, usb_receptacle=None, budget=None, band=0.005):
    rule = Rule(path="memory", sha256="0", name="t", assembly="memory", moving=[moving],
                direction=tuple(direction), travel=travel, start=start, min_clearance=T,
                obstacles=list(obstacles), exclude=[], band=band)
    kind = "insertion"
    if stop:
        rule.allowed_contact = [([stop], "end_of_travel")]
    if usb_receptacle:
        rule.mode, rule.receptacle, rule.seated_at = "usb", [usb_receptacle], start + travel
        kind = "usb_mating"
    keep = {}
    res = run_rule(rule, asm=asm, keep=keep, progress=QUIET)
    tols = [t(asm) if callable(t) else t for t in tols]
    try:
        from motioncheck.project import _motion_items
        items = _motion_items(res, keep, rule)
    except Exception:  # noqa: BLE001 - the lead's item builder is optional for these tests
        items = []
    ctx = MotionContext(requirement_id="r", kind=kind, asm=asm, band=band, tolerances=tols,
                        budget=budget or ToleranceBudget(), nominal_items=items, rule=rule,
                        settings=keep["settings"], movers=keep["moving"], obstacles=keep["obstacles"],
                        receptacle=keep.get("receptacle", []), stops=keep.get("stops", []),
                        requirement_for=keep.get("req_for", {}), nominal_pairs=keep["pairs"], nominal_result=res,
                        min_clearance=T)
    return res, analyze(ctx)


def static(asm, tols, A, B, T=0.25, band=0.005, budget=None):
    from motioncheck.project import _static_pair
    st = Settings(min_clearance=T, band=band)
    a_l, b_l = asm.select(A), asm.select(B)
    pairs = [_static_pair(a, b, T, band, st) for a in a_l for b in b_l]
    ctx = MotionContext(requirement_id="s", kind="clearance", asm=asm, band=band, tolerances=tols,
                        budget=budget or ToleranceBudget(), nominal_items=[], settings=st, movers=a_l,
                        obstacles=b_l, nominal_pairs=pairs, nominal_result=None, min_clearance=T)
    return pairs, analyze(ctx)


def item(tol, key_part):
    return next(i for i in tol["items"] if key_part in i["key"])


def codes(tol):
    return {r["code"] for r in tol["reasons"]}


def check_scenarios_in_range(tc, tol, tols):
    """Every reported scenario value lies inside its own tolerance's range."""
    rng = {}
    for t in tols:
        d = t.defn
        if d.kind == "placement":
            rng[d.id] = {f"{a}_mm": d.box[i] for i, a in enumerate("xyz")}
        elif d.kind == "profile":
            rng[d.id] = {"offset_mm": (-d.t, d.t)}
    scen = [i.get("scenario") for i in tol["items"]] + [s.get("scenario") for s in tol["scenarios"]]
    if tol.get("worst_evaluated"):
        scen.append(tol["worst_evaluated"]["scenario"])
    n = 0
    for sc in scen:
        for tid, vals in (sc or {}).items():
            for k, v in vals.items():
                if k in rng.get(tid, {}):
                    lo, hi = rng[tid][k]
                    tc.assertTrue(lo - 1e-9 <= v <= hi + 1e-9, f"{tid}.{k} = {v} outside [{lo}, {hi}]")
                    n += 1
    tc.assertGreater(n, 0)


# Pin (2 x 2 mm, 4 mm long) moving +Y through y in [0, 10]; obstacles placed beside the path.
def pin():
    return leaf("pin", box(2.0, 4.0, 2.0, (0, 0, 0)))


def corner_block(g):
    """A block diagonal from the pin: its corner edge (along Y) at x = z = 1 + g, so the two
    corner edges are g*sqrt(2) apart while they pass each other."""
    a = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
    return leaf("block", box(3.0, 3.0, 3.0, (1.0 + g, 6.0, 1.0 + g), align=a))


def rod_case(xoff=0.6):
    """Two rods of radius 0.1 along Y; the moving one passes the fixed one 'xoff' apart (centres)."""
    return [leaf("rod", ycyl(0.1, -2.0, 0.0)), leaf("post", ycyl(0.1, 5.0, 7.0, x=xoff))]


# ---- motion: ordinary pairs ------------------------------------------------------------------------

class Combination(unittest.TestCase):
    def test_combination_only_failure(self):
        """Each tolerance alone passes; together (a corner) they fail."""
        asm = assembly([pin(), corner_block(0.33)])
        tx = placement("block_x", asm, ["block"], x=0.2)
        tz = placement("block_z", asm, ["block"], z=0.2)
        res, tol = motion(asm, [tx, tz], moving="pin")
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertIn("fails_within_tolerance", codes(tol))
        ns = tol["naive_sweeps"]
        self.assertGreater(ns["one_at_a_time_margin_mm"], 0.005)          # one at a time passes
        self.assertLess(ns["corners_margin_mm"], -0.005)                   # the corner fails
        w = tol["worst_evaluated"]
        self.assertAlmostEqual(w["margin_mm"], 0.13 * math.sqrt(2) - 0.25, delta=0.004)
        self.assertAlmostEqual(w["scenario"]["block_x"]["x_mm"], -0.2, places=6)
        self.assertAlmostEqual(w["scenario"]["block_z"]["z_mm"], -0.2, places=6)
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], w["margin_mm"] + 1e-9)
        it = item(tol, "block")
        self.assertEqual(it["status"], "FAIL")
        self.assertIn("toward", it["correction"])
        self.assertIn("block_x, block_z", it["correction"])
        self.assertIn("+X+Z", it["correction"])
        check_scenarios_in_range(self, tol, [tx, tz])


class InteriorWorst(unittest.TestCase):
    def test_interior_worst_fails_although_every_corner_passes(self):
        """Corners and nominal pass, the worst offset is inside the box (an edge midpoint):
        the corner sweep is no proof, the cell search must find the interior witness."""
        asm = assembly(rod_case(0.6))
        t = placement("post_pos", asm, ["post"], x=0.2, z=0.3)
        res, tol = motion(asm, [t], moving="rod", start=0.0, travel=9.0)
        self.assertEqual(res["verdict"], "PASS")
        corners = [s for s in tol["scenarios"] if s["kind"].startswith("corner")]
        allc = [s for s in tol["scenarios"]]
        self.assertTrue(all(s["margin_mm"] > 0.005 for s in allc if s["kind"].startswith("corner")))
        self.assertGreater(tol["naive_sweeps"]["corners_margin_mm"], 0.005)
        self.assertEqual(tol["verdict"], "FAIL")
        w = tol["worst_evaluated"]
        self.assertLess(w["margin_mm"], -0.005)
        self.assertGreater(w["margin_mm"], -0.05 - 1e-6)          # never below the true worst (-0.05)
        sc = w["scenario"]["post_pos"]
        self.assertAlmostEqual(sc["x_mm"], -0.2, places=6)
        self.assertLess(abs(sc["z_mm"]), 0.3 - 1e-6)              # strictly inside the z range
        del corners
        check_scenarios_in_range(self, tol, [t])

    def test_interior_worst_that_passes_is_proven(self):
        asm = assembly(rod_case(0.6))
        t = placement("post_pos", asm, ["post"], x=0.1, z=0.3)
        res, tol = motion(asm, [t], moving="rod", start=0.0, travel=9.0)
        self.assertEqual(tol["verdict"], "PASS")
        pr = tol["proved"]
        self.assertTrue(pr["complete"])
        self.assertGreaterEqual(pr["margin_lower_bound_mm"], 0.005)
        self.assertLessEqual(pr["margin_lower_bound_mm"], 0.05 + 1e-6)      # the true worst is 0.05
        self.assertIn("lipschitz_cells", pr["method"])
        self.assertGreaterEqual(tol["worst_evaluated"]["margin_mm"], 0.05 - 1e-6)
        self.assertLess(tol["worst_evaluated"]["margin_mm"], 0.06)

    def test_budget_exhaustion_is_inconclusive(self):
        asm = assembly(rod_case(0.6))
        t = placement("post_pos", asm, ["post"], x=0.1, z=0.3)
        _, tol = motion(asm, [t], moving="rod", start=0.0, travel=9.0,
                        budget=ToleranceBudget(max_cells_per_pair=2, refine_worst=0))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unproven", codes(tol))
        self.assertTrue(tol["proved"]["unresolved"])
        it = item(tol, "post")
        self.assertTrue(it["unresolved"])
        self.assertIn("per_tolerance", it["unresolved"][0])

    def test_time_budget_is_inconclusive(self):
        asm = assembly(rod_case(0.6))
        t = placement("post_pos", asm, ["post"], x=0.1, z=0.3)
        _, tol = motion(asm, [t], moving="rod", start=0.0, travel=9.0,
                        budget=ToleranceBudget(max_seconds_per_requirement=0.0))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")


class MidPathRib(unittest.TestCase):
    def test_rib_intrudes_only_within_tolerance(self):
        """A channel wall with a rib at mid-stroke: nominal PASS (0.1 mm spare), the wall's placement
        brings the rib 0.15 mm closer: FAIL realized at mid-path."""
        wall = box(1.0, 30.0, 4.0, (1.0 + 0.6 + 0.5, -5.0, 0.0))            # far wall face at x = 1.6
        rib = box(0.25, 0.5, 4.0, (1.0 + 0.35 + 0.125 + 0.0, 7.0, 0.0))      # rib face at x = 1.35
        asm = assembly([pin(), leaf("channel", wall.fuse(rib))])
        t = placement("channel_x", asm, ["channel"], x=0.15)
        res, tol = motion(asm, [t], moving="pin", start=0.0, travel=10.0)
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        w = tol["worst_evaluated"]
        self.assertAlmostEqual(w["margin_mm"], 0.35 - 0.15 - 0.25, delta=0.003)
        self.assertAlmostEqual(w["scenario"]["channel_x"]["x_mm"], -0.15, places=6)
        self.assertTrue(2.9 < w["at_stroke_mm"] < 8.0, w["at_stroke_mm"])    # mid-path (rib plateau 3..7.5)
        self.assertEqual(w["where"]["plane"][:3], "Y =")


class Fold(unittest.TestCase):
    def test_along_axis_placement_extends_the_stroke(self):
        """A wall 0.5 mm beyond the end of travel; its placement along the motion axis is folded
        into the stroke ([start + a, end + b]) and brings it within 0.2 mm."""
        asm = assembly([pin(), leaf("front", box(6.0, 1.0, 6.0, (0, 14.5, 0)))])
        t = placement("front_y", asm, ["front"], y=0.3)
        res, tol = motion(asm, [t], moving="pin", travel=10.0)
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        w = tol["worst_evaluated"]
        self.assertAlmostEqual(w["margin_mm"], 0.5 - 0.3 - 0.25, delta=1e-4)
        self.assertAlmostEqual(w["scenario"]["front_y"]["y_mm"], -0.3, places=6)
        self.assertAlmostEqual(w["at_stroke_mm"], 10.0, places=6)          # inside the nominal stroke

    def test_non_axis_aligned_motion_searches_3d_cells(self):
        asm = assembly(rod_case(0.6))
        t = placement("post_pos", asm, ["post"], x=0.2, z=0.3)
        _, tol = motion(asm, [t], moving="rod", start=0.0, travel=9.0, direction=(0.0, 1.0, 0.02))
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertLess(tol["worst_evaluated"]["margin_mm"], -0.005)
        self.assertTrue(any("not axis-aligned" in a for a in tol["assumptions"]))
        check_scenarios_in_range(self, tol, [t])


class Profiles(unittest.TestCase):
    def test_profile_only_failure_is_exact(self):
        asm = assembly([pin(), corner_block(0.35 / math.sqrt(2))])          # nominal 0.35 mm
        t = profile("pin_profile", asm, ["pin"], 0.15)
        res, tol = motion(asm, [t], moving="pin")
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], 0.35 - 0.15 - 0.25, delta=1e-4)
        self.assertEqual(tol["worst_evaluated"]["scenario"]["pin_profile"]["offset_mm"], 0.15)
        self.assertIn("exact_minkowski", tol["proved"]["method"])

    def test_profile_pass_is_proven(self):
        asm = assembly([pin(), corner_block(0.35 / math.sqrt(2))])
        t1 = profile("pin_profile", asm, ["pin"], 0.03)
        t2 = profile("block_profile", asm, ["block"], 0.02)
        _, tol = motion(asm, [t1, t2], moving="pin")
        self.assertEqual(tol["verdict"], "PASS")
        self.assertGreaterEqual(tol["proved"]["margin_lower_bound_mm"], 0.005)
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], 0.35 - 0.05 - 0.25 + 1e-6)
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], 0.35 - 0.05 - 0.25, delta=1e-4)

    def test_profile_on_both_parts_of_one_tolerance_counts_twice(self):
        asm = assembly([pin(), corner_block(0.35 / math.sqrt(2))])
        t = profile("all_profile", asm, ["pin", "block"], 0.06)
        _, tol = motion(asm, [t], moving="pin")
        self.assertEqual(tol["verdict"], "FAIL")                     # 0.35 - 2 x 0.06 - 0.25 = -0.02
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], -0.02, delta=1e-4)


class Nominal(unittest.TestCase):
    def test_no_tolerance_returns_none(self):
        asm = assembly([pin(), corner_block(0.5)])
        _, tol = motion(asm, [], moving="pin")
        self.assertIsNone(tol)

    def test_far_pair_proven_by_nominal_bound(self):
        asm = assembly([pin(), corner_block(2.0)])
        t = placement("block_pos", asm, ["block"], x=0.2, z=0.2)
        _, tol = motion(asm, [t], moving="pin")
        self.assertEqual(tol["verdict"], "PASS")
        self.assertEqual(tol["proved"]["method"], "nominal_bound")
        self.assertTrue(tol["proved"]["complete"])

    def test_asymmetric_ranges_stay_inside(self):
        asm = assembly([pin(), corner_block(0.33)])
        t1 = placement("a", asm, ["block"], x=(-0.25, -0.05), z=(0.0, 0.1))
        t2 = placement("b", asm, ["block"], x=(0.0, 0.05), z=(-0.12, 0.02))
        t3 = profile("p", asm, ["pin"], 0.02)
        _, tol = motion(asm, [t1, t2, t3], moving="pin")
        check_scenarios_in_range(self, tol, [t1, t2, t3])
        self.assertEqual(tol["verdict"], "FAIL")       # hypot(0.33 - 0.25, 0.33 - 0.12) - 0.02 - 0.25 = -0.045
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], math.hypot(0.08, 0.21) - 0.27, delta=0.003)
        sc = tol["worst_evaluated"]["scenario"]
        self.assertAlmostEqual(sc["a"]["x_mm"], -0.25, places=6)
        self.assertAlmostEqual(sc["b"]["x_mm"], 0.0, places=6)
        self.assertAlmostEqual(sc["b"]["z_mm"], -0.12, places=6)


class OneAtATimeIsInformational(unittest.TestCase):
    def test_sweep_point_outside_the_combined_range_never_decides(self):
        """phase5 FIXES_AFTER_RUN1 (review5 v12): two placements of one part whose ranges exclude zero. One at a
        time (the other at zero) the corners touch; every combination inside the ranges clears by 0.146."""
        asm = assembly([pin(), corner_block(0.33)])
        ta = placement("a", asm, ["block"], x=(-0.30, -0.25), z=(-0.30, -0.25))
        tb = placement("b", asm, ["block"], x=(0.25, 0.30), z=(0.25, 0.30))
        _, tol = motion(asm, [ta, tb], moving="pin")
        self.assertLess(tol["naive_sweeps"]["one_at_a_time_margin_mm"], -0.15)     # informational only
        self.assertEqual(tol["verdict"], "PASS")
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], math.hypot(0.28, 0.28) - 0.25, delta=0.004)
        self.assertTrue(tol["proved"]["complete"])
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], tol["worst_evaluated"]["margin_mm"] + 1e-9)
        check_scenarios_in_range(self, tol, [ta, tb])
        for sc in tol["scenarios"]:
            self.assertNotEqual(sc["kind"], "informational sweep point")


# ---- declared stops and USB ------------------------------------------------------------------------

class Unsupported(unittest.TestCase):
    def test_stop_moved_by_tolerance_is_unsupported(self):
        """Insertion with a declared stop; a placement of the stop changes where the stroke ends."""
        stop = box(4.0, 1.0, 4.0, (0, 14.0, 0))
        asm = assembly([pin(), leaf("stop", stop), corner_block(1.0)])
        t = placement("stop_y", asm, ["stop"], y=0.1)
        _, tol = motion(asm, [t], moving="pin", obstacles=("block",), stop="stop", travel=10.0)
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unsupported", codes(tol))
        self.assertEqual(item(tol, "stop")["status"], "INCONCLUSIVE")

    def test_stop_unchanged_other_pairs_evaluated(self):
        stop = box(4.0, 1.0, 4.0, (0, 14.0, 0))
        asm = assembly([pin(), leaf("stop", stop), corner_block(0.33)])
        tx = placement("block_xz", asm, ["block"], x=0.2, z=0.2)
        _, tol = motion(asm, [tx], moving="pin", obstacles=("block",), stop="stop", travel=10.0)
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertNotIn("tolerance_unsupported", codes(tol))


def usb_scene(**plug_kw):
    from make_usb_case import plug, receptacle, wall
    s, b = plug(**plug_kw)
    leaves = [leaf("enclosure/enclosure_wall", wall()), leaf("enclosure/usb_receptacle", receptacle()),
              leaf("usb_plug/shell", s, slot=2), leaf("usb_plug/boot", b, slot=2)]
    return assembly(leaves)


class Usb(unittest.TestCase):
    def run_usb(self, tols, **kw):
        asm = usb_scene(**kw)
        return asm, motion(asm, [lambda a, f=f: f(a) for f in tols], moving="usb_plug", start=-30.0, travel=30.0,
                           usb_receptacle="usb_receptacle")

    def test_receptacle_placement_moves_the_plug_too(self):
        """The plug follows the receptacle: mating pairs unchanged, the boot meets the wall opening."""
        _, (res, tol) = self.run_usb([lambda a: placement("rec_x", a, ["usb_receptacle"], x=0.3)])
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertTrue(any("follows the receptacle" in s for s in tol["assumptions"]))
        w = tol["worst_evaluated"]
        self.assertIn("enclosure_wall", w["item"])
        self.assertAlmostEqual(w["margin_mm"], 0.5 - 0.3 - 0.25, delta=0.003)
        mating = [i for i in tol["items"] if i["kind"] == "mating_pair"]
        self.assertTrue(mating and all(i["status"] == "PASS" for i in mating))

    def test_profile_on_sections_pair_unsupported_and_separated_pair_judged_against_zero(self):
        _, (res, tol) = self.run_usb([lambda a: profile("rec_profile", a, ["usb_receptacle"], 0.7)])
        self.assertEqual(res["verdict"], "PASS")
        shell = item(tol, "shell | @1:enclosure/usb_receptacle")
        self.assertEqual(shell["status"], "INCONCLUSIVE")
        self.assertEqual(shell["reason"]["code"], "tolerance_unsupported")
        boot = item(tol, "boot | @1:enclosure/usb_receptacle")
        self.assertEqual(boot["status"], "FAIL")                       # 0.6 mm at the seat - 0.7 mm
        self.assertAlmostEqual(boot["worst_margin_mm"], 0.6 - 0.7, delta=1e-4)
        self.assertEqual(tol["verdict"], "FAIL")

    def test_profile_on_separated_pair_passes_against_zero(self):
        _, (res, tol) = self.run_usb([lambda a: profile("boot_profile", a, ["usb_plug/boot"], 0.1)])
        boot = item(tol, "boot | @1:enclosure/usb_receptacle")
        self.assertEqual(boot["status"], "PASS")
        self.assertAlmostEqual(boot["proved_margin_mm"], 0.5, delta=1e-4)
        self.assertEqual(tol["verdict"], "PASS")                       # wall: 0.5 - 0.1 - 0.25 = 0.15

    def test_profile_on_pair_touching_at_the_seat_is_unsupported(self):
        """Conservative reading (lanes/tolerance/PROPOSALS.md P1): the boot drawn touching the receptacle
        face at the seat is a seating contact (the datum); seat_distance - P would be a false FAIL."""
        _, (res, tol) = self.run_usb([lambda a: profile("boot_profile", a, ["usb_plug/boot"], 0.1)], length=5.0)
        boot = item(tol, "boot | @1:enclosure/usb_receptacle")
        self.assertEqual(boot["status"], "INCONCLUSIVE")
        self.assertEqual(boot["reason"]["code"], "tolerance_unsupported")
        self.assertNotEqual(tol["verdict"], "PASS")

    def test_plug_without_receptacle_is_unsupported(self):
        _, (res, tol) = self.run_usb([lambda a: placement("plug_x", a, ["usb_plug"], x=0.1)])
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unsupported", codes(tol))

    def test_approach_start_grown_by_placement(self):
        """At start -30 the plug's front is 2.4 mm before the wall's approach face (y = -3, the shell
        front at 5 - 30 = -25 ... boot at -50.6..-30.6): grow the wall by 25 mm along Y to overlap."""
        _, (res, tol) = self.run_usb([lambda a: placement("wall_y", a, ["enclosure_wall"], y=(-30.0, 0.0))])
        self.assertIn("approach_starts_inside", codes(tol))
        self.assertNotEqual(tol["verdict"], "PASS")


# ---- static clearance --------------------------------------------------------------------------------

class Static(unittest.TestCase):
    def test_static_interior_worst_found(self):
        """Two spheres; D's corners stay clear, the face centre toward the other sphere fails."""
        a = leaf("a", bd.Sphere(0.5))
        b = leaf("b", bd.Sphere(0.5).moved(bd.Location((1.4, 0, 0))))
        asm = assembly([a, b])
        t = placement("b_pos", asm, ["b"], x=0.2, y=0.6, z=0.6)
        _, tol = static(asm, [t], "a", "b", T=0.25)
        corners = [s for s in tol["scenarios"] if s["kind"].startswith("corner")]
        del corners
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], 0.2 - 0.25, delta=0.01)
        check_scenarios_in_range(self, tol, [t])

    def test_static_pass_proven(self):
        a = leaf("a", bd.Sphere(0.5))
        b = leaf("b", bd.Sphere(0.5).moved(bd.Location((1.4, 0, 0))))
        asm = assembly([a, b])
        t = placement("b_pos", asm, ["b"], x=0.08)
        _, tol = static(asm, [t], "a", "b", T=0.25)
        self.assertEqual(tol["verdict"], "PASS")
        self.assertGreaterEqual(tol["proved"]["margin_lower_bound_mm"], 0.005)
        self.assertLessEqual(tol["proved"]["margin_lower_bound_mm"], 0.4 - 0.08 - 0.25 + 1e-6)


# ---- holes: closed form ----------------------------------------------------------------------------

class _L:
    def __init__(self, path):
        self.path, self.slot = path, 1


class _HRule:
    screw_d, min_clearance, max_offset, band = 3.0, 0.05, 0.25, 0.005


def hole_json(name="H1", r_b=1.75, e=(0.1, 0.0, 0.0), status="PASS", parts=("base",)):
    c = r_b - 1.5 - math.hypot(*e)
    return {"id": name, "name": name, "status": status, "reasons": [], "board_part": "pcb",
            "board_hole": {"axis": [0, 0, 1], "radius": r_b},
            "partner": {"parts": list(parts), "r_m": 1.25, "r_p": 0.0, "fit": "pilot"},
            "offset_vector_seat_xyz": list(e), "offset_vector_far_xyz": list(e),
            "offset_mm": math.hypot(*e), "clearance_mm": c, "center_seat_xyz": [10.0, 5.0, 1.6],
            "tests": {"angle": "clear", "offset": "clear", "clearance": "clear", "seating_gap": "clear",
                      "seating_interference": "clear"}}


def holes_ctx(holes, tols, board=("pcb",), mounts=("base",)):
    b = [_L(p) for p in board]
    m = [_L(p) for p in mounts]
    by = {x.path: x for x in b + m}
    rts = []
    for t in tols:
        rt = ResolvedTolerance(defn=t)
        for p in t.parts:
            rt.leaf_ids.add(id(by[p]))
        rts.append(rt)
    return HolesContext(requirement_id="h", asm=None, rule=_HRule(), board=b, mounts=m,
                        nominal_result={"holes": holes, "reasons": []}, nominal_items=[], tolerances=rts, band=0.005)


class Holes(unittest.TestCase):
    # nominal: r_b 1.75, r_s 1.5, e 0.1 -> c = 0.15; margin min(0.15 - 0.05, 0.25 - 0.1) = 0.1
    def zone(self, d):
        return ToleranceDef(id="mount_position", kind="position", of="mounts", zone_d=d)

    def test_pass(self):
        tol = analyze(holes_ctx([hole_json()], [self.zone(0.1)]))
        self.assertEqual(tol["verdict"], "PASS")
        self.assertAlmostEqual(tol["proved"]["margin_lower_bound_mm"], 0.05, places=6)
        self.assertEqual(tol["proved"]["margin_lower_bound_mm"], tol["worst_evaluated"]["margin_mm"])
        self.assertEqual(tol["proved"]["method"], "closed_form")

    def test_fail_with_enlarge_correction(self):
        dia = ToleranceDef(id="hole_size", kind="diameter", of="board_holes", diameter=(-0.02, 0.02))
        place = ToleranceDef(id="base_pos", kind="placement", parts=["base"], box=((-0.05, 0.05), (0, 0), (0, 0)))
        tol = analyze(holes_ctx([hole_json()], [self.zone(0.1), dia, place]))
        # e_w = 0.1 + 0.05 + 0.05 = 0.2; r_b_w = 1.74; c_w = 1.74 - 1.5 - 0.2 = 0.04 < 0.05 - 0.005
        self.assertEqual(tol["verdict"], "FAIL")
        it = tol["items"][0]
        self.assertAlmostEqual(it["c_worst_mm"], 0.04, places=6)
        self.assertAlmostEqual(it["worst_margin_mm"], -0.01, places=6)
        # 3.52 gives c_w = 0.05, the requirement alone and so within the band; a PASS takes 2 * 0.005 more, and a hair for the kernel
        self.assertIn("enlarge the board hole to >= 3.531 mm", it["correction"])
        for d, verdict in ((3.531, "PASS"), (3.529, "INCONCLUSIVE"), (3.520, "INCONCLUSIVE")):
            h = hole_json()
            h["board_hole"]["radius"], h["clearance_mm"] = d / 2, round(d / 2 - 1.5 - 0.1, 6)
            self.assertEqual(analyze(holes_ctx([h], [self.zone(0.1), dia, place]))["verdict"], verdict, d)
        self.assertAlmostEqual(it["scenario"]["base_pos"]["x_mm"], 0.05, places=6)
        self.assertEqual(it["scenario"]["hole_size"]["change_mm"], -0.02)

    def test_near_threshold(self):
        tol = analyze(holes_ctx([hole_json()], [self.zone(0.196)]))      # c_w = 0.052: within the band
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_near_threshold", codes(tol))

    def test_partial_partner_placement_unsupported(self):
        place = ToleranceDef(id="standoff", kind="placement", parts=["standoff"], box=((-0.1, 0.1), (0, 0), (0, 0)))
        h = hole_json(parts=("base", "standoff"))
        tol = analyze(holes_ctx([h], [place], mounts=("base", "standoff")))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")
        self.assertIn("tolerance_unsupported", codes(tol))

    def test_nominal_reason_kept(self):
        h = hole_json(status="INCONCLUSIVE")
        h.pop("clearance_mm")
        h["reasons"] = ["unpaired"]
        tol = analyze(holes_ctx([h], [self.zone(0.01)]))
        self.assertEqual(tol["verdict"], "INCONCLUSIVE")

    @unittest.skipUnless(os.path.isfile(os.path.join(ROOT, "tests", "fixtures", "pcbfit", "nominal.step")),
                         "tests/fixtures/pcbfit is not present")
    def test_real_fixture_fields(self):
        from motioncheck.holes.check import run_rule as holes_run
        from motioncheck.holes.rules import load_rule
        rule = load_rule(os.path.join(ROOT, "tests", "fixtures", "pcbfit", "nominal.toml"))
        res = holes_run(rule)
        self.assertEqual(res["verdict"], "PASS")
        from motioncheck.step_loader import load_steps
        asm = load_steps(rule.assembly)
        board, mounts = asm.select(rule.board), asm.select(rule.mating)
        margins = [min(h["clearance_mm"] - rule.min_clearance, rule.max_offset - h["offset_mm"])
                   for h in res["holes"]]
        m0 = min(margins)
        z = ToleranceDef(id="zone", kind="position", of="mounts", zone_d=2 * (m0 + 0.02))   # margin -0.02
        ctx = HolesContext(requirement_id="h", asm=asm, rule=rule, board=board, mounts=mounts, nominal_result=res,
                           nominal_items=[], tolerances=[ResolvedTolerance(defn=z)], band=rule.band)
        tol = analyze(ctx)
        self.assertEqual(tol["verdict"], "FAIL")
        self.assertAlmostEqual(tol["worst_evaluated"]["margin_mm"], -0.02, delta=1e-5)


if __name__ == "__main__":
    unittest.main()
