"""workbench.server.measure.

Run from the repository root:  bin/py -m unittest discover -s workbench/tests -p 'test_measure.py'

References are computed here directly with the checker's own calls on a fresh, never-meshed load: BRepExtrema as in
motioncheck.witnesses.measure, poses as motioncheck.replay._rotation_trsf + motioncheck.witnesses.place.
"""
from __future__ import annotations

import json
import math
import os
import unittest

from workbench.server import geometry as G
from workbench.server import measure as M
from workbench.server import poses as P

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
QUICK = os.path.join(ROOT, "examples/quickstart/quickstart.step")
ENC_INT = os.path.join(ROOT, "examples/phase10/enclosure/enclosure_interior.step")
DEMO_INT_JSON = os.path.join(ROOT, "workbench/examples/enclosure/enclosure/enclosure_interior.json")

HINGE = {"point_mm": [125.0, -2.0, 0.0], "axis": [0.0, 0.0, 1.0]}
DOOR_SWING = {"kind": "rotation",
              "rotation": {"axis_point_mm": HINGE["point_mm"], "axis_direction": HINGE["axis"],
                           "from_deg": 0.0, "to_deg": 90.0}}


def direct(s1, s2):
    """The checker's distance call (motioncheck.witnesses.measure), first solution."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.Extrema import Extrema_ExtFlag_MIN
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.LoadS1(s1)
    d.LoadS2(s2)
    d.Perform()
    assert d.IsDone() and d.NbSolution() >= 1
    return d.Value()


def checker_rotated(shape, angle_deg):
    from motioncheck.replay import _rotation_trsf
    from motioncheck.witnesses import place
    return place(shape, _rotation_trsf({"point_mm": HINGE["point_mm"], "axis": HINGE["axis"], "angle_deg": angle_deg}))


def checker_translated(shape, v):
    from OCP.gp import gp_Trsf, gp_Vec
    from motioncheck.witnesses import place
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return place(shape, t)


def nth_face(shape, i):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    e = TopExp_Explorer(shape, TopAbs_FACE)
    k = 0
    while e.More():
        k += 1
        if k == i:
            return face(e.Current())
        e.Next()
    raise LookupError(i)


class Enclosure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from motioncheck.project_types import solid_key
        from motioncheck.step_loader import load_steps
        cls.mid = G.load_model([ENC_INT])["model_id"]
        cls.ref = {solid_key(lf): lf for lf in load_steps([ENC_INT]).leaves}     # fresh, never meshed
        with open(DEMO_INT_JSON) as fh:
            cls.res = json.load(fh)
        cls.fb = cls.res["procedures"][0]["first_blocked"]


class TestDistance(Enclosure):
    def test_cad_pose_matches_brepextrema(self):
        pairs = [("@1:door", "@1:enclosure"), ("@1:door", "@1:screw"), ("@1:standoff", "@1:enclosure"),
                 ("@1:hinge_pin", "@1:standoff")]
        for a, b in pairs:
            r = M.distance(self.mid, {"solid": a}, {"solid": b})
            json.dumps(r)
            self.assertLessEqual(abs(r["distance_mm"] - direct(self.ref[a].shape, self.ref[b].shape)), 1e-9, (a, b))
            self.assertFalse(r["posed"])
            self.assertTrue(r["exact"])
            self.assertIn("BRepExtrema_DistShapeShape", r["method"])
            self.assertEqual(r["method"], M.METHOD_CURVED, (a, b))                   # one of each pair has a hole or is round
            self.assertAlmostEqual(math.dist(r["point_a_mm"], r["point_b_mm"]), r["distance_mm"], places=9)
        self.assertAlmostEqual(M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:enclosure"})["distance_mm"],
                               0.4, places=12)
        # face to face and face to solid
        r = M.distance(self.mid, {"solid": "@1:door", "face_index": 2}, {"solid": "@1:enclosure", "face_index": 17})
        want = direct(nth_face(self.ref["@1:door"].shape, 2), nth_face(self.ref["@1:enclosure"].shape, 17))
        self.assertLessEqual(abs(r["distance_mm"] - want), 1e-9)
        self.assertEqual(r["a"], {"solid": "@1:door", "face_index": 2})
        r = M.distance(self.mid, {"solid": "@1:door", "face_index": 2}, {"solid": "@1:enclosure"})
        self.assertLessEqual(abs(r["distance_mm"] - direct(nth_face(self.ref["@1:door"].shape, 2),
                                                           self.ref["@1:enclosure"].shape)), 1e-9)

    def test_posed_matches_checker_first_failure(self):
        """The checker's first failure: @1:door at 17.205734 deg about (125,-2,0) +z, 0.194976 mm from
        @1:enclosure, door face 2 against enclosure face 17."""
        where = self.fb["where"]
        ang = self.fb["pose"]["rotation"]["angle_deg"]
        self.assertEqual(ang, 17.205734)
        self.assertEqual(self.fb["pose"]["rotation"]["point_mm"], HINGE["point_mm"])
        self.assertEqual(self.fb["pose"]["rotation"]["axis"], HINGE["axis"])
        pose = P.rotation(HINGE["point_mm"], HINGE["axis"], ang)
        whole = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:enclosure"}, poses={"@1:door": pose})
        self.assertTrue(whole["posed"])
        want = direct(checker_rotated(self.ref["@1:door"].shape, ang), self.ref["@1:enclosure"].shape)
        self.assertLessEqual(abs(whole["distance_mm"] - want), 1e-9)
        self.assertLessEqual(abs(whole["distance_mm"] - where["distance_mm"]), 1e-6)   # JSON: 6 decimals
        faces = M.distance(self.mid, {"solid": "@1:door", "face_index": where["faces"]["moving"]["face_index"]},
                           {"solid": "@1:enclosure", "face_index": where["faces"]["base"]["face_index"]},
                           poses={"@1:door": pose})
        wantf = direct(checker_rotated(nth_face(self.ref["@1:door"].shape, 2), ang),
                       nth_face(self.ref["@1:enclosure"].shape, 17))
        self.assertLessEqual(abs(faces["distance_mm"] - wantf), 1e-9)
        self.assertLessEqual(abs(faces["distance_mm"] - where["distance_mm"]), 1e-6)
        # the closest points lie on the posed door and the enclosure in the plane of the checker's points
        for got, ref in ((whole["point_b_mm"], where["xyz_mm"]), (whole["point_a_mm"], where["mover_xyz_mm"])):
            self.assertAlmostEqual(got[0], ref[0], places=5)
            self.assertAlmostEqual(got[1], ref[1], places=5)

    def test_contact_and_common_volume(self):
        r = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:hinge_pin"})
        self.assertEqual(r["distance_mm"], 0.0)
        self.assertEqual(r["contact"], "touching")
        self.assertLessEqual(r["common_volume_mm3"], 1e-6)
        pose = P.rotation(HINGE["point_mm"], HINGE["axis"], 30.0)
        r = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:enclosure"}, poses={"@1:door": pose})
        self.assertLessEqual(r["distance_mm"], 1e-9)
        self.assertEqual(r["contact"], "interpenetrating")
        self.assertGreater(r["common_volume_mm3"], 1e-3)
        self.assertIn("interpenetrate", r["note"])
        r = M.distance(self.mid, {"solid": "@1:door", "face_index": 9}, {"solid": "@1:hinge_pin", "face_index": 1})
        self.assertEqual(r["contact"], "touching_or_interpenetrating")
        self.assertNotIn("common_volume_mm3", r)

    def test_identity_and_unrelated_poses(self):
        base = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:screw"})
        r = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:screw"},
                       poses={"@1:door": list(P.IDENTITY), "@1:standoff": P.translation([1, 0, 0], 50)})
        self.assertFalse(r["posed"])
        self.assertEqual(r["distance_mm"], base["distance_mm"])
        # posing b instead of a: translate the screw 3 mm along +y
        r = M.distance(self.mid, {"solid": "@1:door"}, {"solid": "@1:screw"},
                       poses={"@1:screw": P.translation([0, 1, 0], 3.0)})
        want = direct(self.ref["@1:door"].shape, checker_translated(self.ref["@1:screw"].shape, [0, 3.0, 0]))
        self.assertLessEqual(abs(r["distance_mm"] - want), 1e-9)

    def test_bad_input(self):
        good = {"solid": "@1:door"}
        for bad in (None, "door", {"solid": "@1:nothing"}, {"solid": "@1:door", "face_index": 0},
                    {"solid": "@1:door", "face_index": 99}, {"solid": "@1:door", "face_index": "x"}, {}):
            with self.assertRaises((ValueError, LookupError), msg=repr(bad)):
                M.distance(self.mid, good, bad)
        with self.assertRaises(LookupError):
            M.distance(self.mid, good, {"solid": "@1:nothing"})
        with self.assertRaises(LookupError):
            M.distance("nope", good, good)
        shear = list(P.IDENTITY)
        shear[1] = 0.5
        scale = list(P.IDENTITY)
        scale[0] = 2.0
        mirror = list(P.IDENTITY)
        mirror[0] = -1.0
        for pose in (shear, scale, mirror, [1, 2, 3], [float("nan")] * 16, "x"):
            with self.assertRaises(ValueError, msg=repr(pose)):
                M.distance(self.mid, good, {"solid": "@1:enclosure"}, poses={"@1:door": pose})
        with self.assertRaises(LookupError):
            M.distance(self.mid, good, {"solid": "@1:enclosure"}, poses={"@1:ghost": list(P.IDENTITY)})
        with self.assertRaises(ValueError):
            M.distance(self.mid, good, {"solid": "@1:enclosure"}, poses=[1, 2])


class TestProbe(Enclosure):
    AGAINST = ["@1:enclosure", "@1:standoff", "@1:screw"]

    def check_samples(self, pr, motion, moving, against, base=None):
        base = base or {}
        for s in pr["samples"]:
            mp = P.motion_pose(motion, s["value"])
            best = None
            for mk in moving:
                pose = P.compose(mp, base[mk]) if mk in base else mp
                for ok in against:
                    poses = {mk: pose}
                    if ok in base:
                        poses[ok] = base[ok]
                    r = M.distance(self.mid, {"solid": mk}, {"solid": ok}, poses=poses)
                    if best is None or r["distance_mm"] < best:
                        best = r["distance_mm"]
                    if [mk, ok] == s["pair"]:
                        self.assertLessEqual(abs(r["distance_mm"] - s["distance_mm"]), 1e-9, s)
            self.assertLessEqual(abs(best - s["distance_mm"]), 1e-9, s)
            self.assertAlmostEqual(math.dist(s["point_a_mm"], s["point_b_mm"]), s["distance_mm"], places=9)

    def test_rotation(self):
        vals = [0.0, 5.0, 10.0, 17.205734, 45.0, 90.0]
        pr = M.probe(self.mid, DOOR_SWING, ["@1:door"], self.AGAINST, vals)
        json.dumps(pr)
        self.assertEqual(pr["kind"], "sampled")
        self.assertEqual(pr["note"], "exact distances at sampled poses; not a proof of the interval between them")
        self.assertIsNone(pr["truncated"])
        self.assertEqual([s["value"] for s in pr["samples"]], vals)
        self.check_samples(pr, DOOR_SWING, ["@1:door"], self.AGAINST)
        at = pr["samples"][3]
        self.assertEqual(at["pair"], ["@1:door", "@1:enclosure"])
        self.assertLessEqual(abs(at["distance_mm"] - self.fb["where"]["distance_mm"]), 1e-6)
        want = direct(checker_rotated(self.ref["@1:door"].shape, 17.205734), self.ref["@1:enclosure"].shape)
        self.assertLessEqual(abs(at["distance_mm"] - want), 1e-9)

    def test_rotation_from_a_base_pose(self):
        """The motion is applied after the base pose: 10 deg base + 7.205734 deg of motion = 17.205734 deg."""
        base = {"@1:door": P.rotation(HINGE["point_mm"], HINGE["axis"], 10.0)}
        pr = M.probe(self.mid, DOOR_SWING, ["@1:door"], ["@1:enclosure"], [7.205734, 20.0], poses=base)
        self.check_samples(pr, DOOR_SWING, ["@1:door"], ["@1:enclosure"], base)
        want = direct(checker_rotated(self.ref["@1:door"].shape, 17.205734), self.ref["@1:enclosure"].shape)
        self.assertLessEqual(abs(pr["samples"][0]["distance_mm"] - want), 1e-9)

    def test_translation_with_present_and_group(self):
        mot = {"kind": "translation", "translation": {"direction": [0, 0, 2], "from_mm": 0, "to_mm": 20}}
        vals = [0.0, 2.5, 5.0, 12.0, -3.0]
        pr = M.probe(self.mid, mot, ["@1:screw", "@1:standoff"], ["@1:enclosure", "@1:door", "@1:standoff"],
                     vals, present=["@1:screw", "@1:standoff", "@1:enclosure"])
        self.assertEqual(pr["kind"], "sampled")
        self.assertEqual(pr["against"], ["@1:enclosure"])
        self.assertEqual({e["solid"] for e in pr["excluded"]}, {"@1:door", "@1:standoff"})
        self.check_samples(pr, mot, ["@1:screw", "@1:standoff"], ["@1:enclosure"])
        # translation is by the unit direction times the value (direction normalised, as the checker does)
        s = pr["samples"][1]
        want = min(direct(checker_translated(self.ref[k].shape, [0, 0, 2.5]), self.ref["@1:enclosure"].shape)
                   for k in ("@1:screw", "@1:standoff"))
        self.assertLessEqual(abs(s["distance_mm"] - want), 1e-9)

    def test_caps(self):
        self.assertEqual(M.MAX_PROBE_VALUES, 400)
        vals = [0.001 * i for i in range(405)]
        pr = M.probe(self.mid, DOOR_SWING, ["@1:door"], ["@1:screw"], vals, budget_s=1200.0)            # (400 proven searches)
        self.assertEqual(len(pr["samples"]), 400)
        self.assertEqual(pr["truncated"]["reason"], "max_values")
        self.assertEqual((pr["truncated"]["requested"], pr["truncated"]["evaluated"]), (405, 400))
        self.assertEqual([s["value"] for s in pr["samples"]], vals[:400])
        pr = M.probe(self.mid, DOOR_SWING, ["@1:door"], self.AGAINST, [1.0, 2.0, 3.0], budget_s=0.0)
        self.assertEqual(len(pr["samples"]), 1)
        self.assertEqual(pr["truncated"]["reason"], "time_budget")
        self.assertIn("only the first 1 of 3", pr["truncated"]["message"])

    def test_bad_input(self):
        ok = (self.mid, DOOR_SWING, ["@1:door"], ["@1:enclosure"], [1.0])
        cases = [
            dict(motion={"kind": "screw"}), dict(motion="rotation"), dict(motion={"kind": "rotation"}),
            dict(motion={"kind": "translation", "translation": {"direction": [0, 0, 0]}}),
            dict(values=[]), dict(values=[float("nan")]), dict(values=["1"]), dict(values=5),
            dict(moving=[]), dict(against=[]), dict(against=["@1:door"]),
            dict(present=["@1:enclosure"]),                     # the moving door is not present
            dict(poses={"@1:door": [0] * 16}),
        ]
        names = ["model_id", "motion", "moving", "against", "values"]
        for c in cases:
            args = dict(zip(names, ok))
            args.update(c)
            with self.assertRaises((ValueError, LookupError), msg=repr(c)):
                M.probe(**args)
        with self.assertRaises(LookupError):
            M.probe(self.mid, DOOR_SWING, ["@1:ghost"], ["@1:enclosure"], [1.0])
        with self.assertRaises(LookupError):
            M.probe("nope", *ok[1:])


class TestQuickstartCard(unittest.TestCase):
    """A second model: the quick example's card lowered into its slot (a translation probe)."""

    def test_card_insertion(self):
        from motioncheck.project_types import solid_key
        from motioncheck.step_loader import load_steps
        mid = G.load_model([QUICK])["model_id"]
        ref = {solid_key(lf): lf for lf in load_steps([QUICK]).leaves}
        mot = {"kind": "translation", "translation": {"direction": [0, 0, -1], "from_mm": 0, "to_mm": 15}}
        vals = [0.0, 1.0, 3.0, 5.173, 8.0]
        pr = M.probe(mid, mot, ["@1:card"], ["@1:base", "@1:lid"], vals)
        for s in pr["samples"]:
            r = M.distance(mid, {"solid": s["pair"][0]}, {"solid": s["pair"][1]},
                           poses={"@1:card": P.translation([0, 0, -1], s["value"])})
            self.assertLessEqual(abs(r["distance_mm"] - s["distance_mm"]), 1e-9)
            want = min(direct(checker_translated(ref["@1:card"].shape, [0, 0, -s["value"]]), ref[k].shape)
                       for k in ("@1:base", "@1:lid"))
            self.assertLessEqual(abs(s["distance_mm"] - want), 1e-9)


if __name__ == "__main__":
    unittest.main()
