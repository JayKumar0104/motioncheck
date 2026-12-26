"""Second review of the search over the play (Gemini, 25 December): bodies that are not convex, parts that move together, which of two obstacles decides, curved faces. The rule: a direction and an amount are
given only where a plane across that direction is measured to lie between the whole body and the wall as drawn; elsewhere the place is named, and that nothing sure is known."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ, report  # noqa: E402
from mcecad.checks import base, motion, mounting, play, static  # noqa: E402
from tests.test_amounts import context, part, solid  # noqa: E402
from tests.test_walls import judged, one  # noqa: E402

NONE = "no direction or amount that is sure to help is known"


def look(body, obst, req, tol, **kw):
    ctx = context(obst, {"J1": part(body)}, tol=tol, **kw)
    f, = static.component_clearance(ctx, {"min_mm": req}, static.component_pairs(ctx, req + 3.0)).findings
    return f


def pair(ctx, a, b, **kw):
    return base.Pair("wall", "wall", a, b, occ.distance(a, b), **kw)


class NotConvex(unittest.TestCase):
    def test_a_rib_in_a_fork(self):
        """1: legs at x 0..0.7 and 1.8..2.0, a rib at 1.4..1.6 between them: 0.2 to the right leg, 0.7 to the left one, play 0.5: it runs into the right leg. The advice was +X, into that leg."""
        fork = one([occ.box((0, -.5, 1.6), (2, 0, 3.1)), occ.box((0, -.5, 1.6), (.7, 2, 3.1)), occ.box((1.8, -.5, 1.6), (2, 2, 3.1))])
        f = look(fork, [solid("rib", occ.box((1.4, .5, 1.6), (1.6, 1.5, 3.1)))], .25, {"board_position_mm": [.5, 0, 0]})
        self.assertEqual((f.verdict, round(f.margin_mm, 6), f.measured["at_shift"]["value_mm"], f.measured["at_shift"]["same_place_as_drawn_mm"]), ("FAIL", -.25, 0, .2))
        self.assertLess(f.location["shift_mm"][0], -.2 + 1e-6)
        self.assertIn(NONE, f.action)
        self.assertNotIn("toward", f.action)
        self.assertNotIn("No shift of the board was found", f.action)

    def test_an_opening_that_the_profile_leaves(self):
        """1: a profile of 6 x 2, 0.2 from the +Y side of its opening and 0.9 from the other, play 0.4: they meet at +Y, by 0.2. That side gives way by 0.255 + 0.4 - 0.2 = 0.455; no other wall is too close."""
        sides = [occ.box((10, 3.2, 0), (11, 8, 9)), occ.box((10, -8, 0), (11, -3.9, 9)), occ.box((10, -8, 6), (11, 8, 9)), occ.box((10, -8, 0), (11, 8, 2))]
        ctx = context([solid("wall", one(sides))], {"J1": part(occ.box((4, -3, 3), (9, 3, 5)))}, tol={"board_position_mm": [0, .4, 0]}, board=N(thickness=1.6, footprints={"J1": N(x=6., y=0., rot=0., side="top")}))
        f, = motion.connector(ctx, {"ref": "J1", "axis": "+x", "min_mm": .25, "reach_mm": 5., "profile": {"kind": "rect", "width_mm": 6., "height_mm": 2.}})
        self.assertEqual((f.verdict, f.measured["at_shift"]["value_mm"], f.measured["at_shift"]["same_place_as_drawn_mm"]), ("FAIL", 0, .2))
        self.assertIn("by at least 0.456 mm toward +Y", f.action)
        self.assertNotIn("-Y", f.action)


class Together(unittest.TestCase):
    def test_a_part_on_the_board_beside_a_screw(self):
        """2: both are on the board, the play moves both. 0.30 - 0.10 = 0.20 is on the limit: INCONCLUSIVE, and no shift. The cells had moved one against the other: a FAIL that was none."""
        hole = N(name="H1", ref="H1", x=0., y=0., diameter=3.2, kind="mounting", kind_basis="test")
        for d in (.30, .25):
            ctx = context([], {"U1": part(occ.box((2.75 + d, -1, 1.6), (6, 1, 3)))}, tol={"component_profile_mm": .1, "board_position_mm": [.2, 0, 0]}, board=N(thickness=1.6, holes=[hole], footprints={}))
            f = mounting.screw_access(ctx, {"min_mm": .2, "head_diameter_mm": 5.5, "head_height_mm": 2.}).findings[0]
            self.assertEqual((f.verdict, f.location.get("shift_mm")), ("INCONCLUSIVE", None), f.reasons)

    def test_the_play_is_not_left(self):
        ctx = context([], tol={"board_position_mm": [.2, 0, 0]})
        self.assertEqual([len(play.Play(ctx, False, [(.1, 0, 0)]).starts), max(abs(play.Play(ctx, True, [(.2000004, .1, 0)]).starts[-1] - [.2, 0, 0]))], [1, 0])


class WhichDecides(unittest.TestCase):
    J = occ.box((0, 0, 0), (2, 2, 1))

    def test_offsets_count_for_all(self):
        """3: y 0.30, x 0.42, play 0.10 in x, profile 0.10, 0.25 asked for: y 0.20 net, x 0.22 net. y decides, margin -0.05."""
        f = look(self.J, [solid("A", occ.box((-3, 2.3, -1), (5, 4, 2))), solid("B", occ.box((2.42, -3, -1), (4, 2.2, 2)))], .25, {"board_position_mm": [.1, 0, 0], "enclosure_profile_mm": .1})
        self.assertEqual((f.subjects["assembly_solids"], round(f.margin_mm, 6)), (["A"], -.05))

    def test_no_jump_with_a_tilt(self):
        """3: 0.20 at y, profile 0.10, play in x: 0.10 net, margin -0.15 also when the closest place is the one as drawn."""
        f = look(self.J, [solid("A", occ.box((-3, 2.2, -1), (5, 4, 2)))], .25, {"board_position_mm": [.1, 0, 0], "enclosure_profile_mm": .1})
        self.assertEqual((f.verdict, round(f.margin_mm, 6)), ("FAIL", -.15))

    def test_what_touches_as_drawn_comes_first(self):
        for red in (0., .1):
            f = look(self.J, [solid("B", occ.box((2.15, -3, -1), (4, 1.9, 2))), solid("A", occ.box((-3, 2, -1), (2.1, 4, 2)))], .25, {"board_position_mm": [.2, 0, 0], "enclosure_profile_mm": red})
            self.assertEqual((f.verdict, f.subjects["assembly_solids"]), ("FAIL", ["A"]))
            self.assertTrue(f.action.startswith("A and J1 touch"), f.action)
            self.assertIn("B by", f.action)


class Faces(unittest.TestCase):
    def test_a_face_beside_a_closer_one(self):
        """4: g is flat, 0.15 over the body; it ends in an arc that comes down to y = 1 at x = 1.2617. With 0.35 of play in x the body runs into the arc, though as drawn their closest point is on g's edge."""
        r = math.hypot(.2, .17)
        block = occ.box((-2, .5, 0), (3, 2, 1))
        hollow = occ.cut(occ.cut(block, occ.box((-3, 0, -1), (1.2, 1.15, 2))), occ.cut(occ.cylinder((1, .98, -1), (0, 0, 1), r, 3), occ.box((-3, 1.15, -2), (4, 4, 4))))
        f = look(occ.box((0, 0, 0), (1, 1, 1)), [solid("wall", occ.solids(hollow)[0])], .12, {"board_position_mm": [.35, 0, 0]})
        self.assertEqual((f.verdict, f.measured["at_shift"]["value_mm"]), ("FAIL", 0), f.reasons)
        self.assertNotIn("No shift of the board was found", f.action)

    def test_as_drawn_is_as_drawn(self):
        """5: corner to corner, 0.20 and 0.30: 0.360555 as drawn; at y +0.30 it is 0.20."""
        f = look(occ.box((-1, -1, 0), (1, 1, 2)), [solid("W", occ.box((1.2, 1.3, 0), (2.2, 2.3, 2)))], .25, {"board_position_mm": [0, .5, 0]})
        self.assertEqual((f.measured["at_shift"]["value_mm"], f.measured["at_shift"]["same_place_as_drawn_mm"]), (.2, .360555))
        self.assertIn("0.2000 mm there, 0.3606 mm as drawn", " ".join(r["message"] for r in f.reasons))

    def test_a_minimum_inside_the_play(self):
        """10: two rods of 5 mm, axes 10.45 and 0.90 apart, play 0.20 and 1.50: 10.25 - 10 = 0.25 at (0.20, 0.90)."""
        a, b = occ.cylinder((0, 0, 0), (0, 0, 1), 5, 3), occ.cylinder((10.45, .9, 0), (0, 0, 1), 5, 3)
        ctx = context([], tol={"board_position_mm": [.2, 1.5, 0]})
        x = play.places(ctx, a, b, occ.distance(a, b), 2.)[0]
        self.assertAlmostEqual(x.gap, .25, places=4)


