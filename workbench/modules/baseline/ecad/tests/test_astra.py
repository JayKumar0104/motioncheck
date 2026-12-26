"""Third review (Astra, 25 December): what a PASS and a published bound rest on. Every expected value is worked out by hand in the test. PASS: gap as drawn - exact offsets - play - registration >= minimum + 0.005."""
import itertools
import math
import os
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import geom2d, occ, report  # noqa: E402
from mcecad.checks import base, consistency, motion, mounting, static  # noqa: E402
from mcecad.errors import SetupError  # noqa: E402
from mcecad.geometry import Component  # noqa: E402
from mcecad.project import load_project  # noqa: E402
from tests import test_pairs  # noqa: E402
from tests.test_amounts import context, part, solid  # noqa: E402
from tests.test_walls import one  # noqa: E402

HOLE = N(name="H1", ref="H1", x=0., y=0., diameter=3.2, kind="mounting", kind_basis="test")
J = (0, 0, 1.6, 2, 2, 3.1)


def box(b):
    return occ.box(tuple(b[:3]), tuple(b[3:]))


def walls(obst):
    return [solid(k, v if not isinstance(v, tuple) else box(v)) for k, v in obst.items()]


def plate(x=10, y=10):
    pts = [(0, 0), (x, 0), (x, y), (0, y)]
    loop = geom2d.Loop([geom2d.Prim("seg", (pts[i], pts[(i + 1) % 4])) for i in range(4)])
    return N(thickness=1.6, outline=N(usable=True, outer=loop, cutouts=[]), holes=[], footprints={})


def edge(obst, play=(0, 0, 0), req=.25, u=0., **tol):
    r = static.perimeter(context(walls(obst), tol={"board_position_mm": list(play), **tol}, u_reg=u, board=plate()), {"min_mm": req})
    f = next((f for f in r.findings if f.verdict == r.verdict), r.findings[0])
    f.bounds = [bound(x) for x in r.findings if bound(x) is not None]
    return f


def comp(body, obst, play=(0, 0, 0), req=.25, side=None, ev="exact", **tol):
    ctx = context(walls(obst), {"J1": part(box(body) if isinstance(body, tuple) else body, ev)}, tol={"board_position_mm": list(play), **tol})
    f, = static.component_clearance(ctx, {"min_mm": req}, {} if side else static.component_pairs(ctx, req + 3.), side_slice=side).findings
    return f


def screw(obst, play=(0, 0, 0), body=None, req=.2, **tol):
    ctx = context(walls(obst), {} if body is None else {"J1": part(box(body))}, tol={"board_position_mm": list(play), **tol}, board=N(thickness=1.6, holes=[HOLE], footprints={}))
    return mounting.screw_access(ctx, {"min_mm": req, "head_diameter_mm": 5.5, "head_height_mm": 2.}).findings[0]


def access(obst, body, ev="exact", play=(.1, 0, 0), profile=None, **cfg):
    ctx = context(walls(obst), {"J1": part(box(body), ev)}, tol={"board_position_mm": list(play)}, board=N(thickness=1.6, footprints={"J1": N(x=6., y=0., rot=0., side="top")}))
    return motion.connector(ctx, {"ref": "J1", "axis": "+x", "min_mm": .25, "reach_mm": 5., "profile": {"kind": "rect", "width_mm": 2., "height_mm": 2., **(profile or {})}, **cfg})[0]


def bound(f):
    return (f.tolerance or {}).get("proved_bound_mm")


