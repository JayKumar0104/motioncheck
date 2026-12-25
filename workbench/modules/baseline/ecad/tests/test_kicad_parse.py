"""KiCad board extraction: real boards, the version matrix, coordinate conventions, outline problems."""
import hashlib
import math
import os
import unittest

from mcecad.errors import InputError
from mcecad.kicad.board import parse_board, load_board
from mcecad import geom2d as g

from tests import kicad_versions as KV

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NODE = os.path.join(ROOT, "examples", "original_node", "node.kicad_pcb")


class VendoredParser(unittest.TestCase):
    def test_vendored_body_unchanged(self):
        path = os.path.join(ROOT, "mcecad", "kicad", "sexpr.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        body = text.split("# ---- vendored body starts on the next line ----\n", 1)[1]
        self.assertEqual(hashlib.sha256(body.encode()).hexdigest(),
                         "d013dcfa8ff28f5e645d7c53449e18c795f9c5df8744d380c7b070026000ff95")


class VersionMatrix(unittest.TestCase):
    """The same board written in KiCad 6, 7, 8 and 9 syntax gives the same mechanical content."""

    def boards(self):
        return {v: parse_board(KV.board(v).encode(), f"k{v}") for v in (6, 7, 8, 9)}

    def test_series_detection(self):
        for v, b in self.boards().items():
            self.assertEqual(b.series, str(v))

    def test_same_mechanical_content(self):
        bs = self.boards()
        ref = bs[8]
        for v, b in bs.items():
            self.assertTrue(b.outline.usable, (v, b.outline.problems))
            self.assertAlmostEqual(b.outline.outer.area, ref.outline.outer.area, places=6)
            self.assertEqual(len(b.outline.cutouts), 1)
            self.assertEqual(sorted(b.footprints), ["C1", "H1", "R1"])
            for r in ("R1", "C1", "H1"):
                fa, fb = b.footprints[r], ref.footprints[r]
                self.assertEqual((fa.x, fa.y, fa.rot, fa.side), (fb.x, fb.y, fb.rot, fb.side))
            self.assertEqual(b.footprints["C1"].models[0].offset, (0.5, 0.25, 0.0))
            self.assertEqual(b.footprints["C1"].models[0].rotate, (0.0, 0.0, 30.0))
            self.assertEqual([h.name for h in b.mounting_holes()], ["H1"])
            self.assertEqual(b.fingerprint()["holes"], ref.fingerprint()["holes"])

    def test_outline_area_exact(self):
        b = self.boards()[9]
        # 50 x 30 rectangle minus the corner square plus the quarter disc of radius 5, minus nothing (cutout separate)
        expected = 50 * 30 - 25 + math.pi * 25 / 4
        self.assertAlmostEqual(b.outline.outer.area, expected, places=5)      # the fixture's mid point has 6 decimals
        self.assertAlmostEqual(b.outline.cutouts[0].area, math.pi * 4, places=6)

    def test_frame_y_negated(self):
        b = self.boards()[8]
        r1 = b.footprints["R1"]
        self.assertEqual((r1.x, r1.y), (20.0, -20.0))
        self.assertEqual(b.aux_origin, (10.0, -10.0))

    def test_bottom_side_and_courtyard(self):
        b = self.boards()[7]
        c1 = b.footprints["C1"]
        self.assertEqual(c1.side, "bottom")
        poly = c1.courtyard_polygon()
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        # rotated 90 degrees: the 2.96 x 1.46 courtyard becomes 1.46 wide in x, 2.96 in y, centred on (30, -30)
        self.assertAlmostEqual(max(xs) - min(xs), 1.46, places=6)
        self.assertAlmostEqual(max(ys) - min(ys), 2.96, places=6)
        self.assertAlmostEqual((max(xs) + min(xs)) / 2, 30.0, places=6)

    def test_keepout_from_kicad7(self):
        for v, b in self.boards().items():
            ko = [k for k in b.keepouts if k.rules.get("footprints") == "not_allowed"]
            self.assertEqual(len(ko), 0 if v == 6 else 1, v)
            if ko:
                self.assertEqual([round(x, 6) for x in ko[0].loops[0].bbox()], [12.0, -38.0, 18.0, -32.0])

    def test_legacy_model_at_in_inches(self):
        b = parse_board(KV.board(6, legacy_model_at=True).encode(), "k6legacy")
        m = b.footprints["R1"].models[0]
        self.assertAlmostEqual(m.offset[0], 2.54, places=9)
        self.assertTrue(any("inches" in n for n in m.notes))

    def test_kicad9_net_table_accepted(self):
        b = self.boards()[9]
        self.assertEqual(b.footprints["R1"].pads[0].net, "GND")


class Rejections(unittest.TestCase):
    def test_kicad5_module_rejected(self):
        with self.assertRaises(InputError):
            parse_board(b'(kicad_pcb (version 20171130) (module "x" (layer F.Cu) (at 0 0)))', "k5")

    def test_not_a_board(self):
        with self.assertRaises(InputError):
            parse_board(b"(kicad_sch (version 20211014))", "sch")

    def test_open_outline_unusable(self):
        txt = KV.board(8).replace('  (gr_line (start 10 40) (end 10 10) (layer "Edge.Cuts") (stroke (width 0.1) (type solid)) (uuid "00000005-0000-0000-0000-000000000000"))\n', "")
        b = parse_board(txt.encode(), "open")
        self.assertFalse(b.outline.usable)
        self.assertTrue(any("open or branching" in p for p in b.outline.problems))

    def test_self_crossing_outline(self):
        txt = KV.board(8).replace("(gr_line (start 55 40) (end 10 40)", "(gr_line (start 55 40) (end 10 40)")
        txt = txt.replace('(gr_circle (center 40 25) (end 42 25)', '(gr_circle (center 59 25) (end 62 25)')
        b = parse_board(txt.encode(), "cross")
        self.assertFalse(b.outline.usable)

    def test_two_boards(self):
        txt = KV.board(8).replace('(gr_circle (center 40 25) (end 42 25)', '(gr_circle (center 100 25) (end 102 25)')
        b = parse_board(txt.encode(), "panel")
        self.assertFalse(b.outline.usable)
        self.assertTrue(any("outer contour" in p for p in b.outline.problems))


class FootprintZones(unittest.TestCase):
    """KiCad 10 stores zones inside footprints in board coordinates (fixture written by KiCad 10.0.8's pcbnew)."""

    def test_esp32_keepout_absolute(self):
        b = load_board(os.path.join(HERE, "fixtures", "zone", "esp32_zone.kicad_pcb"))
        ko = [k for k in b.keepouts if k.owner == "U1"]
        self.assertEqual(len(ko), 1)
        bb = ko[0].loops[0].bbox()
        self.assertAlmostEqual(bb[0], 3.84539, places=4)
        self.assertAlmostEqual(bb[3], 8.621621, places=4)


class OriginalNode(unittest.TestCase):
    def test_node_board(self):
        b = load_board(NODE)
        self.assertTrue(b.outline.usable)
        self.assertEqual(len(b.outline.cutouts), 1)
        self.assertEqual(sorted(h.name for h in b.mounting_holes()), ["H1", "H2", "H3", "H4"])
        self.assertEqual(b.footprints["U2"].side, "bottom")
        self.assertEqual(b.footprints["BZ1"].models, [])


class Geom2d(unittest.TestCase):
    def test_arc_bbox_and_area(self):
        a = g.Prim("arc", ((1, 0), (math.sqrt(0.5), math.sqrt(0.5)), (0, 1)))
        c, r, t0, sw = a.arc_params()
        self.assertAlmostEqual(r, 1.0)
        self.assertAlmostEqual(sw, math.pi / 2)
        lp = g.Loop([g.Prim("seg", ((0, 0), (1, 0))), a, g.Prim("seg", ((0, 1), (0, 0)))])
        self.assertAlmostEqual(lp.area, math.pi / 4, places=9)

    def test_chain_reports_gap(self):
        res = g.chain([g.Prim("seg", ((0, 0), (1, 0))), g.Prim("seg", ((1, 0), (1, 1))), g.Prim("seg", ((1, 1), (0, 0.005)))])
        self.assertEqual(len(res.loops), 1)
        self.assertTrue(res.warnings)


if __name__ == "__main__":
    unittest.main()