class Curved(unittest.TestCase):
    """6 and 8: what the kernel gets wrong beside curved faces is put in its mouth here."""

    def rods(self, gap=.2):
        return occ.cylinder((0, 0, 0), (0, 0, 1), 1, 2), occ.cylinder((2 + gap, 0, 0), (0, 0, 1), 1, 2)

    def test_a_false_zero(self):
        a, b = self.rods()
        ctx, d, true = context([], tol={}), occ.distance(a, b), occ.distance

        def wrong(s, t, prove=True):
            got = true(s, t, prove)
            return got if prove or t.ShapeType() != occ.faces(b)[0].ShapeType() else occ.Dist(0., got.p1, got.p1)
        with mock.patch.object(occ, "distance", wrong):
            got = play.places(ctx, a, b, d, .5)
        self.assertEqual([round(x.gap, 5) for x in got], [.2])

    def test_a_contact_that_is_proven(self):
        """The kernel says 0.8 of a face that is touched: the proof counts, no amount is made of 0.8, and nobody reads "not asked"."""
        a, b = self.rods()
        ctx, true = context([], tol={}), occ.distance
        p = pair(ctx, a, b)
        x = p.places(ctx, .25)[0]
        for real, value in ((True, 0.), (False, 0.)):
            with mock.patch.object(base.occ, "distance", lambda s, t, prove=True: occ.Dist(value, (1, 0, 0), (1, 0, 0), least=None, why="no proof", real=real) if prove else true(s, t, prove)):
                lack, = base.lacking(ctx, [p], .25)
            self.assertIsNone(lack.need)
        self.assertIsNotNone(x)

    def test_points_and_shift_belong_together(self):
        a, b = self.rods()
        ctx = context([], tol={"board_position_mm": [0., .001, 0.]})
        p = pair(ctx, a, b, play=.001)
        x = p.places(ctx, .25)[0]
        p.known = [play.replace(x, at=(0., 0., 0.), shift=(0., .001, 0.))]
        at, shift, _ = base._closest_in_play(ctx, p, .25)
        self.assertAlmostEqual(math.dist(at.p1, (0, .001, at.p1[2])), 1, places=7)                      # on the rod where it is now

    def test_a_witness_of_the_cells_alone(self):
        """The cells find 0.10 at a wall that the search never saw; the only wall it knows keeps enough. A FAIL must not say that no such shift was found."""
        a, b = occ.box((0, 0, 0), (1, 1, 1)), occ.box((1.45, -2, -1), (3, 3, 2))
        ctx = context([], tol={"board_position_mm": [.1, .3, 0]})
        p = pair(ctx, a, b, play=math.hypot(.1, .3))

        def cells(ctx, f, *rest, **kw):
            f.verdict, f.reasons = "FAIL", []
            f.tolerance = {"cells": {"status": "witness", "min_seen": .1, "min_shift": [.05, 0, 0]}}
        with mock.patch.object(base, "refine_with_cells", cells):
            f, at, shift, *_ = base._judge_pair(ctx, p, .25)
        self.assertEqual((f.verdict, shift), ("FAIL", (.05, 0, 0)))
        lacks = base.lacking(ctx, [p], .25)
        self.assertEqual((lacks[0].holds, lacks[0].need), (False, None))

    def test_only_the_proof_is_missing(self):
        """8 A: 0.27 found and 0.250 proven, no play, 0.255 asked for: (0.255 - 0.250) 0.27 / 0.250 = 0.0054."""
        a, b = self.rods(.27)
        ctx = context([], tol={})
        p = base.Pair("wall", "wall", a, b, base.replace(occ.distance(a, b), least=.25))
        lack, = base.lacking(ctx, [p], .25)
        self.assertAlmostEqual(lack.need, .0054, places=5)

    def test_one_that_holds_does_not_hide_one_that_fails(self):
        """8 B: two faces with one direction; the larger amount stays, and that one of them is too close stays, too."""
        a, b = occ.box((0, 0, 0), (1, 1, 1)), occ.box((1.3, -2, -1), (3, 3, 2))
        ctx = context([], tol={"board_position_mm": [.05, .2, 0]})
        p = pair(ctx, a, b, play=math.hypot(.05, .2))
        x = p.places(ctx, .25)[0]
        p.known = [x, play.replace(x, gap=.26, drawn=x.drawn, d=play.replace(x.d, value=x.d.value - .05))]
        with mock.patch.object(base, "_holds", lambda *a: False):
            lack, = base.lacking(ctx, [p], .25)
        self.assertFalse(lack.holds)


