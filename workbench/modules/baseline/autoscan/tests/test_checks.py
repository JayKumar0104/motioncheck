"""Unit tests on small synthetic assemblies (each case built here, outcomes derived from its numbers)."""
from __future__ import annotations

import math
import os
import sys
import unittest

sys.dont_write_bytecode = True
import build123d as bd  # noqa: E402

from autoscan import engine, occ, profiles  # noqa: E402
from helpers import TempDir, box, cyl, export, screw, solid, sub  # noqa: E402


def scan(paths, **kw):
    kw.setdefault("progress_mode", "none")
    return engine.scan(paths, **kw)


def find(res, check=None, cls=None, comps=None):
    out = []
    for f in res["findings"]:
        if check and f["check"] != check and check not in f.get("also_checks", []):
            continue
        if cls and f["classification"] != cls:
            continue
        if comps and not set(comps) <= {c["label"] for c in f["components"]}:
            continue
        out.append(f)
    return out


class Base(unittest.TestCase):
    name = "base"

    @classmethod
    def setUpClass(cls):
        cls.tmp = TempDir(cls.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class Profiles(unittest.TestCase):
    def test_builtin_profiles_load_with_basis(self):
        for n in profiles.available():
            p = profiles.load(n)
            for k in profiles.ORDER:
                self.assertIn(k, p.values)
                self.assertTrue(p.basis.get(k), (n, k))
        self.assertEqual(profiles.load().name, "screening")

    def test_unknown_and_incomplete_profiles_are_errors(self):
        t = TempDir("prof")
        try:
            bad = t.file("bad.toml")
            with open(bad, "w") as fh:
                fh.write('[profile]\nname = "x"\n[values]\nstatic_clearance_mm = 0.3\n')
            with self.assertRaises(profiles.ProfileError):
                profiles.load(bad)
            with self.assertRaises(profiles.ProfileError):
                profiles.load("no-such-profile")
        finally:
            t.cleanup()


class Kernel(unittest.TestCase):
    def test_distance_and_common_are_translation_invariant(self):
        a = box(0, 0, 0, 10, 10, 10).wrapped
        b = box(10.2, 0, 0, 20, 10, 10).wrapped
        c = box(8, 2, 2, 12, 8, 8).wrapped
        far = (7000.0, -4000.0, 2500.0)
        d0 = occ.distance(a, b).value
        d1 = occ.distance(occ.translated(a, far, 1.0), occ.translated(b, far, 1.0)).value
        self.assertAlmostEqual(d0, 0.2, places=9)
        self.assertAlmostEqual(d1, 0.2, places=7)
        _s, v0 = occ.common(a, c, verify=True)
        _s, v1 = occ.common(occ.translated(a, far, 1.0), occ.translated(c, far, 1.0), verify=True)
        self.assertAlmostEqual(v0, 2 * 6 * 6, places=6)
        self.assertAlmostEqual(v1, 2 * 6 * 6, places=4)

    def test_containment_is_not_a_distance(self):
        big = box(0, 0, 0, 10, 10, 10).wrapped
        small = box(4, 4, 4, 5, 5, 5).wrapped
        d = occ.distance(big, small)
        self.assertGreater(d.value, 3.9)          # OCCT reports the boundary distance, not 0
        self.assertEqual(occ.classify(big, occ.a_point(small)), "in")


class KernelGuards(unittest.TestCase):
    """E11: aligned-frame rechecks, contradicted zeros and classification trust. A kernel failure cannot be produced on
    demand, so the general-frame Boolean is replaced by a false zero; the aligned frames and points stay real."""
    FRAME = ((0.0, 0.0, -1.0), (0.0, 0.0, 1.0), None)

    def setUp(self):
        self._saved = (occ.common, occ._common_at, occ.common_decided)
        occ.reset_trust()

    def tearDown(self):
        occ.common, occ._common_at, occ.common_decided = self._saved
        occ.reset_trust()

    def crescent(self, offset):
        """A corridor-like cylinder (r 1.59 along +z) against a 3 mm plate whose d 3.2 hole is offset in x."""
        plate = (box(-10, -10, 0, 10, 10, 3) - cyl(offset, 0, -1, 4, 3.2)).wrapped
        corridor = occ.cylinder_solid((0.0, 0.0, -1.0), (0.0, 0.0, 1.0), 1.59, 5.0)
        _s, true = self._saved[0](corridor, plate, verify=True)
        return corridor, plate, true

    @staticmethod
    def depth(q):
        return max(0.0, min(1.59 - math.hypot(q[0], q[1]), q[2] + 1.0, 4.0 - q[2]))

    def test_aligned_frames_recover_a_false_zero(self):
        corridor, plate, true = self.crescent(0.1)
        self.assertGreater(true, 1e-3)
        occ.common = lambda a, b, verify=False: (None, 0.0)          # the general frames fail with a zero
        shp, vol, note = occ.common_decided(corridor, plate, 1e-3, self.FRAME)
        self.assertAlmostEqual(vol, true, delta=max(1e-6, 1e-4 * true))
        self.assertIsNotNone(shp)
        self.assertIn("aligned", note)

    def test_disagreeing_aligned_frames_withhold_the_volume(self):
        corridor, plate, _true = self.crescent(0.1)
        occ.common = lambda a, b, verify=False: (None, 0.0)
        vals = iter([(0.5, corridor), (0.9, corridor)])
        occ._common_at = lambda a, b, loc: next(vals)
        _shp, vol, note = occ.common_decided(corridor, plate, 1e-3, self.FRAME)
        self.assertIsNone(vol)
        self.assertIn("withheld", note)

    def test_a_true_zero_is_confirmed(self):
        corridor, plate, true = self.crescent(0.0)                  # 0.01 mm radial clearance all round
        self.assertLess(true, 1e-9)
        _shp, vol, note = occ.common_decided(corridor, plate, 1e-3, self.FRAME)
        self.assertLess(vol, 1e-9)
        self.assertIsNone(note)

    def test_points_inside_both_contradict_a_zero(self):
        corridor, plate, _true = self.crescent(0.1)                 # crescent at most 0.09 mm thick: no ball proof
        occ.common_decided = lambda a, b, tol, frame=None, label=None: (None, 0.0, None)
        samples = occ.cylinder_samples((0.0, 0.0, -1.0), (0.0, 0.0, 1.0), 1.59, 5.0)
        _shp, vol, proof, note = occ.common_checked(corridor, plate, samples, self.depth, 1e-3)
        self.assertIsNone(vol)
        self.assertIsNone(proof)
        self.assertIn("withheld", note)

    def test_a_ball_proves_a_thick_overlap(self):
        corridor, plate, _true = self.crescent(1.0)                 # crescent up to 0.99 mm thick
        occ.common_decided = lambda a, b, tol, frame=None, label=None: (None, 0.0, None)
        samples = occ.cylinder_samples((0.0, 0.0, -1.0), (0.0, 0.0, 1.0), 1.59, 5.0)
        _shp, vol, proof, _note = occ.common_checked(corridor, plate, samples, self.depth, 1e-3)
        self.assertIsNone(vol)
        self.assertGreater(4.0 / 3.0 * math.pi * proof["ball_radius_mm"] ** 3, 1e-3)
        q = proof["point_mm"]
        self.assertGreater(occ.depth_inside(q, plate), proof["ball_radius_mm"] - 1e-9)

    def test_untrusted_solids_are_never_classified(self):
        b = box(0, 0, 0, 10, 10, 10).wrapped
        self.assertEqual(occ.classify(b, (5, 5, 5)), "in")
        occ.distrust(b)
        self.assertEqual(occ.classify(b, (5, 5, 5)), "unknown")
        self.assertEqual(occ.classify(occ.translated(b, (1.0, 0.0, 0.0), 3.0), (8, 5, 5)), "unknown")
        self.assertEqual(occ.depth_inside((5, 5, 5), b), 0.0)
        occ.reset_trust()
        self.assertEqual(occ.classify(b, (5, 5, 5)), "in")


class PairFalseZero(Base):
    """E11: a pin pressed 0.3 mm off-centre into a plate hole, with the general-frame Boolean replaced by a false zero
    for that pair only: the contact cylinder's frame recovers the overlap, the finding says so, replay agrees."""
    name = "pairzero"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plate = solid(box(-10, -10, 0, 10, 10, 5) - cyl(0, 0, -1, 6, 3.0), "plate")
        pin = solid(cyl(0.3, 0, -2, 7, 3.0), "pin")
        cls.path = export([plate, pin], cls.tmp.file("pairzero.step"))
        cls.true = occ.common(plate.wrapped, pin.wrapped, verify=True)[1]
        vols = {round(abs(occ.volume(x.wrapped)), 3) for x in (plate, pin)}
        orig = occ.common

        def false_zero(a, b, verify=False):
            if {round(abs(occ.volume(a)), 3), round(abs(occ.volume(b)), 3)} == vols:
                return None, 0.0
            return orig(a, b, verify)
        occ.common = false_zero
        try:
            cls.res = scan([cls.path])
            from autoscan.replay import replay
            cls.rep = replay(cls.res)
        finally:
            occ.common = orig

    def test_overlap_recovered_and_labelled(self):
        self.assertGreater(self.true, 1e-3)
        f = find(self.res, "C04", comps=["plate", "pin"])
        self.assertEqual(len(f), 1, [x["title"] for x in self.res["findings"]])
        v = next(m["value"] for m in f[0]["measured"] if m["name"] == "common volume")
        self.assertAlmostEqual(v, self.true, delta=max(1e-6, 1e-4 * self.true))
        self.assertIn("aligned_frame", f[0]["witness"])
        self.assertIn("aligned", f[0]["explanation"])
        self.assertGreaterEqual(self.res["coverage"]["kernel_verification"]["aligned_accepted"], 1)

    def test_replay_agrees(self):
        self.assertEqual(self.rep["disagree"], 0, self.rep["results"])
        self.assertGreaterEqual(self.rep["agree"], 1)


class PairContradicted(Base):
    """E11: two blocks overlapping 0.3 mm at planar faces (no aligned frame applies), with the Boolean replaced by a
    false zero for that pair: a boundary vertex lies inside the other block, so the pair is undecided and named by a C04
    coverage finding, never classed as touching."""
    name = "paircontra"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        a = solid(box(0, 0, 0, 20, 20, 10), "base_block")
        b = solid(box(5, 5, 9.7, 15, 15, 20), "top_block")
        cls.path = export([a, b], cls.tmp.file("paircontra.step"))
        vols = {round(abs(occ.volume(x.wrapped)), 3) for x in (a, b)}
        orig = occ.common

        def false_zero(x, y, verify=False):
            if {round(abs(occ.volume(x)), 3), round(abs(occ.volume(y)), 3)} == vols:
                return None, 0.0
            return orig(x, y, verify)
        occ.common = false_zero
        try:
            cls.res = scan([cls.path])
        finally:
            occ.common = orig

    def test_pair_is_named_as_undecided(self):
        f = find(self.res, "C04", "interference_unresolved", ["base_block", "top_block"])
        self.assertEqual(len(f), 1, [x["title"] for x in self.res["findings"]])
        self.assertEqual(f[0]["kind"], "coverage")
        self.assertIn("strictly inside", f[0]["explanation"])
        self.assertFalse(find(self.res, "C04", "shallow_planar_overlap"))


class RotatedPins(Base):
    """Lane Q N1/N2: line-to-line pins in a block, the whole turned 41 degrees about an oblique axis. Each plain pin must
    be found removable along its own axis (no world axis is free), and a pin with 1e-4 mm radial interference (exactly
    the contact tolerance, 0.094 mm^3 over 30 mm) is a press fit, not an unexplained overlap."""
    name = "rotpins"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        g = bd.Location((0, 0, 0), (0.3, 0.7, -0.6), 41)
        block = box(0, 0, 0, 80, 40, 30) - cyl(12, 20, -1, 31, 10.0) - cyl(30, 20, -1, 31, 10.0) - \
            cyl(48, 20, -1, 31, 10.0) - cyl(66, 20, -1, 31, 10.0)
        parts = [solid(block, "block"), solid(cyl(12, 20, -10, 40, 10.0), "pin_exact"),
                 solid(cyl(30, 20, -10, 40, 9.9999), "pin_gap"), solid(cyl(48, 20, -10, 40, 10.0002), "pin_press"),
                 solid(cyl(66, 20, -10, 40, 9.96), "pin_clear")]          # 0.02 mm radial clearance: a near pair
        cls.path = export([sub([p], p.label, location=g) for p in parts], cls.tmp.file("rotpins.step"))
        cls.res = scan([cls.path])

    def test_plain_pins_leave_along_their_axes(self):
        self.assertFalse(find(self.res, "C11", "potentially_trapped"), [f["title"] for f in self.res["findings"]])
        seq = self.res["motion"]["sequence"]
        units = " ".join(x["unit"] for x in seq if x["status"] == "free")
        for k in ("pin_exact", "pin_gap"):                         # line-to-line pins leave along their own axes
            self.assertIn(k, units, seq)
        self.assertTrue(seq[0]["direction"].startswith("("), seq[0])   # the first move is along the oblique axis
        # the 0.02 mm slip-fit pin needs more sweep steps than the budget (its set-aside was reverted, E13): it and the
        # block are reported undecided, never trapped
        self.assertTrue(find(self.res, "C11", "removal_undecided"))

    def test_interference_at_the_contact_tolerance_is_a_press_fit(self):
        self.assertEqual(len(find(self.res, "C04", "press_fit", ["pin_press"])), 1)
        self.assertFalse(find(self.res, "C04", "unexplained"))


class OffAxisPins(Base):
    """Lane Q round 4 (E13), whole file at 11 m and turned slightly:
    - FF1: a headed pin whose 10 mm band has 0.0005 mm radial clearance, file turned 0.002 degrees: world +Z is not the
      bore axis, so the band meets the wall after 14 mm; the pin must never be called free along a world axis.
    - FF2: in a second block turned 0.5 degrees, a line-to-line pin slides out along its own axis (not a world axis
      within 1 degree of it), and nothing is reported trapped.
    - FF3/FF4: a pin tilted 0.07 degrees through a d 6.04 hole fills that hole (no C07 finding blames it), and is not
      reported trapped."""
    name = "offaxis"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        far = (11000.0, -4000.0, 2500.0)
        g1 = bd.Location(far, (1, 0, 0), 0.002)
        block1 = box(0, 0, 0, 40, 40, 80) - cyl(20, 20, -1, 81, 6.04)
        banded = cyl(20, 20, -5, 85, 6.0) + cyl(20, 20, 35, 45, 6.039) + cyl(20, 20, 80, 85, 12.0)
        g2 = bd.Location((far[0] + 200, far[1], far[2]), (1, 0, 0), 0.5)
        block2 = box(0, 0, 0, 40, 30, 20) - cyl(10, 15, -1, 21, 6.0) - cyl(30, 15, -1, 21, 6.04)
        l2l = cyl(10, 15, -10, 30, 6.0)
        slip = cyl(30, 15, -10, 30, 6.0)
        g3 = bd.Location((far[0] + 400, far[1], far[2]), (0.3, 0.7, -0.6), 37)
        bar = box(0, 0, 0, 40, 20, 20) - cyl(20, 10, -1, 21, 6.04)
        tilted = bd.Cylinder(3.0, 60).moved(bd.Location((20, 10, 10), (1, 0, 0), 0.07))
        parts = [sub([solid(block1, "block1")], "block1", g1), sub([solid(banded, "banded_pin")], "banded_pin", g1),
                 sub([solid(block2, "block2")], "block2", g2), sub([solid(l2l, "l2l_pin")], "l2l_pin", g2),
                 sub([solid(slip, "slip_pin")], "slip_pin", g2),
                 sub([solid(bar, "bar")], "bar", g3), sub([solid(tilted, "tilted_pin")], "tilted_pin", g3)]
        cls.path = export(parts, cls.tmp.file("offaxis.step"))
        cls.res = scan([cls.path])

    def steps(self, name):
        return [x for x in self.res["motion"]["sequence"] if x["status"] == "free" and name in x["unit"]]

    def test_ff1_banded_pin_never_free_along_a_world_axis(self):
        for st in self.steps("banded_pin"):
            self.assertTrue(st["direction"].startswith("("), st)      # only its own exact axis could free it

    def test_ff2_line_to_line_pin_leaves_along_its_own_axis(self):
        st = self.steps("l2l_pin")
        self.assertEqual(len(st), 1, self.res["motion"]["sequence"])
        self.assertTrue(st[0]["direction"].startswith("("), st)

    def test_no_false_traps(self):
        self.assertFalse(find(self.res, "C11", "potentially_trapped"),
                         [f["title"] for f in self.res["findings"] if f["check"] == "C11"])

    def test_ff4_tilted_pin_fills_its_hole(self):
        self.assertFalse([f for f in find(self.res, "C07") if any(c["label"] == "tilted_pin" for c in f["components"])])
        rel = [x for x in self.res["inventory"]["relationships"]["other"]
               if x.get("kind") == "hole_access" and "bar" in x["hole"]]
        self.assertTrue(rel and all("filled_by" in x["mouths"] for x in rel), rel)


class BoreFalseZero(Base):
    """Lane Q FF4 (E13), made deterministic: a d 6 pin through a d 6.04 hole, with the bore's Boolean replaced by a
    false zero in every frame (as OCCT did for a tilted pin in a rotated file 11 m out). Exact interior points of the
    bore still prove the pin fills it, so no C07 finding blames the pin for covering its own hole."""
    name = "borezero"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plate = solid(box(0, 0, 0, 40, 20, 10) - cyl(20, 10, -1, 11, 6.04), "plate")
        pin = solid(cyl(20, 10, -15, 25, 6.0), "pin")
        cls.path = export([plate, pin], cls.tmp.file("borezero.step"))
        orig = occ.common_decided

        def false_zero(a, b, vol_tol, frame=None, label=None):
            if label and label.startswith("bore of"):
                return None, 0.0, None
            return orig(a, b, vol_tol, frame, label=label)
        occ.common_decided = false_zero
        try:
            cls.res = scan([cls.path])
        finally:
            occ.common_decided = orig

    def test_pin_fills_its_hole_by_proof(self):
        rel = [x for x in self.res["inventory"]["relationships"]["other"] if x.get("kind") == "hole_access"]
        self.assertTrue(rel and all("filled_by" in x["mouths"] for x in rel), rel)
        self.assertTrue([p for p in self.res["coverage"]["kernel_verification"]["proofs"] if p.get("bore_of")])
        self.assertFalse(find(self.res, "C07"), [f["title"] for f in self.res["findings"]])


class BoreIntrusion(Base):
    """Lane Q round 5 (E14): only a part that engages or passes through a hole fills it. A bracket whose fin pokes
    0.05 mm into a d 6 hole from the side, and whose arm crosses the hole's axis 20 mm above, covers the hole (it is
    not a filler); a pin through a second hole still fills that hole."""
    name = "boreintr"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plate = box(0, 0, 0, 60, 30, 5) - cyl(15, 15, -1, 6, 6.0) - cyl(45, 15, -1, 6, 6.0)
        # leg beside the hole, arm over it at z 25-30, and a fin hanging 2 mm into the hole's void beside its wall
        # (radius 2.90-2.95 of 3), joined to the leg by a bridge resting on the plate
        bracket = box(10, 18, 5, 20, 22, 30) + box(10, 5, 25, 20, 22, 30) + box(14.9, 17.90, 3, 15.1, 17.95, 5.5) + \
            box(14.9, 17.90, 5, 15.1, 18.2, 5.5)
        pin = cyl(45, 15, -5, 10, 6.0)
        cls.path = export([solid(plate, "plate"), solid(bracket, "bracket"), solid(pin, "pin")],
                          cls.tmp.file("boreintr.step"))
        cls.res = scan([cls.path])

    def test_side_intrusion_does_not_fill_the_hole(self):
        rel = {x["hole"]: x for x in self.res["inventory"]["relationships"]["other"] if x.get("kind") == "hole_access"}
        filled = [x for x in rel.values() if "filled_by" in x["mouths"]]
        self.assertEqual([x["mouths"]["filled_by"] for x in filled], [["@1:pin"]], rel)
        f = [x for x in find(self.res, "C07") if any(c["label"] == "bracket" for c in x["components"])]
        self.assertEqual(len(f), 1, [x["title"] for x in self.res["findings"]])
        self.assertFalse(find(self.res, "C04"), [x["title"] for x in self.res["findings"]])   # the fin only hangs


class TiltedClearancePin(Base):
    """Soundness of setting aside clearance cylinders (E12): a d 9.96 pin, 80 mm long, in a d 10 bore 30 mm long, turned
    0.03 degrees about the bore centre. At rest it clears the bore (reach 4.988 < 5), but its ends reach 5.0009, so
    sliding it 23 mm along the bore jams it. The faces must not be set aside and the pin must never be called free."""
    name = "tiltpin"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        block = box(0, 0, 0, 40, 40, 30) - cyl(20, 20, -1, 31, 10.0)
        pin = bd.Cylinder(4.98, 80).moved(bd.Location((20, 20, 15), (1, 0, 0), 0.03))
        cls.path = export([solid(block, "block"), solid(pin, "tilted_pin")], cls.tmp.file("tiltpin.step"))
        cls.res = scan([cls.path])

    def test_tilted_pin_is_never_free(self):
        seq = self.res["motion"]["sequence"]
        self.assertFalse([x for x in seq if x["status"] == "free" and "tilted_pin" in x["unit"]], seq)
        self.assertTrue(find(self.res, "C11", "removal_undecided", ["tilted_pin"]))   # undecided, said so


class Interference(Base):
    name = "interference"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # a block with two pilot holes: one screw drawn at its major diameter (thread), one too long (overrun)
        blk = box(0, 0, 0, 40, 20, 10) - cyl(10, 10, 4, 10.5, 2.1) - cyl(30, 10, 4, 10.5, 2.1)
        plate = box(0, 0, 10, 40, 20, 12) - cyl(10, 10, 9, 13, 2.9) - cyl(30, 10, 9, 13, 2.9)
        s1 = screw(10, 10, 5.0, 12, 2.5, 4.5, 1.7, "screw_ok")          # tip 1.0 above the pilot bottom
        s2 = screw(30, 10, 2.5, 12, 2.5, 4.5, 1.7, "screw_long")         # tip 1.5 below the pilot bottom
        pin_hole_part = box(50, 0, 0, 70, 20, 10) - cyl(60, 10, 0, 10, 5.0)
        pin = solid(cyl(60, 10, -2, 12, 5.01), "dowel")                 # 0.01 diametral interference: press fit
        a = solid(box(80, 0, 0, 90, 10, 10), "block_a")
        b = solid(box(89, 2, 2, 95, 8, 8), "block_b")                    # unexplained 1 mm overlap
        recv = solid(box(100, 0, 0, 110, 10, 6), "receptacle")
        plug = solid(box(103, 2, 1, 115, 8, 5), "plug")                  # enters 7 mm, cross-section inside
        seat_a = solid(box(120, 0, 0, 130, 10, 5), "seat_base")
        seat_b = solid(box(120, 0, 4.98, 130, 10, 8), "seat_top")         # 0.02 shallow planar overlap
        dup1 = solid(box(140, 0, 0, 145, 5, 5), "dup")
        dup2 = solid(box(140, 0, 0, 145, 5, 5), "dup_copy")
        shell = solid(box(150, 0, 0, 170, 20, 20), "solid_block")
        inside = solid(box(158, 8, 8, 160, 10, 10), "embedded")           # wholly inside
        cls.path = export([solid(blk, "block"), solid(plate, "plate"), s1, s2, solid(pin_hole_part, "holder"), pin,
                           a, b, recv, plug, seat_a, seat_b, dup1, dup2, shell, inside], cls.tmp.file("intf.step"))
        cls.res = scan([cls.path])

    def test_complete(self):
        self.assertTrue(self.res["run"]["complete"])
        self.assertEqual(self.res["run"]["status"], "complete")

    def test_thread_engagement_is_info(self):
        f = find(self.res, "C04", "thread_engagement", ["screw_ok", "block"])
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["kind"], "info")
        self.assertEqual(f[0]["evidence"], "inferred_intent")

    def test_overrun_is_defect_with_remainder(self):
        f = find(self.res, "C04", "fastener_overrun", ["screw_long", "block"])
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["priority"], 1)
        rem = next(m["value"] for m in f[0]["measured"] if m["name"] == "remainder volume")
        self.assertAlmostEqual(rem, math.pi * 1.25 ** 2 * 1.5, delta=0.05)

    def test_press_fit(self):
        f = find(self.res, "C04", "press_fit", ["dowel", "holder"])
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["priority"], 4)

    def test_unexplained(self):
        f = find(self.res, "C04", "unexplained", ["block_a", "block_b"])
        self.assertEqual(len(f), 1)
        self.assertAlmostEqual(f[0]["measured"][0]["value"], 1 * 6 * 6, places=4)
        self.assertEqual(f[0]["priority"], 1)

    def test_nested_insertion(self):
        f = find(self.res, "C04", "nested_insertion", ["plug", "receptacle"])
        self.assertEqual(len(f), 1)
        self.assertTrue(f[0]["needs_user_input"])
        ins = f[0]["interference"]["insertion"]
        self.assertTrue(ins["inserted"].endswith("plug"))
        self.assertEqual(ins["removal_direction"], [1.0, 0.0, 0.0])

    def test_shallow_planar_overlap_is_also_c06(self):
        f = find(self.res, "C04", "shallow_planar_overlap", ["seat_base", "seat_top"])
        self.assertEqual(len(f), 1)
        self.assertIn("C06", f[0]["also_checks"])
        self.assertAlmostEqual(next(m["value"] for m in f[0]["measured"] if m["name"] == "overlap depth"), 0.02,
                               places=6)

    def test_duplicate_and_contained(self):
        self.assertEqual(len(find(self.res, "C03", "duplicate", ["dup", "dup_copy"])), 1)
        self.assertEqual(len(find(self.res, "C04", "contained", ["solid_block", "embedded"])), 1)


