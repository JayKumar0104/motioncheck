"""Tests for workbench/server/evidence.py (phase11/SPEC.md 3.4, 3.5). Lane E.

    bin/py -m unittest discover -s workbench/tests -p 'test_evidence.py'      (from the repository root)

The corpus tests read every distinct checker result JSON of the shipped examples and of workbench/tests/fixtures/results
(deduplicated by sha256). MC_EVIDENCE_CORPUS=FOLDER adds the results of a folder of your own.
"""
from __future__ import annotations

import collections
import copy
import hashlib
import json
import os
import tempfile
import unittest

from workbench.server import evidence, poses

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENC = os.path.join(ROOT, "workbench/examples/enclosure/enclosure")
RESULTS = os.path.join(ROOT, "workbench/tests/fixtures/results")
QUICKSTART = os.path.join(ROOT, "workbench/examples/quickstart/result.json")
TRAY_JAM = os.path.join(RESULTS, "jam.json")
VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")
FINDING_VERDICTS = VERDICTS + ("ERROR", "NOT_RUN")
INTERVAL_KINDS = {"proved_clear", "violation", "unproved", "contact_window", "interference"}


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def checkers(x):
    """The checker's own result, out of one that the bare command line wrote. The examples of the enclosure are recorded with it: their parts are curved, so each PASS is INCONCLUSIVE there and
    has the checker's word beside it (`checker_...`, motioncheck/words.py). What is certified and what is conditional is tested on this one, with the values of the runs of the Workbench."""
    if isinstance(x, list):
        return [checkers(v) for v in x if not (isinstance(v, dict) and v.get("code") == "not_proven")]
    if not isinstance(x, dict):
        return x
    out = {k: checkers(v) for k, v in x.items() if k != "not_proven"}
    for k in [k for k in out if k.startswith("checker_")]:
        name = k[len("checker_"):]
        out["overall" if name == "verdict" and "verdict" not in out else name] = out.pop(k)
    return out


def _own(path):
    """load_evidence of that result."""
    return evidence.build_evidence(checkers(_load(path)), path, sha256="0" * 64, origin="run")


def _family(d):
    if not isinstance(d, dict):
        return None
    k = d.get("kind")
    if isinstance(k, str) and k.startswith("motioncheck."):
        return k
    if k is None and "tool" in d and isinstance(d.get("holes"), list) and "verdict" in d:
        return "legacy.holes"
    if k is None and "tool" in d and isinstance(d.get("rule"), dict) and "verdict" in d:
        return "legacy.check"
    return None


_CORPUS = None


def corpus():
    """[(path, sha256, obj, family, doc)] for every distinct checker result of the examples and the fixtures."""
    global _CORPUS
    if _CORPUS is not None:
        return _CORPUS
    roots = [os.path.join(ROOT, "workbench/examples"), RESULTS, os.path.join(ROOT, "examples")]
    roots += [os.environ["MC_EVIDENCE_CORPUS"]] if os.environ.get("MC_EVIDENCE_CORPUS") else []
    seen, out = set(), []
    for r in roots:
        for dp, dn, fn in os.walk(r):
            dn.sort()
            for f in sorted(fn):
                if not f.endswith(".json"):
                    continue
                p = os.path.join(dp, f)
                with open(p, "rb") as fh:
                    b = fh.read()
                h = hashlib.sha256(b).hexdigest()
                if h in seen:
                    continue
                seen.add(h)
                try:
                    d = json.loads(b)
                except ValueError:
                    continue
                fam = _family(d)
                if fam is None:
                    continue
                out.append((p, h, d, fam, evidence.build_evidence(d, p, sha256=h, origin="run")))
    _CORPUS = out
    return out


def fnd(doc, fid):
    hits = [f for f in doc["findings"] if f["id"] == fid]
    assert len(hits) == 1, (fid, [f["id"] for f in doc["findings"]])
    return hits[0]


def mot(doc, mid):
    hits = [m for m in doc["motions"] if m["id"] == mid]
    assert len(hits) == 1, (mid, [m["id"] for m in doc["motions"]])
    return hits[0]


def reproduced(motion, w):
    """max |compose(motion_pose(motion, value), base) - mat4|."""
    m = poses.motion_pose(motion, w["value"])
    if w.get("base"):
        m = poses.compose(m, w["base"])
    return poses.max_abs_diff(m, w["mat4"])


# ============================================================================== corpus