class TheBand(unittest.TestCase):
    """1: a board of 10 x 10 x 1.6. The band is 0.02..1.58; a lip of 0.05 beside the edge begins at z = 1.65, over the band."""
    LIP = (10.05, 2, 1.65, 11, 8, 2)

    def test_a_lip_that_the_play_brings_in(self):
        """Up by 0.2 the band ends at 1.78: 0.05 beside the lip, 0.25 asked for: margin -0.20."""
        for more in ({}, {"guard": (11, 2, .2, 12, 8, 1.4)}):
            f = edge({"lip": self.LIP, **more}, (0, 0, .2))
            self.assertEqual((f.verdict, round(f.margin_mm, 6), f.measured["at_shift"]["value_mm"]), ("FAIL", -.2, .05), f.reasons)
            self.assertIsNone(f.measured["value_mm"] if not more else None)
            self.assertGreaterEqual(f.location["shift_mm"][2], .07 - 1e-6)
            self.assertIsNone(f.measured["at_shift"]["same_place_as_drawn_mm"])

    def test_play_beside_a_step(self):
        """With 0.05 of play the band ends at 1.63, 0.02 under the lip: the board never stands beside it."""
        self.assertEqual(edge({"lip": self.LIP}, (0, 0, .05)).verdict, "PASS")
        self.assertEqual(edge({"lip": self.LIP}).verdict, "PASS")

    def test_uncertainty_brings_it_in(self):
        """No play, but the registration may be off by 0.1: no shift is a witness, and no PASS is proven."""
        for kw in ({"u": .1}, {"enclosure_profile_mm": .1}, {"board_thickness_mm": .1}):
            f = edge({"lip": self.LIP}, **kw)
            self.assertEqual((f.verdict, f.reasons[0]["code"]), ("INCONCLUSIVE", "enters_in_the_play"), (kw, f.reasons))

    def test_what_it_stands_on(self):
        """A ledge under the board and a wall at 0.5: 0.5 is enough for 0.255, and the ledge that carries the board doesn't count, play or not."""
        obst = {"case": one([occ.box((-3, -3, -2), (13, 13, 0)), occ.box((10.5, -3, -2), (13, 13, 6))])}
        for play in ((0, 0, 0), (0, 0, .2)):
            f = edge(obst, play)
            self.assertEqual(f.verdict, "PASS", f.reasons)


class Distances(unittest.TestCase):
    """2: a search that ends before the play does."""

    def test_a_wall_beyond_three_millimetres(self):
        """3.30 as drawn, play 3.20: 0.10, margin -0.15; J1 gives way by 0.255 + 3.2 - 3.3 = 0.155."""
        for side, body in ((None, J), ("above", J), ("below", (0, 0, -2, 2, 2, -1))):
            f = comp(body, {"wall": (5.3, -1, -5, 6, 3, 6)}, (3.2, 0, 0), side=side)
            self.assertEqual((f.verdict, round(f.margin_mm, 6)), ("FAIL", -.15), (side, f.reasons))
            self.assertIn("by at least 0.156 mm toward +X", f.action)
            self.assertEqual(comp(body, {"wall": (5.46, -1, -5, 6, 3, 6)}, (3.2, 0, 0), side=side).verdict, "PASS")       # 3.46 - 3.2 = 0.26

    def test_a_screw_head(self):
        """Head of 5.5: 2.25 to the wall, play 2.25: they touch."""
        self.assertEqual((screw({"wall": (5, -1, 1, 6, 1, 4)}, (2.25, 0, 0)).verdict, screw({"wall": (5.21, -1, 1, 6, 1, 4)}, (2.25, 0, 0)).verdict), ("FAIL", "PASS"))

    def test_the_edge(self):
        """The wall is 15.5 away, 15 were looked at, the play is 15.4."""
        self.assertEqual(edge({"wall": (25.5, -30, -5, 27, 30, 6)}, (15.4, 0, 0)).verdict, "FAIL")

    def test_pairs_of_a_shorter_search_are_refused(self):
        ctx = context(walls({"wall": (5.3, -1, -5, 6, 3, 6)}), {"J1": part(box(J))}, tol={"board_position_mm": [3.2, 0, 0]})
        with self.assertRaises(ValueError):
            static.component_clearance(ctx, {"min_mm": .25}, static.component_pairs(ctx, 0.), side_slice=None)


class Bounds(unittest.TestCase):
    def test_what_was_left_out(self):
        """3: a ring at 4.5 is looked at (its box is near), a plate at 3.30 over the part is what is closest: no bound over 3.30."""
        ring = occ.cut(occ.cylinder((0, 0, 1.6), (0, 0, 1), 7, 2), occ.cylinder((0, 0, 0), (0, 0, 1), 5.5, 6))
        f = comp(occ.cylinder((0, 0, 1.6), (0, 0, 1), 1, 2), {"ring": ring, "plate": (-1, -1, 6.9, 1, 1, 7.9)}, (.2, 0, 0))
        self.assertEqual(f.verdict, "PASS")
        self.assertLessEqual(bound(f), 3.3)

    def test_a_screw(self):
        """3: J1 is 2.15 from the head; the wall at 2.25 has 0.5 of play: 1.75."""
        f = screw({"wall": (5, -1, 1, 6, 1, 4)}, (.5, 0, 0), (-1, 4.9, 1.6, 1, 6, 3))
        self.assertEqual(f.verdict, "PASS")
        self.assertLessEqual(bound(f), 1.75)


