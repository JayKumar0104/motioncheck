"""Phase 16 (C2 continuous contact, C3 resolution) unit tests for motioncheck-core.

Run with the qualified interpreter (development mode, as tests/test_core.py):
  MCCORE_PYTHON=<python> MCCORE_CHECKER_ROOT=<core>/vendor <python> -B -m unittest tests/test_phase16_motion.py
Fixtures are elementary boxes written with build123d into a temporary folder; every expected value below follows from
the drawing (box overlaps and gaps), never from a run.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "src" if (ROOT / "src" / "mccore").is_dir() else ROOT
sys.path.insert(0, str(SRC))
MCCORE = ROOT / "bin" / "mccore"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Policy16(unittest.TestCase):
    """C3: the measured resolution model and strict comparisons beyond the distance uncertainty (no CAD run)."""

    def test_resolution_model_bounds(self):
        from mccore import policy as P
        self.assertEqual(P.dist_lower(0.0), 0.0)                       # a kernel zero never proves separation
        self.assertEqual(P.dist_lower(P.DIST_RES_MM), 0.0)
        self.assertGreater(P.dist_lower(3e-7), 0.0)                    # above the resolution: separated
        self.assertGreaterEqual(P.dist_upper(0.0), 1e-7)               # true gaps up to 1e-7 read as ~0 (measured)
        self.assertAlmostEqual(P.dist_upper(0.494) - 0.494, P.DIST_UNC_MM, delta=1e-15)
        self.assertLess(P.DIST_UNC_MM, 1e-7)                           # d3 (1e-7 below the line) must still FAIL
        self.assertGreater(P.DIST_UNC_MM, 7.6e-10)                     # above the largest error measured
        r = P.describe()["resolution"]
        for k in ("distance_resolution_mm", "distance_uncertainty_mm", "penetration_resolution_mm",
                  "volume_cutoff_mm3"):
            self.assertIn(k, r)

    def test_strict_lines_are_decided_beyond_the_uncertainty(self):
        from mccore import policy as P
        # equal3: 0.4939999999999145 against the exact 0.494 line -> not a definite violation
        d, why = P.decide(floor=0.5, band=0.005, measured=0.4939999999999145, lower_bound=0.4939999999999145)
        self.assertEqual(d, "UNDECIDED")
        self.assertIn("within_distance_uncertainty", [r["code"] for r in why])
        # d3: 1e-7 below the line still FAILs
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.4939999)[0], "FAIL")
        # 1e-9 above the line is never a FAIL
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.494000001)[0], "UNDECIDED")
        # positive0: a kernel zero means "within resolution", the 5e-8 FAIL line lies inside it
        d, why = P.decide(floor=0.00600005, band=0.005, measured=0.0, lower_bound=0.0)
        self.assertEqual(d, "UNDECIDED")
        self.assertIn("contact_within_resolution", [r["code"] for r in why])
        # a touch against a positive line well above the resolution is a definite violation
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.0)[0], "FAIL")
        # the controls of Phase 15 keep their decisions
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.494, lower_bound=0.494)[0], "UNDECIDED")
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.5060099, lower_bound=0.5060099)[0], "UNDECIDED")
        self.assertEqual(P.decide(floor=0.5, band=0.005, measured=0.506011, lower_bound=0.506011)[0], "PASS")

    def test_no_artificial_precision_in_text(self):
        from mccore import policy as P
        self.assertEqual(P.dist_text(0.4939999999999145), "0.49400000 mm")      # 1e-8: eight decimals at most
        self.assertEqual(P.dist_text(0.4939999), "0.49399990 mm")
        self.assertEqual(P.dist_text(0.4), "0.400000 mm")
        self.assertIn("not a proven touch", P.dist_text(0.0))
        self.assertNotIn("touch or overlap", P.dist_text(0.0))
        self.assertEqual(P.bound_text(0.4939999999999145), "0.49399999")         # a bound is printed rounded down
        self.assertEqual(P.bound_text(4.9999e-8), "0.00000004")                 # never in exponent notation
        # rc2 (review rc1 C3): a witness station prints as recorded; brackets and ranges round outward
        self.assertEqual(P.st_text(2.5060000205175785), "2.5060000205175785")
        self.assertEqual(P.bracket_text([2.505999956, 2.5059999865175784]), "[2.5059999, 2.506]")   # contains 2.505999966
        self.assertEqual(P.range_text(-4.89199878, 3.09699977), "-4.8919988..3.0969998")


class Geometry(unittest.TestCase):
    """Probe-level tests on boxes built in memory (no STEP round trip needed for the kernel calls)."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.bd = bd
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap
        bootstrap.install()

    def box(self, x0, y0, z0, x1, y1, z1):
        bd = self.bd
        return bd.Solid(bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(
            bd.Location((x0, y0, z0))).wrapped)

    def union(self, *boxes):
        s = boxes[0]
        for b in boxes[1:]:
            s = s + b
        return self.bd.Solid(s.solids()[0].wrapped)

    def rail(self, ribs=((1.12, 0.012, 0.2),), extra=()):
        parts = [self.box(1, 1, 0, 5, 2, 1)] + [self.box(x, 1 - d, 0, x + w, 1, 1) for x, w, d in ribs] + list(extra)
        return self.union(*parts).wrapped

    def probe(self, mover, obstacle, *, u=(1.0, 0.0, 0.0), fr=0.0, to=6.0, F=0.001, budgets=None):
        from mccore import motion

        class C:
            pass
        c = C()
        c.direction, c.from_mm, c.to_mm = u, fr, to
        fl = F - 0.005 - 0.001
        return motion.probe_move(c, [("a", mover)], [("b", obstacle)], {}, fl, budgets=budgets)

    def test_swept_solid_bounds_every_station(self):
        from mccore import motion
        mover = self.box(0, 0, 0, 0.012, 1, 1).wrapped
        pr = motion.Probe([("a", mover)], [("b", self.rail())], (1.0, 0.0, 0.0))
        self.assertEqual(len(pr.front_faces(0)), 1)                     # one face has n . u > 0 along +X
        self.assertAlmostEqual(pr.sweep_vol(1.0, 1.2, 0, 0), 0.0024, delta=1e-12)   # the whole rib 0.012 x 0.2 x 1
        self.assertEqual(pr.sweep_vol(2.0, 4.0, 0, 0), 0.0)            # sliding contact only: no common volume
        self.assertEqual(pr.sweep_vol(1.0, 1.1, 0, 0), 0.0)            # stops 0.008 short of the rib
        self.assertLessEqual(pr.sweep_dist(1.0, 1.1, 0, 0), 1e-12)     # touching the rail's underside
        self.assertAlmostEqual(pr.sweep_dist(0.5, 0.98, 0, 0), 0.008, delta=1e-9)  # the gap at its narrowest
        for k in range(11):                                            # every station's volume is bounded
            s = 1.10 + 0.004 * k
            self.assertLessEqual(pr.volume(s, 0, 0), pr.sweep_vol(1.10, 1.14, 0, 0) + 1e-12)
        oblique = motion.Probe([("a", mover)], [("b", self.rail())], (0.6, 0.8, 0.0))
        self.assertEqual(len(oblique.front_faces(0)), 2)

    def test_rail0_rib_is_witnessed_and_the_first_entry_withheld(self):
        out = self.probe(self.box(0, 0, 0, 0.012, 1, 1).wrapped, self.rail())
        self.assertEqual(out["status"], "ok", out["note"])
        w = out["interference"][0]["first_interpenetrating_s_mm"]
        self.assertTrue(1.108 < w < 1.132, w)                         # the rib, never later
        self.assertGreater(out["interference"][0]["common_volume_mm3"], 1e-9)
        self.assertIsNone(out["first_event"])                          # sliding contact before it: unresolved
        self.assertIn("first entry not established", out["first_event_note"])
        self.assertIsNotNone(out["earliest_event"])
        self.assertFalse(out["earliest_event"]["established"])
        mid = (0.988 + 1.108) / 2
        self.assertTrue(any(u["range_mm"][0] <= mid <= u["range_mm"][1] for u in out["unresolved"]))
        ce = out["events"]["contact"]
        self.assertTrue(ce["bracket_mm"][0] <= 0.988 + 1e-9 and ce["s_mm"] >= 0.988 - 5e-7, ce)
        self.assertLessEqual(out["events"]["volume"]["no_resolved_interpenetration_before_mm"], 1.108 + 1e-6)
        # rc2 (QA C2-04): no bracket lower end inside the overlap (the rib's entry is 1.108)
        self.assertLessEqual(out["interference"][0]["entry_bracket_mm"][0], 1.108)
        self.assertLessEqual(out["events"]["volume"]["bracket_mm"][0], 1.108)

    def test_later_protrusion_is_never_first(self):
        out = self.probe(self.box(0, 0, 0, 0.012, 1, 1).wrapped, self.rail(extra=[self.box(3, 0.7, 0, 3.5, 1, 1)]))
        self.assertTrue(1.108 < out["earliest_event"]["s_mm"] < 1.132, out["earliest_event"])

    def test_pure_sliding_touch_is_not_a_failure(self):
        out = self.probe(self.box(0, 0, 0, 0.012, 1, 1).wrapped, self.rail(ribs=()))
        self.assertEqual(out["interference"], [])
        self.assertIsNone(out["events"]["volume"])
        self.assertIsNotNone(out["events"]["contact"])
        self.assertTrue(any(u["why"] == "contact_within_resolution" for u in out["unresolved"]))

    def test_head_on_entry_is_established_with_a_valid_bracket(self):
        out = self.probe(self.box(0, 0, 0, 0.04, 1, 1).wrapped, self.box(37.123, 0, 0, 37.163, 1, 1).wrapped,
                         to=100.0)
        fe = out["first_event"]
        self.assertIsNotNone(fe, out["first_event_note"])
        lo, hi = fe["bracket_mm"]
        self.assertLessEqual(lo, 37.083)                               # the true entry
        self.assertGreaterEqual(hi, 37.083000001)                      # the 1e-9 mm3 cutoff crossing
        self.assertLessEqual(hi - lo, 1e-5)
        self.assertTrue(fe["established"])

    def test_reverse_motion_meets_the_protrusion_first(self):
        mover = self.box(6, 0, 0, 6.012, 1, 1).wrapped
        out = self.probe(mover, self.rail(extra=[self.box(3, 0.7, 0, 3.5, 1, 1)]), u=(-1.0, 0.0, 0.0))
        self.assertTrue(2.5 < out["earliest_event"]["s_mm"] < 3.012, out["earliest_event"])

    def test_budget_exhaustion_is_reported_never_clear(self):
        from mccore import engine
        for b in ({"distance": 3}, {"sweep": 2}, {"volume": 2}):
            out = self.probe(self.box(0, 0, 0, 0.012, 1, 1).wrapped, self.rail(), budgets=b)
            self.assertEqual(out["status"], "budget", b)
            self.assertTrue(out["unresolved"], b)
            self.assertIsNone(out["first_event"], b)

            class C:
                min_clearance_mm, band_mm, from_mm, to_mm = 0.001, 0.005, 0.0, 6.0
            d = engine._move_decision(C, {"requirement": {"result": {"pairs": [{"status": "PASS",
                                                                                "certified_lower_bound_mm": 1.0}]}}},
                                      True, 0.001, out)
            self.assertNotEqual(d["decision"], "PASS", b)

    def test_curved_mover_withholds_the_sweep(self):
        bd = self.bd
        pin = bd.Solid(bd.Cylinder(0.5, 1.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
            bd.Location((0.5, 0.5, 0))).wrapped).wrapped
        out = self.probe(pin, self.rail(ribs=((2.0, 0.012, 0.2),)))
        self.assertIn("cylindrical", out["sweep_support"]["a"])
        self.assertIsNone(out["first_event"])
        self.assertTrue(any(u["why"] == "sweep_unsupported" for u in out["unresolved"]))
        for e in out["interference"]:
            self.assertTrue(1.1 < e["first_interpenetrating_s_mm"] < 1.912, e)


