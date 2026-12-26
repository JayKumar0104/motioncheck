"""Audit of rc3, finding 1: which pair does a finding name? Two walls: Y 0.30 away, X 0.31 away, and the board may move +/-0.20 along X; 0.20 is required. The FAIL was right (X comes to
0.11), but title, parts, place, highlight and advice named Y, the closest pair as drawn, "apart by 0.000 mm". Now every pair is judged by itself, and the finding is that of the
pair that decides. The property: with the named pair alone the same verdict stands for the same reason; without it that reason is gone; and the verdict of all is the worst of the single ones."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ  # noqa: E402
from mcecad.checks.base import ORDER  # noqa: E402
from tests.test_amounts import N, Components, Edges, context, part, shift, solid  # noqa: E402
from mcecad.checks import motion, mounting, static  # noqa: E402


def finding(obstacles, comp, req, **kw):
    ctx = context(obstacles, {"J1": comp}, **kw)
    f, = static.component_clearance(ctx, {"min_mm": req}, static.component_pairs(ctx, req + 3.0)).findings
    return f


def names_of(f):
    """Every place of a finding that names an obstacle, or shows one."""
    return {"title": f.title.split(" to ")[1].split(" (")[0], "subject": f.subjects["assembly_solids"][0], "highlight": f.viewer["highlight"][1].removeprefix("solid:"),
            "geometry": f.evidence["geometry"][1].split(" (")[0]}


class LeftOut(unittest.TestCase):
    """Independent review of the rc4 packages, W1, the class: a check that leaves out a solid says so by name. By hand: a board of 20 x 20 x 1.6 goes up 30 mm; a bar over it at Z = 10 is in the way
    after 8.4 mm, and a wall 5 mm beside it never is."""

    def scene(self, **kw):
        bar, wall = solid("top/bar", occ.box((5, 5, 10), (15, 15, 12))), solid("wall", occ.box((25, 0, -5), (27, 20, 40)))
        ctx = context([bar, wall, *kw.get("more", [])])
        ctx.board_solid = occ.box((0, 0, 0), (20, 20, 1.6))
        ctx.board, ctx.normal = N(thickness=1.6, outline=N(outer=None, cutouts=[])), (0.0, 0.0, 1.0)
        ctx.asm.select = lambda n: [s for s in ctx.asm.solids if s.name == n or s.path == n]
        ctx.asm.select_all = lambda ns: ([s for n in ([ns] if isinstance(ns, str) else ns) for s in ctx.asm.select(n)], [])
        ctx.project = N(states={"open": {"absent_paths": ["top/bar"]}})
        return ctx

    def install(self, ctx=None, **cfg):
        f, = motion.install(ctx or self.scene(), {"min_mm": 0.2, "travel_mm": 30.0, "direction": [0, 0, 1], **cfg}).findings
        return f, f.information.get("not_checked")

    def test_installation(self):
        f, left = self.install()
        self.assertEqual((f.verdict, left), ("FAIL", None))                                        # it looked at everything
        for cfg, why in (({"ignore": ["top/bar"]}, "left out by ignore of [checks.install]"), ({"state": "open"}, "absent in state 'open'")):
            with self.subTest(why):
                f, left = self.install(**cfg)
                self.assertEqual((f.verdict, left), ("PASS", ["top/bar: " + why]))
                self.assertEqual(f.evidence["obstacles"], ["wall"])
        bar, screw, line, skin = (solid(n, occ.box((5, 5, 10), (15, 15, 12))) for n in ("m", "screw", "line", "skin"))
        bar.role, screw.role, line.role, skin.kind = "modules", "fasteners", "ignore", "shell"
        ctx = self.scene(more=[bar, screw, line, skin])
        ctx.asm.solids[0].role = "board_parts"                                                     # (the board's own part is no obstacle, and nothing that was left out)
        f, left = self.install(ctx)
        self.assertEqual(left, ["m: this check does not look at parts of the role modules", "screw: this check does not look at parts of the role fasteners",
                                "line: declared as not physical (role ignore)", "skin: it is not a closed solid"])
        f, left = self.install(ctx, modules_ride=["m"])                                            # what moves with the board is its subject
        self.assertEqual([x.split(":")[0] for x in left], ["screw", "line", "skin"])

    def test_components(self):
        """A list of `parts`, and a contact that is allowed for one part only."""
        ctx = self.scene()
        ctx.components = {"U1": part(occ.box((6, 6, 1.6), (9, 9, 4))), "U2": part(occ.box((10, 6, 1.6), (13, 9, 4)))}

        def left(cfg, **kw):
            return {f.subjects["components"][0]: f.information.get("not_checked") for f in static.component_clearance(ctx, {"min_mm": 0.2, **cfg}, static.component_pairs(ctx, 3.2, **kw), "lid").findings}
        self.assertEqual(left({}), {"U1": None, "U2": None})
        self.assertEqual(left({"parts": ["wall"]}), {r: ["top/bar: not among the parts of [checks.lid]"] for r in ("U1", "U2")})
        self.assertEqual(left({}, allow=[("U1", "top/bar")]), {"U1": ["top/bar: its contact with U1 is declared as allowed ([[mate]] or allow_contact)"], "U2": None})

    def test_the_state_of_a_check_of_the_parts(self):
        """Independent review of the rc5 packages (N1): with `state = "open"` the finding said "not checked: wall_b, absent in state 'open'" beside "FAIL U1 to wall_b": the state was ignored. By hand: the
        bar stands 6 mm over U1, 0.2 is asked for; a lid lies in it and is absent in the open state. And for every state and every part of the check: no solid is named as not checked by a
        finding that names it as what decides, or measured a gap to it."""
        lid, wall = solid("lid", occ.box((6, 6, 3), (9, 9, 5))), solid("side", occ.box((9.1, 6, 0), (12, 9, 5)))
        ctx = self.scene(more=[lid, wall])
        ctx.components = {"U1": part(occ.box((6, 6, 1.6), (9, 9, 4)))}
        ctx.project = N(states={"open": {"absent_paths": ["lid"]}, "bare": {"absent_paths": ["lid", "side"]}})
        seen = set()
        for state, looked, verdict in ((None, "lid", "FAIL"), ("open", "side", "FAIL"), ("bare", None, "PASS")):
            for side in (None, "above"):
                with self.subTest(state=state, side=side):
                    f, = static.component_clearance(ctx, {"min_mm": 0.2, **({"state": state} if state else {})}, static.component_pairs(ctx, 3.2), "lid", side_slice=side).findings
                    left = [x.split(": ")[0] for x in f.information.get("not_checked") or []]
                    self.assertEqual((f.verdict, left), (verdict, ctx.project.states[state]["absent_paths"] if state else []))
                    named = [*(f.subjects.get("assembly_solids") or []), *(f.evidence.get("geometry") or [])]
                    self.assertEqual([x for x in left if any(x in str(y) for y in named)], [])
                    if looked:
                        self.assertIn(looked, f.subjects["assembly_solids"])
                    seen.add(f.verdict)
        self.assertEqual(seen, {"FAIL", "PASS"})

    def test_the_result_and_the_terminal(self):
        import contextlib
        import io

        from mcecad import cli, run
        f, _left = self.install(ignore=["top/bar"])
        res = {"verdict": "PASS", "status": "ok", "checks": [{"check": "install", "title": "t", "verdict": "PASS", "counts": {"PASS": 1, "FAIL": 0, "INCONCLUSIVE": 0}, "findings": [f.as_dict()]}]}
        said = "top/bar: left out by ignore of [checks.install]"
        self.assertEqual(run.information_summary(res)["not_checked"], [said])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.brief(res)
        self.assertIn("not checked: " + said, out.getvalue())


class Margins(unittest.TestCase):
    """Set C of the independent test designer, C-E3: a boss 0.4 mm too low was a FAIL with a margin of +0.25, that of the screw's room. The margin, the limit and the place of a finding are those of
    the rule that decides: of a FAIL the margin is negative, or there is none."""

    def hole(self, dx=0.0, low=0.0, room=0.1, tol=None):
        stud = occ.cut(occ.cylinder((20 + dx, 15, -5 - low), (0, 0, 1), 3.0, 5.0), occ.cylinder((20 + dx, 15, -8), (0, 0, 1), 1.25, 14.0))
        board = N(thickness=1.6, holes=[N(name="H4", ref="H4", x=20.0, y=15.0, diameter=3.2, kind="mounting", kind_basis="test")], footprints={}, outline=None)
        return mounting.mounting(context([solid("base", stud)], board=board, tol=tol), {"screw_diameter_mm": 2.5, "min_radial_mm": room, "seat_tolerance_mm": 0.05}).findings[0]

    def test_a_boss_that_is_too_low(self):
        """By hand: the room is 1.6 - 1.25 = 0.35, at least 0.1: +0.25. The seat is 0.4 low, at most 0.05: -0.35. Off by 0.45 as well, the room is -0.1: -0.2, and the seat still decides."""
        f = self.hole(low=0.4)
        self.assertEqual((f.verdict, round(f.margin_mm, 6), f.reasons[0]["code"]), ("FAIL", -0.35, "not_seated"))
        self.assertEqual(f.measured["decides"], {"quantity": "seating_gap", "value_mm": 0.4, "limit_mm": 0.05, "sense": "max"})
        self.assertEqual((f.requirement["kind"], f.requirement["max_mm"]), ("seating_gap", 0.05))
        self.assertAlmostEqual(f.location["points"][0][2] - f.location["points"][1][2], 0.4, places=4)
        self.assertEqual(f.measured["radial_clearance_mm"], 0.35)                       # (it stays in the record, under its own name)
        good = self.hole()
        self.assertEqual((good.verdict, round(good.margin_mm, 6)), ("PASS", 0.25))
        f = self.hole(dx=0.45, low=0.4)
        self.assertEqual((f.verdict, round(f.margin_mm, 6), f.reasons[0]["code"]), ("FAIL", -0.35, "not_seated"))
        f = self.hole(dx=0.45, low=0.1)                                                  # the seat -0.05, the room -0.2: the room
        self.assertEqual((f.verdict, round(f.margin_mm, 6), f.measured["decides"]["quantity"]), ("FAIL", -0.2, "screw_room"))
        self.assertIn("not_seated", [r["code"] for r in f.reasons])

    def test_every_failure(self):
        """Random holes, walls and plays: a FAIL has a negative margin or none; what passes has none that is negative; a case of the play that fails brings its own."""
        rnd, seen = random.Random(48), set()
        for _ in range(40):
            f = self.hole(rnd.choice((0.0, rnd.uniform(0, 0.6))), rnd.choice((0.0, rnd.uniform(0, 0.5))), rnd.uniform(0.02, 0.2))
            self.margin(f, seen)
        block = part(occ.box((0, 0, 0), (2, 2, 1)))
        for _ in range(60):
            g, play = rnd.uniform(-0.1, 0.6), rnd.choice((0.0, 0.2))
            f = finding([solid("X", occ.box((2 + g, -5, -1), (4 + g, 5, 2)))], block, 0.2, tol={"board_position_mm": [play, 0.0, 0.0]})
            self.margin(f, seen)
            if f.verdict == "FAIL" and g >= 0.2:                                         # clear as drawn: only the play takes it below
                self.assertAlmostEqual(f.margin_mm, g - play - 0.2, places=3)
                seen.add("play")
        self.assertLessEqual({"FAIL", "PASS", "play", "seating_gap", "screw_room"}, seen)

    def margin(self, f, seen):
        seen |= {f.verdict, (f.measured.get("decides") or {}).get("quantity")}
        if f.verdict == "FAIL":
            self.assertTrue(f.margin_mm is None or f.margin_mm < 0, (f.margin_mm, f.reasons))
        elif f.verdict == "PASS":
            self.assertGreaterEqual(f.margin_mm, 0)


class Named(unittest.TestCase):
    def test_the_case_of_the_audit(self):
        block = part(occ.box((0, 0, 0), (2, 2, 1)))
        x, y = solid("X", occ.box((2.31, -5, 0), (4, 2.2, 1))), solid("Y", occ.box((-5, 2.30, 0), (7, 4, 1)))
        tol = {"board_position_mm": [0.2, 0.0, 0.0]}
        both, one, other = (finding(some, block, 0.2, tol=tol) for some in ([y, x], [x], [y]))
        self.assertEqual((both.verdict, one.verdict, other.verdict), ("FAIL", "FAIL", "PASS"))
        self.assertEqual(set(names_of(both).values()), {"X"})
        self.assertEqual((both.location["shift_mm"], both.location["shifted"], both.measured["overlap"]), ([0.2, 0.0, 0.0], ["board", "component:J1"], False))
        p, q = both.location["points"]
        self.assertAlmostEqual(q[0] - p[0], 0.11, places=4)                          # the two points of X at that shift, on faces that look at each other
        self.assertEqual((p[0], q[0]), (2.2, 2.31))
        self.assertEqual((both.measured["value_mm"], both.measured["at_shift"]["value_mm"], both.tolerance["worst_checked_mm"]), (0.31, 0.11, 0.11))
        self.assertIn("X with the board shifted by [0.2, 0.0, 0.0] mm", " ".join(r["message"] for r in both.reasons))
        self.assertTrue(both.action.startswith("X has to give way near [2.31, "), both.action)
        self.assertIn("by at least 0.096 mm toward +X", both.action)                 # 0.2 + 0.005 + 0.2 - 0.31
        self.assertNotIn("Y", both.action.replace("+Y", ""))
        self.assertEqual(finding([y, shift(x, (0.096, 0, 0))], block, 0.2, tol=tol).verdict, "PASS")
        self.assertNotIn("shift_mm", other.location)

    def test_random_scenes(self):
        rnd, seen = random.Random(20261225), set()
        block = part(occ.box((0, 0, 0), (2, 2, 1)))
        for _ in range(120):
            play = [rnd.choice((0.0, 0.0, rnd.uniform(0.05, 0.3))) for _ in range(3)]
            tol, reg, req = {"board_position_mm": play, "enclosure_profile_mm": rnd.choice((0.0, 0.05))}, rnd.choice((0.0, 0.0, 0.04)), 0.2
            g = [rnd.choice((rnd.uniform(-0.1, 0.25), rnd.uniform(0.2, 0.8))) for _ in range(3)]
            some = [solid("X", occ.box((2 + g[0], -5, -1), (4 + g[0], 2.05, 2))), solid("Y", occ.box((-5, 2 + g[1], -1), (2.05, 4 + g[1], 2))), solid("Z", occ.box((-1, -1, 1 + g[2]), (2.05, 2.05, 3 + g[2])))]
            some = rnd.sample(some, rnd.choice((2, 3, 3)))
            f = finding(some, block, req, tol=tol, u_reg=reg)
            alone = {o.name: finding([o], block, req, tol=tol, u_reg=reg) for o in some}
            self.assertEqual(f.verdict, max((x.verdict for x in alone.values()), key=ORDER.get), (g, play))
            name, = set(names_of(f).values())
            said = [(r["code"], r["message"]) for r in f.reasons]
            self.assertEqual((alone[name].verdict, [(r["code"], r["message"]) for r in alone[name].reasons]), (f.verdict, said))
            if f.location["points"][0] != f.location["points"][1]:                                     # (where they touch or overlap the kernel gives any of the points that do)
                self.assertEqual(alone[name].location["points"], f.location["points"])
            if f.verdict == "PASS":
                self.assertEqual(f.action, "")
                continue
            rest = [o for o in some if o.name != name]
            without = finding(rest, block, req, tol=tol, u_reg=reg)
            self.assertNotEqual(set(names_of(without).values()), {name})
            self.assertLessEqual(ORDER[without.verdict], ORDER[f.verdict])
            told = {o.name for o in some if f"{o.name} has to give way" in f.action or f"raise {o.name} " in f.action or f"{o.name} and J1 " in f.action or f"{o.name} by " in f.action or
                    f"{o.name} (touches or overlaps)" in f.action}
            self.assertEqual(told, {n for n, x in alone.items() if x.verdict != "PASS"}, f.action)      # each that fails by itself is told, and no other one
            self.assertNotIn("0.000 mm toward", f.action)
            nearest = min(alone, key=lambda n: alone[n].measured["value_mm"])
            seen.add((f.verdict, name == nearest))
        self.assertTrue({("FAIL", True), ("FAIL", False)} <= seen, seen)

    def test_an_exact_failure_behind_an_envelope(self):
        """The closest body is an envelope, which shows no violation; an exact body of the same part, farther away, does."""
        far, close = part(occ.box((0, 0, 0), (2, 2, 1))), part(occ.box((0, 0, 0), (2, 2, 1.05)), "envelope")
        far.bodies = [*close.bodies, *far.bodies]
        f = finding([solid("lid", occ.box((-1, -1, 1.1), (3, 3, 2)))], far, 0.2)
        self.assertEqual(f.verdict, "FAIL")
        self.assertEqual(f.measured["value_mm"], 0.1)


class Others(unittest.TestCase):
    """The same rule in the other checks that look at several obstacles."""

    def test_the_edge_of_the_board(self):
        ed = Edges()
        walls = [solid("near", occ.box((-3, 30.30, -5), (43, 33, 5))), solid("side", occ.box((40.31, -3, -5), (43, 30.2, 5)))]
        res = static.perimeter(context(walls, tol={"board_position_mm": [0.2, 0.0, 0.0]}, board=ed.board()), {"min_mm": 0.2})
        bad = [f for f in res.findings if f.verdict != "PASS"]
        self.assertTrue(bad)
        for f in bad:
            self.assertEqual((f.subjects["assembly_solids"], f.viewer["highlight"], f.location["shift_mm"]), (["side"], ["solid:side"], [0.2, 0.0, 0.0]), f.title)
            self.assertIn("side", f.title)
            self.assertIn("toward +X", f.action)

    def test_the_head_of_a_screw(self):
        from types import SimpleNamespace as N
        from mcecad.checks import mounting
        hole = N(name="H1", ref="H1", x=0.0, y=0.0, diameter=3.2, kind="mounting", kind_basis="test")
        walls = [solid("near", occ.box((-9, 3.05, -2), (9, 5, 20))), solid("side", occ.box((3.06, -9, -2), (5, 2.9, 20)))]
        f = mounting.screw_access(context(walls, tol={"board_position_mm": [0.2, 0, 0]}, board=N(thickness=1.6, holes=[hole], footprints={})),
                                  {"min_mm": 0.2, "head_diameter_mm": 5.5, "head_height_mm": 2.0}).findings[0]
        self.assertEqual((f.verdict, f.subjects["limit"], f.measured["limit"], f.location["shift_mm"]), ("FAIL", "side", "side", [0.2, 0.0, 0.0]))
        self.assertTrue(f.action.startswith("side has to give way"), f.action)
        self.assertNotIn("near", f.action)


if __name__ == "__main__":
    unittest.main()
