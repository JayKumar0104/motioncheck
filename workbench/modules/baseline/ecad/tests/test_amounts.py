"""An amount that is recommended has to be enough: carried out in the direction that the sentence names it gives a PASS, and with 0.002 mm less it
does not. The sentences are read as a user reads them; nothing else of the finding is used. judge(): PASS when what is proven of the gap, less the
tolerances and the registration's uncertainty, is at least the requirement plus the band (0.005 mm), so the gap that has to be there is
    G = min + band + u,   u = exact offsets + |board position tolerance| + registration,
and the amount G - gap, rounded up to thousandths after 0.000002 mm for the kernel. Before, 0.1 mm of gap against 0.3 said "raise by 0.200 mm": 0.2 + 0.1
= 0.3 is within the band, no PASS; and tolerances were left out of every FAIL."""
import math
import random
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ  # noqa: E402
from mcecad.checks import motion, mounting, static  # noqa: E402
from mcecad.checks.base import Ctx, up  # noqa: E402

BAND = 0.005
MM = r"(?:at least )?(\d+\.\d{3}) mm(?: \(enough[^)]*\))?"
DIR = r"([+-][XYZ]|\(-?\d\.\d+, -?\d\.\d+, -?\d\.\d+\))"
AXES = {s + a: [(1 if s == "+" else -1) * (i == k) for k in range(3)] for i, a in enumerate("XYZ") for s in "+-"}


def way(text):
    return np.array(AXES[text] if text in AXES else [float(x) for x in text.strip("()").split(",")], float)


def solid(name, shape):
    return N(shape=shape, path=name, name=name, bbox=occ.bbox(shape), kind="solid", role="enclosure")


def shift(ob, v):
    return solid(ob.name, occ.moved(ob.shape, occ.mat_translate(tuple(float(x) for x in v))))


def part(shape, evidence="exact"):
    from mcecad.geometry import Body
    b = Body(shape, evidence, "a model")
    b.bbox = occ.bbox(shape)
    return N(bodies=[b], evidence=evidence, proves=evidence in ("exact", "envelope"), basis="a model", info_class="measured", notes=[], side="top", footprint=None)


def context(obstacles, comps=None, tol=None, u_reg=0.0, T=None, board=None):
    ctx = Ctx(N(states={}), board or N(thickness=1.6), N(T=occ.mat_identity() if T is None else T, uncertainty_mm=u_reg, method="explicit"), N(solids=list(obstacles)), comps or {}, None, tol or {}, BAND)
    return ctx


def tilt(a, axis):
    """A rigid motion: turned by a degrees about X or Y."""
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    M = np.eye(4)
    i, j = (1, 2) if axis == "X" else (2, 0)
    M[i, i], M[i, j], M[j, i], M[j, j] = c, -s, s, c
    return M


