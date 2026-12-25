"""Hand-made result fixtures for the report tests.

The shapes of `record`, `overall`, `fix` and `procedures` are the checker's. The geometry is real: a STEP base with a Ø4.30 bore and a ridge
narrowing it to Ø3.90 at Z 4..5, and a Ø4.00 x 2.00 envelope approaching +Z with its tip at 10.2 + s (s = 0 at
the target plane Z = 10.2). Analytic values (min clearance 0.1, band 0.005):
  * axial gap to the ridge underside = -6.2 - s: first definite violation (< 0.095) at s = -6.29 (gap 0.09);
  * interference for s in (-6.2, -3.2): at s = -6.1 the common volume is pi (2.0^2 - 1.95^2) 0.1 = 0.0620465 mm3;
  * radial gap in the open bore 0.15 (margin +0.05).

    from fixtures5 import build_scene, procedure_result, record_result, fix_results
"""
import copy
import math
import os
from types import SimpleNamespace

import build123d as bd

ENV = {"name": "ph_tip", "kind": "cylinder", "diameter_mm": 4.0, "length_mm": 2.0, "tip_mm": [0.0, 0.0, 10.2],
       "direction": [0.0, 0.0, 1.0], "basis": "declared test value: synthetic shank, reporting-lane fixture"}
FROM, TO, T, BAND = -14.0, -0.2, 0.1, 0.005
RIDGE_OVERLAP_AT_61 = math.pi * (2.0 ** 2 - 1.95 ** 2) * 0.1


