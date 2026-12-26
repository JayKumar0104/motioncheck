"""ECAD through the adapter: real `mcecad` runs on examples/original_node (rev A, enclosure rev B), the D05
missing-model qualification fixture, the scene bound to its result, and the Circuitique interchange round trip."""
from __future__ import annotations

import unittest
from pathlib import Path

import support as S
from workbench.server.modules.base import contains_key, provenance_of, read_result_once

NODE = S.ECAD / "examples" / "original_node"
# without KiCad's own 3D models (not in this repository) the example is rightly INCONCLUSIVE: tests/test_checks.py of the module, WithoutTheLibrary
needs_models = unittest.skipUnless(any(Path(d).is_dir() for d in ("/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels", "/usr/share/kicad/3dmodels", "/usr/local/share/kicad/3dmodels")), "KiCad 10 3D model library not installed")
SCOPE_WORDS = "module-specific (motioncheck-ecad): not an assembly or project verdict"


def rev_a():
    return S.ecad_check(NODE / "node.toml", key="node_revA")


def rev_b():
    return S.ecad_check(NODE / "revB" / "node_revB.toml", key="node_revB")


def j1(rv):
    f = [x for x in rv["findings"] if x["id"] == "connector_access/J1"]
    assert len(f) == 1, [x["id"] for x in rv["findings"] if "J1" in x["id"]]
    return f[0]


def meas(f, name):
    m = [x["value"] for x in f["measured"] if x["name"] == name]
    return m[0] if m else None