class CorpusTest(unittest.TestCase):

    def test_every_result_loads_and_covers_every_kind(self):
        c = corpus()
        self.assertGreater(len(c), 25)
        fams = collections.Counter(x[3] for x in c)
        op_kinds, req_kinds = set(), set()
        for path, _, obj, fam, doc in c:
            with self.subTest(path=path):
                self.assertEqual({"source", "tool", "verdict", "inputs", "findings", "motions", "unsupported",
                                  "warnings"} - set(doc), set())
                self.assertFalse([u for u in doc["unsupported"] if u["code"] == "adapter_error"], doc["unsupported"])
                self.assertIn(doc["verdict"]["overall"], FINDING_VERDICTS)
                for f in doc["findings"]:
                    self.assertIn(f["verdict"], FINDING_VERDICTS)
                    for k in ("id", "requirement_id", "kind", "aspect", "headline", "reasons", "parts", "faces",
                              "json_path"):
                        self.assertIn(k, f)
                    self.assertIn(f["aspect"], ("nominal", "tolerance", "procedure", "operation"))
                    for fc in f["faces"]:
                        self.assertIn(fc["role"], ("moving", "base", "obstacle", "other"))
                        self.assertIsInstance(fc["face_index"], int)
                if fam == evidence.PROJECT_KIND:
                    self.assertGreater(len(doc["findings"]), 0)
                if fam == "legacy.check":
                    self.assertEqual(doc["source"]["kind"], evidence.LEGACY_CHECK_KIND)
                if fam not in (evidence.PROJECT_KIND, evidence.COMPARISON_KIND, evidence.REPLAY_KIND,
                               "legacy.check", "legacy.holes"):
                    self.assertEqual(doc["verdict"]["overall"], "ERROR")
                    self.assertIn("result_kind_unsupported", [u["code"] for u in doc["unsupported"]])
                for pr in obj.get("procedures") or [] if fam == evidence.PROJECT_KIND else []:
                    for op in (pr.get("operations") or []) if isinstance(pr, dict) else []:
                        op_kinds.add(op.get("kind"))
                for q in obj.get("requirements") or [] if fam == evidence.PROJECT_KIND else []:
                    if isinstance(q, dict):
                        req_kinds.add(q.get("kind"))
        for k in (evidence.PROJECT_KIND, evidence.COMPARISON_KIND, evidence.REPLAY_KIND, "legacy.check",
                  "legacy.holes"):
            self.assertGreater(fams[k], 0, k)
        self.assertLessEqual({"move", "tool_approach", "clearance", "lift_off", "slide", "swing"}, op_kinds)
        self.assertLessEqual({"clearance", "usb_mating", "pcb_mounting"}, req_kinds)

    def test_no_verdict_is_invented(self):
        """Each finding's verdict is the JSON string at its verdict_path; nothing becomes PASS that is not PASS."""
        n = 0
        for path, _, obj, fam, doc in corpus():
            with self.subTest(path=path):
                ov = doc["verdict"]
                if ov.get("json_path") and ov["overall"] in VERDICTS:
                    raw = evidence.resolve_path(obj, ov["json_path"])
                    raw = raw.get("overall") if isinstance(raw, dict) else raw
                    if isinstance(raw, dict):            # comparison: verdict.overall.{before, after, change}
                        raw = raw.get("after")
                    self.assertEqual(raw, ov["overall"])
                for f in doc["findings"]:
                    vp = f.get("verdict_path")
                    if f["verdict"] in VERDICTS:
                        n += 1
                        self.assertIsNotNone(vp, f["id"])
                        self.assertEqual(evidence.resolve_path(obj, vp), f["verdict"], (f["id"], vp))
                    elif vp is not None:
                        try:
                            raw = evidence.resolve_path(obj, vp)
                        except (KeyError, IndexError):
                            continue
                        self.assertNotIn(raw, VERDICTS, (f["id"], vp))   # a readable verdict is never hidden
        self.assertGreater(n, 40)

    def test_certified_intervals_are_stated_by_the_json(self):
        kinds = collections.Counter()
        for path, _, obj, fam, doc in corpus():
            with self.subTest(path=path):
                for m in doc["motions"]:
                    self.assertIn(m["kind"], ("translation", "rotation"))
                    self.assertLessEqual(m["param"]["min"], m["param"]["max"])
                    self.assertIn(m["param"]["unit"], ("mm", "deg"))
                    self.assertTrue(m["param"]["convention"])
                    self.assertTrue(m["moving"])
                    self.assertIn("present", m["state"])       # every motion states its scene
                    for iv in m["tracks"]["certified"]:
                        kinds[iv["kind"]] += 1
                        self.assertIn(iv["kind"], INTERVAL_KINDS)
                        self.assertLessEqual(iv["lo"], iv["hi"])
                        val = evidence.resolve_path(obj, iv["json_path"])
                        self.assertIn(iv["scope"], ("operation", "stage"))     # P11-E2: every interval scoped
                        if iv["scope"] == "stage":
                            self.assertTrue(iv["stage"], iv)
                        if iv["kind"] == "proved_clear":       # only where the JSON states PASS for it
                            self.assertEqual(val, "PASS", iv)
                            if iv["scope"] == "operation":         # synthesized from the verdict, and says so
                                self.assertEqual(m["engine_verdict"]["raw"], "PASS")
                                self.assertIn("synthesized", iv["note"])
                            else:                                  # a stage's own status path, for its own pairs
                                self.assertTrue(iv["json_path"].endswith(".status"), iv)
                                self.assertTrue(iv["pairs"], iv)
                    # P11-E2 invariant: an operation-scoped proved_clear never overlaps (with positive length) any
                    # violation, interference or unproved interval of the same motion
                    ops = [iv for iv in m["tracks"]["certified"] if iv["kind"] == "proved_clear"
                           and iv["scope"] == "operation"]
                    bad = [iv for iv in m["tracks"]["certified"] if iv["kind"] in ("violation", "interference",
                                                                                     "unproved")]
                    for a in ops:
                        for b in bad:
                            self.assertLessEqual(min(a["hi"], b["hi"]) - max(a["lo"], b["lo"]), 0.0, (m["id"], a, b))
                    for s in m["tracks"]["sampled"]:
                        self.assertEqual(s["source"], "checker_evaluated")
                        v = evidence.resolve_path(obj, s["json_path"])
                        if isinstance(v, list):               # a profile row [value, distance]
                            self.assertEqual([float(v[0]), float(v[1])], [s["value"], s["distance_mm"]])
                    ff = m.get("first_failure")
                    if ff:
                        evidence.resolve_path(obj, ff["json_path"])
        self.assertLessEqual(INTERVAL_KINDS, set(kinds), kinds)

    def test_witness_poses_reproduce(self):
        """compose(motion_pose(motion, value), base) equals each witness's own transform within 1e-9 (the legacy
        check JSON rounds translation_mm to 1e-6, its own precision). A witness that is moved by 0.5 mm must not."""
        per = collections.Counter()
        for path, _, obj, fam, doc in corpus():
            for m in doc["motions"]:
                for w in m["witness_poses"]:
                    poses.validate(w["mat4"])
                    tol = max(1e-9, w.get("precision_mm") or 0.0)
                    diff = reproduced(m, w)
                    moved = dict(w, mat4=poses.compose(poses.translation_vector([0.5, 0.0, 0.0]), w["mat4"]))
                    self.assertGreater(reproduced(m, moved), tol, (path, w["witness_id"]))
                    fam_key = m["id"]
                    op_kind = None
                    for f in doc["findings"]:
                        if f["id"] == m["finding_id"]:
                            op_kind = f["kind"]
                    per[w.get("source") + ":" + str(op_kind)] += 1
                    self.assertLessEqual(diff, tol, (path, fam_key, w["witness_id"], w["value"]))
                    if w.get("source") == "witness" and not w.get("base"):
                        self.assertLessEqual(poses.max_abs_diff(poses.motion_pose(m, w["value"]), w["mat4"]), 1e-9)
                    if w.get("base") and not w.get("scenario") and w["solid"] in (m.get("base_poses") or {}):
                        # a state pose / origin_mm stated twice (witness and state) must agree
                        self.assertLessEqual(poses.max_abs_diff(w["base"], m["base_poses"][w["solid"]]), 1e-9)
        for k in ("witness:swing", "witness:slide", "witness:lift_off", "witness:move", "witness:tool_approach",
                  "legacy_check:check"):
            self.assertGreater(per[k], 0, (k, per))

    def test_origin_moves_and_posed_movers_carry_base_poses(self):
        seen = 0
        for path, _, obj, fam, doc in corpus():
            for m in doc["motions"]:
                o = (m.get("translation") or {}).get("origin_mm")
                if o and any(o):
                    seen += 1
                    for k in m["moving"]:
                        self.assertLessEqual(poses.max_abs_diff(m["base_poses"][k], poses.translation_vector(o)), 0)
        self.assertGreater(seen, 0)


