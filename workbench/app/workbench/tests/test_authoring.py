"""Phase 12 authoring (phase12/SPEC.md 1 I4-I6, 2, 3): TOML preservation, units, form compile, identity binding.

Run from the repository root:  bin/py -m unittest workbench.tests.test_authoring -v

The checker is the reference throughout: validation is its load_project, face bindings are its resolvers, and the
end-to-end tests run bin/motioncheck on the authored project and read the verdicts it writes.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.environ.setdefault("MOTIONCHECK_APP_HOME", tempfile.mkdtemp(prefix="wb-auth-home-"))

from workbench.server import authoring as A  # noqa: E402
from workbench.server import geometry as G  # noqa: E402
from workbench.server import tomldoc as T  # noqa: E402
from workbench.server import units as U  # noqa: E402

QUICK = os.path.join(ROOT, "examples/quickstart/quickstart.step")
ENC = os.path.join(ROOT, "examples/phase10/enclosure/enclosure_source.step")
ENC_TOML = os.path.join(ROOT, "examples/phase10/enclosure/enclosure.toml")
DESIGNER_TOML = os.path.join(ROOT, "examples/designer/designer.toml")
MC = os.path.join(ROOT, "bin", "motioncheck")


def faces_where(model_id, solid, pred):
    """Face indices of a solid whose exact properties satisfy pred(info)."""
    m = G.get_model(model_id)
    out = []
    for i in range(1, len(m.faces_of(solid)) + 1):
        info = G.face_info(model_id, solid, i)
        if pred(info):
            out.append(i)
    return out


def run_check(project, out):
    p = subprocess.run([MC, "project", "check", project, "--out", out], capture_output=True, text=True, timeout=600)
    with open(out) as fh:
        return p.returncode, json.load(fh)


def op_verdicts(res):
    v = {}
    for pr in res.get("procedures") or []:
        for o in pr.get("operations") or []:
            v[f"{pr['id']}/{o['id']}"] = o.get("verdict")
    for r in res.get("requirements") or []:
        v[r["id"]] = r.get("verdict")
    return v


class TomlPreservation(unittest.TestCase):
    def test_every_repo_project_round_trips(self):
        """Every example and lane project re-renders to the same document, and unchanged files to the same bytes."""
        files = sorted(set(glob.glob(os.path.join(ROOT, "examples", "**", "*.toml"), recursive=True)
                           + glob.glob(os.path.join(ROOT, "lanes", "review1*", "**", "*.toml"), recursive=True)))
        self.assertGreater(len(files), 10)
        identical = 0
        for f in files:
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
            doc = tomllib.loads(text)
            try:
                out, _ = T.render(text, doc)
            except T.RenderError:
                continue        # non-finite fixtures: refused, never written
            self.assertEqual(tomllib.loads(out), doc, f)
            identical += out == text
        self.assertGreater(identical / len(files), 0.95)

    def test_edit_keeps_untouched_blocks_and_comments(self):
        text = open(ENC_TOML, encoding="utf-8").read()
        doc = tomllib.loads(text)
        doc["procedure"][0]["operation"][0]["min_clearance_mm"] = 0.25
        out, mode = T.render(text, doc)
        self.assertEqual(mode, "preserved")
        self.assertEqual(tomllib.loads(out), doc)
        # the file's header comment and every unchanged block (with its text) survive
        self.assertTrue(out.startswith(text.split("[project]")[0]))
        for blk in ("[hinges.door_hinge]", "[datums.screw_axis]", "[envelopes.driver]", 'id = "reach_earth_screw"'):
            self.assertIn(blk, out)
        self.assertIn("min_clearance_mm = 0.25", out)

    def test_unknown_content_is_preserved(self):
        text = ('# top comment\n[project]\nname = "x"\nunits = "mm"\nfuture_key = 3  # kept\n\n[inputs]\na = "q.step"\n'
                '\n[[requirement]]\nid = "r1"\nkind = "usb_mating"\nplug = "p"\n\n[mystery]\nx = [1, 2]\n')
        doc = tomllib.loads(text)
        doc.setdefault("requirement", []).append({"id": "r2", "kind": "clearance", "parts": ["a"], "against": "*",
                                                  "min_clearance_mm": 0.5})
        out, _ = T.render(text, doc)
        back = tomllib.loads(out)
        self.assertEqual(back, doc)
        self.assertIn("future_key = 3  # kept", out)
        self.assertIn("[mystery]", out)
        self.assertIn('kind = "usb_mating"', out)

    def test_values(self):
        for v in (0.1, 1e-05, 2.5e+20, -0.0, 3, True, "a\"b\\c\n", [1, 2.5], {"x": [1, {"y": "z"}]}):
            doc = {"t": {"v": v}}
            self.assertEqual(tomllib.loads(T.dumps(doc)), doc)
        with self.assertRaises(T.RenderError):
            T.dumps({"t": {"v": float("nan")}})


class Units(unittest.TestCase):
    def test_lengths(self):
        self.assertEqual(U.length_mm("0.5")[0], 0.5)
        self.assertEqual(U.length_mm("0.02 in")[0], 0.508)
        self.assertEqual(U.length_mm("20 thou")[0], 0.508)
        self.assertEqual(U.length_mm("1 in")[0], 25.4)
        self.assertEqual(U.length_mm("150 um")[0], 0.15)
        self.assertEqual(U.length_mm("1.5 cm")[0], 15.0)
        for bad in ("", "abc", "5 parsecs", "1 deg"):
            with self.assertRaises(U.UnitError):
                U.length_mm(bad)

    def test_angles(self):
        self.assertEqual(U.angle_deg("90")[0], 90.0)
        self.assertAlmostEqual(U.angle_deg("1.5707963267948966 rad")[0], 90.0, places=8)
        with self.assertRaises(U.UnitError):
            U.angle_deg("3 mm")


class FormsWithoutGeometry(unittest.TestCase):
    """Edits that need no pick: existing aliases, numbers. The checker's load_project validates every result."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wb-auth-")
        for f in ("designer.toml", "designer_revA.step"):
            shutil.copy(os.path.join(ROOT, "examples/designer", f), self.dir)
        self.p = os.path.join(self.dir, "designer.toml")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_existing_check_is_editable_and_lossless(self):
        d = A.open_document(self.p)
        chk = {c["ref"]: c for c in d["checks"]}["operation:fit_module/lower_module"]
        self.assertTrue(chk["editable"])
        self.assertEqual(chk["form"], "move")
        # re-saving the decompiled spec unchanged changes nothing
        r = A.apply(self.p, {"op": "put", "spec": chk["spec"], "replace": chk["ref"]}, commit=False)
        self.assertEqual(r["text"], d["text"])
        self.assertEqual(r["validation"]["status"], "ok")

    def test_create_edit_duplicate_delete(self):
        spec = {"form": "clearance", "id": "clip_gap", "parts": {"parts": [{"alias": "cable_clip"}],
                                                                  "against": [{"alias": "module"}]},
                "values": {"min_clearance_mm": "0.012 in"}, "basis": "declared test value"}
        r = A.apply(self.p, {"op": "put", "spec": spec}, commit=True)
        self.assertTrue(r["saved"])
        self.assertTrue(os.path.exists(r["history"]))
        doc = tomllib.loads(open(self.p).read())
        req = doc["requirement"][0]
        self.assertEqual(req["min_clearance_mm"], 0.3048)      # 0.012 in, exactly
        self.assertEqual(req["parts"], ["cable_clip"])
        # edit
        spec["values"]["min_clearance_mm"] = 0.4
        A.apply(self.p, {"op": "put", "spec": spec, "replace": "requirement:clip_gap"}, commit=True)
        self.assertEqual(tomllib.loads(open(self.p).read())["requirement"][0]["min_clearance_mm"], 0.4)
        # duplicate, delete
        r = A.apply(self.p, {"op": "duplicate", "ref": "requirement:clip_gap"}, commit=True)
        ids = [x["id"] for x in tomllib.loads(open(self.p).read())["requirement"]]
        self.assertEqual(ids, ["clip_gap", "clip_gap_copy"])
        A.apply(self.p, {"op": "delete", "ref": "requirement:clip_gap"}, commit=True)
        doc = tomllib.loads(open(self.p).read())
        self.assertEqual([x["id"] for x in doc["requirement"]], ["clip_gap_copy"])
        self.assertEqual(doc["procedure"][0]["operation"][0]["id"], "lower_module")   # untouched

    def test_missing_values_are_errors_not_defaults(self):
        spec = {"form": "clearance", "id": "x", "parts": {"parts": [{"alias": "module"}], "against": "*"},
                "values": {}}
        with self.assertRaises(A.AuthoringError) as cm:
            A.apply(self.p, {"op": "put", "spec": spec})
        self.assertEqual(cm.exception.code, "missing_value")

    def test_checker_refusal_blocks_save(self):
        # a stroke that is not a stroke: to <= from is refused before writing
        chk = {c["ref"]: c for c in A.open_document(self.p)["checks"]}["operation:fit_module/lower_module"]
        spec = json.loads(json.dumps(chk["spec"]))
        spec["values"]["to_mm"] = spec["values"]["from_mm"]
        with self.assertRaises(A.AuthoringError):
            A.apply(self.p, {"op": "put", "spec": spec, "replace": chk["ref"]}, commit=True)
        self.assertEqual(open(self.p).read(), open(os.path.join(ROOT, "examples/designer/designer.toml")).read())

    def test_conflict_on_changed_file(self):
        d = A.open_document(self.p)
        with open(self.p, "a") as fh:
            fh.write("\n# edited elsewhere\n")
        with self.assertRaises(A.AuthoringError) as cm:
            A.apply(self.p, {"op": "duplicate", "ref": "operation:fit_module/lower_module"},
                    base_sha256=d["sha256"], commit=True)
        self.assertEqual(cm.exception.code, "conflict")