class Said(unittest.TestCase):
    def test_a_side_that_touches_does_not_hide_the_others(self):
        """7: the profile touches the +Y side; the top is 0.15 away: 0.255 - 0.15 = 0.105."""
        sides = [occ.box((10, 3, 0), (11, 8, 9)), occ.box((10, -8, 0), (11, -5, 9)), occ.box((10, -8, 5.15), (11, 8, 9)), occ.box((10, -8, 0), (11, 8, 2))]
        ctx = context([solid("wall", one(sides))], {"J1": part(occ.box((4, -3, 3), (9, 3, 5)))}, board=N(thickness=1.6, footprints={"J1": N(x=6., y=0., rot=0., side="top")}))
        f, = motion.connector(ctx, {"ref": "J1", "axis": "+x", "min_mm": .25, "reach_mm": 5., "profile": {"kind": "rect", "width_mm": 6., "height_mm": 2.}})
        self.assertEqual(f.verdict, "FAIL")
        self.assertIn("wall touches or overlaps the profile near", f.action)
        self.assertIn("wall by at least 0.106 mm toward +Z", f.action)

    def test_folders_in_messages(self):
        """9"""
        with mock.patch.dict("os.environ", {"HOME": "/Users/alice"}):
            for text, want in (("enclosure file not found: /Users/alice/secret_client/cad/enclosure.step", "enclosure file not found: enclosure.step"),
                               ("enclosure file not found: /tmp/CAD Files/enclosure.step", "enclosure file not found: enclosure.step"),
                               ("cannot read /Users/alice/Bob's own box/a.step", "cannot read a.step"),
                               ("/tmp/x y/a.step and /tmp/z/b.step differ", "a.step and b.step differ"),
                               ("box/lid is 1/2 mm from field/base", "box/lid is 1/2 mm from field/base")):
                self.assertEqual(report.without_folders({"m": text, "p": "/Users/alice/secret_client/proj/node.toml"}), {"m": want, "p": "node.toml"})