class Components(unittest.TestCase):
    """A part of 10 x 10 x 2 over the board, under or beside enclosure solids."""

    def run_check(self, obstacles, comp, req, **kw):
        ctx = context(obstacles, {"U1": comp}, **kw)
        pairs = static.component_pairs(ctx, req + 3.0)
        res = static.component_clearance(ctx, {"min_mm": req}, pairs)
        self.assertEqual(len(res.findings), 1)
        return res.findings[0]

    def advice(self, f, names):
        """{obstacle: (amount, direction)} as the sentence says it; the normal of the board is Z in these scenes."""
        out = {}
        m = re.search(rf"^(raise|lower) (\w+) (?:over|under) U1 by {MM}", f.action)
        if m:
            out[m[2]] = float(m[3]), way("+Z" if m[1] == "raise" else "-Z")
        m = re.search(rf"^(\w+) has to give way near \[[^\]]*\] by {MM} toward {DIR}, or U1 as much the other way", f.action)
        if m:
            out[m[1]] = float(m[2]), way(m[3])
        for who, mm, d in re.findall(rf"(\w+) by {MM} toward {DIR}", f.action.split("Also too close: ")[1]) if "Also too close: " in f.action else ():
            out[who] = float(mm), way(d)
        self.assertEqual(set(out), names, f.action)
        return out

    def carried_out(self, obstacles, comp, req, exact=True, **kw):
        before = self.run_check(obstacles, comp, req, **kw)
        self.assertNotEqual(before.verdict, "PASS")
        told = self.advice(before, {o.name for o in obstacles})
        after = self.run_check([shift(o, told[o.name][0] * told[o.name][1]) for o in obstacles], comp, req, **kw)
        self.assertEqual(after.verdict, "PASS", (before.action, after.action, after.reasons))
        for o in obstacles:                                                  # each of them is needed, and to 0.002 mm
            less = self.run_check([shift(x, (told[x.name][0] - (0.002 if x is o else 0.0)) * told[x.name][1]) for x in obstacles], comp, req, **kw)
            if exact:
                self.assertNotEqual(less.verdict, "PASS", (o.name, before.action))
        self.assertEqual("at least" in before.action, exact, before.action)
        return before, told

    def lid(self, gap, name="lid"):
        return solid(name, occ.box((-10, -10, 2 + gap), (20, 20, 3 + gap)))

    def test_known(self):
        chip = part(occ.box((0, 0, 0), (10, 10, 2)))
        for gap, tol, amount, verdict in ((0.1, {}, 0.206, "FAIL"), (0.1, {"enclosure_profile_mm": 0.1, "board_position_mm": [0, 0, 0.05]}, 0.356, "FAIL"),
                                          (0.4, {"enclosure_profile_mm": 0.1, "board_position_mm": [0, 0, 0.05]}, 0.056, "FAIL"),          # 0.25 in the worst place: demonstrated
                                          (0.452, {"enclosure_profile_mm": 0.1, "board_position_mm": [0, 0, 0.05]}, 0.004, "INCONCLUSIVE")):   # 0.302: within the band
            f, told = self.carried_out([self.lid(gap)], chip, 0.3, tol=tol)
            self.assertEqual((f.verdict, told["lid"][0]), (verdict, amount), f.action)
            self.assertTrue(f.action.startswith(f"raise lid over U1 by at least {amount:.3f} mm, or use a part that is as much lower"), f.action)

    def test_random_scenes(self):
        rnd, seen = random.Random(20261224), set()
        chip = part(occ.box((0, 0, 0), (10, 10, 2)))
        for n in range(60):
            req, reg = round(rnd.choice((0.0, 0.2, rnd.uniform(0.05, 0.8))), rnd.choice((2, 3, 6))), rnd.choice((0.0, 0.0, rnd.uniform(0, 0.1)))
            k = rnd.randrange(3)
            play = [0.0, 0.0, 0.0]
            play[k] = rnd.choice((0.0, rnd.uniform(0.01, 0.2)))
            tol = {"enclosure_profile_mm": rnd.choice((0.0, rnd.uniform(0.01, 0.2))), "component_profile_mm": rnd.choice((0.0, 0.05)), "board_position_mm": play}
            need = req + BAND + tol["enclosure_profile_mm"] + tol["component_profile_mm"] + play[k] + reg
            g = max(rnd.uniform(0.0, 0.98) * need, 0.0011)
            lo, hi = [-15, -15, -15], [25, 25, 17]                                                  # an obstacle on the side k, as wide as the part and more
            up_ = rnd.random() < 0.5
            size = (10, 10, 2)
            lo[k], hi[k] = (size[k] + g, size[k] + g + 1) if up_ else (-g - 1, -g)
            f, told = self.carried_out([solid("wall", occ.box(lo, hi))], chip, req, tol=tol, u_reg=reg)
            want = [0.0] * 3
            want[k] = 1.0 if up_ else -1.0
            self.assertEqual(list(told["wall"][1]), want, f.action)
            self.assertTrue(need - g <= told["wall"][0] <= need - g + 0.0010021, (need - g, f.action))
            seen.add((f.verdict, k, up_))
        self.assertEqual({v for v, *_ in seen}, {"FAIL", "INCONCLUSIVE"})
        self.assertEqual(len({x[1:] for x in seen}), 6)

    def test_a_slanted_face_and_a_round_part(self):
        """The closest line is not along an axis: the sentence names its direction, and not "raise"."""
        rnd = random.Random(7)
        for shape in (occ.box((-5, -5, 0), (5, 5, 2)), occ.cylinder((-8, 0, 0), (1, 0, 0), 2.0, 16.0)):
            for a in (12.0, 30.0, 60.0):
                gap = rnd.uniform(0.05, 0.28)
                slab = occ.moved(occ.box((-30, -30, 0), (30, 30, 1)), tilt(a, "X"))
                far = occ.moved(slab, occ.mat_translate((0, 0, 20)))
                d = occ.distance(shape, far).value                                                         # bring it to the gap, along its own normal
                nn = np.array([0, -math.sin(math.radians(a)), math.cos(math.radians(a))])
                wall = solid("wall", occ.moved(far, occ.mat_translate(tuple(-(d - gap) * nn))))
                f, told = self.carried_out([wall], part(shape), 0.3)
                self.assertRegex(f.action, r"^wall has to give way near .* by at least ")
                self.assertGreater(float(told["wall"][1] @ nn), 0.999999)

    def test_every_obstacle_that_is_too_close(self):
        chip = part(occ.box((0, 0, 0), (10, 10, 2)))
        walls = [self.lid(0.1), solid("left", occ.box((-1.25, -1, -1), (-0.25, 11, 1.5))), solid("back", occ.box((-0.1, 10.05, -1), (10, 11, 1.5)))]
        f, told = self.carried_out(walls, chip, 0.3)
        self.assertEqual({k: v[0] for k, v in told.items()}, {"back": 0.256, "lid": 0.206, "left": 0.056}, f.action)

    def test_the_play_of_the_board_in_more_directions_than_one(self):
        """Counted in full (sqrt(x2 + y2 + z2)) it is enough; the cells may settle for less, so the sentence does not say "at least"."""
        chip = part(occ.box((0, 0, 0), (10, 10, 2)))
        f, told = self.carried_out([self.lid(0.2)], chip, 0.3, exact=False, tol={"board_position_mm": [0.1, 0.1, 0.05]})
        self.assertAlmostEqual(told["lid"][0], up(0.305 + 0.15 - 0.2), places=9)
        self.assertIn("(enough; ", f.action)

    def test_a_second_place_that_is_as_close(self):
        """A part in a slot of one solid, 0.1 free on both sides: what is named is right for the one side, and to move the solid by it is no PASS. The sentence says for what it is."""
        chip = part(occ.box((0, 0, 0), (10, 10, 2)))
        slot = solid("housing", occ.cut(occ.box((-5, -5, -5), (15, 15, 5)), occ.box((-0.1, -9, -9), (10.1, 19, 9))))
        f = self.run_check([slot], chip, 0.3)
        told = self.advice(f, {"housing"})
        self.assertEqual(told["housing"][0], 0.206)
        self.assertNotEqual(self.run_check([shift(slot, told["housing"][0] * told["housing"][1])], chip, 0.3).verdict, "PASS")
        wide = solid("housing", occ.cut(occ.box((-5, -5, -5), (15, 15, 5)), occ.box((-0.306, -9, -9), (10.306, 19, 9))))       # both sides give way by it
        self.assertEqual(self.run_check([wide], chip, 0.3).verdict, "PASS")
        self.assertRegex(f.action, r"Amounts are for the places named alone: the same parts can be as close elsewhere, so check again after the change$")
        self.assertNotIn("PASS", f.action)

    def test_an_overlap_has_no_amount_to_move(self):
        chip, req = part(occ.box((0, 0, 0), (10, 10, 2))), 0.5
        rods = part(occ.cylinder((-8, 0, 0), (1, 0, 0), 2.0, 16.0)), [solid("lid", occ.cylinder((0, -8, 1.0), (0, 1, 0), 2.0, 16.0))]
        for comp, obst in ((chip, [self.lid(-2.0 + 1e-3)]), (chip, [self.lid(-0.25)]), rods):
            f = self.run_check(obst, comp, req)
            self.assertEqual(f.verdict, "FAIL")
            self.assertNotRegex(f.action, r"\b(raise|lower|move)\b.* by ", f.action)
            gap = float(re.search(rf"overlap.*: separate them, so that a gap of {MM} remains", f.action)[1])
            self.assertEqual(gap, 0.506)
            self.assertIn(f"{f.measured['overlap_extent_mm']:.3f} mm", f.action)
            self.assertIn("not how far", f.action)
        for g, want in ((gap, True), (gap - 0.002, False)):
            self.assertEqual(self.run_check([self.lid(g)], chip, req).verdict == "PASS", want)
        f = self.run_check([self.lid(0.0)], chip, req)                        # they touch: no shared volume
        self.assertRegex(f.action, rf"^lid and U1 touch: separate them, so that a gap of {MM} remains")

    def test_geometry_that_proves_nothing(self):
        f = self.run_check([self.lid(0.1)], part(occ.box((0, 0, 0), (10, 10, 2)), "courtyard"), 0.3)
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        self.assertIn("proves no PASS", f.action)
        f = self.run_check([self.lid(1.0)], part(occ.box((0, 0, 0), (10, 10, 2)), "courtyard"), 0.3)
        self.assertNotIn("0.000", f.action)