# ============================================================================== named results

class EnclosureTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.interior = _own(os.path.join(ENC, "enclosure_interior.json"))
        cls.raw = checkers(_load(os.path.join(ENC, "enclosure_interior.json")))

    def compared(self):
        """The comparison of the two results of the checker, made anew; the recorded one is of the results as the command line states them."""
        from motioncheck import compare
        a, b = (os.path.join(ENC, f"enclosure_{n}.json") for n in ("interior", "repaired"))
        return compare.compare(checkers(_load(a)), checkers(_load(b)), before_file=a, after_file=b)

    def test_what_is_recorded_says_what_is_not_proven(self):
        """An unproven PASS of the bare command line is INCONCLUSIVE in the file and in everything that is read from it; a PASS that a run of the Workbench proved stays one."""
        n = 0
        for name in ("source", "door_closed", "interior", "repaired", "short_swing", "no_interface"):
            path = os.path.join(ENC, f"enclosure_{name}.json")
            raw, d = _load(path), evidence.load_evidence(path, origin="imported")
            for x in raw["not_proven"]["checks"]:
                f = fnd(d, f"operation:{x['id']}")
                if x.get("checker_verdict") == "PASS":
                    n += 1
                    self.assertEqual((x["verdict"], f["verdict"]), ("INCONCLUSIVE", "INCONCLUSIVE"), (name, x["id"]))
                    self.assertIn("not_proven", [r["code"] for r in f["reasons"]])
                    self.assertTrue((f.get("margin") or {}).get("proved_mm") is None)
            self.assertNotEqual((raw["verdict"]["overall"], d["verdict"]["overall"]), ("PASS", "PASS"))
        self.assertGreaterEqual(n, 7)
        c = evidence.load_evidence(os.path.join(ENC, "enclosure_interior_to_repaired.json"), origin="imported")["comparison"]
        row = {r["id"]: r for r in c["rows"]}["earth_screw_service/swing_door"]
        self.assertEqual((c["fail_to_pass"], row["resolution"], row["overall"]["before"], row["overall"]["after"]), ([], "failure_now_inconclusive", "FAIL", "INCONCLUSIVE"))
        proven = _load(os.path.join(ROOT, "workbench/examples/designer/revB.json"))
        self.assertEqual((proven["verdict"]["overall"], "not_proven" in proven), ("PASS", False))

    def test_swing_door_fails_at_17_205734(self):
        d = self.interior
        self.assertEqual(d["verdict"]["overall"], "FAIL")
        f = fnd(d, "operation:earth_screw_service/swing_door")
        self.assertEqual(f["verdict"], "FAIL")
        self.assertEqual(f["verdict_path"], "procedures[0].operations[0].overall")
        self.assertEqual(f["at"]["param"], "theta")
        self.assertEqual(f["at"]["value"], 17.205734)
        self.assertEqual(f["at"]["bracket"], [17.204955, 17.205734])
        self.assertEqual(f["at"]["json_path"], "procedures[0].operations[0].requirement.result.first_failure")
        self.assertIn("@1:door", f["parts"])
        self.assertIn({"solid": "@1:door", "face_index": 2, "role": "moving"},
                      [{k: x[k] for k in ("solid", "face_index", "role")} for x in f["faces"]])
        self.assertIn("below_minimum", [r["code"] for r in f["reasons"]])
        m = mot(d, f["motion_id"])
        self.assertEqual(m["kind"], "rotation")
        self.assertEqual(m["moving"], ["@1:door"])
        self.assertEqual(m["rotation"], {"axis_point_mm": [125.0, -2.0, 0.0], "axis_direction": [0.0, 0.0, 1.0],
                                         "from_deg": 0.0, "to_deg": 105.0})
        self.assertEqual((m["param"]["name"], m["param"]["unit"], m["param"]["min"], m["param"]["max"]),
                         ("theta", "deg", 0.0, 105.0))
        self.assertEqual(m["first_failure"]["value"], 17.205734)
        self.assertEqual(m["first_failure"]["bracket"], [17.204955, 17.205734])
        viol = [iv for iv in m["tracks"]["certified"]
                if iv["json_path"] == "procedures[0].operations[0].requirement.result.first_failure"]
        self.assertEqual([(iv["lo"], iv["hi"], iv["kind"]) for iv in viol], [(17.205734, 84.872704, "violation")])
        self.assertNotIn("proved_clear", [iv["kind"] for iv in m["tracks"]["certified"]])
        wids = {w["witness_id"]: w for w in m["witness_poses"]}
        w = wids["earth_screw_service/swing_door/first_failure"]
        self.assertLessEqual(poses.max_abs_diff(poses.motion_pose(m, w["value"]),
                                                poses.rotation((125, -2, 0), (0, 0, 1), 17.205734253)), 1e-12)

    def test_approach_sees_the_door_posed_at_105(self):
        f = fnd(self.interior, "operation:earth_screw_service/reach_earth_screw")
        self.assertEqual(f["verdict"], "PASS")                  # copied; the result is conditional
        self.assertTrue(f["conditional"])
        self.assertEqual(f["prerequisite_status"], "blocked")
        self.assertEqual(f["blocked_by"], ["swing_door"])
        st = f["state"]
        self.assertEqual(st["id"], "door_open")
        self.assertEqual(len(st["posed"]), 1)
        pz = st["posed"][0]
        self.assertEqual(pz["solids"], ["@1:door"])
        self.assertEqual(pz["angle_deg"], 105.0)
        self.assertLessEqual(poses.max_abs_diff(pz["mat4"], poses.rotation((125, -2, 0), (0, 0, 1), 105)), 1e-12)
        m = mot(self.interior, f["motion_id"])
        self.assertEqual(m["moving"], ["@env:driver"])
        self.assertEqual(m["state"]["posed"][0]["mat4"], pz["mat4"])
        self.assertEqual(m["envelope"]["diameter_mm"], 6.0)
        self.assertEqual(m["translation"], {"direction": [0.0, 1.0, 0.0], "from_mm": -60.0, "to_mm": -0.5})
        self.assertIn("transition_segment_failed", [r["code"] for r in fnd(self.interior,
                                                                              "procedure:earth_screw_service")["reasons"]])

    def test_conditional_pass_is_kept_and_marked(self):
        """P11-E2: the checker's PASS stays PASS; the finding and the synthesized interval say it is conditional."""
        f = fnd(self.interior, "operation:earth_screw_service/reach_earth_screw")
        self.assertEqual((f["verdict"], f["conditional"]), ("PASS", True))
        for frag in ("conditional:", "prerequisite swing_door not credited (FAIL)",
                     "transition door_open/door not credited (failed"):
            self.assertIn(frag, f["conditional_note"])
        m = mot(self.interior, f["motion_id"])
        pc = [iv for iv in m["tracks"]["certified"] if iv["kind"] == "proved_clear"]
        self.assertEqual(len(pc), 1)
        self.assertEqual((pc[0]["scope"], pc[0]["conditional"]), ("operation", True))
        self.assertTrue(pc[0]["note"].startswith(f["conditional_note"]))
        sw = fnd(self.interior, "operation:earth_screw_service/swing_door")
        self.assertFalse(sw["conditional"])
        self.assertNotIn("conditional_note", sw)

    def test_datum_faces_are_one_based(self):
        """datums.py writes 0-based face indices; the adapter converts only those (+1) and says so."""
        f = fnd(self.interior, "operation:earth_screw_service/reach_earth_screw")
        df = {x["label"].split()[1]: x for x in f["faces"] if x["label"].startswith("datum ")}
        self.assertEqual((df["screw_axis"]["solid"], df["screw_axis"]["face_index"],
                          df["screw_axis"]["raw_face_index"]), ("@1:screw", 1, 0))
        self.assertEqual((df["screw_head_top"]["face_index"], df["screw_head_top"]["raw_face_index"]), (3, 2))
        for x in df.values():
            self.assertIn("0-based in the checker's JSON; converted to 1-based", x["index_note"])
            self.assertEqual(evidence.resolve_path(self.raw, x["json_path"]), x["raw_face_index"])
        # no other face reference is shifted
        sw = fnd(self.interior, "operation:earth_screw_service/swing_door")
        for x in sw["faces"]:
            self.assertNotIn("raw_face_index", x)
            self.assertEqual(evidence.resolve_path(self.raw, x["json_path"])["face_index"], x["face_index"])

    def test_short_swing_passes_but_pose_credit_is_incomplete(self):
        d = _own(os.path.join(ENC, "enclosure_short_swing.json"))
        sw = fnd(d, "operation:earth_screw_service/swing_door")
        self.assertEqual(sw["verdict"], "PASS")
        m = mot(d, sw["motion_id"])
        self.assertEqual((m["rotation"]["from_deg"], m["rotation"]["to_deg"]), (0.0, 60.0))
        self.assertIn((0.0, 60.0, "proved_clear"), [(i["lo"], i["hi"], i["kind"]) for i in m["tracks"]["certified"]])
        pr = fnd(d, "procedure:earth_screw_service")
        self.assertEqual(pr["verdict"], "INCONCLUSIVE")
        self.assertEqual(d["verdict"]["overall"], "INCONCLUSIVE")
        tr = pr["transitions"][0]
        self.assertEqual((tr["key"], tr["credit"]), ("door_open/door", "incomplete"))
        self.assertIn("transition_destination_unreached", [r["code"] for r in pr["reasons"]])
        self.assertEqual(pr["first"]["kind"], "first_unresolved")

    def test_comparison_has_exactly_one_recorded_fix_and_credits_none(self):
        d = evidence.build_evidence(self.compared(), origin="run")
        self.assertEqual(d["source"]["kind"], evidence.COMPARISON_KIND)
        c = d["comparison"]
        self.assertEqual((c["verified_fixes"], c["fail_to_pass"]), ([], ["earth_screw_service/swing_door"]))      # Phase 18; rc3: no word of a fix
        rows = {r["id"]: r for r in c["rows"]}
        self.assertEqual(rows["earth_screw_service/swing_door"]["resolution"], "fail_to_pass")
        self.assertEqual([x["code"] for x in rows["earth_screw_service/swing_door"]["transition"]["not_established"]][-2:], ["proof", "cause"])
        self.assertEqual(rows["earth_screw_service/swing_door"]["margin_delta_mm"], 0.4)
        self.assertEqual(rows["earth_screw_service/reach_earth_screw"]["resolution"], "unchanged")
        self.assertEqual(sum(r["resolution"] == "fail_to_pass" for r in c["rows"]), 1)
        enc = {p["alias"]: p for p in c["parts"]}["enclosure"]
        self.assertEqual((enc["change"], enc["same_shape"], enc["same_place"]), ("changed", False, False))
        self.assertEqual(enc["moved_mm"], [0.0228, 0.004, 0.0])
        self.assertEqual(c["procedures"][0]["change"], "fail_before_pass_after")
        self.assertNotIn("unverified_resolutions", c)
        self.assertEqual(d["verdict"]["overall"], "PASS")       # the AFTER verdict, copied
        self.assertEqual(d["findings"], [])

    def test_project_comparison_block(self):
        c = self.interior["comparison"]
        self.assertEqual(c["verified_fixes"], [])
        rows = {r["id"]: r for r in c["rows"]}
        self.assertEqual(rows["earth_screw_service/swing_door"]["resolution"], "new_failure")
        self.assertEqual(c["json_path"], "comparison")

    def test_a_file_that_credits_a_fix_is_read_without_it_and_says_so(self):
        """Files of earlier versions, and edited ones: the credit in the row, in the summary, or in both."""
        raw = self.compared()
        clean = copy.deepcopy(raw)
        clean["requirements"][0]["fix"] = {"status": "verified_fix", "credited": True, "why": "w"}
        clean["summary"].update(verified_fixes=1, verified_fix_rows=["earth_screw_service/swing_door"])
        row_alone, summary_alone = copy.deepcopy(clean), copy.deepcopy(clean)
        row_alone["summary"].update(verified_fixes=0, verified_fix_rows=[])
        summary_alone["requirements"][0].pop("fix")
        for doc in (clean, row_alone, summary_alone):
            d = evidence.build_evidence(doc, origin="run")
            row = d["comparison"]["rows"][0]
            self.assertEqual((d["comparison"]["verified_fixes"], row["resolution"], "fix" in row), ([], "fail_to_pass", False))
            self.assertTrue([w for w in d["warnings"] if "credits a fix" in w and "this version verifies none" in w], d["warnings"])
        other = copy.deepcopy(clean)
        other["requirements"][0]["fix"].update(status="nominal_only", credited=False)
        other["summary"].update(verified_fixes=0, verified_fix_rows=[])
        d = evidence.build_evidence(other, origin="run")
        self.assertEqual(d["comparison"]["rows"][0]["resolution"], "nominal_only")
        self.assertFalse([w for w in d["warnings"] if "credits a fix" in w])

    def test_replay_report_is_not_a_verdict(self):
        d = evidence.load_evidence(os.path.join(ENC, "enclosure_interior.replay.json"), origin="run")
        self.assertEqual(d["verdict"]["overall"], "NOT_RUN")
        self.assertEqual(d["findings"], [])
        self.assertTrue(d["replay"]["witnesses"])
        self.assertEqual({w["status"] for w in d["replay"]["witnesses"]}, {"agree"})