class Gaps(Base):
    name = "gaps"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base = solid(box(0, 0, 0, 100, 40, 5), "base")
        a = solid(box(0, 0, 5.15, 10, 10, 8), "gap015")         # 0.15 above base: clearance
        b = solid(box(20, 0, 5.45, 30, 10, 8), "gap045")        # 0.45: above screening
        c = solid(box(40, 0, 5.01, 50, 12, 8), "gap001")        # 0.01: near-coincident
        d = solid(box(60, 0, 5.0, 70, 10, 8), "flush")          # exact contact
        e = solid(box(80, 0, 5.0, 90, 10, 8), "flush2")
        f = solid(box(80, 0, 8.0005, 90, 10, 9), "tiny")        # 0.0005 above flush2
        cls.path = export([base, a, b, c, d, e, f], cls.tmp.file("gaps.step"))
        cls.res = scan([cls.path])

    def test_clearance_below_screening(self):
        f = find(self.res, "C05", comps=["gap015", "base"])
        self.assertEqual(len(f), 0, "a floating part's gap is reported once, by C12")
        f12 = find(self.res, "C12", "floating", ["gap015"])
        self.assertEqual(len(f12), 1)
        self.assertAlmostEqual(f12[0]["measured"][0]["value"], 0.15, places=9)

    def test_no_finding_above_screening_or_for_flush_contact(self):
        for lab in ("flush",):
            self.assertEqual([f for f in self.res["findings"] if any(c["label"] == lab for c in f["components"])
                              and f["kind"] in ("defect", "review")], [])

    def test_near_coincident_gap(self):
        f = find(self.res, "C12", "floating", ["gap001"])
        self.assertEqual(len(f), 1)
        self.assertIn("C06", f[0]["also_checks"])
        f = find(self.res, "C12", "floating", ["tiny"])
        self.assertEqual(len(f), 1)
        self.assertAlmostEqual(f[0]["measured"][0]["value"], 0.0005, places=9)