class Edges(unittest.TestCase):
    """A board of 40 x 30 x 1.6 in a frame."""

    def board(self):
        from mcecad import geom2d as g
        pts = [(0, 0), (40, 0), (40, 30), (0, 30)]
        loop = g.Loop([g.Prim("seg", (pts[i], pts[(i + 1) % 4])) for i in range(4)])
        return N(thickness=1.6, outline=N(usable=True, outer=loop, cutouts=[]), holes=[], footprints={})

    def run_check(self, gaps, req, tol, reg):
        walls = [solid("frame", occ.cut(occ.box((-gaps[0] - 5, -gaps[1] - 5, -5), (40 + gaps[2] + 5, 30 + gaps[3] + 5, 5)),
                                        occ.box((-gaps[0], -gaps[1], -6), (40 + gaps[2], 30 + gaps[3], 6))))]
        res = static.perimeter(context(walls, tol=tol, u_reg=reg, board=self.board()), {"min_mm": req})
        self.assertIsNone(res.error)
        return [f for f in res.findings if f.verdict != "PASS"]

    def test_the_frame(self):
        rnd, sides = random.Random(3), {"-X": 0, "-Y": 1, "+X": 2, "+Y": 3}
        for _ in range(8):
            req, reg, prof = round(rnd.uniform(0.1, 0.6), 3), rnd.choice((0.0, 0.03)), rnd.choice((0.0, 0.1))
            tol = {"board_outline_mm": 0.1, "enclosure_profile_mm": prof}
            need = req + BAND + 0.1 + prof + reg
            gaps = [need + 1.0] * 4
            side = rnd.choice(sorted(sides))
            gaps[sides[side]] = rnd.uniform(0.05, 0.95) * need
            before = self.run_check(gaps, req, tol, reg)
            mine = [re.search(rf"^open the enclosure at \[[^\]]*\] by {MM} toward {DIR}", f.action) for f in before]
            self.assertEqual({m and (m[1], m[2]) for m in mine}, {(f"{up(need - gaps[sides[side]]):.3f}", side)}, [f.action for f in before])     # (its two neighbours end at the same wall)
            for less in (0.0, 0.002):
                wider = list(gaps)
                wider[sides[side]] += float(mine[0][1]) - less
                self.assertEqual(self.run_check(wider, req, tol, reg) == [], not less, (before[0].action, less))

    def test_a_frame_that_reaches_the_edge(self):
        told = [f.action for f in self.run_check([0.0, 2, 2, 2], 0.2, {}, 0.0)]
        self.assertTrue(any(re.search(rf"reaches the board edge.*so that a gap of {MM} remains", x) for x in told), told)
        self.assertFalse(any("0.000" in x for x in told), told)


