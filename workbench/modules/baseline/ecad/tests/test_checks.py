"""Verdict policy, sweeps, tolerance cells, and the original assembly end to end (known values)."""
import json
import os
import unittest

import numpy as np

from mcecad import occ
from mcecad.checks.base import Finding, judge
from mcecad.checks.sweep import sweep
from mcecad.run import run

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NODE = os.path.join(ROOT, "examples", "original_node", "node.toml")
# The connectors of the example board are models of KiCad's library, which is not in this repository. What is expected with them can only be
# tested where it is installed; WithoutTheLibrary says what has to happen where it isn't. (Looked for here, and not by the code under test.)
needs_models = unittest.skipUnless(any(map(os.path.isdir, ("/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels", "/usr/share/kicad/3dmodels", "/usr/local/share/kicad/3dmodels"))), "KiCad 10 3D model library not installed")


class _S:
    def __init__(self, shape, path="obstacle"):
        self.shape, self.path, self.bbox, self.kind, self.role = shape, path, occ.bbox(shape), "solid", "enclosure"


class Judge(unittest.TestCase):
    def f(self):
        return Finding("x", "c", "PASS", "t")

    def test_pass_needs_proof(self):
        self.assertEqual(judge(self.f(), 0.5, 0.2, True, True).verdict, "PASS")
        self.assertEqual(judge(self.f(), 0.5, 0.2, False, False).verdict, "INCONCLUSIVE")     # courtyard / missing

    def test_envelope_overlap_is_not_a_collision(self):
        f = judge(self.f(), 0.0, 0.2, True, False, overlap=True)
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        self.assertIn("envelope_overlap", [r["code"] for r in f.reasons])

    def test_exact_violation_fails(self):
        self.assertEqual(judge(self.f(), 0.1, 0.2, True, True).verdict, "FAIL")

    def test_band_and_registration(self):
        f = judge(self.f(), 0.2, 0.2, True, True)
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        self.assertIn("near_threshold", [r["code"] for r in f.reasons])
        f = judge(self.f(), 0.15, 0.2, True, True, u_reg=0.1, u_pass=0.1)
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        self.assertIn("registration_uncertain", [r["code"] for r in f.reasons])

    def test_tolerance_unresolved(self):
        f = judge(self.f(), 0.3, 0.2, True, True, u_pass=0.2)
        self.assertEqual(f.verdict, "INCONCLUSIVE")
        self.assertIn("tolerance_unresolved", [r["code"] for r in f.reasons])
        f = judge(self.f(), 0.3, 0.2, True, True, u_pass=0.2, witness=0.1)
        self.assertEqual(f.verdict, "FAIL")


class Sweep(unittest.TestCase):
    """A 2 x 2 x 2 box moving +x past a wall with a 4 mm wide slot (walls at y = +/-2): clearance 1 mm in the slot."""

    def setUp(self):
        wall = occ.cut(occ.box((10, -10, -5), (12, 10, 5)), occ.box((9, -2, -6), (13, 2, 6)))
        self.wall = _S(wall)
        self.mover = occ.box((-1, -1, -1), (1, 1, 1))

    def test_certified_through_slot(self):
        sw = sweep([("m", self.mover, "exact")], [self.wall], (1, 0, 0), 0.0, 20.0, 0.5)
        p = sw.pairs[0]
        self.assertTrue(p.certified)
        self.assertAlmostEqual(p.min_seen, 1.0, places=6)

    def test_witness_when_blocked(self):
        sw = sweep([("m", occ.moved(self.mover, occ.mat_translate((0, 1.5, 0))), "exact")], [self.wall], (1, 0, 0),
                   0.0, 20.0, 0.1)
        p = sw.pairs[0]
        self.assertIsNotNone(p.witness)
        # the mover's front face (x = 1 + s) meets the wall face x = 10 at s = 9; the 0.1 mm requirement (less the
        # 0.005 band) is first broken at s = 8.905, found within the 0.002 mm resolution
        self.assertAlmostEqual(p.witness["s"], 8.905, delta=0.003)

    def test_cropped_values_are_true_distances(self):
        # regression (2026-12-19, found before any frozen run): the crop margin variable was shadowed by the
        # interval midpoint and capped evaluated distances at the midpoint value (0.3125 reported for a true 0.5)
        tube = _S(occ.cut(occ.box((-10, -5, -5), (10, 5, 5)), occ.box((-11, -1.5, -1.5), (11, 1.5, 1.5))))
        sw = sweep([("m", self.mover, "exact")], [tube], (1, 0, 0), 0.0, 0.625, 0.2)
        p = sw.pairs[0]
        self.assertTrue(p.certified)
        self.assertAlmostEqual(p.min_seen, 0.5, places=9)