WB_ENC = os.path.join(ROOT, "workbench/examples/enclosure/enclosure")
WB_DESIGNER = os.path.join(ROOT, "workbench/examples/designer")


@unittest.skipUnless(os.path.isdir(WB_ENC) and os.path.isdir(WB_DESIGNER), "workbench/examples not generated")
class ComparisonBindingsTest(unittest.TestCase):
    """ComparisonView.parts[] node bindings read from the result files the comparison names (lead UI finding)."""

    NODE = staticmethod(lambda a: [{"slot": 1, "node_path": a, "selector": a, "solids": 1}])

    def test_standalone_comparison_reads_both_result_files(self):
        d = evidence.load_evidence(os.path.join(WB_ENC, "enclosure_interior_to_repaired.json"), origin="run")
        c = d["comparison"]
        self.assertEqual((c["binding_sources"]["before"]["status"], c["binding_sources"]["after"]["status"]),
                         ("ok", "ok"))
        self.assertEqual(c["binding_sources"]["before"]["path"], os.path.join(WB_ENC, "enclosure_interior.json"))
        parts = {p["alias"]: p for p in c["parts"]}
        self.assertEqual(set(parts), {"enclosure", "hinge_pin", "door", "standoff", "screw"})
        for a, p in parts.items():
            self.assertEqual(p["selectors_before"], [a])
            self.assertEqual(p["selectors_after"], [a])
            self.assertEqual(p["nodes_before"], self.NODE(a))
            self.assertEqual(p["nodes_after"], self.NODE(a))
            self.assertEqual((p["solids_before"], p["solids_after"]), ([], []))      # never guessed
        before = _load(os.path.join(WB_ENC, "enclosure_interior.json"))
        enc = {pt["alias"]: pt for pt in before["parts"]}["enclosure"]
        self.assertEqual([n["selector"] for n in enc["nodes"]], parts["enclosure"]["selectors_before"])

    def test_project_result_comparison_block(self):
        d = evidence.load_evidence(os.path.join(WB_DESIGNER, "revB.json"), origin="run")
        c = d["comparison"]
        self.assertEqual(c["binding_sources"]["after"]["source"], "this result's parts[]")
        self.assertEqual(c["binding_sources"]["before"]["status"], "ok")
        self.assertEqual(c["binding_sources"]["before"]["path"], os.path.join(WB_DESIGNER, "revA.json"))
        clip = {p["alias"]: p for p in c["parts"]}["cable_clip"]
        self.assertEqual(clip["change"], "changed")
        self.assertEqual((clip["selectors_before"], clip["selectors_after"]), (["cable_clip"], ["cable_clip"]))
        self.assertEqual(clip["nodes_after"], self.NODE("cable_clip"))
        self.assertEqual((c["verified_fixes"], c["fail_to_pass"]), ([], ["fit_module/lower_module"]))     # recorded, not credited

    def test_missing_or_replaced_before_file_leaves_bindings_empty(self):
        raw = _load(os.path.join(WB_ENC, "enclosure_interior_to_repaired.json"))
        with tempfile.TemporaryDirectory() as td:
            for target, status in ((os.path.join(td, "gone.json"), "missing"),
                                   (os.path.join(WB_ENC, "enclosure_repaired.json"), "changed"),  # other inputs
                                   (os.path.join(WB_ENC, "enclosure_interior.replay.json"), "not_a_project_result")):
                bad = copy.deepcopy(raw)
                bad["before"]["file"] = target
                # Phase 16: the after side names the shipped file explicitly. The test used to rely on the absolute path
                # recorded inside the comparison existing on the machine that produced it (true only there; the
                # regenerated examples record a neutral folder that does not exist elsewhere)
                bad["after"]["file"] = os.path.join(WB_ENC, "enclosure_repaired.json")
                d = evidence.build_evidence(bad, origin="run")
                c = d["comparison"]
                self.assertEqual(c["binding_sources"]["before"]["status"], status)
                self.assertTrue(c["binding_sources"]["before"]["note"])
                self.assertTrue(any("comparison before part bindings" in w for w in d["warnings"]))
                for p in c["parts"]:
                    self.assertEqual((p["nodes_before"], p["selectors_before"]), ([], []))
                    self.assertTrue(p["nodes_after"])