class Holes(unittest.TestCase):
    """fit(): radial = r_hole - r_screw - e, PASS when radial - u >= min + band."""

    def judged(self, hole_d, screw_d, e, req, u):
        return hole_d / 2 - screw_d / 2 - e - u >= req + BAND

    def ways(self, hole_d, screw_d, e, req, u, head=None):
        text = mounting.fit("H1", hole_d, screw_d, e, [0.0, -e, 0.0], req, BAND, u, head)
        move = re.search(r"move the mount under H1 by (\d+\.\d+) mm along \[[^\]]*\]", text)
        both = re.search(rf"move the mount[^;]*? and enlarge the hole by {MM} as well", text)
        alone = re.search(rf"(?:^|or |without that )enlarge the hole by {MM} to Ø(\d+\.\d+)", text)
        return text, move and float(move[1]), both and float(both[1]), alone and (float(alone[1]), float(alone[2]))

    def test_known(self):
        text, move, both, alone = self.ways(3.2, 3.0, 0.3, 0.05, 0.0)
        self.assertEqual((move, both, alone[0]), (0.3, None, 0.511), text)
        text, move, both, alone = self.ways(3.05, 3.0, 0.3, 0.05, 0.0)
        self.assertEqual((move, both, alone[0]), (0.3, 0.061, 0.661), text)
        self.assertIn("as long as the screw head stays larger than the hole", text)
        text, move, both, alone = self.ways(3.2, 3.0, 1.35, 0.05, 0.0, head=5.5)             # the hole would be 5.81: the head falls through
        self.assertEqual((move, both, alone), (1.35, None, None), text)
        self.assertIn("Ø5.5", text)
        text, move, both, alone = self.ways(3.05, 3.0, 0.0, 0.05, 0.0)                        # centred: there is nothing to move
        self.assertEqual((move, both, alone[0]), (None, None, 0.061), text)
        self.assertEqual(self.ways(3.3, 3.0, 0.0, 0.05, 0.0)[0], "")

    def test_no_room_is_promised(self):
        for args in ((3.2, 3.0, 0.3, 0.05, 0.0), (3.05, 3.0, 0.3, 0.05, 0.0), (3.2, 3.0, 1.35, 0.05, 0.0, 5.5), (3.05, 3.0, 0.0, 0.05, 0.0)):
            self.assertTrue(self.ways(*args)[0].endswith("Whether there is room for it (the board's edge, copper, other holes, the enclosure) is not looked at here"), self.ways(*args)[0])

    def test_random(self):
        rnd, seen = random.Random(11), set()
        for _ in range(4000):
            screw, e, req, u = rnd.choice((2.0, 2.5, 3.0)), rnd.choice((0.0, rnd.uniform(0, 1.2))), rnd.choice((0.0, 0.05, rnd.uniform(0, 0.3))), rnd.choice((0.0, rnd.uniform(0, 0.2)))
            hole = round(screw + rnd.uniform(-0.1, 1.2), 3)
            head = rnd.choice((None, screw * 1.8))
            text, move, both, alone = self.ways(hole, screw, e, req, u, head)
            if self.judged(hole, screw, e, req, u):
                self.assertEqual(text, "")
                continue
            self.assertTrue(text)
            if move is not None and both is None:
                self.assertTrue(self.judged(hole, screw, 0.0, req, u), text)
            if both is not None:
                self.assertTrue(self.judged(hole + both, screw, 1e-6, req, u), text)
                self.assertFalse(self.judged(hole + both - 0.002, screw, 0.0, req, u), text)
                self.assertFalse(self.judged(hole, screw, 0.0, req, u), text)
            if alone is not None:
                self.assertTrue(self.judged(hole + alone[0], screw, e, req, u), text)
                self.assertFalse(self.judged(hole + alone[0] - 0.002, screw, e, req, u), text)
                self.assertTrue(self.judged(alone[1], screw, e, req, u), text)
                self.assertTrue(head is None or alone[1] < head, text)
            seen.add((move is not None, both is not None, alone is not None))
        self.assertGreaterEqual(len(seen), 5, seen)

    def test_through_the_check(self):
        """The same through mounting(): a plate with a stud under the hole, moved as the sentence says."""
        def run(dx, d):
            stud = occ.cylinder((20 + dx, 15, -5), (0, 0, 1), 3.0, 5.0)
            stud = occ.cut(stud, occ.cylinder((20 + dx, 15, -6), (0, 0, 1), 1.25, 12.0))
            hole = N(name="H1", ref="H1", x=20.0, y=15.0, diameter=d, kind="mounting", kind_basis="test")
            ctx = context([solid("base", stud)], board=N(thickness=1.6, holes=[hole], footprints={}, outline=None))
            return mounting.mounting(ctx, {"screw_diameter_mm": 3.0, "min_radial_mm": 0.05}).findings[0]
        f = run(0.3, 3.2)
        self.assertEqual(f.verdict, "FAIL", f.reasons)
        d = float(re.search(r"to Ø(\d+\.\d+)", f.action)[1])
        self.assertEqual((run(0.0, 3.2).verdict, run(0.3, d).verdict, run(0.3, d - 0.002).verdict == "PASS"), ("PASS", "PASS", False), f.action)
        f = run(0.047, 3.2)                                                    # 0.053: within the band, INCONCLUSIVE: that had no advice at all
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        d = float(re.search(r"to Ø(\d+\.\d+)", f.action)[1])
        self.assertEqual(run(0.047, d).verdict, "PASS")