class Opening(unittest.TestCase):
    """4: an envelope is larger than the part, so its middle and its front are not those of the opening."""

    def test_an_envelope_locates_nothing(self):
        for cfg in ({}, {"face_mm": 3.}, {"profile": {"lateral_mm": 0.}}, {"face_mm": 3., "profile": {"lateral_mm": 0.}}):
            f = access({"stop": (10, 1.5, 3, 11, 2, 5)}, (4, -1, 3, 9, 1, 5), "envelope", **cfg)
            self.assertEqual((f.verdict, bound(f)), ("INCONCLUSIVE", None), (cfg, f.reasons))
            self.assertIn("opening_not_located", [r["code"] for r in f.reasons])
            self.assertTrue(f.action.startswith("declare "), f.action)

    def test_declared_or_exact(self):
        """The part is at x = 6, z = 1.6: face at 9, middle 2.4 over the board (z 3..5). 0.5 - 0.1 = 0.4 is enough."""
        place = {"face_mm": 3., "profile": {"lateral_mm": 0., "center_height_mm": 2.4}}
        for ev, cfg in (("envelope", place), ("exact", {})):
            near = access({"stop": (10, 1.1, 3, 11, 2, 5)}, (4, -1, 3, 9, 1, 5), ev, **cfg)
            self.assertEqual((access({"stop": (10, 1.5, 3, 11, 2, 5)}, (4, -1, 3, 9, 1, 5), ev, **cfg).verdict, near.verdict), ("PASS", "FAIL"), (ev, near.reasons))

    def test_no_wall_at_a_place_that_is_not_known(self):
        self.assertEqual([access({}, (4, -1, 3, 9, 1, 5), ev, expect_wall=False).verdict for ev in ("exact", "envelope")], ["PASS", "INCONCLUSIVE"])


class Screws(unittest.TestCase):
    def test_a_missing_part_under_the_tool(self):
        """5: a tool of 10 reaches to 5 mm; the region of J1 begins at 4, 2 mm outside the head of 4 (r = 2)."""
        board = N(thickness=1.6, holes=[HOLE], footprints={})
        far = [(9, -.2), (9.5, -.2), (9.5, .2), (9, .2)]
        for poly, want in (([(4, -.2), (4.5, -.2), (4.5, .2), (4, .2)], ["PASS", "INCONCLUSIVE"]), (far, ["PASS", "PASS"])):
            ctx = context([], tol={}, board=board)
            ctx.components["J1"] = Component("J1", "top", N(courtyard_polygon=lambda p=poly: p), "missing", "no model")
            got = mounting.screw_access(ctx, {"min_mm": .2, "head_diameter_mm": 4., "head_height_mm": 2., "tool_diameter_mm": 10., "tool_length_mm": 12.}).findings
            self.assertEqual([f.verdict for f in got], want)

    def test_a_hole_that_is_not_there(self):
        ctx = context([], tol={}, board=N(thickness=1.6, holes=[HOLE], footprints={}))
        r = mounting.screw_access(ctx, {"min_mm": .2, "head_diameter_mm": 4., "head_height_mm": 2., "holes": ["H1", "H9"]})
        self.assertEqual((r.verdict, [f.verdict for f in r.findings]), ("INCONCLUSIVE", ["INCONCLUSIVE", "PASS"]))