class QuickstartTest(unittest.TestCase):
    """docs/INSTALL.md: lift_lid PASS, insert_card FAIL with the first verified violation at s = -5.166 mm."""

    @classmethod
    def setUpClass(cls):
        cls.raw = _load(QUICKSTART)
        cls.d = evidence.build_evidence(cls.raw, QUICKSTART, origin="run")

    def test_verdicts(self):
        self.assertEqual(self.d["verdict"]["overall"], "FAIL")
        self.assertEqual(fnd(self.d, "operation:demo/lift_lid")["verdict"], "PASS")
        self.assertEqual(fnd(self.d, "operation:demo/insert_card")["verdict"], "FAIL")
        self.assertEqual(fnd(self.d, "procedure:demo")["verdict"], "FAIL")

    def test_insert_card_first_violation_and_samples(self):
        f = fnd(self.d, "operation:demo/insert_card")
        self.assertEqual((f["at"]["param"], f["at"]["unit"]), ("s", "mm"))
        self.assertAlmostEqual(f["at"]["value"], -5.166, places=3)
        self.assertTrue(f["at"]["bracket"][0] <= f["at"]["value"] <= f["at"]["bracket"][1])
        self.assertIn("change", f)
        m = mot(self.d, f["motion_id"])
        self.assertEqual(m["translation"], {"direction": [0.0, 0.0, -1.0], "from_mm": -15.0, "to_mm": 0.0})
        self.assertEqual(m["moving"], ["@1:card"])
        prof = self.raw["procedures"][0]["operations"][1]["requirement"]["result"]["pairs"][0]["profile"]
        card_base = [s for s in m["tracks"]["sampled"] if s["pair"] == ["@1:card", "@1:base"]]
        self.assertEqual([[s["value"], s["distance_mm"]] for s in card_base], prof)
        from motioncheck.report import lower_bound_envelope       # the checker's own function (no OCP import)
        res = self.raw["procedures"][0]["operations"][1]["requirement"]["result"]
        cap = res["requirement"]["min_clearance_mm"] + res["requirement"]["band_mm"] + res["settings"]["margin"]
        self.assertEqual(m["tracks"]["envelope"], evidence.certified_line(prof, cap))
        least = min(y for _s, y in lower_bound_envelope(prof, cap))
        self.assertAlmostEqual(min(y for _s, y in m["tracks"]["envelope"]), max(0.0, least - 1e-6), 9)     # review rc2, W-P
        self.assertEqual(m["tracks"]["envelope_pair"], ["@1:card", "@1:base"])
        viol = [i for i in m["tracks"]["certified"] if i["kind"] == "violation"]
        self.assertEqual(viol[0]["lo"], -5.166016)
        self.assertNotIn("proved_clear", [i["kind"] for i in m["tracks"]["certified"]])
        w = {x["witness_id"]: x for x in m["witness_poses"]}["demo/insert_card/first_violation"]
        self.assertEqual(w["value"], -5.166016)
        self.assertLessEqual(reproduced(m, w), 1e-12)

    def test_lift_lid_stages_proved(self):
        """The certified track is the JSON's own stage intervals (near_seat [0, 0.5], clear_segment [0.5, 5])."""
        f = fnd(self.d, "operation:demo/lift_lid")
        m = mot(self.d, f["motion_id"])
        self.assertEqual((m["param"]["name"], m["param"]["min"], m["param"]["max"]), ("t", 0.0, 5.0))
        rp = "procedures[0].operations[0].requirement.result"
        self.assertEqual([(i["lo"], i["hi"], i["kind"], i["scope"], i["stage"], i["json_path"])
                          for i in m["tracks"]["certified"]],
                         [(0.0, 0.5, "proved_clear", "stage", "near_seat", rp + ".near_seat.status"),
                          (0.5, 5.0, "proved_clear", "stage", "clear_segment", rp + ".clear_segment.status")])
        self.assertEqual(m["tracks"]["certified"][1]["pairs"], [["@1:lid", "@1:base"]])
        self.assertEqual(len(m["witness_poses"]), 5)