class PicksOnGeometry(unittest.TestCase):
    """New projects from STEP, picks bound by the checker's resolvers, verdicts from bin/motioncheck."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="wb-auth-geo-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_quickstart_from_scratch(self):
        p = A.new_project(os.path.join(self.dir, "qs"), "Quick from scratch", [QUICK])
        self.assertEqual(A.validate_text(p, open(p).read())[0]["status"], "empty")
        step = os.path.join(os.path.dirname(p), "inputs", "quickstart.step")
        info = G.load_model([step])
        model = G.get_model(info["model_id"])
        keys = {s["label"]: s["key"] for s in info["solids"]}
        lid, base, card = keys["lid"], keys["base"], keys["card"]
        lid_under = faces_where(info["model_id"], lid, lambda f: f["surface"] == "plane"
                                and f["plane"]["normal"][2] < -0.999 and abs(f["centroid_mm"][2] - 10) < 1e-6)
        pad_tops = faces_where(info["model_id"], base, lambda f: f["surface"] == "plane"
                               and f["plane"]["normal"][2] > 0.999 and abs(f["centroid_mm"][2] - 10) < 1e-6)
        self.assertEqual(len(lid_under), 1)
        self.assertEqual(len(pad_tops), 2)
        spec = {"form": "lift_off", "id": "lift_lid", "parts": {"moving": [{"solid": lid}], "base": [{"solid": base}]},
                "values": {"normal": [0, 0, 1], "to_mm": "5", "near_seat_mm": 0.5, "near_seat_floor_mm": 0.05,
                           "min_clearance_mm": 0.2},
                "faces": {"pairs": [{"name": f"pad_{i}", "moving": {"solid": lid, "face_index": lid_under[0]},
                                     "base": {"solid": base, "face_index": f}} for i, f in enumerate(pad_tops)]}}
        r = A.apply(p, {"op": "put", "spec": spec}, model=model, commit=True)
        self.assertEqual(r["validation"]["status"], "ok", r["validation"])
        self.assertEqual(r["problems"], [])
        seat = r["bindings"]["seats"]["lift_lid_seat"]
        self.assertEqual([pr["status"] for pr in seat["pairs"]], ["seated", "seated"])
        self.assertEqual(sorted(pr["base_face"]["face_index"] for pr in seat["pairs"]), sorted(pad_tops))
        spec2 = {"form": "move", "id": "insert_card", "parts": {"moving": [{"solid": card}]},
                 "values": {"direction": [0, 0, -1], "from_mm": -15, "to_mm": 0, "min_clearance_mm": "0.2 mm"}}
        r = A.apply(p, {"op": "put", "spec": spec2}, model=model, commit=True)
        self.assertEqual(r["validation"]["status"], "ok", r["validation"])
        rc, res = run_check(p, os.path.join(self.dir, "qs_result.json"))
        v = op_verdicts(res)
        self.assertEqual(v["checks/lift_lid"], "PASS")
        self.assertEqual(v["checks/insert_card"], "FAIL")      # the known quick-example failure
        self.assertEqual(rc, 1)

    def test_misbinding_is_refused(self):
        """A pick the checker would bind to another face is refused (I5): a seat pair whose base pick is a pad top
        but whose moving pick is a face that does not rest on it has no common interior point."""
        p = A.new_project(os.path.join(self.dir, "qs2"), "Quick misbind", [QUICK])
        step = os.path.join(os.path.dirname(p), "inputs", "quickstart.step")
        info = G.load_model([step])
        model = G.get_model(info["model_id"])
        keys = {s["label"]: s["key"] for s in info["solids"]}
        lid, base = keys["lid"], keys["base"]
        lid_top = faces_where(info["model_id"], lid, lambda f: f["surface"] == "plane"
                              and f["plane"]["normal"][2] > 0.999)
        pad = faces_where(info["model_id"], base, lambda f: f["surface"] == "plane"
                          and f["plane"]["normal"][2] > 0.999 and abs(f["centroid_mm"][2] - 10) < 1e-6)[0]
        spec = {"form": "lift_off", "id": "bad", "parts": {"moving": [{"solid": lid}], "base": [{"solid": base}]},
                "values": {"normal": [0, 0, 1], "to_mm": 5, "near_seat_mm": 0.5, "near_seat_floor_mm": 0.05,
                           "min_clearance_mm": 0.2},
                "faces": {"pairs": [{"name": "p", "moving": {"solid": lid, "face_index": lid_top[0]},
                                     "base": {"solid": base, "face_index": pad}}]}}
        with self.assertRaises(A.AuthoringError):
            A.apply(p, {"op": "put", "spec": spec}, model=model, commit=True)

    def test_tool_approach_matches_hand_written_datums(self):
        """Picking the enclosure screw's cylinder and head face gives the datums written by hand in enclosure.toml."""
        d = os.path.join(self.dir, "enc")
        os.makedirs(d)
        for f in ("enclosure.toml", "enclosure_source.step"):
            shutil.copy(os.path.join(ROOT, "examples/phase10/enclosure", f), d)
        p = os.path.join(d, "enclosure.toml")
        info = G.load_model([os.path.join(d, "enclosure_source.step")])
        model = G.get_model(info["model_id"])
        screw = {s["label"]: s["key"] for s in info["solids"]}["screw"]
        cyl = faces_where(info["model_id"], screw, lambda f: f["surface"] == "cylinder"
                          and abs(f["cylinder"]["radius_mm"] - 2.75) < 1e-6)
        top = faces_where(info["model_id"], screw, lambda f: f["surface"] == "plane"
                          and f["plane"]["normal"][1] < -0.999)
        top = [i for i in top if abs(G.face_info(info["model_id"], screw, i)["centroid_mm"][1] - 42.6) < 1e-6]
        self.assertTrue(cyl and len(top) == 1)
        spec = {"form": "tool_approach", "id": "reach_again", "state": "door_open", "procedure": "earth_screw_service",
                "parts": {"screw": [{"alias": "screw"}]},
                "values": {"tool_diameter_mm": 6.0, "tool_length_mm": 100.0, "from_mm": -60, "to_mm": -0.5,
                           "min_clearance_mm": 0.2},
                "faces": {"axis": {"solid": screw, "face_index": cyl[0]},
                          "target": {"solid": screw, "face_index": top[0]}}}
        r = A.apply(p, {"op": "put", "spec": spec}, model=model, commit=False)
        self.assertEqual(r["problems"], [])
        doc = tomllib.loads(r["text"])
        ax, tg = doc["datums"]["reach_again_axis"], doc["datums"]["reach_again_target"]
        self.assertEqual(ax["direction"], [0.0, 1.0, 0.0])
        self.assertEqual(ax["radius_mm"], 2.75)
        self.assertEqual(tg["normal"], [0.0, -1.0, 0.0])
        self.assertEqual(r["bindings"]["datums"]["reach_again_axis"]["status"], "resolved")
        hand = r["bindings"]["datums"]["screw_axis"]
        mine = r["bindings"]["datums"]["reach_again_axis"]
        self.assertEqual(hand["direction"], mine["direction"])
        for i in range(3):
            # the same axis line: both resolved points lie on it (they differ only along the axis)
            if i != 1:
                self.assertAlmostEqual(hand["point_mm"][i], mine["point_mm"][i], places=6)

    def test_swing_interface_pick(self):
        """The enclosure hinge rebuilt from picks: door bore on the pin, resolved by the checker's hinge resolver."""
        d = os.path.join(self.dir, "enc2")
        os.makedirs(d)
        for f in ("enclosure.toml", "enclosure_source.step"):
            shutil.copy(os.path.join(ROOT, "examples/phase10/enclosure", f), d)
        p = os.path.join(d, "enclosure.toml")
        info = G.load_model([os.path.join(d, "enclosure_source.step")])
        model = G.get_model(info["model_id"])
        k = {s["label"]: s["key"] for s in info["solids"]}
        spec = {"form": "swing", "id": "swing_again", "state": "closed", "procedure": "earth_screw_service",
                "parts": {"moving": [{"alias": "door"}], "base": [{"group": "frame"}]},
                "values": {"from_deg": 0, "to_deg": 105, "min_clearance_mm": 0.2},
                "faces": {"interfaces": [{"name": "bore_on_pin", "kind": "cylinder",
                                          "moving": {"solid": k["door"], "face_index": 9},
                                          "base": {"solid": k["hinge_pin"], "face_index": 1}}]}}
        r = A.apply(p, {"op": "put", "spec": spec}, model=model, commit=False)
        self.assertEqual(r["validation"]["status"], "ok", r["validation"])
        self.assertEqual(r["problems"], [])
        rows = r["bindings"]["hinges"]["swing_again_hinge"]["interfaces"]
        self.assertEqual((rows[0]["moving_face"]["face_index"], rows[0]["base_face"]["face_index"]), (9, 1))


if __name__ == "__main__":
    unittest.main()