class Setup(unittest.TestCase):
    """6 and 7: what cannot be checked is said before anything is checked."""

    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p.toml"
            p.write_text('[inputs]\nboard = "a.kicad_pcb"\nenclosure = "a.step"\n' + text)
            return load_project(str(p))

    def test_axes(self):
        for bad in ('"+z"', '"fp:-z"', "[1, 0, 1]", "[0, 0, 0]", "[nan, 0, 0]", "[1, 0]", '"x"', "3"):
            with self.assertRaises(SetupError, msg=bad):
                self.load(f'[[connector]]\nref = "J1"\naxis = {bad}\n')
        for good in ('"+x"', '"fp:-y"', "[1, 1, 0]", "[0, -2.5, 0]"):
            self.load(f'[[connector]]\nref = "J1"\naxis = {good}\n')
        with self.assertRaises(SetupError):
            access({}, (4, -1, 3, 9, 1, 5), axis=[1, 0, 1])

    def test_sizes(self):
        for bad in ("[tolerances]\nenclosure_profile_mm = -0.3", "[tolerances]\nboard_position_mm = [0.1, -0.1, 0]", "[tolerances]\nboard_position_mm = [0.1, 0.1]", "[tolerances]\nboard_position_mm = 0.1",
                    "[tolerances]\nboard_outline_mm = nan", "[tolerances]\nboard_outline_mm = inf", '[tolerances]\nboard_outline_mm = "0.1"', "[tolerances]\nboard_outline_mm = true", "[checks]\nband_mm = -0.3",
                    "[checks.components]\nmin_mm = nan", "[checks.screw_access]\nhead_diameter_mm = 0\nhead_height_mm = 2", "[checks.screw_access]\nhead_diameter_mm = 5",
                    '[[connector]]\nref = "J1"\nmin_mm = -1', '[[connector]]\nref = "J1"\nprofile = {kind = "rect", width_mm = -2, height_mm = 2}', "[checks.install]\ndirection = [0, 0, 0]"):
            with self.assertRaises(SetupError, msg=bad):
                self.load(bad + "\n")
        self.load('[tolerances]\nboard_position_mm = [0, 0.1, 0.2]\nenclosure_profile_mm = 0\n[checks]\nband_mm = 0\n[[connector]]\nref = "J1"\nface_mm = -3.5\nprofile = {kind = "rect", width_mm = 2, height_mm = 2, lateral_mm = -1}\n')

    def test_a_context_refuses_them_too(self):
        for tol in ({"enclosure_profile_mm": -.3}, {"board_position_mm": [0, math.nan, 0]}, {"component_profile_mm": math.inf}):
            with self.assertRaises(SetupError):
                context([], tol=tol)


