"""3D model placement against kicad-cli's own export, model resolution, board solids and registration."""
import json
import os
import unittest

import numpy as np

from mcecad import geometry, occ
from mcecad import registration as R
from mcecad.assembly import Assembly, infer_fasteners
from mcecad.kicad.board import load_board
from mcecad.kicad.models3d import Resolver

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = json.load(open(os.path.join(HERE, "data", "kicad_cli_export_reference.json")))
LIB = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"
NODE = os.path.join(ROOT, "examples", "original_node")


def _boxes(board_path, seat_top=None):
    b = load_board(os.path.expanduser(board_path))
    comps = geometry.build_components(b, Resolver(os.path.expanduser(board_path)), seat_top=seat_top)
    return b, {r: occ.box_union([x.bbox for x in c.bodies]) for r, c in comps.items() if c.evidence == "exact"}


@unittest.skipUnless(os.path.isdir(LIB), "KiCad 10 3D model library not installed")
class ModelPlacement(unittest.TestCase):
    """X/Y equal kicad-cli 10.0.8's export exactly; Z differs only by KiCad's seating (top -0.005, bottom -0.085)."""

    def check(self, name, bottom_offset=-0.085, skip=()):
        ref = REF["boards"][name]
        b, mine = _boxes(ref["board"])
        self.assertEqual(b.sha256, ref["board_sha256"])
        n = 0
        for r, bb in mine.items():
            k = ref["bbox_by_ref"].get(r)
            if k is None:
                self.assertIn(r, skip, r)      # KiCad omitted it (missing .wrl), this package substituted the STEP
                continue
            for i in (0, 1, 3, 4):
                self.assertAlmostEqual(bb[i], k[i], places=3, msg=f"{name} {r} axis {i}")
            dz = -0.005 if b.footprints[r].side == "top" else bottom_offset
            self.assertAlmostEqual(k[2] - bb[2], dz, places=3, msg=f"{name} {r} z")
            n += 1
        return n

    def test_convention_board(self):
        self.assertEqual(self.check("conv"), 7)

    def test_scale_board(self):
        self.assertEqual(self.check("scale", skip=("R4",)), 3)    # R4: missing .wrl, substituted here, omitted by KiCad

class ModelResolution(unittest.TestCase):
    def test_statuses(self):
        r = Resolver(os.path.join(NODE, "node.kicad_pcb"), {"MYLIB": "/nonexistent"}, use_kicad_config=False)
        self.assertEqual(r.resolve("kicad-embed://x.step").status, "embedded_unsupported")
        self.assertEqual(r.resolve("${NOPE}/x.step").status, "unresolved_variable")
        self.assertEqual(r.resolve("${MYLIB}/x.step").status, "not_found")
        if os.path.isdir(LIB):
            s = r.resolve("${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0805_2012Metric.wrl")
            self.assertEqual(s.status, "substituted")

    def test_missing_model_is_missing(self):
        b = load_board(os.path.join(NODE, "node.kicad_pcb"))
        comps = geometry.build_components(b, Resolver(os.path.join(NODE, "node.kicad_pcb")))
        self.assertEqual(comps["BZ1"].evidence, "missing")
        self.assertEqual(comps["TP1"].evidence, "none")          # excluded from BOM and position files
        self.assertEqual(comps["H1"].evidence, "none")
        decl = {"BZ1": {"envelope": [{"kind": "cylinder", "base": [3.8, 0, 0], "axis": [0, 0, 1], "diameter": 12.0,
                                      "height": 9.5}]}}
        comps = geometry.build_components(b, Resolver(os.path.join(NODE, "node.kicad_pcb")), decl)
        self.assertEqual(comps["BZ1"].evidence, "envelope")
        self.assertFalse(comps["BZ1"].demonstrates)
        self.assertTrue(comps["BZ1"].proves)