class NearFlush16(unittest.TestCase):
    """C3: a measured Boolean failure mode. With a pair of parallel faces nearly flush (3.65e-7 mm apart) the kernel's
    Common returned 0 for a 1.8 mm3 overlap (2 x 3 x 0.3). A zero is never used to exclude without the translated-copy
    check, and the overlap is established through it (solids read back through the STEP loader, as a user's input)."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap
        bootstrap.install()
        from motioncheck.step_loader import load_steps
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-p16f-"))

        def box(label, x0, y0, z0, x1, y1, z1):
            s = bd.Solid(bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(
                bd.Location((x0, y0, z0))).wrapped)
            s.label = label
            return s
        root = bd.Compound(children=[box("a", 28.0, 6.5, 5.0, 36.0 + 3.65e-7, 10.5, 10.6),
                                     box("b", 34.0, 7.0, 10.3, 36.0, 10.0, 13.5),
                                     box("m", 18.0, 6.5, 5.0, 24.0, 10.5, 10.6),
                                     box("p", 0.0, 50.0, 0.0, 1.0, 51.0, 1.0),
                                     box("q", 1.0 - 3e-7, 50.0, 0.0, 2.0 - 3e-7, 51.0, 1.0)])
        root.label = "flush"
        cls.step = cls.d / "flush.step"
        assert bd.export_step(root, str(cls.step), timestamp="2026-12-21T00:00:00")
        cls.leaves = {lf.label: lf.shape for lf in load_steps(str(cls.step)).leaves}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_a_failed_zero_is_detected_and_bounded(self):
        from mccore import motion
        pr = motion.Probe([("a", self.leaves["a"])], [("b", self.leaves["b"])], (1.0, 0.0, 0.0))
        lb = pr.station_lower_bound(0.0, 0, 0)
        # the kernel may or may not fail on this build; whichever it does, the overlap is never read as absent
        v = pr.volume(0.0, 0, 0)
        self.assertTrue(v > 1.0 or (lb is not None and 1.0 < lb <= 1.8 + 1e-9), (v, lb))

    def test_slice0_penetration_is_bounded_by_a_translated_copy(self):
        from mccore import motion
        pr = motion.Probe([("p", self.leaves["p"])], [("q", self.leaves["q"])], (1.0, 0.0, 0.0))
        self.assertEqual(pr.volume(0.0, 0, 0), 0.0)                    # below the kernel's resolution (measured)
        lb = pr.station_lower_bound(0.0, 0, 0)
        self.assertIsNotNone(lb)
        self.assertTrue(1e-9 < lb <= 3e-7 * (1 + 2e-3), lb)            # never above the true 3e-7 mm3

    def test_a_pure_touch_gets_no_lower_bound(self):
        from mccore import motion
        p, q = self.leaves["p"], self.leaves["q"]
        pr = motion.Probe([("p", p)], [("q", q)], (1.0, 0.0, 0.0))
        self.assertIsNone(pr.station_lower_bound(-3e-7, 0, 0))         # exactly touching at s = -3e-7: no overlap

    def test_a_swept_solid_is_not_excluded_by_a_failed_zero(self):
        from mccore import motion
        pr = motion.Probe([("m", self.leaves["m"])], [("b", self.leaves["b"])], (1.0, 0.0, 0.0))
        # m (x 18..24) swept over [9.99999999, 12.000000365]: front face prism ends 3.65e-7 past the boss's far face
        self.assertGreater(pr.sweep_vol(9.99999999, 12.000000365, 0, 0), 1.0)


class Comb16(unittest.TestCase):
    """rc2 (review rc1 C1): a translated copy of a non-convex solid enters several fingers at once. The bound
    V(X n O) >= V((X + t) n O) - |t| W must count every face a ray can leave through (W), never a single projection;
    no lower bound may appear where there is no overlap, in either member order. Combs as the reviewer drew them: four fingers
    at unit pitch, z 0..1; gaps 0 and 5e-8, and a genuine 0.01 interpenetration."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap
        bootstrap.install()
        from motioncheck.step_loader import load_steps
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-p16c-"))

        def box(x0, y0, z0, x1, y1, z1):
            return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))

        def comb(label, parts):
            s = parts[0]
            for p in parts[1:]:
                s = s + p
            s = bd.Solid(s.solids()[0].wrapped)
            s.label = label
            return s
        kids = []
        for tag, g, y in (("t", 0.0, 0.0), ("g", 5e-8, 10.0), ("d", -0.01, 20.0)):
            kids.append(comb("a" + tag, [box(0, y - 0.1, 0, 4, y, 1)] + [box(k, y, 0, k + 0.3, y + 1, 1) for k in range(4)]))
            kids.append(comb("b" + tag, [box(0, y + 1.1, 0, 4, y + 1.2, 1)] +
                             [box(k + 0.3 + g, y + 0.1, 0, k + 0.6 + g, y + 1.1, 1) for k in range(4)]))
        root = bd.Compound(children=kids)
        root.label = "combs"
        step = cls.d / "combs.step"
        assert bd.export_step(root, str(step), timestamp="2026-12-21T00:00:00")
        cls.leaves = {lf.label: lf.shape for lf in load_steps(str(step)).leaves}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_face_weight_counts_every_finger(self):
        from mccore import motion
        pr = motion.Probe([("a", self.leaves["at"])], [("b", self.leaves["bt"])], (1.0, 0.0, 0.0))
        terms = pr.face_terms(self.leaves["at"])
        w = sum(a * max(0.0, n[0]) for a, n in terms if n is not None)
        self.assertAlmostEqual(w, 4 * 1.0 + 0.1, delta=1e-9)            # four finger faces + the spine's end face

    def test_no_bound_without_overlap_in_either_order(self):
        from mccore import motion
        for x, o in (("at", "bt"), ("bt", "at"), ("ag", "bg"), ("bg", "ag")):
            pr = motion.Probe([("x", self.leaves[x])], [("o", self.leaves[o])], (1.0, 0.0, 0.0))
            self.assertLessEqual(pr.volume(0.0, 0, 0), 1e-9, (x, o))
            self.assertIsNone(pr.station_lower_bound(0.0, 0, 0), (x, o))
            for z in ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)):                 # swept solids along +Z and +X are not overlaps
                pr = motion.Probe([("x", self.leaves[x])], [("o", self.leaves[o])], z)
                v = pr.sweep_vol(0.0, 0.2, 0, 0) if z[2] else None
                if v is not None:
                    self.assertLessEqual(v, 1e-9, (x, o, z))

    def test_genuine_overlap_still_found(self):
        from mccore import motion
        pr = motion.Probe([("x", self.leaves["ad"])], [("o", self.leaves["bd"])], (0.0, 0.0, 1.0))
        self.assertAlmostEqual(pr.volume(0.0, 0, 0), 4 * 0.01 * 0.9, delta=1e-6)

    def test_moving_comb_has_no_interference(self):
        from mccore import motion

        class C:
            direction, from_mm, to_mm = (0.0, 0.0, 1.0), 0.0, 0.2
        for x, o in (("at", "bt"), ("ag", "bg")):
            out = motion.probe_move(C(), [("a", self.leaves[x])], [("b", self.leaves[o])], {}, -0.001)
            self.assertEqual(out["interference"], [], x)
            self.assertIsNone(out["events"]["volume"], x)
            self.assertIsNone(out["earliest_event"], x)


