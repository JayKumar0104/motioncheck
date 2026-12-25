"""Phase 19: what the module calls proved. A sweep gave the smallest distance that it had evaluated as its proved lower bound; between two
evaluated poses the parts can be closer. And a "proved bound" stood beside bodies of which the module itself says that they prove nothing."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcecad import occ  # noqa: E402
from mcecad.checks import motion  # noqa: E402
from mcecad.checks.base import Finding, down  # noqa: E402
from mcecad.checks.sweep import sweep  # noqa: E402


def solid(shape):
    return N(shape=shape, path="wall", name="wall", bbox=occ.bbox(shape))


class Passing(unittest.TestCase):
    """A cube of 0.2 mm goes along u = (1, 1, 0)/sqrt(2) past another one; its centre passes at P = 0.7 mm. With r = s - 1 along the way:
    dx = (0.7 - r)/sqrt(2) - 0.2 and dy = (0.7 + r)/sqrt(2) - 0.2 while both are positive, so dx^2 + dy^2 is least at r = 0:
        d = sqrt(2) (0.7/sqrt(2) - 0.2) = 0.7 - 0.2 sqrt(2) = 0.417157 mm, at s = 1.
    The ends of the stroke [0, 1.5] have 1.0022 and 0.6485 mm: (1.0022 + 0.6485 - 1.5)/2 = 0.0754 is all that they prove, and enough for a
    requirement of 0. The module evaluated nothing between them, and said "proved_lower_bound_mm": 0.648528."""
    U = (math.sqrt(0.5), math.sqrt(0.5), 0.0)
    TRUE = 0.7 - 0.2 * math.sqrt(2)

    def cubes(self, way=0.7):
        c = [math.sqrt(0.5) * (1.0 + way), math.sqrt(0.5) * (1.0 - way), 0.0]
        return occ.box((-.1, -.1, -.1), (.1, .1, .1)), solid(occ.box([x - .1 for x in c], [x + .1 for x in c]))

    def test_the_bound_is_not_a_sample(self):
        mover, other = self.cubes()
        for req in (0.0, 0.05, 0.2, 0.35, 0.41):
            p = sweep([("m", mover, "exact")], [other], self.U, 0.0, 1.5, req).pairs[0]
            self.assertTrue(p.certified, req)
            self.assertTrue(req + 0.005 <= p.lower <= self.TRUE, (req, p.lower))
        p = sweep([("m", mover, "exact")], [other], self.U, 0.0, 1.5, 0.0).pairs[0]
        self.assertGreater(p.min_seen, self.TRUE + 0.2)                             # the sample that was called proved
        self.assertAlmostEqual(p.lower, (math.hypot(1.7 * math.sqrt(.5) - .2, .3 * math.sqrt(.5) - .2) + 1.2 * math.sqrt(.5) - .2 - 1.5) / 2, places=6)

    def test_nothing_is_proved_of_a_stroke_that_was_not_settled(self):
        mover, other = self.cubes()
        for req, budget in ((0.6, {}), (0.2, {"time_budget": -1.0})):                # a violation; no time
            self.assertIsNone(sweep([("m", mover, "exact")], [other], self.U, 0.0, 1.5, req, **budget).pairs[0].lower)
        p = sweep([("m", mover, "exact")], [other], self.U, 0.0, 1.5, self.TRUE).pairs[0]    # on the requirement: not certified, and yet a bound
        self.assertFalse(p.certified)
        self.assertTrue(self.TRUE - 0.0021 <= p.lower <= self.TRUE, p.lower)

    def test_the_finding(self):
        mover, other = self.cubes()
        ctx = N(stack=lambda kinds: (0.0, 0.0, []), u_reg=0.0, band=0.005, T=None)
        f = motion._plug_sweep(ctx, Finding("plug/J1", "plug_insertion", "PASS", "J1"), mover, [other], self.U, 1.5, 0.0, {}, "J1")
        self.assertEqual(f.verdict, "PASS")
        self.assertTrue(0 < f.measured["proved_lower_bound_mm"] <= self.TRUE, f.measured)
        far = solid(occ.box((9, 9, 0), (10, 10, 1)))                                   # settled by its box: (9 - 1.5/sqrt(2) - 0.1) sqrt(2)
        f = motion._plug_sweep(ctx, Finding("plug/J1", "plug_insertion", "PASS", "J1"), mover, [far], self.U, 1.5, 0.0, {}, "J1")
        true = (9 - .1) * math.sqrt(2) - 1.5
        self.assertTrue(true - 1e-5 < f.measured["proved_lower_bound_mm"] <= true, (f.measured, true))
        f = motion._plug_sweep(ctx, Finding("plug/J1", "plug_insertion", "PASS", "J1"), mover, [], self.U, 1.5, 0.0, {}, "J1")
        self.assertIsNone(f.measured["proved_lower_bound_mm"])


class Written(unittest.TestCase):
    def test_a_bound_is_rounded_down(self):
        for x in (0.1234565, 0.12345650001, 0.4171572875, 1 / 3, 0.0, -0.0000004, -0.1234565, 41.9999999):
            for n in (4, 6):
                got = down(x, n)
                self.assertTrue(x - 1.1 * 10 ** -n < got <= x, (x, n, got))
        self.assertEqual([down(None), down(math.inf), down(math.nan)], [None] * 3)


if __name__ == "__main__":
    unittest.main()