class PlacedByItsHoles(unittest.TestCase):
    """The board of examples/original_node is placed by its four mounting holes. One mount that is 0.12 off is spread over all of them by the fit: H3 has 0.070, H1 0.053, and to
    move the mount under H3 by 0.070 moves the board as well. The first version told every hole to move its mount. One that is 0.25 off is left out of the fit: there the move is known."""

    def run_node(self, shift, holes=None):
        import build123d as bd
        import tempfile
        from mcecad.run import run
        node = Path(__file__).resolve().parents[1] / "examples" / "original_node"
        sys.path.insert(0, str(node))
        try:
            import make_enclosure
        finally:
            sys.path.remove(str(node))
        parts, _ = make_enclosure.build({"shift_standoff": ["H3", *shift]} if any(shift) else {})
        with tempfile.TemporaryDirectory() as d:
            enc, board = Path(d) / "enc.step", Path(d) / "node.kicad_pcb"
            root = bd.Compound(children=parts)
            root.label = "field_node_enclosure"
            self.assertTrue(bd.export_step(root, enc))
            text = (node / "node.kicad_pcb").read_text()
            for name, dia in (holes or {}).items():
                a = text.index(f'"Reference" "{name}"') if f'"Reference" "{name}"' in text else text.index(f'"{name}"')
                b = text.index("(size 3.2 3.2)", a)
                text = text[:b] + re.sub(r"3\.2(?!\d)", str(dia), text[b:b + 60]) + text[b + 60:]
            board.write_text(text)
            toml = (node / "node.toml").read_text().replace('board = "node.kicad_pcb"', f'board = "{board}"').replace('enclosure = "enclosure.step"', f'enclosure = "{enc}"')
            (Path(d) / "p.toml").write_text(toml)
            r = run(str(Path(d) / "p.toml"), only={"mounting"}, log=lambda *a: None)
        self.assertEqual(r["status"], "ok", r.get("setup_error") or r.get("internal_error"))
        return {f["id"].split("/")[1]: f for f in next(c for c in r["checks"] if c["check"] == "mounting")["findings"]}, r["registration"]

    def test_a_pattern_that_does_not_fit(self):
        got, reg = self.run_node((0.0, 0.12))
        self.assertEqual((reg["method"], {f["verdict"] for f in got.values()}), ("holes", {"INCONCLUSIVE"}))
        self.assertGreater(reg["uncertainty_mm"], 0.1)
        wide = {}
        for name, f in got.items():
            self.assertNotIn("move the mount under", f["action"])
            self.assertIn("no amount is known for that; the hole with the largest offset is the first to look at", f["action"])
            wide[name] = float(re.search(r"^enlarge the hole by at least \d+\.\d+ mm to Ø(\d+\.\d+)", f["action"])[1])
        self.assertEqual(max(got, key=lambda k: got[k]["measured"]["axis_offset_mm"]), "H3")
        after, again = self.run_node((0.0, 0.12), wide)                                    # the holes as they were told: the fit stays, and all have the room
        self.assertAlmostEqual(again["uncertainty_mm"], reg["uncertainty_mm"], places=5)
        self.assertEqual({k: f["verdict"] for k, f in after.items()}, dict.fromkeys(got, "PASS"), {k: f["reasons"] for k, f in after.items()})

    def test_a_mount_that_the_fit_leaves_out(self):
        got, reg = self.run_node((0.0, 0.25))
        self.assertEqual((reg["uncertainty_mm"], {k for k, f in got.items() if f["verdict"] != "PASS"}), (0.0, {"H3"}))
        self.assertRegex(got["H3"]["action"], r"^move the mount under H3 by 0\.250 mm along \[-0\.25, 0\.0, 0\.0\] \(assembly frame\)")
        self.assertEqual({f["verdict"] for f in self.run_node((0.0, 0.0))[0].values()}, {"PASS"})                       # that move carried out is the enclosure as it was