class Onset16(unittest.TestCase):
    """rc2 (review rc1 C3a): the contact event's lower end is where readings are definitely outside the contact
    resolution (true distance above 4e-7), not merely positive: block, unit cubes 3 mm apart."""

    def test_block_contact_bracket_covers_readings_within_resolution(self):
        import build123d as bd
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap, motion
        bootstrap.install()
        a = bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).wrapped).wrapped
        b = bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).moved(bd.Location((4, 0, 0))).wrapped).wrapped

        class C:
            direction, from_mm, to_mm = (1.0, 0.0, 0.0), 0.0, 9.0
        out = motion.probe_move(C(), [("a", a)], [("b", b)], {}, 0.494)
        ce = out["events"]["contact"]
        lo, hi = ce["bracket_mm"]
        self.assertTrue(ce["established"])
        self.assertLessEqual(lo, 3.0 - 4e-7 + 1e-12)                       # every reading before lo is above 2e-7
        self.assertLessEqual(lo, 2.99999985)                               # review: 1.5e-7 read there
        self.assertGreaterEqual(hi, 3.0 - 4e-7)
        self.assertLessEqual(hi - lo, 1e-5)


class Decision16(unittest.TestCase):
    """_move_decision with recorded probes (pure function: replay re-derives it)."""

    class C:
        min_clearance_mm, band_mm, from_mm, to_mm = 0.001, 0.005, 0.0, 6.0

    def probe(self, **kw):
        p = {"kind": "move_probe", "status": "ok", "limiting": {"s_mm": 1.0, "distance_mm": 0.0, "member_a": "a",
                                                                "member_b": "b", "points": None},
             "interference": [], "searched": [], "first_event": None, "first_event_note": None, "earliest_event": None,
             "events": {"distance_threshold": None, "contact": None, "volume": None}, "unresolved": []}
        p.update(kw)
        return p

    def test_unresolved_contact_is_never_clear(self):
        from mccore import engine
        mx = self.probe(unresolved=[{"member_a": "a", "member_b": "b", "range_mm": [0.988, 5.0],
                                     "why": "contact_within_resolution", "analysis": "contact", "note": "x"}])
        d = engine._move_decision(self.C, {"requirement": {"result": {"pairs": [{"status": "PASS"}]}}}, True, 0.001, mx)
        self.assertEqual(d["decision"], "UNDECIDED")
        self.assertIn("unresolved_contact", [r["code"] for r in d["reasons"]])
        self.assertEqual(d["unresolved_intervals"][0]["range_mm"], [0.988, 5.0])

    def test_witness_without_established_entry(self):
        from mccore import engine
        ev = {"kind": "first_interference", "member_a": "a", "member_b": "b", "s_mm": 1.10801,
              "bracket_mm": [0.988, 1.10801], "common_volume_mm3": 2e-6, "location_mm": [1.12, 0.9, 0.5],
              "established": False, "lower_end_basis": "x"}
        mx = self.probe(interference=[{"kind": "interference", "member_a": "a", "member_b": "b",
                                       "first_interpenetrating_s_mm": 1.10801, "entry_bracket_mm": [1.108, 1.10801],
                                       "common_volume_mm3": 2e-6, "location_mm": [1.12, 0.9, 0.5]}],
                        earliest_event=ev, first_event_note="first entry not established; no completeness claim: x")
        d = engine._move_decision(self.C, {"requirement": {"result": {"pairs": []}}}, True, 0.001, mx)
        self.assertEqual(d["decision"], "FAIL")
        self.assertIsNone(d["first_event"])
        self.assertIn("first entry not established", d["first_event_note"])
        self.assertEqual(d["earliest_event"]["pose"]["s_mm"], 1.10801)
        self.assertFalse(d["earliest_event"]["established"])

    def test_replay_compares_the_new_probe_fields(self):
        from mccore import replay
        a = self.probe(unresolved=[{"member_a": "a", "member_b": "b", "range_mm": [0.988, 5.0],
                                    "why": "contact_within_resolution", "analysis": "contact"}],
                       events={"distance_threshold": None, "volume": None,
                               "contact": {"member_a": "a", "member_b": "b", "s_mm": 0.988, "bracket_mm": [0.988, 0.988],
                                           "established": True}})
        b = json.loads(json.dumps(a))
        self.assertEqual(replay._probe_values(a), replay._probe_values(b))
        b["unresolved"][0]["range_mm"][1] = 4.9
        self.assertNotEqual(replay._probe_values(a), replay._probe_values(b))
        b = json.loads(json.dumps(a))
        b["events"]["contact"]["established"] = False
        self.assertNotEqual(replay._probe_values(a), replay._probe_values(b))