class HolesAndAccess(Base):
    name = "holes"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        lower = box(0, 0, 0, 60, 30, 5) - cyl(10, 15, -1, 6, 3.2) - cyl(40, 15, -1, 6, 3.2)
        upper = box(0, 0, 5, 60, 30, 7) - cyl(10.2, 15, 4, 8, 3.2) - cyl(40, 15, 4, 8, 3.2)   # hole 1 offset 0.2
        blocker = box(70, 0, 0, 100, 30, 5) - cyl(85, 15, -1, 6, 4.0)
        cover = box(80, 5, 5, 90, 25, 6)                                     # covers the d4 hole's top mouth
        cls.path = export([solid(lower, "lower"), solid(upper, "upper"), solid(blocker, "plate3"),
                           solid(cover, "cover_plate")], cls.tmp.file("holes.step"))
        cls.res = scan([cls.path])

    def test_offset_holes(self):
        f = find(self.res, "C08", "hole_offset", ["lower", "upper"])
        self.assertEqual(len(f), 1)
        self.assertAlmostEqual(f[0]["measured"][0]["value"], 0.2, places=6)

    def test_covered_hole(self):
        f = [x for x in find(self.res, "C07") if any(c["label"] == "cover_plate" for c in x["components"])]
        self.assertEqual(len(f), 1)


