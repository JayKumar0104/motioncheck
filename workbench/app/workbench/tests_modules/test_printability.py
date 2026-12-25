"""Printability through the adapter: the module's `review_bundle` on the Workbench's actual MeshBundle
(`workbench.server.geometry.load_model` + `mesh_bundle`, in the runner subprocess), refusals of broken mappings, and
the standalone 3MF path with an instance transform."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import support as S
from workbench.server.modules.base import contains_key
from workbench.server.modules.printability import SLICER_DIFFERENCES

HUB_A = str(S.PRINT / "samples" / "Hub-A.step")
KEY = "@1:COMPOUND"


def hub_a():
    return S.cached(("print", "hubA"), lambda: S.api.printability_review_bundle(files=[HUB_A], solid=KEY))


def pose(rv, key):
    return [f for f in rv["findings"] if f["pose"] == key]


class HubA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = hub_a()
        cls.rv = cls.job["review"]

    def test_advisory_review_on_the_workbench_meshbundle(self):
        self.assertEqual(self.job["status"], "complete", self.job["reason"])
        rv = self.rv
        self.assertEqual(rv["authority"], "advisory")
        self.assertEqual(rv["status"], "complete")
        self.assertFalse(contains_key(self.job, "verdict"))
        self.assertIsNone(S.load(Path(self.job["run_dir"]) / "result.json.run.json")["verdict"])
        pr = rv["printability"]
        self.assertEqual(pr["mode"], "workbench_meshbundle")
        self.assertEqual(pr["channel"], "printability.advisories")
        fm = pr["face_mapping"]
        self.assertTrue(fm["complete"])
        self.assertEqual(fm["model"]["source"], "workbench.server.geometry.load_model + mesh_bundle")
        self.assertEqual(fm["model"]["model_id"], pr["model_id"])
        self.assertEqual(fm["bundle"]["model_id"], pr["model_id"])
        self.assertEqual(fm["bundle"]["solid_entries_for_key"], 1)
        bundle = S.load(Path(self.job["run_dir"]) / "bundle.json")
        self.assertEqual(bundle["model_id"], pr["model_id"])
        n_faces = len([s for s in bundle["solids"] if s["key"] == KEY][0]["faces"])
        self.assertEqual(fm["faces"], n_faces)
        self.assertIn("no print approval", pr["authority_note"])
        self.assertTrue(pr["binding"])

    def test_poses_overlays_profile_uncertainty_slicer_differences(self):
        rv = self.rv
        pr = rv["printability"]
        keys = [p["key"] for p in pr["poses"]]
        self.assertEqual(sorted(keys), sorted(["+Z", "−Z", "+X", "−X", "+Y", "−Y"]))
        self.assertEqual(keys[0], "+Z")                                # the module's ranking
        self.assertEqual([g["id"] for g in rv["groups"]], [f"pose:{k}" for k in keys])
        cells = rv["coverage"]["planned"]
        for k in keys:
            sup = pr["overlays"]["poses"][k]["support"]
            self.assertEqual(sum(sup["cells_per_class"].values()), cells, k)
            self.assertTrue(sup["pointer"].startswith("/event/report/poses/"))
        self.assertTrue({"triangles", "face", "cells", "thickness"} <= set(pr["overlays"]["display"]))
        th = {t["name"]: t for t in rv["profile"]["thresholds"]}
        self.assertEqual(th["wall"]["value"], 0.8)
        self.assertEqual(th["bridge"]["value"], 10)
        self.assertEqual(th["angle"]["unit"], "deg")
        self.assertIn("Bambu Lab A1", rv["profile"]["name"])
        self.assertIn("No guaranteed error bound", pr["uncertainty"])
        self.assertIn("No guaranteed error bound", rv["coverage"]["uncertainty"])
        self.assertGreater(rv["coverage"]["area_percent_with_accepted_depth"], 99.0)
        self.assertEqual(len(pr["known_slicer_differences"]), len(SLICER_DIFFERENCES))
        for src, text in SLICER_DIFFERENCES:                         # quoted verbatim from the pinned docs
            doc = re.sub(r"\s+", " ", (S.PRINT / src).read_text("utf-8"))
            self.assertIn(text, doc, src)

    def test_validation_record_values_through_the_bundle(self):
        # docs/VALIDATION.md (Hub A, +Z, A1 PLA): wall ~0.560 mm, stroke ~0.320 mm, boss radial 0.600 mm on two
        # posts, bridge 18.00 mm, horizontal 6 mm bore
        z = pose(self.rv, "+Z")
        by = {}
        for f in z:
            by.setdefault(f["check"], []).append(f)
        wall = by["wall"][0]
        self.assertAlmostEqual([m["value"] for m in wall["measured"] if m["name"] == "sampled depth (ray)"][0],
                               0.56, places=3)
        self.assertEqual(wall["threshold"]["value"], 0.8)
        self.assertEqual(wall["where"]["faces"][0]["solid"], KEY)
        self.assertIsInstance(wall["where"]["faces"][0]["face_index"], int)
        self.assertEqual(len(wall["where"]["point_mm"]), 3)
        self.assertTrue(any("No guaranteed error bound" in u for u in wall["unknowns"]))
        detail = by["detail"][0]
        self.assertAlmostEqual([m["value"] for m in detail["measured"] if m["name"] == "sampled depth (ray)"][0],
                               0.32, places=3)
        bosses = by["boss"]
        self.assertEqual(len(bosses), 2)
        for b in bosses:
            self.assertAlmostEqual([m["value"] for m in b["measured"] if m["name"] == "radial difference"][0], 0.6,
                                   places=4)
            self.assertEqual(b["threshold"]["value"], 1.2)
        self.assertIn("18.00 mm", by["bridge"][0]["what_happened"])
        self.assertIn("Horizontal bore", by["hole"][0]["title"])
        for f in self.rv["findings"]:
            self.assertIn(f["module_outcome"]["level"], ("warning", "violation", "note"))
            self.assertTrue(f["action"])
            self.assertIn("advisory", f["module_outcome"]["scope"])

    def test_review_route(self):
        rv = S.api.review("printability", self.job["result"]["path"])
        self.assertEqual(rv["provenance"]["origin"], "run")
        self.assertEqual(len(rv["findings"]), len(self.rv["findings"]))


class Refusals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = hub_a()
        cls.bundle = S.load(Path(cls.base["run_dir"]) / "bundle.json")
        cls.dir = S.WORK / "bundles"
        cls.dir.mkdir(parents=True, exist_ok=True)

    def _run(self, name, bundle, solid=KEY):
        p = self.dir / name
        p.write_text(json.dumps(bundle))
        return S.api.printability_review_bundle(bundle_path=str(p), solid=solid)

    def _refused(self, job, words, by="the module (printability.adapter.review_bundle)"):
        self.assertEqual(job["status"], "error")
        self.assertIn(f"refused by {by}", job["reason"])
        self.assertIn(words, job["reason"])
        self.assertIsNone(job["review"])
        self.assertEqual(job["exit_code"], 3)

    def test_unchanged_bundle_file_is_accepted(self):
        job = self._run("same.json", self.bundle)
        self.assertEqual(job["status"], "complete", job["reason"])
        self.assertEqual(len(job["review"]["findings"]), len(self.base["review"]["findings"]))

    def test_ambiguous_key_refused(self):
        b = json.loads(json.dumps(self.bundle))
        b["solids"].append(json.loads(json.dumps(b["solids"][0])))
        self._refused(self._run("dup.json", b), "Need one identified solid")

    def test_unknown_key_refused(self):
        self._refused(self._run("same2.json", self.bundle, solid="@1:nothing"), "Need one identified solid")

    def test_partial_mapping_refused(self):
        b = json.loads(json.dumps(self.bundle))
        b["solids"][0]["faces"] = b["solids"][0]["faces"][:-1]                 # last face's triangles unmapped
        self._refused(self._run("partial.json", b), "Unmapped triangles")

    def test_zero_triangle_face_refused(self):
        b = json.loads(json.dumps(self.bundle))
        f = b["solids"][0]["faces"]
        f[3]["count"] = 0
        self._refused(self._run("zero.json", b), "Broken face ordering")

    def test_changed_model_id_refused(self):
        job = S.api.printability_review_bundle(files=[HUB_A], solid=KEY, model_id="0" * 24)
        self._refused(job, "is not the requested model", by="the runner's model-id binding")


class ThreeMF(unittest.TestCase):
    def test_3mf_with_an_instance_transform(self):
        job = S.run_job("printability", {"action": "inspect", "file": S.BOX_3MF})
        self.assertEqual(job["status"], "complete", job["reason"])
        rv = job["review"]
        part = rv["printability"]["part"]
        # 3MF row-vector convention: rows m00 m01 m02 / m10 m11 m12 / m20 m21 m22 / translation (module's 4x4 form)
        self.assertEqual(part["buildTransform"], [[0.0, 1.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0],
                                                  [30.0, 40.0, 0.0, 1.0]])
        self.assertEqual([round(v, 6) for v in part["size"]], [10.0, 20.0, 5.0])     # rotated 90 deg about Z
        self.assertEqual(rv["printability"]["mode"], "standalone_file")
        self.assertEqual(rv["authority"], "advisory")
        self.assertTrue(part["closed"])
        self.assertFalse(contains_key(job, "verdict"))


if __name__ == "__main__":
    unittest.main()


class HttpRoute(unittest.TestCase):
    """Visual review F2 (rc1): the Workbench route answers with the review itself (the client's format), bound to the
    open model and solid; a failed review answers with its reason."""

    def test_review_bundle_route_returns_the_review_of_the_open_model(self):
        import threading
        import urllib.request
        from workbench.server import app
        from workbench.tests import _hosts
        _hosts.need_loopback()
        srv = app.make_server(port=0, token="tp")
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def call(path, body):
                req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", method="POST",
                                             data=json.dumps(body).encode(),
                                             headers={"X-MC-Token": "tp", "Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=1200) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read() or b"{}")
            import urllib.error
            st, info = call("/api/model/load", {"files": [HUB_A]})
            self.assertEqual(st, 200, info)
            st, rv = call("/api/modules/printability/review_bundle", {"model_id": info["model_id"], "solid": KEY})
            self.assertEqual(st, 200, rv)
            self.assertEqual(rv["schema"], "motioncheck.workbench-module-review/1")
            self.assertEqual((rv["module"]["name"], rv["authority"]), ("printability", "advisory"))
            self.assertEqual((rv["model_id"], rv["solid"]), (info["model_id"], KEY))
            self.assertTrue(rv["findings"] and isinstance(rv["groups"], list) and rv["coverage"])
            st, bad = call("/api/modules/printability/review_bundle", {"model_id": info["model_id"], "solid": "@9:NONE"})
            self.assertNotEqual(st, 200, bad)
            self.assertIn("error", bad)
        finally:
            srv.shutdown()
            srv.server_close()