def make_step(path):
    base = bd.Box(20, 20, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    base = base - bd.Cylinder(2.15, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    ring = (bd.Cylinder(2.15, 1, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
            - bd.Cylinder(1.95, 1, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))).moved(bd.Location((0, 0, 4)))
    base = base + ring
    base.label = "base"
    head = bd.Cylinder(2.0, 1.5, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(bd.Location((0, 0, 10.2)))
    head.label = "screw"
    asm = bd.Compound(children=[base, head])
    asm.label = "assembly"
    assert bd.export_step(asm, path, timestamp="2026-01-01T00:00:00")
    return path


def build_scene(d):
    """(step path, ctx, req_out) for the tool approach: ctx is a MotionContext with the envelope as mover."""
    from motioncheck.project_types import MotionContext
    from motioncheck.step_loader import Leaf, load_step
    from motioncheck.witnesses import cylinder
    step = make_step(os.path.join(d, "bore.step"))
    asm = load_step(step)
    base = next(lf for lf in asm.leaves if lf.path == "base")
    screw = next(lf for lf in asm.leaves if lf.path == "screw")
    env = Leaf(path="ph_tip", label="ph_tip", ancestors=(), slot="env", file="",
               shape=cylinder(ENV["diameter_mm"], ENV["length_mm"], ENV["tip_mm"], ENV["direction"]), node="ph_tip")
    rule = SimpleNamespace(direction=(0.0, 0.0, 1.0), start=FROM, travel=TO - FROM, min_clearance=T)
    ctx = MotionContext(requirement_id="service/reach_screw", kind="insertion", asm=asm, band=BAND, tolerances=[],
                        budget=None, nominal_items=[], rule=rule, movers=[env], obstacles=[base, screw],
                        min_clearance=T)
    key = "@env:ph_tip | @1:base"
    item = {"key": key, "kind": "pair", "label": "ph_tip / base", "parts": ["@env:ph_tip", "@1:base"], "status": "FAIL",
            "value_mm": 0.0, "requirement_mm": T, "margin_mm": -0.1, "margin_proved_mm": None, "margin_kind": "evaluated",
            "where": {"xyz_mm": [1.95, 0.0, 4.0], "mover_xyz_mm": [1.95, 0.0, 4.0], "plane": "Z = 4.00", "at_stroke_mm": 8.0},
            "correction": "base comes within 0.000 mm of ph_tip: open the bore (candidate)"}
    item2 = {"key": "@env:ph_tip | @1:screw", "kind": "pair", "label": "ph_tip / screw", "parts": ["@env:ph_tip", "@1:screw"],
             "status": "PASS", "value_mm": 0.2, "requirement_mm": T, "margin_mm": 0.1, "margin_proved_mm": 0.1,
             "margin_kind": "evaluated", "where": {"xyz_mm": [0.0, 0.0, 10.2], "mover_xyz_mm": [0.0, 0.0, 10.0],
                                                    "plane": "Z = 10.20", "at_stroke_mm": 13.8}, "correction": None}
    result = {"verdict": "FAIL", "stroke": {"start_travel_mm": FROM, "end_travel_mm": TO},
              "first_violation": {"moving": "ph_tip", "obstacle": "base", "kind": "below minimum clearance, reaching contact",
                                  "travel_mm": -6.29, "stroke_mm": 7.71, "bracket_mm": [-6.3, -6.29],
                                  "translation_mm": [0.0, 0.0, -6.29]},
              "pairs": [{"moving": "ph_tip", "obstacle": "base", "status": "FAIL", "requirement_mm": T,
                         "violations": [{"s_from": -6.29, "s_to": -3.2, "kind": "below minimum clearance, reaching contact",
                                         "bracket_from": [-6.3, -6.29], "stroke_from_mm": 7.71}],
                         "contact_intervals": [{"s_from": -6.1, "s_to": -3.3, "kind": "interference", "overlap_max": 0.6,
                                                "stroke_from_mm": 7.9, "stroke_to_mm": 10.7}]},
                        {"moving": "ph_tip", "obstacle": "screw", "status": "PASS", "requirement_mm": T,
                         "violations": [], "contact_intervals": []}]}
    req_out = {"id": "service/reach_screw", "kind": "insertion", "verdict": "FAIL", "evaluated": True, "items": [item, item2],
               "margin": {"item": key, "margin_mm": -0.1, "margin_proved_mm": None, "requirement_mm": T, "value_mm": 0.0},
               "tolerance": None, "result": result, "reasons": [{"code": "interference", "status": "FAIL",
                                                                 "message": "the envelope runs into the ridge"}],
               "basis": "declared test value: 0.1 mm floor, reporting-lane fixture",
               "definition": {"requirement": {"kind": "insertion", "travel_mm": TO - FROM, "start_mm": FROM,
                                              "min_clearance_mm": T, "direction": [0, 0, 1]}}}
    req_out["record"] = record_block(step, asm, envelopes=[ENV], rule="service/reach_screw", passed=False,
                                     state={"id": "closed", "present_solids": 2, "removed": []})
    req_out["overall"] = "FAIL"
    return step, ctx, req_out


def record_block(step, asm, envelopes=(), rule="travel", passed=True, state=None, missing=False):
    sha = asm.files[0][2]
    rec = {"schema": 1, "rule": rule,
           "frame": {"units": "mm", "inputs": [{"role": "a", "slot": 1, "file": step, "sha256": sha}],
                     "datums": [{"id": "bore_axis", "kind": "axis", "source": "measured", "point_mm": [0.0, 0.0, 0.0],
                                 "direction": [0.0, 0.0, 1.0], "status": "resolved",
                                 "measured_on": {"alias": "base", "solid": "@1:base", "face_index": 7, "radius_mm": 2.15,
                                                 "distance_from_near_mm": 0.0}, "message": None}],
                     "envelopes": list(envelopes), "state": state},
           "occurrences": [{"role": "moving", "selection": "alias", "aliases": ["ph_tip"], "solids": ["@env:ph_tip"],
                            "count": 1, "membership_sha256": "0" * 64},
                           {"role": "obstacles", "selection": "*", "aliases": [], "solids": ["@1:base", "@1:screw"],
                            "count": 2, "membership_sha256": "1" * 64}],
           "dependencies": [{"alias": "base", "roles": ["obstacles"], "via": ["obstacles = \"*\""], "required": True,
                             "status": "matched", "identity": "unchanged", "usable": True, "irrelevant_because": None,
                             "candidate_rebind": None}],
           "tolerances": {"declared": ["bore_shift"], "applicable": [], "applied": [], "not_applied": [],
                          "out_of_scope": [{"id": "bore_shift", "reason": "applies_to names other requirements"}]},
           "binding": {"pinned": True, "sha256": "2" * 64, "changes": [], "rebinds": []},
           "proof": {"required": "nominal", "obtained": "nominal_proved" if passed else "none", "complete": passed},
           "gate": {"pass_allowed": passed, "blocking": [], "verified_failure": None if passed else True,
                    "unverified_failure": None},
           "semantic_sha256": "3" * 64, "binding_sha256": "4" * 64, "definition_sha256": "5" * 64}
    if missing:
        cand = {"alias": "gate", "selector": "gate_v2", "solid": "@1:gate_v2", "reason": "same shape and place",
                "fingerprint_match": True,
                "command": "motioncheck project rebind alias.toml gate --to gate_v2 --reason TEXT --confirm"}
        rec["dependencies"].append({"alias": "gate", "roles": ["tolerance:gate_shift"], "via": ["tolerance gate_shift (applies_to)"],
                                    "required": True, "status": "missing", "identity": "unresolved", "usable": False,
                                    "irrelevant_because": None, "candidate_rebind": cand})
        rec["tolerances"] = {"declared": ["gate_shift"], "applicable": ["gate_shift"], "applied": [],
                             "not_applied": [{"id": "gate_shift", "reason": "target_unresolved", "alias": "gate"}],
                             "out_of_scope": []}
        rec["proof"] = {"required": "tolerance", "obtained": "none", "complete": False}
        reason = {"code": "dependency_missing", "status": "INCONCLUSIVE", "alias": "gate", "rule": rule,
                  "tolerance": "gate_shift", "message": "tolerance gate_shift names alias gate, which is missing in this export",
                  "next_step": "confirm the candidate rebind, or fix the selector", "candidate_rebind": cand}
        rec["gate"] = {"pass_allowed": False, "blocking": [reason], "verified_failure": None, "unverified_failure": None}
    return rec


def procedure_result(d):
    """A project result with one procedure: a failing tool approach and a dependent move (blocked)."""
    from motioncheck.sections import compute as sections
    from motioncheck.witnesses import compute as witnesses
    step, ctx, q = build_scene(d)
    q["sections"] = sections(q, ctx)
    q["witnesses"] = witnesses(q, ctx)
    lift = {"id": "service/lift_cover", "kind": "insertion", "verdict": "PASS", "overall": "PASS", "evaluated": True,
            "items": [], "margin": {"item": None, "margin_mm": 1.5, "margin_proved_mm": 1.45}, "tolerance": None,
            "result": {}, "reasons": [], "sections": [], "witnesses": [],
            "basis": "declared test value: lift clearance 0.2 mm"}
    first_blocked = {"operation": "reach_screw", "kind": "tool_approach", "state": "closed",
                     "pair": ["@env:ph_tip", "@1:base"],
                     "pose": {"stroke_mm": 7.71, "tip_xyz_mm": [0.0, 0.0, 3.91], "translation_mm": [0.0, 0.0, -6.29],
                              "frame": "assembly frame of input slot 1, mm"},
                     "where": {"xyz_mm": [1.95, 0.0, 4.0], "at_stroke_mm": 7.71}, "margin_mm": -0.01,
                     "dependents": ["lift_cover"]}
    proc = {"id": "service", "basis": "synthetic service card, reporting-lane fixture", "verdict": "FAIL",
            "first_blocked": first_blocked, "first_unresolved": None,
            "states": [{"id": "closed", "from": None, "present_solids": 2, "removed": [], "added": [], "after": []},
                       {"id": "screw_out", "from": "closed", "present_solids": 1,
                        "removed": [{"alias": "screw", "solids": ["@1:screw"], "how": "assumed",
                                     "reason": "screw withdrawal through the thread is not modeled"}],
                        "added": [], "after": ["reach_screw"]}],
            "operations": [
                {"id": "reach_screw", "kind": "tool_approach", "state": "closed", "required": True,
                 "effective_required": True, "required_by": ["lift_cover"], "depends_on": [],
                 "blocked_by": [], "mover": {"kind": "envelope", "name": "ph_tip", "diameter_mm": 4.0, "length_mm": 2.0},
                 "frame": {"axis": "bore_axis", "target": "screw_head", "origin_mm": [0.0, 0.0, 10.2], "direction": [0.0, 0.0, 1.0]},
                 "path": {"from_mm": FROM, "to_mm": TO, "direction": [0.0, 0.0, 1.0]},
                 "condition": {"min_clearance_mm": T, "stop": None}, "claims": [],
                 "not_claimed": ["tip engagement", "hand/handle access", "thread engagement", "force", "deformation"],
                 "basis": "declared test value", "requirement": q},
                {"id": "lift_cover", "kind": "move", "state": "screw_out", "required": True, "effective_required": True,
                 "required_by": [], "depends_on": ["reach_screw"],
                 "blocked_by": ["reach_screw"], "mover": {"kind": "part", "aliases": ["base"]},
                 "frame": {"axis": None, "target": None, "origin_mm": None, "direction": [0.0, 0.0, 1.0]},
                 "path": {"from_mm": 0.0, "to_mm": 25.0, "direction": [0.0, 0.0, 1.0]},
                 "condition": {"min_clearance_mm": 0.2, "stop": None},
                 "claims": ["straight-line path clear by 0.2 mm"],
                 "not_claimed": ["tip engagement", "hand/handle access", "thread engagement", "force", "deformation",
                                 "screw removed: assumed (screw withdrawal through the thread is not modeled)"],
                 "requirement": lift},
                {"id": "head_gap", "kind": "clearance", "state": "closed", "required": False, "effective_required": False,
                 "required_by": [], "depends_on": [], "blocked_by": [], "overall": "FAIL",
                 "path": {}, "condition": {"min_clearance_mm": 0.5, "stop": None}, "claims": [],
                 "not_claimed": ["tip engagement", "hand/handle access", "thread engagement", "force", "deformation"],
                 "requirement": {"id": "service/head_gap", "kind": "clearance", "verdict": "FAIL", "overall": "FAIL",
                                 "evaluated": True, "items": [], "margin": {"item": None, "margin_mm": -0.25},
                                 "tolerance": None, "result": {}, "reasons": [], "sections": [], "witnesses": [],
                                 "basis": "declared test value: informational check"}}],
            "informational_failures": [{"operation": "head_gap", "key": "service/head_gap", "kind": "clearance",
                                        "state": "closed", "pair": ["@1:screw", "@1:base"],
                                        "pose": {"stroke_mm": None, "translation_mm": [0.0, 0.0, 0.0],
                                                 "frame": "assembly frame of input slot 1, mm"},
                                        "margin_mm": -0.25}],
            "assumptions": [{"kind": "transition", "text": "state screw_out: screw removed by assumption, not checked"}]}
    res = {"kind": "motioncheck.project_result", "schema": 1, "tool": {"name": "motioncheck", "version": "fixture"},
           "project": {"file": os.path.join(d, "service.toml"), "sha256": "6" * 64, "name": "service fixture"},
           "inputs": [{"role": "a", "slot": 1, "file": step, "sha256": ctx.asm.files[0][2], "solids": 2}],
           "lock": None, "parts": [], "requirements": [], "reasons": [], "comparison": None,
           "design_revision": "FIXTURE-REV-A", "procedures": [proc],
           "verdict": {"nominal": None, "tolerance": None, "procedures": "FAIL", "overall": "FAIL"},
           "summary": {"headline": "FAIL: service / reach_screw", "lines": []}}
    return res


def record_result(base):
    """The renamed result (a dict) turned into the SPEC 1.3 outcome: INCONCLUSIVE with the missing tolerance
    dependency and its candidate rebind in the record."""
    res = copy.deepcopy(base)
    q = res["requirements"][0]
    rec = record_block(res["inputs"][0]["file"], SimpleNamespace(files=[(1, res["inputs"][0]["file"], res["inputs"][0]["sha256"])]),
                       rule=q["id"], passed=False, missing=True)
    rec["frame"]["datums"] = []
    rec["occurrences"] = [{"role": "moving", "selection": "alias", "aliases": ["m"], "solids": ["@1:mover"], "count": 1,
                           "membership_sha256": "7" * 64},
                          {"role": "obstacles", "selection": "*", "aliases": [], "solids": ["@1:gate_v2"], "count": 1,
                           "membership_sha256": "8" * 64}]
    q["record"] = rec
    q["reasons"] = list(q.get("reasons") or []) + rec["gate"]["blocking"]
    q["overall"] = "INCONCLUSIVE"
    res["verdict"] = dict(res["verdict"], overall="INCONCLUSIVE")
    res["design_revision"] = None
    return res


def fix_results(shorter, restored):
    """The pair with SPEC 1.7 comparison rows: the shorter rule -> requirement_changed, the restored
    knob -> verified_fix with the after-proof."""
    a, b = copy.deepcopy(shorter), copy.deepcopy(restored)
    for res, fix, dc in ((a, {"status": "requirement_changed", "credited": False,
                              "why": "passes only after its definition changed: travel_mm 0.8 → 0.2",
                              "after_proof": {"required": "nominal", "obtained": "nominal_proved", "complete": True}},
                          [{"field": "travel_mm", "before": 0.8, "after": 0.2}]),
                         (b, {"status": "verified_fix", "credited": True,
                              "why": "same requirement, confirmed binding, nominal proof obtained, input sha256 changed",
                              "after_proof": {"required": "nominal", "obtained": "nominal_proved", "complete": True}}, [])):
        row = res["comparison"]["requirements"][0]
        row["fix"] = fix
        row["semantic_changed"] = bool(dc)
        row["definition_changes"] = dc
        row["binding_changes"] = []
        sm = res["comparison"]["summary"]
        sm["verified_fixes"] = 1 if fix["status"] == "verified_fix" else 0
        sm["unverified_resolutions"] = [] if fix["status"] == "verified_fix" else [
            {"id": row["id"], "status": fix["status"], "why": fix["why"]}]
        for q in res["requirements"]:
            q["overall"] = q["verdict"]
    return a, b