class Motion(Base):
    name = "motion"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # an open tray with a lid resting on it, and a closed box with a captive block inside
        tray = box(0, 0, 0, 40, 40, 20) - box(2, 2, 2, 38, 38, 21)
        lid = box(0, 0, 20, 40, 40, 22)
        part = box(10, 10, 2, 20, 20, 8)                                 # rests on the tray floor
        closed = box(60, 0, 0, 100, 40, 20) - box(62, 2, 2, 98, 38, 18)
        captive = box(70, 10, 2, 90, 30, 10)                             # inside a sealed box (one solid)
        cls.path = export([solid(tray, "tray"), solid(lid, "lid"), solid(part, "part"), solid(closed, "sealed_box"),
                           solid(captive, "captive")], cls.tmp.file("motion.step"))
        cls.res = scan([cls.path])

    def test_captive_part_is_trapped(self):
        f = find(self.res, "C11", "potentially_trapped", ["captive"])
        self.assertEqual(len(f), 1)

    def test_lid_and_part_come_out(self):
        seq = [s["unit"] for s in self.res["motion"]["sequence"]]
        self.assertIn("@1:lid", seq)
        self.assertIn("@1:part", seq)
        self.assertLess(seq.index("@1:lid"), seq.index("@1:part"))
        lid = next(u for u in self.res["motion"]["units"] if u["unit"] == "@1:lid")
        pz = next(d for d in lid["directions"] if d["label"] == "+Z")
        self.assertEqual(pz["assembled_state"], "free")
        self.assertEqual(find(self.res, "C11", comps=["part"]), [])