class Access(unittest.TestCase):
    def run_check(self, gap, req, tol, side=(1, 0)):
        hole = N(name="H1", ref="H1", x=0.0, y=0.0, diameter=3.2, kind="mounting", kind_basis="test")
        r = 2.75 + gap                                                         # the head is 5.5 wide; a wall across the direction `side`
        lo, hi = (r, -20, -2) if side == (1, 0) else (-20, r, -2), (r + 1, 20, 20) if side == (1, 0) else (20, r + 1, 20)
        ctx = context([solid("wall", occ.box(lo, hi))], tol=tol, board=N(thickness=1.6, holes=[hole], footprints={}))
        return mounting.screw_access(ctx, {"min_mm": req, "head_diameter_mm": 5.5, "head_height_mm": 2.0}).findings[0]

    def test_the_head(self):
        for gap, req, tol in ((0.05, 0.2, {}), (0.1, 0.2, {"enclosure_profile_mm": 0.1}), (0.25, 0.2, {"enclosure_profile_mm": 0.1, "board_position_mm": [0.05, 0, 0]})):
            f = self.run_check(gap, req, tol)
            m = re.search(rf"^wall has to give way to the head envelope at H1 by {MM} toward {DIR}", f.action)
            self.assertTrue(m, f.action)
            self.assertEqual(m[2], "+X")
            self.assertEqual([self.run_check(gap + float(m[1]) - x, req, tol).verdict == "PASS" for x in (0.0, 0.002)], [True, False], f.action)
        f = self.run_check(-0.5, 0.2, {})
        self.assertRegex(f.action, rf"enters or touches the head envelope at H1: take it out, so that a gap of {MM} remains")