class OriginalNodeRevA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = rev_a()
        cls.rv = cls.job["review"]

    @needs_models
    def test_outcome_is_module_specific_never_a_verdict(self):
        self.assertEqual(self.job["status"], "complete", self.job["reason"])
        self.assertEqual(self.job["exit_code"], 1)                      # the module's FAIL exit
        rv = self.rv
        self.assertEqual(rv["authority"], "module_specific")
        self.assertEqual(rv["module_outcome"]["value"], "FAIL")
        self.assertEqual(rv["module_outcome"]["scope"], SCOPE_WORDS)
        self.assertFalse(contains_key(self.job, "verdict"))
        for name in ("job.json", "review.json"):
            self.assertFalse(contains_key(S.load(Path(self.job["run_dir"]) / name), "verdict"))
        self.assertIsNone(S.load(Path(self.job["run_dir"]) / "result.json.run.json")["verdict"])
        for f in rv["findings"]:
            self.assertEqual(f["module_outcome"]["scope"], SCOPE_WORDS)
        self.assertEqual(rv["provenance"]["origin"], "run")
        self.assertFalse(rv["stale"]["stale"])
        self.assertTrue(any(i["role"] == "project" for i in rv["stale"]["checked"]))

    def test_registration_alignment_and_units(self):
        reg = self.rv["ecad"]["registration"]
        self.assertEqual(reg["status"], "registered")
        self.assertEqual(reg["method"], "holes")
        self.assertEqual(reg["max_residual_mm"], 0.0)
        self.assertEqual(reg["uncertainty_mm"], 0.0)
        # EXPECTED.md: T(p) = (-y - 23, x - 36, z + 6)
        self.assertEqual(reg["transform_board_to_assembly"], [[0.0, -1.0, 0.0, -23.0], [1.0, 0.0, 0.0, -36.0],
                                                              [0.0, 0.0, 1.0, 6.0], [0.0, 0.0, 0.0, 1.0]])
        units = self.rv["ecad"]["units"]
        self.assertIn("mm", units["board"])
        self.assertTrue(any(u and u[0]["unit"] == "mm" for u in units["enclosure"].values()))
        self.assertTrue(all(i["units"] for i in self.rv["inputs"]))

    @needs_models
    def test_coverage_lists_components_and_missing(self):
        cov = self.rv["coverage"]
        self.assertIn("missing_components", cov)
        self.assertEqual(cov["missing_components"], [])                  # this example has none (D05 below has)
        comp = cov["components"]
        self.assertEqual(comp["by_evidence"], {"exact": 13, "envelope": 1, "courtyard": 0, "none": 5, "missing": 0})
        self.assertIn("BZ1", comp["refs"]["envelope"])
        self.assertTrue(any("envelope" in n for n in cov["notes"]))
        self.assertEqual(cov["checked"], len(self.rv["findings"]))

    @needs_models
    def test_usb_opening_fails_within_tolerance(self):
        f = j1(self.rv)
        self.assertEqual(f["module_outcome"]["value"], "FAIL")
        self.assertEqual([r["code"] for r in f["module_outcome"]["reasons"]], ["fails_within_tolerance", "at_a_shift"])       # (and where: audit of rc3, 1)
        self.assertAlmostEqual(meas(f, "clearance_mm"), 0.2916, places=4)            # nominal
        self.assertAlmostEqual(meas(f, "adverse: worst checked tolerance scenario"), 0.1217, places=4)
        self.assertEqual(f["threshold"]["value"], 0.25)
        self.assertEqual(f["threshold"]["unit"], "mm")
        self.assertAlmostEqual(f["tolerance"]["nominal_mm"], 0.291622, places=6)
        self.assertAlmostEqual(f["tolerance"]["worst_checked_mm"], 0.121668, places=6)
        self.assertEqual({t["tolerance"] for t in f["tolerance"]["stack"]}, {"enclosure_profile", "board_position"})
        self.assertEqual(f["where"]["refdes"], ["J1"])
        self.assertIsNotNone(f["where"]["board_xy_mm"])
        self.assertIn("--only connector_access", f["witness"]["replay"])
        self.assertEqual(f["priority"], 1)

    def test_connectors_and_holes(self):
        con = {f["id"] for f in self.rv["ecad"]["connectors"]}
        self.assertTrue({"connector_access/J1", "connector_access/J2"} <= con)
        self.assertTrue(any(i.startswith("plug_insertion/") for i in con))
        holes = {h["name"]: h for h in self.rv["ecad"]["holes"] if h["kind"] == "mounting"}
        self.assertEqual(sorted(holes), ["H1", "H2", "H3", "H4"])
        self.assertTrue(all(h["diameter_mm"] == 3.2 for h in holes.values()))
        mounting = [f for f in self.rv["findings"] if f["check"] == "mounting"]
        self.assertEqual(len(mounting), 4)
        self.assertTrue(all(f["module_outcome"]["value"] == "PASS" for f in mounting))

    @needs_models
    def test_scene_bound_to_the_result(self):
        out = S.api.ecad_scene(str(NODE / "node.toml"), result=self.job["result"]["path"])
        self.assertEqual(out["job"]["status"], "complete", out["job"]["reason"])
        scene = S.load(out["scene"])
        self.assertEqual(scene["kind"], "mcecad.scene")
        self.assertTrue(scene["display_only"])
        b = out["binding"]
        self.assertEqual(b["result"]["sha256"], self.job["result"]["sha256"])
        self.assertEqual(b["result"]["origin"], "run")
        self.assertTrue(b["result"]["same_project"])
        self.assertEqual(b["result"]["module_outcome"]["value"], "FAIL")
        self.assertEqual(b["scene"]["sha256"], out["job"]["extra"]["output_sha256"]["scene"])
        self.assertFalse(contains_key(out, "verdict"))
        jp = Path(out["job"]["run_dir"]) / "job.json"                    # sealed after the binding was added
        data, sha, doc = read_result_once(jp)
        self.assertEqual(provenance_of(jp, sha)["origin"], "run")
        self.assertEqual(doc["extra"]["binding"]["result"]["sha256"], self.job["result"]["sha256"])
        bp = Path(out["job"]["run_dir"]) / "binding.json"
        self.assertEqual(provenance_of(bp, read_result_once(bp)[1])["origin"], "run")
        # without an explicit result: the latest owned ECAD result for the same project is used
        out2 = S.api.ecad_scene(str(NODE / "node.toml"))
        self.assertIsNotNone(out2["binding"]["result"])
        self.assertEqual(out2["binding"]["result"]["origin"], "run")


class OriginalNodeRevB(unittest.TestCase):
    @needs_models
    def test_enclosure_rev_b_clears_the_usb_opening(self):
        job = rev_b()
        self.assertEqual(job["status"], "complete", job["reason"])
        self.assertEqual(job["exit_code"], 0)
        rv = job["review"]
        self.assertEqual(rv["module_outcome"]["value"], "PASS")
        self.assertEqual(rv["module_outcome"]["scope"], SCOPE_WORDS)
        f = j1(rv)
        self.assertEqual(f["module_outcome"]["value"], "PASS")
        self.assertAlmostEqual(meas(f, "clearance_mm"), 0.713993, places=5)
        self.assertAlmostEqual(meas(f, "proved lower bound over the tolerance box"), 0.472572, places=5)
        self.assertEqual(len(rv["ecad"]["checks"]), 13)
        self.assertTrue(all(c["module_outcome"]["value"] == "PASS" for c in rv["ecad"]["checks"]))