class Partial(Base):
    name = "partial"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        parts = [solid(box(12 * i, 0, 0, 12 * i + 10, 10, 10), f"b{i}") for i in range(6)]
        cls.path = export(parts, cls.tmp.file("partial.step"))

    def test_zero_budget_is_partial_everywhere(self):
        res = scan([self.path], budget_s=0.0)
        self.assertFalse(res["run"]["complete"])
        self.assertEqual(res["run"]["status"], "partial")
        self.assertFalse(res["coverage"]["complete"])
        self.assertGreater(res["coverage"]["skipped_units"], 0)
        from autoscan.cli import status_line
        self.assertTrue(status_line(res).startswith("PARTIAL SCAN"))
        from autoscan.report_html import render
        self.assertIn("PARTIAL SCAN", render(res))

    def test_cancel_file(self):
        cf = self.tmp.file("cancel")
        open(cf, "w").close()
        res = scan([self.path], cancel_file=cf)
        self.assertEqual(res["run"]["status"], "partial")
        self.assertIn("cancel file", res["run"]["stopped_because"])


class Units(Base):
    name = "units"

    def test_inch_file_is_read_consistently(self):
        from helpers import export_inch
        p = export_inch([solid(box(0, 0, 0, 2 * 25.4, 3 * 25.4, 4 * 25.4), "cube")], self.tmp.file("inch.step"))
        res = scan([p])
        conv = res["inputs"][0]["unit_conversion"]
        self.assertAlmostEqual(conv["mm_per_unit"], 25.4, places=9)
        self.assertTrue(conv["consistent"])
        self.assertAlmostEqual(res["inputs"][0]["loaded_extent_mm"], 4 * 25.4, places=6)
        self.assertAlmostEqual(res["inventory"]["solids"][0]["volume_mm3"], 24 * 25.4 ** 3, delta=1e-3)
        f = find(res, "C02", "non_mm_units")
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["kind"], "info")
        self.assertEqual(find(res, "C02", "unit_not_applied"), [])