class OriginalNode(unittest.TestCase):
    """End to end on the original assembly: known values from its parameters (examples/original_node/EXPECTED.md)."""

    @classmethod
    def setUpClass(cls):
        cls.r = run(NODE, log=lambda *a: None)

    def value(self, check, fid, key):
        c = next(c for c in self.r["checks"] if c["check"] == check)
        f = next(f for f in c["findings"] if f["id"] == fid)
        return f["verdict"], f["measured"][key]

    @needs_models
    def test_overall_fails_only_on_the_usb_corner_within_tolerance(self):
        # QA lane finding (root cause A): with the declared 0.1 mm profile and +/-0.1 mm board float the USB opening's
        # rounded corner clears the declared 8.94 x 3.26 profile by 0.1217 mm in the worst case, against 0.25 mm
        self.assertEqual(self.r["status"], "ok")
        self.assertEqual(self.r["verdict"], "FAIL")
        bad = [(c["check"], f["id"]) for c in self.r["checks"] for f in c["findings"] if f["verdict"] == "FAIL"]
        self.assertEqual(bad, [("connector_access", "connector_access/J1")])
        T = np.array(self.r["registration"]["transform_board_to_assembly"])
        self.assertTrue(np.allclose(T, [[0, -1, 0, -23], [1, 0, 0, -36], [0, 0, 1, 6], [0, 0, 0, 1]], atol=1e-6))

    @needs_models
    def test_known_values(self):
        v, x = self.value("connector_access", "connector_access/J1", "clearance_mm")
        self.assertEqual(v, "FAIL")
        self.assertAlmostEqual(x, 1 - (0.47 ** 2 + 0.53 ** 2) ** 0.5, places=4)     # rounded corner of the opening
        c = next(c for c in self.r["checks"] if c["check"] == "connector_access")
        f = next(f for f in c["findings"] if f["id"] == "connector_access/J1")
        self.assertIn("fails_within_tolerance", [r["code"] for r in f["reasons"]])
        v, x = self.value("connector_access", "connector_access/J2", "clearance_mm")
        self.assertAlmostEqual(x, 0.5, places=4)                                       # 8 mm body in a 9 mm hole
        for h in ("H1", "H2", "H3", "H4"):
            v, x = self.value("mounting", f"mounting/{h}", "radial_clearance_mm")
            self.assertAlmostEqual(x, 0.1, places=6)                                   # M3 in 3.2 mm, on axis
        per = [f["measured"]["value_mm"] for c in self.r["checks"] if c["check"] == "perimeter" for f in c["findings"]]
        self.assertAlmostEqual(min(per), 0.5, places=4)

    def test_information_classes(self):
        s = self.r["information_summary"]
        self.assertTrue(any("BZ1" in x for x in s["declared"]))
        self.assertTrue(s["measured"])


if __name__ == "__main__":
    unittest.main()


class FastenersNeverDefineMounts(unittest.TestCase):
    """Regression for E11: a standoff moved under its hole while the screw solid stays drawn in the hole must FAIL the
    mounting check (the screw follows the board in an MCAD model and is not the mount)."""

    def test_shifted_standoff_with_screw_in_hole(self):
        import sys
        import tempfile
        import build123d as bd
        sys.path.insert(0, os.path.join(ROOT, "examples", "original_node"))
        import make_enclosure as ME
        parts, _ = ME.build({"shift_standoff": ["H3", 0.0, 0.6]})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "enc.step")
            root = bd.Compound(children=parts)
            root.label = "field_node_enclosure"
            self.assertTrue(bd.export_step(root, path))
            r = run(NODE, {"enclosure": [path]}, only={"mounting"}, log=lambda *a: None)
        self.assertEqual(r["status"], "ok", r.get("setup_error") or r.get("internal_error"))
        reg = r["registration"]
        self.assertIn("hole_outlier", [p["code"] for p in reg["problems"]])
        m = next(c for c in r["checks"] if c["check"] == "mounting")
        h3 = next(f for f in m["findings"] if f["id"] == "mounting/H3")
        self.assertEqual(h3["verdict"], "FAIL")
        self.assertAlmostEqual(h3["measured"]["axis_offset_mm"], 0.6, places=4)
        self.assertEqual(r["verdict"], "FAIL")


def _read(path):
    with open(path) as fh:
        return fh.read()