class Limits(unittest.TestCase):
    def test_a_height_that_is_left_is_rounded_down(self):
        for z in (3.1227, 2.0, 0.9999999, 4.5004999):
            comp = N(side="top", evidence="missing", height_mm=1.0, region_polygon=lambda: [(0, 0), (5, 0), (5, 5), (0, 5)])
            ctx = context([solid("lid", occ.box((-1, -1, 1.6 + z), (6, 6, 9)))], {"U1": comp})
            f = static.available_height(ctx, {}, ["U1"]).findings[0]
            said = float(re.search(r"(\d+\.\d+) mm are open above the board there, and the clearance that is required comes off that", " ".join(r["message"] for r in f.reasons))[1])
            self.assertTrue(z - 0.0011 < said <= z + 1e-9, (z, said))
            self.assertNotIn("must fit", " ".join(r["message"] for r in f.reasons))

    def test_up(self):
        rnd = random.Random(5)
        for _ in range(2000):
            x = rnd.choice((rnd.uniform(0, 3), round(rnd.uniform(0, 3), 3)))
            self.assertTrue(x + 1.9e-6 <= up(x) <= x + 0.0010021, x)


class Openings(unittest.TestCase):
    """The connector's opening: what has to remain around the profile is G, not the requirement alone."""

    def test_the_sentence(self):
        text = motion.opening("wall", 9.0, 3.0, 0.25, 0.0)
        self.assertRegex(text, rf"^enlarge or move the opening in wall so that a gap of {MM} remains all around the 9 x 3 mm profile")
        self.assertIn("at least 0.251 mm", text)
        self.assertNotIn("at least", motion.opening("wall", 9.0, 3.0, 0.455, 0.1))


if __name__ == "__main__":
    unittest.main()