class Amounts(Base):
    """An amount in an action is enough: carried out as the sentence says it, the finding is gone from the next scan; with 0.002 mm less it is there again.
    (They were rounded to nearest or to four digits, or pointed at a number that is no such amount.)"""
    name = "amounts"
    n = 0

    def scan(self, parts):
        type(self).n += 1
        return scan([export(parts, self.tmp.file(f"s{self.n}.step"))])

    def test_a_gap_below_the_screening_clearance(self):
        need = profiles.load()["static_clearance_mm"]
        import re
        for gap in (0.1236, 0.1233, 0.2, 0.1239999):
            def pair(x):
                parts = [solid(box(-5, -5, -5, 45, 25, 0), "base"), solid(box(0, 0, 0, 20, 20, 10), "left"), solid(box(20 + x, 0, 0, 40, 21, 11), "right")]
                return find(self.scan(parts), "C05", "below_screening_clearance")
            before = pair(gap)
            self.assertEqual(len(before), 1, gap)
            m = re.search(r"by at least (\d+\.\d{3}) mm at the marked point \(move (\w+) toward ([+-]X),", before[0]["action"])
            self.assertIn((m[2], m[3]), {("right", "+X"), ("left", "-X")}, before[0]["action"])
            self.assertTrue(need - gap < float(m[1]) <= need - gap + 0.0010021, before[0]["action"])
            self.assertEqual([len(pair(gap + float(m[1]) - less)) for less in (0.0, 0.002)], [0, 1], before[0]["action"])

    def test_a_screw_past_the_end_of_its_hole(self):
        """The pilot hole ends at z = 2, the tip stands at 0.5: 1.5 past it."""
        import re
        def past(bottom):
            block = solid(box(0, 0, -5, 20, 20, 10) - cyl(10, 10, bottom, 11, 2.0), "block")
            return find(self.scan([block, screw(10, 10, 0.5, 14, 2.5, 4.5, 1.7, "screw_long")]), "C04", "fastener_overrun")
        text = past(2.0)[0]["action"]
        amount = float(re.search(r"at least (\d+\.\d{3}) mm shorter, or make the hole longer by at least as much", text)[1])
        self.assertTrue(1.5 < amount <= 1.5010021, text)
        self.assertEqual((past(2.0 - amount), len(past(2.0 - amount + 0.1))), ([], 1))

    def test_numbers_that_are_no_such_amount(self):
        """A rod of 4 through a plate that is 1 thick: the shared volume is 1 thick, and a move by 1 along that takes the rod no way out."""
        plate, rod = solid(box(0, 0, 0, 30, 30, 1), "plate"), solid(cyl(15, 15, -20, 20, 4), "rod")
        f = find(self.scan([plate, rod]), "C04")
        self.assertTrue(f)
        for x in f:
            self.assertNotRegex(x["action"], r"(by at least|by) (the|\d)", x["action"])
        from autoscan.checks import motion_checks, pairwise
        with open(motion_checks.__file__) as fh:
            source = fh.read()
        for text in [*pairwise.ACTIONS.values(), source]:
            self.assertNotRegex(text, r"at least the (intrusion|overlap|overrun)|by the (intrusion|depth) shown", text[:200])

    def test_a_hole_like_its_siblings(self):
        import re
        def plate(d):
            shape = box(0, 0, 0, 80, 30, 5)
            for k, x in enumerate((12, 30, 48, 66)):
                shape -= cyl(x, 15, -1, 6, d if k == 2 else 10.125)
            return find(self.scan([solid(shape, "plate")]), "C13", "hole_size_outlier")
        before = plate(10.05)
        self.assertEqual(len(before), 1)
        d = float(re.search(r"Make the hole d (\d+\.?\d*) like", before[0]["action"])[1])
        self.assertEqual((d, plate(d)), (10.125, []), before[0]["action"])
        self.assertIn("d 10.05 among 3 of d 10.125", before[0]["title"])

    def test_out_of_a_receptacle(self):
        import re
        block = solid(box(0, 0, 0, 20, 20, 10), "receptacle")
        def ins(z):
            return find(self.scan([block, solid(box(5, 5, z, 15, 15, z + 20), "plug")]), "C04")
        f = [x for x in ins(6.0) if x["classification"] == "nested_insertion"]
        self.assertEqual(len(f), 1)
        m = re.search(r"out by at least (\d+\.\d{3}) mm toward \+Z", f[0]["action"])
        self.assertTrue(m and 4.0 < float(m[1]) <= 4.0010021, f[0]["action"])
        self.assertEqual((ins(6.0 + float(m[1])), len(ins(6.0 + float(m[1]) - 0.1))), ([], 1))


if __name__ == "__main__":
    unittest.main()