def _write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def _node_variant(tmp, replace=None, append=""):
    """node.toml rewritten into tmp with absolute input paths, optional text replacements and appended TOML."""
    src = _read(NODE)
    d = os.path.dirname(NODE)
    src = src.replace('board = "node.kicad_pcb"', f'board = "{os.path.join(d, "node.kicad_pcb")}"')
    src = src.replace('enclosure = "enclosure.step"', f'enclosure = "{os.path.join(d, "enclosure.step")}"')
    for a, b in (replace or {}).items():
        assert a in src, a
        src = src.replace(a, b)
    p = os.path.join(tmp, "project.toml")
    _write(p, src + "\n" + append)
    return p


class WithoutTheLibrary(unittest.TestCase):
    """The same board on a machine without KiCad's models, on every machine: the project names an empty folder in the library's place."""

    def test_nothing_that_needs_a_model_passes_or_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            empty = os.path.join(d, "no_models")
            os.mkdir(empty)
            r = run(_node_variant(d, append=f'[inputs.paths]\nKICAD10_3DMODEL_DIR = "{empty}"\n'), only={"connector_access", "components"}, log=lambda *a: None)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        f = next(f for c in r["checks"] for f in c["findings"] if f["id"] == "connector_access/J1")
        self.assertEqual((f["verdict"], [x["code"] for x in f["reasons"]]), ("INCONCLUSIVE", ["missing_model"]))


class QALaneRegressions(unittest.TestCase):
    """Regressions for the three defects an independent test found."""

    @needs_models
    def test_E18_access_is_judged_net_of_tolerances(self):
        # HX1 in small: 0.15 mm is met nominally (0.2916) and with the profile alone (0.1916), not with the board float
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = _node_variant(d)
            src = _read(p)
            i = src.index('[[connector]]\nref = "J1"')
            j = src.index("\nmin_mm", i) + 1
            k = src.index("\n", j)
            _write(p, src[:j] + "min_mm = 0.15" + src[k:])
            r = run(p, only={"connector_access"}, log=lambda *a: None)
        f = next(f for c in r["checks"] for f in c["findings"] if f["id"] == "connector_access/J1")
        self.assertEqual(f["verdict"], "FAIL")
        self.assertEqual([x["code"] for x in f["reasons"]], ["fails_within_tolerance", "at_a_shift"])          # (the second one names the place: audit of rc3, 1)
        self.assertAlmostEqual(f["tolerance"]["worst_checked_mm"], 0.121668, places=4)
        self.assertAlmostEqual(f["margin_mm"], 0.121668 - 0.15, places=4)                                       # of the case that fails, not what the drawing has to spare

    @needs_models
    def test_E18_rev_b_opening_passes(self):
        revb = os.path.join(ROOT, "examples", "original_node", "revB", "node_revB.toml")
        r = run(revb, only={"connector_access", "plug_insertion"}, log=lambda *a: None)
        self.assertEqual(r["verdict"], "PASS")
        f = next(f for c in r["checks"] for f in c["findings"] if f["id"] == "connector_access/J1")
        self.assertGreater(f["tolerance"]["proved_bound_mm"], 0.25)

    def _explicit(self, translate, rz):
        import tempfile
        t = f'[registration]\nmethod = "explicit"\ntransform = {{translate = {translate}, rotate_deg = [0, 0, {rz}], order = "xyz"}}\n'
        with tempfile.TemporaryDirectory() as d:
            src = _read(NODE)
            i = src.index("[registration]")
            j = src.index("\n[", i + 1)
            body = src[i:j].replace("[registration]\n", "")
            body = "\n".join(l for l in body.splitlines() if not l.startswith("method"))
            p = _node_variant(d, {src[i:j]: t + body})
            return run(p, only={"mounting"}, log=lambda *a: None)

    def test_E19_contradicted_explicit_transform_blocks(self):
        for tr, rz in (("[-23.0, -34.0, 6.0]", 90), ("[23.0, 36.0, 6.0]", 270)):          # 2 mm off; turned 180 deg
            r = self._explicit(tr, rz)
            self.assertEqual(r["verdict"], "INCONCLUSIVE")
            self.assertEqual(r["checks"], [])
            self.assertEqual(r["registration"]["status"], "conflict")
            self.assertIn("explicit_contradicted", [p["code"] for p in r["registration"]["problems"]])

    def test_E19_matching_explicit_transform_is_confirmed(self):
        r = self._explicit("[-23.0, -36.0, 6.0]", 90)
        self.assertEqual(r["registration"]["status"], "registered")
        self.assertTrue(any("confirmed by holes" in e for e in r["registration"]["evidence"]))
        self.assertEqual(r["verdict"], "PASS")

    def test_E20_booleans_are_accepted(self):
        from mcecad.project import load_project
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = _node_variant(d, append='[components.J3]\nexclude_models = true\nheight_mm = 8.5\n')
            proj = load_project(p)
        self.assertIs(proj.data["components"]["J3"]["exclude_models"], True)