class MissingModel(unittest.TestCase):
    def test_missing_component_is_listed_never_empty_space(self):
        job = S.ecad_check(S.ECAD / "qualification" / "fixtures" / "D05_missing_model" / "project.toml",
                           key="D05")
        self.assertEqual(job["status"], "complete", job["reason"])
        rv = job["review"]
        miss = rv["coverage"]["missing_components"]
        self.assertTrue(miss, "D05 removes J1's model")
        self.assertIn("J1", str(miss))
        self.assertIn("J1", rv["coverage"]["components"]["refs"]["missing"])
        self.assertTrue(any("never treated as empty space" in n for n in rv["coverage"]["notes"]))
        self.assertNotEqual(rv["module_outcome"]["value"], "PASS")
        j1f = [f for f in rv["findings"] if "J1" in (f["where"]["refdes"] or [])]
        self.assertTrue(j1f)
        self.assertTrue(any(any(u.startswith("missing_model") or u.startswith("missing:") for u in f["unknowns"])
                            for f in j1f))
        self.assertFalse(any(f["module_outcome"]["value"] == "PASS" and f["check"] == "connector_access"
                             for f in j1f))


class LeftOut(unittest.TestCase):
    """Independent review of the rc4 packages, W1, the class: what an ECAD check did not look at stands in the finding of the Workbench, with every reason, and in full under `unknowns`."""

    def test_a_finding_names_it(self):
        from workbench.server.modules import ecad
        module = next(c for c in vars(ecad).values() if isinstance(c, type) and hasattr(c, "_finding"))
        role = "this check does not look at parts of the role fasteners"
        left = [f"screw_{i}: {role}" for i in range(6)] + ["top: a/bar: left out by ignore of [checks.install]"]
        f = {"id": "install/path", "check": "install", "verdict": "PASS", "title": "t", "reasons": [{"code": "certified", "message": "clearance >= 0.2 mm proved over the whole path"}],
             "information": {"measured": [], "declared": [], "inferred": [], "missing": [], "not_checked": left}, "evidence": {"class": "exact"}}
        made = module._finding(object.__new__(module), f, {"check": "install"}, {"name": "p"}, "cmd")
        self.assertEqual(made["what_happened"], "clearance >= 0.2 mm proved over the whole path. Not checked: "
                         f"screw_0, screw_1, screw_2, screw_3 and 2 more ({role}); top: a/bar (left out by ignore of [checks.install])")
        self.assertEqual(made["unknowns"], ["not checked: " + x for x in left])
        del f["information"]["not_checked"]
        self.assertNotIn("ot checked", str(module._finding(object.__new__(module), f, {"check": "install"}, {"name": "p"}, "cmd")))


class Interchange(unittest.TestCase):
    @needs_models
    def test_circuitique_interchange_round_trip_offline(self):
        board = str(NODE / "node.kicad_pcb")
        ex = S.api.ecad_interchange("export", board)
        self.assertEqual(ex["status"], "complete", ex["reason"])
        exp = ex["outputs"]["interchange"]
        doc = S.load(exp)
        self.assertEqual((doc["kind"], doc["schema"]), ("mcecad.ecad_interchange", 1))
        v1 = S.api.ecad_interchange("validate", exp)
        self.assertEqual(v1["status"], "complete", v1["log_tail"])
        res = rev_a()["result"]["path"]
        fx = S.api.ecad_interchange("findings", res)
        self.assertEqual(fx["status"], "complete", fx["reason"])
        fdoc = S.load(fx["outputs"]["interchange"])
        v2 = S.api.ecad_interchange("validate", fx["outputs"]["interchange"])
        self.assertEqual(v2["status"], "complete", v2["log_tail"])
        bsha = [f["sha256"] for f in doc["design"]["files"] if f.get("role") == "board"]
        fsha = [f["sha256"] for f in fdoc["design"]["files"] if f.get("role") == "board"]
        self.assertEqual(bsha, fsha)                                       # same design on both sides
        self.assertEqual(bsha[0], "72165c1d58edee23ecc40e758000f220861e266b283bf5b4cd8118216f64a7af")
        self.assertEqual((fdoc["kind"], fdoc["schema"]), ("mcecad.ecad_interchange", 1))
        roles = {c["ref"]: c.get("mechanical_role") for c in doc["components"]}
        self.assertEqual(roles.get("J1"), "external_connector")
        self.assertEqual({roles.get(h) for h in ("H1", "H2", "H3", "H4")}, {"mounting"})
        j1x = [f for f in fdoc["findings"] if f["id"] == "connector_access/J1"]
        self.assertEqual(len(j1x), 1)
        self.assertEqual(j1x[0]["refs"], ["J1"])
        self.assertEqual(j1x[0]["reasons"], ["fails_within_tolerance", "at_a_shift"])
        self.assertAlmostEqual(j1x[0]["margin_mm"], 0.1217 - 0.25, places=4)                    # of the case that fails: it was +0.0416 beside FAIL, what the drawing has to spare
        # the interchange document is the module's file (it may say FAIL in the module's words); the adapter's own
        # job record and the review never carry a verdict key
        self.assertFalse(contains_key(fx, "verdict"))

if __name__ == "__main__":
    unittest.main()