class CommandLine16(unittest.TestCase):
    """The text output separates the three events and states what is not established; replay says reproducibility."""

    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-p16-"))

        def box(label, x0, y0, z0, x1, y1, z1):
            s = bd.Solid(bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(
                bd.Location((x0, y0, z0))).wrapped)
            s.label = label
            return s
        rail = (box("x", 1, 1, 0, 5, 2, 1) + box("y", 1.12, 0.8, 0, 1.132, 1, 1))
        rail = bd.Solid(rail.solids()[0].wrapped)
        rail.label = "b"
        root = bd.Compound(children=[box("a", 0, 0, 0, 0.012, 1, 1), rail])
        root.label = "rail0"
        cls.step = cls.d / "rail0.step"
        assert bd.export_step(root, str(cls.step), timestamp="2026-12-21T00:00:00")
        lines = ['schema = "motioncheck.core/1"', "[project]", 'name = "p16"', 'units = "mm"', "[inputs.x]",
                 f'file = "{cls.step.name}"', f'sha256 = "{sha(cls.step)}"']
        for a in ("a", "b"):
            lines += [f"[parts.{a}]", 'input = "x"', f'select = "{a}"', 'confirmed_by = "test drawing"']
        lines += ["[[move]]", 'id = "test"', 'moving = "a"', "direction = [1.0, 0.0, 0.0]", "from_mm = 0.0",
                  "to_mm = 6.0", "min_clearance_mm = 0.001", "band_mm = 0.005", 'obstacles = ["b"]', 'basis = "t"']
        cls.toml = cls.d / "rail0.core.toml"
        cls.toml.write_text("\n".join(lines) + "\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def run_cli(self, *args):
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=dict(os.environ),
                              timeout=900)

    def test_rail0_text_json_and_replay(self):
        out = self.d / "rail0.json"
        r = self.run_cli("check", self.toml, "--quiet", "--json", out)
        self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-800:])
        for s in ("first entry not established", "earliest event:", "contact event:", "volume event:", "unresolved:",
                  "not a proven touch"):
            self.assertIn(s, r.stdout)
        # rc2 (review rc1 C3c): an event that is not established is never worded as a first entry
        early = [x for x in r.stdout.splitlines() if x.strip().startswith(("earliest event:", "volume event:"))]
        self.assertTrue(early and all("first " not in x for x in early), early)
        js = json.loads(out.read_text())
        c = js["checks"][0]
        self.assertTrue(1.108 < c["earliest_event"]["pose"]["s_mm"] < 1.132)
        self.assertIsNone(c["first_event"])
        self.assertIn("resolution", js["policy"])
        rp = self.d / "rail0.replay.json"
        r = self.run_cli("replay", out, "--recheck", "--json", rp)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-800:])
        self.assertIn("reproducibility, not validation", r.stdout)
        self.assertIn("not that it is right", json.loads(rp.read_text())["reproducibility_note"])
        # a tampered unresolved interval does not re-derive
        bad = json.loads(out.read_text())
        bad["checker"]["exact"]["test"]["unresolved"][0]["range_mm"][1] = 1.0
        bp = self.d / "rail0.bad.json"
        bp.write_text(json.dumps(bad))
        r = self.run_cli("replay", bp)
        self.assertNotEqual(r.returncode, 0, r.stdout[-800:])