class Places(unittest.TestCase):
    def test_the_shift_stays_in_the_play(self):
        """8: play 0.1000000006; rounded to nine places it would be 0.100000001."""
        t = .1000000006
        ctx = context([], tol={"board_position_mm": [t, 0, 0]})
        a, b = box(J), box((2.345, -3, 0, 4, 5, 4))
        s = base._judge_pair(ctx, base.Pair("wall", "wall", a, b, occ.distance(a, b), play=t), .25)[2]
        self.assertLessEqual(abs(s[0]), t)

    def test_every_wall_that_is_met(self):
        """9: a cube of 1 in a box with 0.2 of room on all six sides, play 0.3: six walls, each by 0.255 + sqrt(3) * 0.3 - 0.2 = 0.5746."""
        obst = {}
        for i, k in itertools.product(range(3), (0, 1)):
            lo, hi = [-2.] * 3, [4.] * 3
            (lo if k else hi)[i] = 1.2 if k else -.2
            obst["XYZ"[i] + ("plus" if k else "minus")] = (*lo, *hi)
        f = comp((0, 0, 0, 1, 1, 1), obst, (.3, .3, .3))
        self.assertEqual((f.verdict, f.action.count("0.575 mm"), "more" in f.action.replace("little more", "")), ("FAIL", 6, False), f.action)
        for k in obst:
            self.assertIn(k, f.action)

    def test_two_steps_of_one_wall(self):
        """9: steps at 0.10 and 0.20, play 0.25: 0.255 + 0.25 - 0.10 = 0.405 and 0.305."""
        f = comp((0, 0, 0, 1, 4, 1), {"steps": one([occ.box((1.1, 0, -2), (2, 1, 3)), occ.box((1.2, 3, -2), (2, 4, 3)), occ.box((1.9, 0, -2), (3, 4, 3))])}, (.25, 0, 0))
        self.assertIn("0.406 mm", f.action)
        self.assertIn("0.306 mm", f.action)

    def test_two_sides_that_are_touched(self):
        """9: a slot as wide as the part: it is touched at x = 0 and x = 2."""
        slot = one([occ.box((-1, -1, -2), (0, 3, 3)), occ.box((2, -1, -2), (3, 3, 3)), occ.box((-1, 2.9, -2), (3, 4, 3))])
        f = comp((0, 0, 0, 2, 2, 1), {"slot": slot}, (.2, 0, 0))
        self.assertEqual({float(x) for x in re.findall(r"near \[([-\d.]+),", f.action)}, {0., 2.}, f.action)

    def test_the_other_leg(self):
        """10: three bodies of one part; the rib at 1.25..1.28 lies between two of them (0.55 and 0.05), play 0.28. Away from one is into the other: no direction."""
        legs = [occ.box((0, -.5, 1.6), (2, 0, 3.1)), occ.box((0, 0, 1.6), (.7, 2, 3.1)), occ.box((1.33, 0, 1.6), (2, 2, 3.1))]
        several = part(legs[0])
        several.bodies = [part(x).bodies[0] for x in legs]
        for p in (part(one(legs)), several):
            ctx = context(walls({"rib": (1.25, .5, 1.6, 1.28, 1.5, 3.1)}), {"J1": p}, tol={"board_position_mm": [.28, 0, 0]})
            f, = static.component_clearance(ctx, {"min_mm": .25}, static.component_pairs(ctx, 3.25)).findings
            self.assertEqual((f.verdict, "toward" in f.action), ("FAIL", False), f.action)

    def test_overlap_before_touch(self):
        """11: one body overlaps the wall by 0.2 and one touches it, in either order. And the margin is the same for both: 0 - 0.1 - 0.25."""
        for bodies in ([(0, 0, 0, 1.2, 1, 1), (0, 2, 0, 1, 3, 1)], [(0, 2, 0, 1, 3, 1), (0, 0, 0, 1.2, 1, 1)]):
            p = part(box(bodies[0]))
            p.bodies = [part(box(b)).bodies[0] for b in bodies]
            ctx = context(walls({"wall": (1, -1, -1, 2, 4, 2)}), {"J1": p}, tol={"board_position_mm": [.1, 0, 0]})
            f, = static.component_clearance(ctx, {"min_mm": .25}, static.component_pairs(ctx, 3.25)).findings
            self.assertEqual((f.reasons[0]["code"], f.measured["overlap_volume_mm3"]), ("interference", .2), f.action)
            self.assertIn("near [1, 2, 1]", f.action)
        self.assertEqual([round(comp(J, {"W": (x, -1, 0, 3, 3, 4)}, (.1, 0, 0), enclosure_profile_mm=.1).margin_mm, 6) for x in (2., 1.99)], [-.35, -.35])

    def test_points_that_are_not_real(self):
        """12: the cells find 0.20 at two rods 0.30 apart with 0.10 of play; the kernel then says 0 at points that are on neither."""
        a, b = occ.cylinder((0, 0, 0), (0, 0, 1), 1, 2), occ.cylinder((2.3, 0, 0), (0, 0, 1), 1, 2)
        true = occ.distance

        def wrong(s, t, prove=True):
            d = true(s, t, prove)
            return occ.Dist(0., (99, 99, 99), (99, 99, 99), real=False) if t is b and d.value < .29 else d
        ctx = context([], tol={"board_position_mm": [.1, 0, 0]})
        with mock.patch.object(occ, "distance", wrong):
            f, at, *_ = base._judge_pair(ctx, base.Pair("post", "post", a, b, true(a, b), play=.1), .25)
        self.assertNotIn(99, at.p1)
        self.assertNotEqual(f.verdict, "PASS")

    def test_two_rods(self):
        """13: axes r + r + 0.45 and 0.9 apart, play 0.2 and 1.5: 0.25 at (0.2, 0.9)."""
        for r in (5, 50):
            f = comp(occ.cylinder((0, 0, 1.6), (0, 0, 1), r, 2), {"rod": occ.cylinder((2 * r + .45, .9, 1.6), (0, 0, 1), r, 2)}, (.2, 1.5, 0), .26)
            self.assertEqual((f.verdict, f.measured["at_shift"]["value_mm"]), ("FAIL", .25), r)


class Page(unittest.TestCase):
    def test_only_the_path_gets_shorter(self):
        """14"""
        for said, want in (("model ${KIPRJMOD}/privateCAD/file.step", "model file.step"), ("model ../privateCAD/file.step", "model file.step"), (r"model C:\Users\a\privateCAD\file.step", "model file.step"),
                           ("model /tmp/privateCAD/file.step and shell/lid is too close", "model file.step and shell/lid is too close"), ("/tmp/CAD Files/file.step", "file.step"),
                           ("/tmp/secret/README and /tmp/other/a.step", "README and a.step"), ("3 mm/s, 1/2 of shell/lid", "3 mm/s, 1/2 of shell/lid")):
            self.assertEqual(report.without_folders({"message": said})["message"], want)


