"""Phase 15 (W2) adapter presentation checks, on real module runs (nothing engineering is mocked):

- AutoScan C11 on a rotated drawer (fixtures/drawer_rotated.step, module note 7) is presented as coverage, "not
  assessed: in-plane sliding of a rotated slide is not a candidate direction", never as a trap; AutoScan's own result
  file is unchanged; a world-aligned captive block (fixtures/phase15/captive_box.step) stays a trap item.
- Printability's ambiguous-mapping refusal is reachable through a saved MeshBundle (`path`, the route's validated key)
  and says why (the key names two solids), with no review.
- The pure direction rule (untried_slides) on recorded motion data.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

import support as S
from workbench.server.modules import autoscan as A

P15 = S.FIXTURES / "phase15"
DRAWER = str(S.FIXTURES / "drawer_rotated.step")
CAPTIVE = str(P15 / "captive_box.step")
AMBIGUOUS = str(P15 / "ambiguous_key.meshbundle.json")


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class RotatedDrawer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = S.scan(DRAWER, key="p15-drawer", timeout_s=900)
        cls.rv = cls.job["review"]

    def test_c11_is_coverage_not_a_trap(self):
        self.assertEqual(self.job["status"], "complete")
        c11 = [f for f in self.rv["findings"] if f["check"] == "C11"]
        self.assertEqual(len(c11), 1)
        f = c11[0]
        self.assertEqual(f["module_outcome"]["classification"], "not_assessed")
        self.assertEqual(f["module_outcome"]["kind"], "coverage")
        self.assertEqual(f["priority"], "coverage")
        self.assertTrue(f["title"].startswith("Not assessed"))
        self.assertIn("In-plane sliding of a rotated slide is not a candidate direction", f["what_happened"])
        self.assertNotIn("trapped", f["title"].lower())
        self.assertEqual(f["recorded_by_autoscan"]["classification"], "potentially_trapped")
        dirs = f["untried_directions"]
        self.assertTrue(any(abs(abs(d[0]) - 0.866025) < 1e-4 and abs(abs(d[1]) - 0.5) < 1e-4 for d in dirs), dirs)
        for g in self.rv["groups"]:
            if f["id"] in g["finding_ids"]:
                self.assertEqual(g["id"], "coverage:C11-not-assessed")
                self.assertNotIn("trapped", g["title"].lower().replace("not a trap", ""))
        self.assertEqual(self.rv["coverage"]["not_assessed"][0]["finding"], f["id"])
        self.assertTrue(any(n.startswith("not assessed:") for n in self.rv["coverage"]["notes"]))

    def test_autoscan_result_file_is_unchanged(self):
        raw = S.load(self.job["result"]["path"]) if isinstance(self.job.get("result"), dict) else None
        if raw is None:
            self.skipTest("job has no result path record")
        self.assertEqual(raw["findings"][0]["classification"], "potentially_trapped")   # AutoScan's own words
        self.assertEqual(raw["findings"][0]["priority"], 2)

    def test_advisory_authority_kept(self):
        self.assertEqual(self.rv["authority"], "advisory")
        self.assertTrue(self.rv["autoscan"]["never_issues_pass"])


class CaptiveBoxControl(unittest.TestCase):
    def test_world_aligned_captive_block_stays_a_trap_item(self):
        job = S.scan(CAPTIVE, key="p15-captive", timeout_s=900)
        rv = job["review"]
        c11 = [f for f in rv["findings"] if f["check"] == "C11"]
        self.assertEqual(len(c11), 1, [f["check"] for f in rv["findings"]])
        self.assertEqual(c11[0]["module_outcome"]["classification"], "potentially_trapped")
        self.assertEqual(c11[0]["priority"], 2)
        self.assertEqual(rv["coverage"]["not_assessed"], [])


class AmbiguousMeshBundle(unittest.TestCase):
    def test_refused_with_reason_and_no_review(self):
        before = _sha(AMBIGUOUS)
        job = S.run_job("printability", {"action": "review_bundle", "path": AMBIGUOUS, "solid": "@1:plate"}, 600)
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["exit_code"], 3)
        self.assertIn("ambiguous mapping", job["reason"])
        self.assertIn("names 2 solids", job["reason"])
        self.assertFalse((job.get("review") or {}).get("findings"))
        self.assertEqual(_sha(AMBIGUOUS), before)


class DirectionRule(unittest.TestCase):
    """untried_slides on a recorded motion block: only the members' own planar-contact normals count, and a slide
    along a world axis that was examined is not reported."""

    def doc(self, extra_dirs=()):
        dirs = [{"label": "+Z", "vector": [0, 0, 1], "reasons": ["axis", "away from planar contact with @1:b"]},
                {"label": "+X", "vector": [1, 0, 0], "reasons": ["axis"]},
                {"label": "+Y", "vector": [0, 1, 0], "reasons": ["axis"]}, *extra_dirs]
        return {"motion": {"units": [{"unit": "@1:a", "directions": dirs}, {"unit": "@1:b", "directions": []}]}}

    def test_oblique_wall_gives_an_untried_slide(self):
        import math
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        normals = {"@1:a": [(0, 0, 1), (-s, c, 0)], "@1:b": []}
        out = A.untried_slides(self.doc(), ["@1:a", "@1:b"], normals)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(abs(out[0][0]), c, places=5)

    def test_axis_aligned_walls_give_nothing(self):
        normals = {"@1:a": [(0, 0, 1), (0, 1, 0), (1, 0, 0)], "@1:b": [(0, 1, 0)]}
        self.assertEqual(A.untried_slides(self.doc(), ["@1:a", "@1:b"], normals), [])

    def test_examined_direction_is_not_reported(self):
        import math
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        normals = {"@1:a": [(-s, c, 0)], "@1:b": []}
        tried = [{"label": "d", "vector": [c, s, 0], "reasons": ["insertion axis"]}]
        self.assertEqual(A.untried_slides(self.doc(tried), ["@1:a", "@1:b"], normals), [])

    def test_contact_with_a_non_member_is_ignored(self):
        normals = {"@1:a": [(0.6, 0.8, 0)], "@1:c": []}
        self.assertEqual(A.untried_slides(self.doc(), ["@1:a", "@1:c"], normals), [])


if __name__ == "__main__":
    unittest.main()