class BoardSolid(unittest.TestCase):
    def test_volume(self):
        b = load_board(os.path.join(NODE, "node.kicad_pcb"))
        s, used = geometry.board_solid(b)
        cut = [h for h in b.holes if h.kind in ("mounting", "tooling", "locating")]
        area = b.outline.outer.area - sum(c.area for c in b.outline.cutouts) - sum(np.pi * (h.diameter / 2) ** 2 for h in cut)
        self.assertAlmostEqual(occ.volume(s), area * 1.6, places=3)
        self.assertTrue({"H1", "H2", "H3", "H4"} <= set(used))
        self.assertEqual({h.kind for h in cut}, {"mounting", "locating"})      # the USB-C receptacle's pegs


class Registration(unittest.TestCase):
    T_NODE = np.array([[0, -1, 0, -23], [1, 0, 0, -36], [0, 0, 1, 6], [0, 0, 0, 1]], float)

    def setUp(self):
        self.b = load_board(os.path.join(NODE, "node.kicad_pcb"))
        self.bs, _ = geometry.board_solid(self.b)

    def asm(self, path):
        a = Assembly.load([path])
        infer_fasteners(a)
        for s in a.solids:
            s.role = s.role or "enclosure"
        return a

    def test_holes_exact(self):
        a = self.asm(os.path.join(NODE, "enclosure.step"))
        reg = R.register_holes(self.b, a.solids, board_solid_b=self.bs)
        self.assertEqual(reg.status, "registered")
        self.assertTrue(np.allclose(reg.T, self.T_NODE, atol=1e-6))
        self.assertLess(reg.max, 1e-6)

    def test_board_solid_on_kicad_export(self):
        # KiCad's own export of the board, read as an assembly: the board solid registers with the identity
        a = Assembly.load([os.path.join(NODE, "node_kicad_export.step")])
        reg = R.register_board_solid(self.b, a.solids)
        self.assertEqual(reg.status, "registered")
        self.assertTrue(np.allclose(reg.T, np.eye(4), atol=1e-6))
        self.assertAlmostEqual(reg.board_solid_thickness, 1.51, places=6)

    def test_points_unit_and_mirror(self):
        pairs = [{"board": "H1", "assembly": [4 * 25.4, -4 * 25.4, 0]}, {"board": "H2", "assembly": [68 * 25.4, -4 * 25.4, 0]},
                 {"board": "H3", "assembly": [4 * 25.4, -42 * 25.4, 0]}]
        reg = R.register_points(self.b, pairs)
        self.assertIn("unit_mismatch", [p["code"] for p in reg.problems])
        mirrored = [{"board": "H1", "assembly": [4, 4, 0]}, {"board": "H2", "assembly": [68, 4, 0]},
                    {"board": "H4", "assembly": [60, 42, 0]}]
        reg = R.register_points(self.b, mirrored)
        self.assertIn("mirrored", [p["code"] for p in reg.problems])

    def test_points_degenerate(self):
        pairs = [{"board": [0, 0], "assembly": [0, 0, 0]}, {"board": [10, 0], "assembly": [10, 0, 0]},
                 {"board": [20, 0], "assembly": [20, 0, 0]}]
        reg = R.register_points(self.b, pairs)
        self.assertIn("degenerate", [p["code"] for p in reg.problems])

    def test_explicit_reflection_rejected(self):
        reg = R.register_explicit(self.b, {"matrix": [[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, 1, 0]]})
        self.assertIn("mirrored", [p["code"] for p in reg.problems])
        reg = R.register_explicit(self.b, {"matrix": [[25.4, 0, 0, 0], [0, 25.4, 0, 0], [0, 0, 25.4, 0]]})
        self.assertIn("unit_mismatch", [p["code"] for p in reg.problems])

    def test_match_2d_symmetric_is_ambiguous(self):
        sq = [R.F2(0, 0), R.F2(10, 0), R.F2(10, 5), R.F2(0, 5)]
        ms = R.match_2d(sq, sq, tol=0.05, use_radius=False)
        proper = [m for m in ms if m.inliers == 4 and not m.mirrored and m.max < 1e-9]
        self.assertEqual(len(proper), 2)     # 0 and 180 degrees


if __name__ == "__main__":
    unittest.main()