class Rc3(unittest.TestCase):
    """rc3 (review rc2 C2, C3, C4 and the plain-replay boundary)."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap
        bootstrap.install()

    @staticmethod
    def cube(x=0.0, y=0.0, z=0.0):
        import build123d as bd
        return bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).moved(bd.Location((x, y, z))).wrapped).wrapped

    def test_volume_text_keeps_the_relation_to_the_cutoff(self):
        from mccore import policy
        for v in (1.00091409912053e-9, 1.0000001e-9, 1e-9, 9.99999e-10, 7.290000000000514e-10, 1.331e-9, 0.036):
            txt = policy.vol_text(v)
            self.assertEqual(float(txt.split()[0]) > policy.INTERFERENCE_MIN_MM3, v > policy.INTERFERENCE_MIN_MM3, txt)
            low = policy.vol_text(v, lower=True)
            self.assertLessEqual(float(low.split()[0]), v, low)
            self.assertEqual(float(low.split()[0]) > policy.INTERFERENCE_MIN_MM3, v > policy.INTERFERENCE_MIN_MM3, low)
        self.assertEqual(policy.vol_text(1.00091409912053e-9), "1.001e-09 mm3")      # review slim: never "1e-09"
        self.assertEqual(policy.vol_text(9.99999e-10), "9.99999e-10 mm3")
        # a distance within resolution never bounds an overlap's depth
        for s in (policy.meas_text(0.0), json.dumps(policy.resolution())):
            self.assertNotIn("less than", s)
            self.assertNotIn("mm deep", s)

    def run_end(self, g):
        from mccore import motion

        class C:
            direction, from_mm, to_mm = (1.0, 0.0, 0.0), 0.0, 1.0
        return motion.probe_move(C(), [("a", self.cube())], [("b", self.cube(2.0 + g))], {}, -0.002)

    def test_contact_at_the_end_of_the_stroke_is_reported(self):
        for g in (1.5e-7, 8e-8):
            out = self.run_end(g)
            ce = out["events"]["contact"]
            self.assertIsNotNone(ce, g)
            s_q = 1.0 - (2.42e-7 - g)                       # true distance 2.42e-7: a reading there may qualify
            self.assertGreaterEqual(ce["s_mm"], 1.0 - (4e-7 - g) - 1e-12)
            if ce["established"]:
                self.assertLessEqual(ce["bracket_mm"][0], s_q + 1e-12, ce)
            self.assertTrue(any(u["range_mm"][1] >= 1.0 - 1e-12 for u in out["unresolved"]), out["unresolved"])
        out = self.run_end(2.3e-7)                          # control: the end is outside the contact resolution
        ce = out["events"]["contact"]
        self.assertTrue(ce is None or ce["s_mm"] >= 1.0 - (4e-7 - 2.3e-7) - 1e-12, ce)

    def test_undecided_action_prints_decimal_lines_and_the_reading_with_its_uncertainty(self):
        from mccore import engine

        class C:
            min_clearance_mm, band_mm = 0.004, 0.005
        for meas, want in ((1.4999999997655777e-07, "within contact resolution"), (0.0050000000123, "+/- 1e-08")):
            d = {"decision": "UNDECIDED", "reasons": [], "measured_mm": meas,
                 "measured_basis": "exact minimum distance at the CAD pose (measured by the core, unrounded)"}
            act = engine._action(C, d)
            self.assertIn("[-0.002000, 0.010010)", act)
            self.assertIn(want, act)
            self.assertNotIn("0.010010000000000002", act)
            self.assertNotIn("0.0000001499999999", act)

    def test_sub_cutoff_overlap_is_disclosed_without_a_depth_claim_and_replay_compares_the_volume(self):
        import build123d as bd
        d = Path(tempfile.mkdtemp(prefix="mccore-p16rc3-"))
        try:
            def box(label, x0):
                s = bd.Solid(bd.Box(1, 1, 1, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, x0, x0))).wrapped)
                s.label = label
                return s
            root = bd.Compound(children=[box("a", 0.0), box("b", 1.0 - 0.0009)])
            root.label = "small"
            step = d / "small.step"
            assert bd.export_step(root, str(step), timestamp="2026-12-21T00:00:00")
            lines = ['schema = "motioncheck.core/1"', "[project]", 'name = "p16"', 'units = "mm"', "[inputs.x]",
                     f'file = "{step.name}"', f'sha256 = "{sha(step)}"']
            for a in ("a", "b"):
                lines += [f"[parts.{a}]", 'input = "x"', f'select = "{a}"', 'confirmed_by = "test drawing"']
            lines += ["[[clearance]]", 'id = "test"', 'parts = ["a"]', 'against = ["b"]', "min_clearance_mm = 0.004",
                      "band_mm = 0.005", 'basis = "t"']
            toml = d / "small.core.toml"
            toml.write_text("\n".join(lines) + "\n")
            out = d / "small.json"
            r = subprocess.run([str(MCCORE), "check", str(toml), "--json", str(out)], capture_output=True, text=True,
                               timeout=900)
            self.assertEqual(r.returncode, 3, r.stdout[-1500:] + r.stderr[-800:])
            js = json.loads(out.read_text())
            c = js["checks"][0]
            self.assertNotIn("mm deep", r.stdout + json.dumps(c))
            self.assertNotIn("overlapping by less than", r.stdout + json.dumps(c))
            self.assertIn("sub_cutoff_volume", [x.get("code") for x in c["reasons"]])
            self.assertNotIn("interpenetration_unresolved", [x.get("code") for x in c["reasons"]])
            self.assertFalse(c["events"]["volume"]["counts_as_interference"])
            r = subprocess.run([str(MCCORE), "replay", str(out)], capture_output=True, text=True, timeout=900)
            self.assertEqual(r.returncode, 0, r.stdout[-800:])
            v = js["checker"]["exact"]["test"]["a|b"]["common_volume_mm3"]
            bad = d / "small.edit.json"
            bad.write_text(out.read_text().replace(repr(v), "2e-10").replace("7.29e-10 mm3", "2e-10 mm3"))
            r = subprocess.run([str(MCCORE), "replay", str(bad)], capture_output=True, text=True, timeout=900)
            self.assertEqual(r.returncode, 1, r.stdout[-800:])
            self.assertIn("common volume", r.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