class Selectors(unittest.TestCase):
    def test_parts_that_are_not_there(self):
        ctx = context(walls({"lid": (0, 0, 9, 2, 2, 10)}), {"J1": part(box(J))}, tol={})
        ctx.asm.select_all = lambda sel: ([], list(sel))
        r = static.component_clearance(ctx, {"min_mm": .25, "parts": ["lidd"]}, {}, name="lid", side_slice="above")
        self.assertEqual((r.verdict, r.findings[0].reasons[0]["code"]), ("INCONCLUSIVE", "selector_unmatched"))

    def test_the_thickness_counts(self):
        """0.40 to the lid, the board may be 0.2 thicker: 0.20 < 0.255. Without it 0.40 is enough."""
        self.assertEqual([comp(J, {"lid": (0, 0, 3.5, 2, 2, 5)}, **t).verdict == "PASS" for t in ({}, {"board_thickness_mm": .2})], [True, False])


class SameKind(unittest.TestCase):
    """The same kinds of fault in checks that the review did not name."""

    def test_a_stroke_with_a_guessed_part(self):
        """The way is free for the board and for J1; of a part that is only a courtyard the height is guessed."""
        lane = test_pairs.LeftOut()
        for ev, want in (("exact", "PASS"), ("envelope", "PASS"), ("courtyard", "INCONCLUSIVE")):
            ctx = lane.scene()
            ctx.components["J1"] = part(occ.box((1, 1, 1.6), (3, 3, 4)), ev)
            self.assertEqual(lane.install(ctx, state="open")[0].verdict, want)
        ctx = lane.scene()
        ctx.asm.select_all = lambda names: ([], ["modul"])
        self.assertEqual(lane.install(ctx, state="open", modules_ride=["modul"])[0].verdict, "INCONCLUSIVE")

    def test_a_seat_that_is_not_certain(self):
        """0.04 of 0.05 is seated; when the registration may be off by 0.02 it can be 0.06."""
        stud = occ.cut(occ.cylinder((20, 15, -5.04), (0, 0, 1), 3., 5.), occ.cylinder((20, 15, -8), (0, 0, 1), 1.25, 14.))
        board = N(thickness=1.6, holes=[N(name="H4", ref="H4", x=20., y=15., diameter=3.2, kind="mounting", kind_basis="test")], footprints={}, outline=None)
        got = [mounting.mounting(context([solid("base", stud)], board=board, u_reg=u), {"screw_diameter_mm": 2.5, "min_radial_mm": .1, "seat_tolerance_mm": .05}).findings[0].verdict for u in (0., .02)]
        self.assertEqual(got, ["PASS", "INCONCLUSIVE"])

    def test_a_mate_at_its_limit(self):
        """The module's low face is d under the pads (z 1.6): engagement d, 0.50 at most. 0.503 is outside by less than the band; 0.49 with 0.02 of registration can be 0.51."""
        for d, u, want in ((.49, 0., "PASS"), (.503, 0., "INCONCLUSIVE"), (.49, .02, "INCONCLUSIVE"), (.52, 0., "FAIL")):
            fp = N(x=0., y=0., rot=0., side="top", pads=[N(x=-1., y=0.), N(x=1., y=0.)])
            m = solid("mod", occ.box((-2, -1, 1.6 - d), (2, 1, 5)))
            ctx = context([m], board=N(thickness=1.6, footprints={"J5": fp}), u_reg=u)
            ctx.asm.select_all = lambda names, m=m: ([m], [])
            f, = consistency.mates(ctx, [{"board": "J5", "module": ["mod"], "engagement_mm": [0., .5]}]).findings
            self.assertEqual(f.verdict, want, (d, u, f.reasons))