class OtherKindsTest(unittest.TestCase):

    def test_slide_first_failure(self):
        d = evidence.load_evidence(TRAY_JAM, origin="run")
        f = fnd(d, "operation:tray_slide/slide_tray")
        self.assertEqual(f["verdict"], "FAIL")
        m = mot(d, f["motion_id"])
        self.assertEqual(m["param"]["name"], "t")
        self.assertEqual(m["first_failure"]["value"], 27.805176)
        self.assertEqual(m["first_failure"]["bracket"], [27.805, 27.805176])          # start_bracket_mm
        self.assertEqual(m["first_failure"]["stretch_bracket"], [27.805, 52.195])
        self.assertIn((27.805176, 52.194824, "violation"),
                      [(i["lo"], i["hi"], i["kind"]) for i in m["tracks"]["certified"]])
        for w in m["witness_poses"]:
            self.assertLessEqual(reproduced(m, w), 1e-9)


# ============================================================================== odd inputs

class OddInputTest(unittest.TestCase):

    def test_unknown_kind_is_unsupported_never_pass(self):
        for obj in ({"kind": "motioncheck.run_archive", "verdict": "PASS"}, {"kind": "something.else"},
                    {"rule": "x", "verdict": "PASS", "checks": []}, [1, 2], "PASS"):
            d = evidence.build_evidence(obj, origin="run")
            self.assertEqual(d["verdict"]["overall"], "ERROR", obj)
            self.assertIn("result_kind_unsupported", [u["code"] for u in d["unsupported"]])
            self.assertTrue(d["findings"])
            self.assertEqual({f["verdict"] for f in d["findings"]}, {"ERROR"})

    def test_unreadable_verdicts_are_errors(self):
        raw = _load(QUICKSTART)
        bad = copy.deepcopy(raw)
        bad["procedures"][0]["operations"][0]["overall"] = "pass"
        bad["verdict"]["overall"] = None
        del bad["procedures"][0]["verdict"]
        d = evidence.build_evidence(bad, origin="run")
        self.assertEqual(d["verdict"]["overall"], "ERROR")
        self.assertEqual(fnd(d, "operation:demo/lift_lid")["verdict"], "ERROR")
        self.assertEqual(fnd(d, "operation:demo/lift_lid")["verdict_raw"], "pass")
        self.assertEqual(fnd(d, "procedure:demo")["verdict"], "ERROR")
        self.assertGreaterEqual([u["code"] for u in d["unsupported"]].count("verdict_unreadable"), 3)

    def test_not_run_mapping(self):
        self.assertEqual(evidence.map_verdict("not_run"), "NOT_RUN")
        self.assertEqual(evidence.map_verdict(None, not_run=True), "NOT_RUN")
        self.assertEqual(evidence.map_verdict(None), "ERROR")
        self.assertEqual(evidence.map_verdict("Pass"), "ERROR")
        self.assertEqual(evidence.map_verdict("INCONCLUSIVE"), "INCONCLUSIVE")
        raw = _load(os.path.join(RESULTS, "usb_board.json"))
        q = copy.deepcopy(raw)
        q["requirements"][2]["tolerance"] = None
        q["requirements"][2]["tolerance_skipped"] = True
        d = evidence.build_evidence(q, origin="run")
        t = fnd(d, "requirement:rec_wall:tolerance")
        self.assertEqual(t["verdict"], "NOT_RUN")
        self.assertIn("tolerance_skipped", [r["code"] for r in t["reasons"]])
        self.assertEqual(fnd(d, "requirement:rec_wall:nominal")["verdict"], "PASS")

    def test_not_json_empty_non_object_raise_and_missing_file(self):
        """Lead ruling K5e/K5e2: a file that is not a JSON object is not a result -> ValueError naming the file."""
        with tempfile.TemporaryDirectory() as td:
            for name, text in (("broken.json", "{not json"), ("empty.json", ""), ("blank.json", "  \n"),
                               ("list.json", "[1, 2]"), ("string.json", '"PASS"'), ("latin.json", None)):
                p = os.path.join(td, name)
                with open(p, "wb") as fh:
                    fh.write(b"\xff\xfe{" if text is None else text.encode())
                with self.assertRaises(ValueError) as cm:
                    evidence.load_evidence(p, origin="run")
                self.assertIn(p, str(cm.exception))
            with self.assertRaises(OSError):
                evidence.load_evidence(os.path.join(td, "missing.json"), origin="run")
            p = os.path.join(td, "unknown.json")                # parseable, unknown kind: a fail-closed document
            with open(p, "w") as fh:
                fh.write('{"kind": "motioncheck.run_archive", "verdict": "PASS"}')
            d = evidence.load_evidence(p, origin="run")
            self.assertEqual(d["verdict"]["overall"], "ERROR")
            with open(p, "rb") as fh:
                self.assertEqual(d["source"]["sha256"], hashlib.sha256(fh.read()).hexdigest())

    def test_source_sha256_and_path(self):
        p = os.path.join(ENC, "enclosure_interior.json")
        d = evidence.load_evidence(p, origin="run")
        with open(p, "rb") as fh:
            self.assertEqual(d["source"]["sha256"], hashlib.sha256(fh.read()).hexdigest())
        self.assertEqual((d["source"]["path"], d["source"]["kind"]), (p, evidence.PROJECT_KIND))

    def test_setup_error_result(self):
        obj = {"kind": evidence.PROJECT_KIND, "schema": 1, "tool": {}, "inputs": [], "parts": [], "requirements": [],
               "reasons": [{"code": "bad_range", "status": "INCONCLUSIVE", "message": "posed twice"}],
               "verdict": {"nominal": "INCONCLUSIVE", "tolerance": None, "overall": "INCONCLUSIVE"},
               "summary": {"headline": "INCONCLUSIVE: posed twice"}}
        d = evidence.build_evidence(obj, origin="run")
        f = fnd(d, "project:setup")
        self.assertEqual(f["verdict"], "INCONCLUSIVE")
        self.assertEqual(f["reasons"][0]["code"], "bad_range")

    def test_resolve_path(self):
        obj = {"a": [{"b": {"c": 3}}]}
        self.assertEqual(evidence.resolve_path(obj, "a[0].b.c"), 3)
        with self.assertRaises(KeyError):
            evidence.resolve_path(obj, "a[0].x")


if __name__ == "__main__":
    unittest.main()