class SecondLook(unittest.TestCase):
    """The second look of the same reviewer, section 2."""

    def test_a_floor_does_not_hide_the_bore_over_it(self):
        """1: a pin 0.05 from its bore and 0.15 over the floor of it, play 0.2 in all directions: it runs into both. Only the floor was named."""
        shell = occ.cut(occ.box((-8, -8, 0), (8, 8, 6)), occ.cylinder((0, 0, 1.45), (0, 0, 1), 4.05, 5.))
        f = look(occ.cylinder((0, 0, 1.6), (0, 0, 1), 4., 2.), [solid("shell", shell)], .25, {"board_position_mm": [.2, .2, .2]})
        self.assertEqual(f.verdict, "FAIL")
        self.assertIn("shell near", f.action)
        self.assertIn(NONE, f.action)
        self.assertRegex(f.action, r"lower shell under J1 by|shell by [^;]* toward -Z")

    def test_two_bores_are_two_places(self):
        """2: two pins in two bores of one solid, 0.10 and 0.12 free, play 0.2: both places are named, the one at x = 0 and the one at x = 10."""
        plate = occ.cut(occ.cut(occ.box((-3, -3, 0), (13, 3, 3.2)), occ.cylinder((0, 0, 1), (0, 0, 1), 1.1, 3)), occ.cylinder((10, 0, 1), (0, 0, 1), 1.12, 3))
        body = one([occ.box((-1, -1, 3.6), (11, 1, 4.6)), occ.cylinder((0, 0, 1.6), (0, 0, 1), 1., 2.5), occ.cylinder((10, 0, 1.6), (0, 0, 1), 1., 2.5)])
        f = look(body, [solid("shell", plate)], .25, {"board_position_mm": [.2, .2, 0]})
        import re
        at = {round(float(x) / 10) for x in re.findall(r"shell near \[(-?[\d.]+),", f.action)}
        self.assertEqual((f.verdict, at), ("FAIL", {0, 1}), f.action)

    def test_the_solid_is_closer_than_the_wall(self):
        """3: the wall that was found keeps 0.30; the whole solid measures 0.10 at the same shift. That place is the witness: named, without the 0.40 of the other face, and nobody says that nothing was found."""
        a, b = occ.box((0, 0, 0), (1, 1, 1)), occ.box((1.4, -2, -1), (3, 3, 2))
        ctx, true = context([], tol={"board_position_mm": [.1, .3, 0]}), occ.distance

        def closer(s, t, prove=True):
            got = true(s, t, prove)
            return base.replace(got, value=.1, least=.1) if t is b and prove and abs(got.value - .3) < 1e-6 else got
        p = pair(ctx, a, b, play=math.hypot(.1, .3))
        with mock.patch.object(occ, "distance", closer):
            f, at, shift, drawn, *_ = base._judge_pair(ctx, p, .25)
            lacks = base.lacking(ctx, [p], .25)
        self.assertEqual((f.verdict, at.value, drawn), ("FAIL", .1, None))
        self.assertEqual((lacks[0].need, lacks[0].way, lacks[0].seen, lacks[0].holds), (None, None, .1, False))

    def test_nothing_proven_no_amount(self):
        """4"""
        a, b = occ.cylinder((0, 0, 0), (0, 0, 1), 1, 2), occ.cylinder((2.2, 0, 0), (0, 0, 1), 1, 2)
        ctx, true = context([], tol={}), occ.distance
        p = pair(ctx, a, b)
        with mock.patch.object(occ, "distance", lambda s, t, prove=True: base.replace(true(s, t, prove), least=None, why="too much")):
            lack, = base.lacking(ctx, [p], .25)
        self.assertEqual((lack.need, lack.way, round(lack.seen, 5)), (None, None, .2))

    def test_an_undecided_margin_and_what_is_named(self):
        """5: an envelope, a lid 0.30 over it, which the play in x and y does not touch, and a wall 0.30 beside it, which comes to 0.10: the wall, -0.15. And of the lid alone, 0.40 less a profile of 0.10: +0.05."""
        lid, wall = solid("A", occ.box((-3, -3, 3.4), (5, 5, 5))), solid("B", occ.box((2.3, -3, 0), (4, 5, 3.3)))
        ctx = context([lid, wall], {"J1": part(occ.box((0, 0, 1.6), (2, 2, 3.1)), "envelope")}, tol={"board_position_mm": [.2, .2, 0]})
        f, = static.component_clearance(ctx, {"min_mm": .25}, static.component_pairs(ctx, 3.25)).findings
        self.assertEqual((f.verdict, f.subjects["assembly_solids"], round(f.margin_mm, 6)), ("INCONCLUSIVE", ["B"], -.15))
        f = look(occ.box((0, 0, 1.6), (2, 2, 3.1)), [solid("A", occ.box((-3, -3, 3.5), (5, 5, 5)))], .25, {"board_position_mm": [.2, .2, 0], "enclosure_profile_mm": .1})
        self.assertEqual((f.verdict, round(f.margin_mm, 6)), ("INCONCLUSIVE", .05))

    def test_the_wall_with_nothing_near_does_not_decide(self):
        """5: a courtyard, play 0.166 in z only: walls at 0.28 and 0.475 beside it, neither comes closer. The nearer one is named, 0.28 - 0.20 = +0.08, though 0.475 is more than anything that was searched for."""
        f = judged({"-X": .475, "-Y": .28}, .2, {"board_position_mm": [0, 0, .166]}, False, "courtyard")
        self.assertEqual((f.verdict, f.subjects["assembly_solids"], round(f.margin_mm, 6)), ("INCONCLUSIVE", ["minusY"], .08))

    def test_folders_with_dots_and_semicolons(self):
        """6"""
        with mock.patch.dict("os.environ", {"HOME": "/Users/alice"}):
            for folder in ("/Users/alice/v1.0 release", "/Users/alice/Rev.A board", "/tmp/a;b", "/tmp/v1.0 release", "/Users/alice/x/y: z, \"q\""):
                got = report.without_folders({"inputs": [{"path": folder + "/node.kicad_pcb"}], "m": f"cannot read {folder}/node.kicad_pcb: gone", "n": f"not found: {folder}/other.step"})
                self.assertEqual(got, {"inputs": [{"path": "node.kicad_pcb"}], "m": "cannot read node.kicad_pcb: gone", "n": "not found: other.step"})
            self.assertEqual(report.without_folders({"m": "/tmp/secret/README and ~/other/a.step"}), {"m": "README and a.step"})

    def test_a_distance_that_is_not_real(self):
        """7: the kernel's false zero at the shift: no value, no place and no margin of it."""
        a, b = occ.box((0, 0, 0), (1, 1, 1)), occ.box((1.3, -2, -1), (3, 3, 2))
        ctx, true = context([], tol={"board_position_mm": [.012, 0, 0]}), occ.distance

        def wrong(s, t, prove=True):
            got = true(s, t, prove)
            return occ.Dist(0., (9, 9, 9), (9, 9, 9), real=False, least=None) if t is b and prove and got.value < .29 else got
        p = pair(ctx, a, b, play=.012, red=.04)
        with mock.patch.object(occ, "distance", wrong):
            f, at, shift, drawn, _bound, worst = base._judge_pair(ctx, p, .25)
        self.assertEqual((f.verdict, at, shift, drawn, round(worst, 6), round(f.margin_mm, 6)), ("INCONCLUSIVE", None, None, None, .26, .01))

    def test_they_are_not_said_to_meet(self):
        """8: rods of 0.1 at (0.30, 0.40), play 0.05 and 0.40: 0.05 is left at the end of the play."""
        a, b = occ.cylinder((0, 0, 0), (0, 0, 1), .1, 1), occ.cylinder((.3, .4, 0), (0, 0, 1), .1, 1)
        ctx = context([], tol={"board_position_mm": [.05, .4, 0]})
        p = pair(ctx, a, b, play=math.hypot(.05, .4))
        p.known = [play.replace(play.drawn_alone(play.Play(ctx), a, b, p.d), sure=False)]
        lack, = base.lacking(ctx, [p], .25)
        self.assertAlmostEqual(lack.seen, .05, places=6)


if __name__ == "__main__":
    unittest.main()