class AgainstSamples(unittest.TestCase):
    """Boxes: the gap at a shift is exact arithmetic. No PASS and no bound may be beaten by any sampled shift, and no FAIL may stand where every shift has the room (the smallest gap of two boxes is
    reached with every axis at an end of its play or where the ranges overlap, so the samples hold the ends)."""

    @staticmethod
    def gap(a, b, s=(0, 0, 0)):
        return math.hypot(*(max(0., a[i] + s[i] - b[i + 3], b[i] - a[i + 3] - s[i]) for i in range(3)))

    def test_boxes(self):
        rnd, seen = random.Random(int(os.environ.get("MCECAD_SEED", 2512))), {}
        u = lambda a, b: round(rnd.uniform(a, b), 3)
        for k in range(int(os.environ.get("MCECAD_SCENES", 48))):
            kind = ("components", "above", "below", "edge", "screw", "access")[k % 6]
            play = tuple(rnd.choice((0., u(.02, .5), u(.5, 4.) if k % 5 == 0 else u(.02, .3))) for _ in range(3))
            red, req = rnd.choice((0., u(.02, .2))), u(.1, .4)
            shifts = list(itertools.product(*(np.linspace(-t, t, 9) if t else (0.,) for t in play)))
            obst, near = {}, sum(play) + red + req
            body = {"below": (0, 0, -2, 2, 2, 0), "edge": (0, 0, .02, 10, 10, 1.58), "access": (9, -1, 3, 14, 1, 5)}.get(kind, J)
            for n in range(rnd.choice((1, 2, 3))):
                i, up_, g = rnd.randrange(2 if kind in ("edge", "screw") else 3), rnd.random() < .5, u(0., 1.6 * near)
                lo = [body[j] + u(-1., 1.) for j in range(3)]
                hi = [max(lo[j] + .3, body[j + 3] + u(-1., 1.)) for j in range(3)]
                if kind == "edge" and rnd.random() < .6:
                    lo[2] = u(1.6, 2.)
                    hi[2] = 3.
                if up_:
                    lo[i], hi[i] = body[i + 3] + g, body[i + 3] + g + 1
                else:
                    lo[i], hi[i] = body[i] - g - 1, body[i] - g
                obst[f"w{n}"] = tuple(round(x, 4) for x in (*lo, *hi))
            kw = {"play": play, "enclosure_profile_mm": red}
            if kind == "edge":
                f = edge(obst, req=req, **kw)
                # the faces of the edge beside what is in the band at that shift
                sides = [(0, 0, 10, 0), (10, 0, 10, 10), (0, 10, 10, 10), (0, 0, 0, 10)]

                def least(s):
                    out = [math.inf]
                    for w in obst.values():
                        z0, z1 = max(w[2], .02 + s[2]), min(w[5], 1.58 + s[2])
                        if z1 - z0 > 1e-6:
                            out += [math.hypot(max(0., x0 + s[0] - w[3], w[0] - x1 - s[0]), max(0., y0 + s[1] - w[4], w[1] - y1 - s[1])) for x0, y0, x1, y1 in sides]
                    return min(out)
            elif kind == "screw":
                f = screw(obst, req=req, **kw)

                def least(s):                                                    # a disc of 2.75 over z 1.6..3.6
                    return min(math.hypot(max(0., math.hypot(max(0., w[0] - s[0], s[0] - w[3]), max(0., w[1] - s[1], s[1] - w[4])) - 2.75), max(0., w[2] - 3.6 - s[2], 1.6 + s[2] - w[5])) for w in obst.values())
            else:
                f = access(obst, (4, -1, 3, 9, 1, 5), min_mm=req, expect_wall=False, **{k_: v for k_, v in kw.items() if k_ == "play"}) if kind == "access" else comp(body, obst, req=req, side=None if kind == "components" else kind, **kw)

                def least(s):
                    return min(self.gap(body, w, s) for w in obst.values())
            worst = min(map(least, shifts)) - (0. if kind == "access" else red)
            why = (k, kind, play, red, req, obst, f.verdict, bound(f), worst, f.reasons)
            seen[kind, f.verdict] = seen.get((kind, f.verdict), 0) + 1
            if f.verdict == "PASS":
                self.assertGreaterEqual(worst, req - 1e-6, why)
            if f.verdict == "FAIL" and kind not in ("edge", "screw"):                               # (there the closest shift can lie between two samples)
                self.assertLess(worst, req, why)
            shown = f.bounds if kind == "edge" else [] if bound(f) is None else [bound(f)]           # (the edge has a finding for each of its sides)
            if shown:
                self.assertLessEqual(min(shown), worst + 1e-6, why)
            if kind in ("components", "above", "below", "access") and worst >= req + .005 + sum(play):
                self.assertEqual(f.verdict, "PASS", why)
        for kind in ("components", "above", "below", "edge", "screw", "access"):
            self.assertTrue({v for k_, v in seen if k_ == kind} >= {"PASS", "FAIL"}, seen)


if __name__ == "__main__":
    unittest.main()
