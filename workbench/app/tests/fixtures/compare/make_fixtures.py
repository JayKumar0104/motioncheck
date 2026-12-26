"""Writes the hand-specified project results in tests/fixtures/compare/ (SPEC 7 shape).

Synthetic: every number below is chosen by hand to exercise one comparison rule; none comes from
the checker or from examples/project/. Regenerate with
    bin/py tests/fixtures/compare/make_fixtures.py
and the files are byte-identical (sorted keys, fixed values).

before.json -> after.json covers, by requirement:
  usb_insertion   nominal unchanged (boot/liner margin increased); tolerance FAIL -> PASS (resolved)
  pcb_mounts      nominal PASS, hole H2 margin reduced, H3 renamed "hole at (4.00, -56.00)" (matched by
                  centre, 0.3 mm), tolerance PASS -> INCONCLUSIVE (new_inconclusive), H1 tolerance margin
                  reduced
  pico_to_liner   nominal and tolerance PASS -> FAIL (new_failure); one item disappears, one appears
  knob_push       FAIL -> FAIL (still failing), margin reduced, definition changed (T 0.25 -> 0.30)
  lid_clearance   FAIL -> INCONCLUSIVE (failure_now_inconclusive)
  button_travel   INCONCLUSIVE -> PASS (now_passing), nominal and tolerance
  fan_clearance   removed
  vent_clearance  added (PASS)
  strain_relief   added and FAILing (new_failure)
  screw_boss      part `boss` missing in AFTER: not evaluated, tolerance null
  usb_latch       margins null on both sides (mating pair without certificate)
robust_after.json: malformed or partial fields (null margin, items without keys, a tolerance block
without a verdict, an unknown verdict string, parts without fingerprints).
holes_result.json: a `motioncheck holes check` result, which compare must refuse (exit 2).
"""
from __future__ import annotations

import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures")
DEMO = "Demo threshold: not a requirement until a real cable and liner are measured"


def where(xyz, plane=None, stroke=None, mover=None):
    w = {"xyz_mm": list(xyz)}
    if mover:
        w["mover_xyz_mm"] = list(mover)
    if plane:
        w["plane"] = plane
    if stroke is not None:
        w["at_stroke_mm"] = stroke
    return w


def item(key, kind, label, status, value, req, margin, proved, w=None, correction=None, parts=None, margin_kind="evaluated"):
    return {"key": key, "kind": kind, "label": label, "parts": parts or [p.strip() for p in key.split(" | ")],
            "status": status, "value_mm": value, "requirement_mm": req, "margin_mm": margin,
            "margin_proved_mm": proved, "margin_kind": margin_kind, "where": w, "correction": correction}


def hole(name, status, c, margin, xyz, correction=None, cmin=0.05):
    return item(f"hole:{name}", "hole", name, status, c, cmin, margin, margin if status == "PASS" else None,
                where(xyz, f"board plane Z = {xyz[2]:.2f}"), correction, parts=["board", "mounts"])


def tol_item(key, status, worst, proved, scenario, w=None, correction=None):
    return {"key": key, "status": status, "worst_margin_mm": worst, "proved_margin_mm": proved, "scenario": scenario,
            "where": w, "correction": correction}


def tolerance(verdict, applied, nominal, worst, worst_item, scenario, proved, complete, items, reasons=(), stroke=None,
              w=None, method="lipschitz_cells", naive=None, assumptions=None, n=9):
    return {"verdict": verdict, "applied": applied, "nominal_margin_mm": nominal,
            "worst_evaluated": {"margin_mm": worst, "item": worst_item, "scenario": scenario, "at_stroke_mm": stroke,
                                "where": w, "kind": "evaluated"},
            "proved": {"margin_lower_bound_mm": proved, "complete": complete,
                       "holds_for": "every combination of the applied tolerances within their ranges", "method": method},
            "naive_sweeps": naive or {"one_at_a_time_margin_mm": None, "corners_margin_mm": worst},
            "scenarios_evaluated": n,
            "scenarios": [{"item": worst_item, "scenario": scenario, "margin_mm": worst, "status": verdict}],
            "items": items,
            "assumptions": assumptions or ["worst-case stack: every tolerance anywhere in its range, independently",
                                           "placement is a rigid translation; rotation is not modelled"],
            "reasons": list(reasons)}


def req(rid, kind, definition, verdict, items, tol=None, reasons=(), basis=None, result="engine", margin=None):
    if margin is None and items:
        lim = min((i for i in items if i["margin_mm"] is not None), key=lambda i: i["margin_mm"], default=None)
        proved = [i["margin_proved_mm"] for i in items]
        margin = {"margin_mm": lim["margin_mm"] if lim else None,
                  "margin_proved_mm": None if any(p is None for p in proved) else min(proved),
                  "item": lim["key"] if lim else None, "requirement_mm": lim["requirement_mm"] if lim else None}
    d = dict(definition, id=rid, kind=kind)
    return {"id": rid, "kind": kind, "definition": d,
            "definition_sha256": "sha:" + json.dumps(d, sort_keys=True),   # stand-in; compared as an opaque string
            "verdict": verdict, "reasons": list(reasons), "basis": basis, "margin": margin, "items": items,
            "summary": {"headline": f"{rid}: {verdict}", "lines": []}, "tolerance": tol,
            "result": None if result is None else {"verdict": verdict, "note": "phase-2 engine result (abridged in this fixture)"},
            "seconds": 1.0}


def fp(volume, bbox, centroid, path=None, solids=1):
    f = {"solids": solids, "volume_mm3": volume, "bbox_mm": bbox, "centroid_mm": centroid}
    if path:
        f["path"] = path
    return f


def part(alias, inp, select, status="matched", identity="unchanged", fingerprint=None, many=False, candidates=(),
         message=None, changes=None):
    return {"alias": alias, "input": inp, "select": select if isinstance(select, list) else [select], "many": many,
            "status": status, "identity": identity,
            "nodes": [] if status == "missing" else [{"selector": s, "path": s, "solids": 1} for s in (select if isinstance(select, list) else [select])],
            "fingerprint": fingerprint, "pinned": fingerprint, "changes": changes, "candidates": list(candidates),
            "message": message, "next_step": None}


def result(name, inputs, parts, reqs):
    from motioncheck.project_types import worst
    nom = worst(*[r["verdict"] for r in reqs])
    tol = worst(*[r["tolerance"]["verdict"] for r in reqs if r["tolerance"]])
    return {"kind": "motioncheck.project_result", "schema": 1, "tool": {"name": "motioncheck", "note": "hand-written fixture"},
            "project": {"file": "enclosure.toml", "sha256": "f" * 64, "name": name, "units": "mm",
                        "compare": {"reduced_margin_mm": 0.01}},
            "inputs": inputs, "lock": {"file": "enclosure.lock.json", "present": True}, "parts": parts, "requirements": reqs,
            "verdict": {"nominal": nom, "tolerance": tol, "overall": worst(nom, tol)},
            "summary": {"headline": f"{name}: {worst(nom, tol)}", "lines": []}, "comparison": None, "seconds": 12.0}


BOOT_LINER = "@2:usb_plug/boot | @1:usb-liner"
SHELL_RCPT = "@2:usb_plug/shell | @1:Micro-B"
BOOT_PICO = "@2:usb_plug/boot | @1:Pico_2_substrate"
PICO_LINER = "@1:Pico_2_substrate | @1:usb-liner"
LINER_APPLIED = [
    {"id": "liner_position", "kind": "placement", "parts": ["liner"], "range": {"x_mm": [-0.2, 0.2], "z_mm": [-0.2, 0.2]},
     "basis": "FDM print position, demo value"},
    {"id": "liner_profile", "kind": "profile", "parts": ["liner"], "range": {"offset_mm": [-0.1, 0.1]}, "basis": "demo value"},
    {"id": "cable_overmold", "kind": "profile", "parts": ["plug_boot"], "range": {"offset_mm": [-0.15, 0.15]}, "basis": "demo value"}]
WORST_SCEN = {"liner_position": {"x_mm": 0.2, "y_mm": 0.0, "z_mm": 0.2}, "liner_profile": {"offset_mm": 0.1},
              "cable_overmold": {"offset_mm": 0.15}}
HOLES_APPLIED = [{"id": "mount_position", "kind": "position", "of": "mounts", "range": {"zone_diameter_mm": [0.0, 0.05]}},
                 {"id": "hole_size", "kind": "diameter", "of": "board_holes", "range": {"diameter_mm": [-0.02, 0.02]}}]
HOLE_SCEN = {"mount_position": {"zone_diameter_mm": 0.05}, "hole_size": {"diameter_mm": -0.02}}
USB_DEF = {"plug": "plug", "receptacle": "receptacle", "direction": [0, 1, 0], "start_mm": -40.0, "seated_at_mm": 0.0,
           "min_clearance_mm": 0.25, "obstacles": "*", "basis": DEMO,
           "tolerances": ["liner_position", "liner_profile", "cable_overmold"]}
PCB_DEF = {"board": "board", "mounts": "mounts", "hole_diameter_range_mm": [3.0, 4.0], "expected_holes": 4,
           "screw_diameter_mm": 3.0, "min_radial_clearance_mm": 0.05, "max_offset_mm": 0.25, "max_angle_deg": 0.5,
           "max_seating_gap_mm": 0.1, "tolerances": ["mount_position", "hole_size"]}
PICO_DEF = {"parts": "pico", "against": ["liner"], "min_clearance_mm": 0.5, "basis": "demo value",
            "tolerances": ["liner_position", "liner_profile"]}


def before():
    usb_items = [
        item(BOOT_LINER, "pair", "boot / usb-liner", "PASS", 0.7248, 0.25, 0.4748, 0.39,
             where((61.29, -66.88, 17.80), "Y = -66.88", 33.6, (61.29, -66.88, 17.55))),
        item(SHELL_RCPT, "mating_pair", "shell / Micro-B", "PASS", 0.05, 0.0, 0.05, 0.05, where((70.9, -60.2, 21.0), "Y = -60.20", 38.0)),
        item(BOOT_PICO, "pair", "boot / Pico_2_substrate", "PASS", 0.5, 0.25, 0.25, 0.25, where((70.0, -62.0, 14.0), "Y = -62.00", 36.0)),
    ]
    usb_tol = tolerance("FAIL", LINER_APPLIED, 0.4748, -0.058, BOOT_LINER, WORST_SCEN, -0.06, True,
                        [tol_item(BOOT_LINER, "FAIL", -0.058, -0.06, WORST_SCEN, where((61.09, -66.88, 17.60), "Y = -66.88", 33.6),
                                  "move the usb-liner surface near (61.09, -66.88, 17.60) at least 0.058 mm toward -X-Z "
                                  "(opens the gap at the worst case), or tighten liner_position, liner_profile, cable_overmold "
                                  "by 0.058 mm in total")],
                        reasons=[{"code": "fails_within_tolerance", "status": "FAIL", "item": BOOT_LINER,
                                  "message": "the boot meets the liner's chamfered corner at the corner of the placement box"}],
                        stroke=33.6, w=where((61.09, -66.88, 17.60), "Y = -66.88", 33.6),
                        naive={"one_at_a_time_margin_mm": 0.025, "corners_margin_mm": -0.058},
                        assumptions=["worst-case stack: every tolerance anywhere in its range, independently",
                                     "the plug follows the receptacle", "placement is a rigid translation; rotation is not modelled"])
    pcb_items = [hole("H1", "PASS", 0.10, 0.05, (4.0, -10.0, 9.0)), hole("H2", "PASS", 0.10, 0.05, (60.0, -10.0, 9.0)),
                 hole("H3", "PASS", 0.10, 0.05, (4.0, -56.0, 9.0)), hole("H4", "PASS", 0.10, 0.05, (60.0, -56.0, 9.0))]
    pcb_tol = tolerance("PASS", HOLES_APPLIED, 0.05, 0.0225, "hole:H1", HOLE_SCEN, 0.0225, True,
                        [tol_item(f"hole:H{i}", "PASS", 0.0225, 0.0225, HOLE_SCEN) for i in range(1, 5)],
                        method="closed_form", n=4)
    pico_items = [item(PICO_LINER, "pair", "Pico_2_substrate / usb-liner", "PASS", 0.62, 0.5, 0.12, 0.12,
                       where((66.0, -64.0, 12.5), "X = 66.00")),
                  item("@1:Pico_2_substrate | @1:liner_rib", "pair", "Pico_2_substrate / liner_rib", "PASS", 1.1, 0.5, 0.6, 0.6,
                       where((50.0, -64.0, 12.5), "X = 50.00"))]
    pico_tol = tolerance("PASS", LINER_APPLIED[:2], 0.12, 0.02, PICO_LINER, {"liner_position": {"x_mm": -0.2, "z_mm": 0.0},
                                                                           "liner_profile": {"offset_mm": 0.1}},
                         0.015, True, [tol_item(PICO_LINER, "PASS", 0.02, 0.015, {"liner_position": {"x_mm": -0.2}})], method="lipschitz_cells")
    knob_items = [item("@1:knob | @1:panel", "pair", "knob / panel", "FAIL", 0.15, 0.25, -0.1, None,
                       where((10.0, 5.0, 3.0), "Z = 3.00", 0.6), "move that panel face by at least 0.100 mm toward +X (overlap 0 mm + 0.25 mm requirement)")]
    lid_items = [item("@1:87_main_PCB | @1:lid", "pair", "board / lid", "FAIL", 0.98, 1.0, -0.02, None,
                      where((30.0, -30.0, 25.0), "Z = 25.00"), "raise the lid by at least 0.020 mm toward +Z", margin_kind="at_most")]
    btn_items = [item("@1:button | @1:bezel", "pair", "button / bezel", "INCONCLUSIVE", 0.203, 0.2, 0.003, None,
                      where((20.0, 0.0, 30.0), "Z = 30.00", 1.2))]
    btn_tol = tolerance("INCONCLUSIVE", [{"id": "bezel_position", "kind": "placement", "parts": ["bezel"], "range": {"x_mm": [-0.05, 0.05]}}],
                        0.003, 0.01, "@1:button | @1:bezel", {"bezel_position": {"x_mm": 0.05}}, -0.02, False,
                        [tol_item("@1:button | @1:bezel", "INCONCLUSIVE", 0.01, None, {"bezel_position": {"x_mm": 0.05}})],
                        reasons=[{"code": "tolerance_unproven", "status": "INCONCLUSIVE", "message": "x in [0.03, 0.05] not proven"}])
    boss_items = [item("@1:screw_boss | @1:87_main_PCB", "pair", "screw_boss / board", "PASS", 0.9, 0.5, 0.4, 0.4, where((5.0, 5.0, 5.0)))]
    boss_tol = tolerance("PASS", [{"id": "boss_profile", "kind": "profile", "parts": ["boss"], "range": {"offset_mm": [-0.1, 0.1]}}],
                         0.4, 0.3, "@1:screw_boss | @1:87_main_PCB", {"boss_profile": {"offset_mm": 0.1}}, 0.3, True,
                         [tol_item("@1:screw_boss | @1:87_main_PCB", "PASS", 0.3, 0.3, {"boss_profile": {"offset_mm": 0.1}})],
                         method="exact_minkowski", n=1)
    latch_items = [item("@2:usb_plug/latch | @1:Micro-B/latch", "mating_pair", "latch / Micro-B latch", "INCONCLUSIVE", None, 0.0, None, None,
                        where((71.0, -61.0, 22.0), "Y = -61.00", 39.5))]
    latch_tol = tolerance("INCONCLUSIVE", LINER_APPLIED[2:], None, None, "@2:usb_plug/latch | @1:Micro-B/latch", {}, None, False,
                          [tol_item("@2:usb_plug/latch | @1:Micro-B/latch", "INCONCLUSIVE", None, None, {})],
                          reasons=[{"code": "tolerance_unsupported", "status": "INCONCLUSIVE", "message": "mating pair without certificate"}])
    reqs = [
        req("usb_insertion", "usb_mating", USB_DEF, "PASS", usb_items, usb_tol, basis=DEMO),
        req("pcb_mounts", "pcb_mounting", PCB_DEF, "PASS", pcb_items, pcb_tol),
        req("pico_to_liner", "clearance", PICO_DEF, "PASS", pico_items, pico_tol, basis="demo value"),
        req("knob_push", "insertion", {"moving": "knob", "direction": [0, 0, -1], "travel_mm": 0.8, "min_clearance_mm": 0.25,
                                       "obstacles": "*"}, "FAIL", knob_items,
            reasons=[{"code": "below_minimum", "message": "knob / panel below 0.25 mm"}]),
        req("lid_clearance", "clearance", {"parts": "board", "against": ["lid"], "min_clearance_mm": 1.0}, "FAIL", lid_items,
            reasons=[{"code": "below_minimum", "message": "board / lid below 1.0 mm"}]),
        req("button_travel", "insertion", {"moving": "button", "direction": [0, 0, -1], "travel_mm": 1.5, "min_clearance_mm": 0.2,
                                           "obstacles": ["bezel"], "tolerances": ["bezel_position"]}, "INCONCLUSIVE", btn_items, btn_tol,
            reasons=[{"code": "near_threshold", "message": "button / bezel within the band"}]),
        req("fan_clearance", "clearance", {"parts": "fan", "against": "*", "min_clearance_mm": 2.0}, "PASS",
            [item("@1:fan | @1:base", "pair", "fan / base", "PASS", 3.0, 2.0, 1.0, 0.95, where((40.0, -40.0, 2.0)))]),
        req("screw_boss", "clearance", {"parts": "boss", "against": ["board"], "min_clearance_mm": 0.5,
                                        "tolerances": ["boss_profile"]}, "PASS", boss_items, boss_tol),
        req("usb_latch", "usb_mating", dict(USB_DEF, plug="plug", tolerances=["cable_overmold"]), "INCONCLUSIVE", latch_items, latch_tol,
            reasons=[{"code": "mating_unverified", "message": "no certificate for latch / Micro-B latch"}]),
    ]
    parts = [
        part("plug", "plug", "usb_plug", fingerprint=fp(900.0, [60, -80, 15, 80, -40, 30], [70, -60, 22])),
        part("plug_boot", "plug", "usb_plug/boot", fingerprint=fp(600.0, [60, -80, 15, 80, -60, 30], [70, -70, 22])),
        part("receptacle", "enclosure", "Micro-B", fingerprint=fp(120.0, [66, -62, 19, 76, -56, 24], [71, -59, 21.5])),
        part("liner", "enclosure", "usb-liner", fingerprint=fp(5000.0, [55, -72, 12, 85, -58, 35], [70, -65, 23.5])),
        part("board", "enclosure", "87_main_PCB", fingerprint=fp(8000.0, [0, -60, 8, 64, -6, 9.6], [32, -33, 8.8])),
        part("mounts", "enclosure", ["base", "H*_nylon_standoff"], many=True,
             fingerprint={"nodes": [fp(30000.0, [0, -70, 0, 70, 0, 6], [35, -35, 2], "base"),
                                    fp(50.0, [2, -58, 2, 6, -54, 8], [4, -56, 5], "H3_nylon_standoff")]}),
        part("boss", "enclosure", "screw_boss", fingerprint=fp(80.0, [3, 3, 0, 7, 7, 8], [5, 5, 4])),
        part("pico", "enclosure", "Pico_2_substrate", fingerprint=fp(1500.0, [40, -70, 10, 75, -50, 12], [57, -60, 11])),
        part("fan", "enclosure", "fan", fingerprint=fp(4000.0, [30, -50, 3, 50, -30, 10], [40, -40, 6.5])),
    ]
    inputs = [{"role": "enclosure", "slot": 1, "file": "enclosure_revA.step", "sha256": "a" * 64, "solids": 147,
               "placement_check_ok": True, "units_in_file": [{"unit": "MILLIMETRE", "mm_per_unit": 1.0}]},
              {"role": "plug", "slot": 2, "file": "usb_plug_seated.step", "sha256": "c" * 64, "solids": 3,
               "placement_check_ok": True, "units_in_file": [{"unit": "MILLIMETRE", "mm_per_unit": 1.0}]}]
    return result("Example enclosure", inputs, parts, reqs)


def after():
    r = copy.deepcopy(before())
    R = {q["id"]: q for q in r["requirements"]}
    # usb_insertion: boot/liner margin up 0.25; tolerance resolved
    u = R["usb_insertion"]
    u["items"][0].update(value_mm=0.9748, margin_mm=0.7248, margin_proved_mm=0.64)
    u["tolerance"] = tolerance("PASS", LINER_APPLIED, 0.7248, 0.192, BOOT_LINER, WORST_SCEN, 0.18, True,
                               [tol_item(BOOT_LINER, "PASS", 0.192, 0.18, WORST_SCEN, where((61.09, -66.88, 17.35), "Y = -66.88", 33.6))],
                               stroke=33.6, w=where((61.09, -66.88, 17.35), "Y = -66.88", 33.6),
                               naive={"one_at_a_time_margin_mm": 0.275, "corners_margin_mm": 0.192})
    # pcb_mounts: H2 reduced, H3 renamed by position, tolerance new_inconclusive, H1 tolerance reduced
    p = R["pcb_mounts"]
    p["items"] = [hole("H1", "PASS", 0.10, 0.05, (4.0, -10.0, 9.0)), hole("H2", "PASS", 0.07, 0.02, (60.0, -10.0, 9.0)),
                  hole("hole at (4.00, -56.00)", "PASS", 0.10, 0.05, (4.3, -56.0, 9.0)), hole("H4", "PASS", 0.10, 0.05, (60.0, -56.0, 9.0))]
    p["margin"] = {"margin_mm": 0.02, "margin_proved_mm": 0.02, "item": "hole:H2", "requirement_mm": 0.05}
    p["tolerance"] = tolerance("INCONCLUSIVE", HOLES_APPLIED, 0.02, -0.003, "hole:H2", HOLE_SCEN, -0.003, True,
                               [tol_item("hole:H1", "PASS", 0.010, 0.010, HOLE_SCEN),
                                tol_item("hole:H2", "INCONCLUSIVE", -0.003, -0.003, HOLE_SCEN, where((60.0, -10.0, 9.0), "board plane Z = 9.00"),
                                         "enlarge the board hole to >= 3.316 mm, or tighten mount_position, hole_size"),
                                tol_item("hole:hole at (4.00, -56.00)", "PASS", 0.0225, 0.0225, HOLE_SCEN),
                                tol_item("hole:H4", "PASS", 0.0225, 0.0225, HOLE_SCEN)],
                               reasons=[{"code": "tolerance_near_threshold", "status": "INCONCLUSIVE", "item": "hole:H2",
                                         "message": "H2 worst clearance within the band"}], method="closed_form", n=4)
    # pico_to_liner: new failure nominal and tolerance; rib item disappears, clip item appears
    q = R["pico_to_liner"]
    q["verdict"] = "FAIL"
    q["reasons"] = [{"code": "below_minimum", "message": "Pico_2_substrate / usb-liner below 0.5 mm"}]
    q["items"] = [item(PICO_LINER, "pair", "Pico_2_substrate / usb-liner", "FAIL", 0.42, 0.5, -0.08, None,
                       where((66.2, -64.0, 12.5), "X = 66.20"),
                       "move that usb-liner face by at least 0.080 mm toward +X (0 mm overlap + 0.5 mm requirement, "
                       "the face is 0.42 mm from the board)"),
                  item("@1:Pico_2_substrate | @1:usb-liner_clip", "pair", "Pico_2_substrate / usb-liner_clip", "PASS", 0.8, 0.5, 0.3, 0.3,
                       where((52.0, -64.0, 12.5), "X = 52.00"))]
    q["margin"] = {"margin_mm": -0.08, "margin_proved_mm": None, "item": PICO_LINER, "requirement_mm": 0.5}
    q["tolerance"] = tolerance("FAIL", LINER_APPLIED[:2], -0.08, -0.38, PICO_LINER, {"liner_position": {"x_mm": -0.2, "z_mm": 0.0},
                                                                                  "liner_profile": {"offset_mm": 0.1}},
                               -0.39, True, [tol_item(PICO_LINER, "FAIL", -0.38, -0.39, {"liner_position": {"x_mm": -0.2}},
                                                      {**where((66.0, -64.0, 12.5), "X = 66.00"), "mover_xyz_mm": [65.88, -64.0, 12.5]},
                                                      "move the usb-liner surface near (66.00, -64.00, 12.50) at least 0.380 mm toward +X "
                                                      "(opens the gap at the worst case), or tighten liner_position, liner_profile by 0.380 mm in total")],
                               reasons=[{"code": "fails_within_tolerance", "status": "FAIL", "item": PICO_LINER, "message": "liner at -X"}],
                               w={**where((66.0, -64.0, 12.5), "X = 66.00"), "mover_xyz_mm": [65.88, -64.0, 12.5]})
    # knob_push: still failing, margin worse, definition changed
    k = R["knob_push"]
    k["definition"]["min_clearance_mm"] = 0.3
    k["definition_sha256"] = "sha:" + json.dumps(k["definition"], sort_keys=True)
    k["items"][0].update(value_mm=0.0, requirement_mm=0.3, margin_mm=-0.3,
                         correction="move that panel face by at least 0.300 mm toward +X (overlap 0 mm + 0.3 mm requirement)")
    k["margin"] = {"margin_mm": -0.3, "margin_proved_mm": None, "item": "@1:knob | @1:panel", "requirement_mm": 0.3}
    # lid_clearance: failure now inconclusive
    l_ = R["lid_clearance"]
    l_["verdict"] = "INCONCLUSIVE"
    l_["reasons"] = [{"code": "near_threshold", "message": "board / lid within the band"}]
    l_["items"][0].update(status="INCONCLUSIVE", value_mm=1.003, margin_mm=0.003, margin_kind="evaluated", correction=None)
    l_["margin"] = {"margin_mm": 0.003, "margin_proved_mm": None, "item": "@1:87_main_PCB | @1:lid", "requirement_mm": 1.0}
    # button_travel: now passing (nominal and tolerance)
    b = R["button_travel"]
    b["verdict"], b["reasons"] = "PASS", []
    b["items"][0].update(status="PASS", value_mm=0.4, margin_mm=0.2, margin_proved_mm=0.18)
    b["margin"] = {"margin_mm": 0.2, "margin_proved_mm": 0.18, "item": "@1:button | @1:bezel", "requirement_mm": 0.2}
    b["tolerance"].update(verdict="PASS", reasons=[], proved={"margin_lower_bound_mm": 0.12, "complete": True,
                                                               "holds_for": "every combination", "method": "lipschitz_cells"})
    b["tolerance"]["worst_evaluated"]["margin_mm"] = 0.15
    b["tolerance"]["items"] = [tol_item("@1:button | @1:bezel", "PASS", 0.15, 0.12, {"bezel_position": {"x_mm": 0.05}})]
    # screw_boss: part missing in AFTER
    s = R["screw_boss"]
    s.update(verdict="INCONCLUSIVE", items=[], result=None, tolerance=None,
             margin={"margin_mm": None, "margin_proved_mm": None, "item": None, "requirement_mm": None},
             reasons=[{"code": "part_missing", "message": "alias boss: selector 'screw_boss' matches nothing in enclosure"}])
    # fan removed; vent and strain relief added
    reqs = [q for q in r["requirements"] if q["id"] != "fan_clearance"]
    reqs.append(req("vent_clearance", "clearance", {"parts": "board", "against": ["vent"], "min_clearance_mm": 1.0}, "PASS",
                    [item("@1:87_main_PCB | @1:vent", "pair", "board / vent", "PASS", 2.0, 1.0, 1.0, 1.0, where((10.0, -5.0, 15.0)))]))
    reqs.append(req("strain_relief", "clearance", {"parts": "plug_boot", "against": ["vent"], "min_clearance_mm": 0.5}, "FAIL",
                    [item("@2:usb_plug/boot | @1:vent", "pair", "boot / vent", "FAIL", 0.3, 0.5, -0.2, None,
                          where((70.0, -82.0, 22.0), "Y = -82.00"), "move that vent face by at least 0.200 mm toward -Y")],
                    reasons=[{"code": "below_minimum", "message": "boot / vent below 0.5 mm"}]))
    parts = [x for x in r["parts"] if x["alias"] != "fan"]
    P = {x["alias"]: x for x in parts}
    P["liner"].update(identity="changed", fingerprint=fp(4800.0, [55, -72, 12, 85.5, -58, 35.5], [70.1, -65, 23.6]),
                      changes={"volume_delta_mm3": -200.0, "extent_delta_mm": [0.5, 0, 0.5], "centroid_delta_mm": [0.1, 0, 0.1]})
    P["mounts"].update(identity="moved", fingerprint={"nodes": [fp(30000.0, [0, -70, 0, 70, 0, 6], [35, -35, 2], "base"),
                                                                fp(50.0, [2.3, -58, 2, 6.3, -54, 8], [4.3, -56, 5], "H3_nylon_standoff")]})
    P["boss"].update(status="missing", identity="not_pinned", fingerprint=None, nodes=[],
                     candidates=[{"selector": "screw_boss_v2", "path": "screw_boss_v2", "reason": "same fingerprint as the pin",
                                  "bbox_mm": [3, 3, 0, 7, 7, 8]}],
                     message="selector 'screw_boss' matches nothing in enclosure")
    parts.append(part("vent", "enclosure", "vent", fingerprint=fp(300.0, [5, -85, 10, 75, -80, 25], [40, -82, 17])))
    r = result("Example enclosure", [dict(r["inputs"][0], file="enclosure_revB.step", sha256="b" * 64), r["inputs"][1]], parts, reqs)
    return r


def robust_after():
    r = copy.deepcopy(before())
    R = {q["id"]: q for q in r["requirements"]}
    R["usb_insertion"]["margin"] = None                       # margin block missing
    R["usb_insertion"]["tolerance"] = {"applied": [], "items": [{"status": "PASS"}, "junk"]}  # no verdict, keyless items
    R["pcb_mounts"]["items"] = [{"status": "PASS"}, None, {"key": "hole:H1", "status": "PASS", "margin_mm": "0.05"}]
    R["pico_to_liner"]["verdict"] = "ERROR"                   # unknown verdict string
    R["pico_to_liner"]["items"] = "not a list"
    R["knob_push"].pop("definition")
    R["knob_push"].pop("definition_sha256")
    R["lid_clearance"]["tolerance"] = None
    R["lid_clearance"]["margin"] = {"margin_mm": float("nan")}
    for p in r["parts"]:
        p["fingerprint"] = None
    r["parts"].append("not a part")
    r["requirements"].append({"no_id": True})
    r["requirements"].append(dict(R["button_travel"]))        # duplicate id
    r["verdict"] = {"nominal": "FAIL", "tolerance": None, "overall": "FAIL"}
    r["project"].pop("compare")
    return r


def holes_result():
    return {"verdict": "PASS", "rule": {"name": "pcb_revA", "file": "pcb_revA.toml"}, "holes": [], "summary": {"headline": "PASS"}}


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, fn in (("before", before), ("after", after), ("robust_after", robust_after), ("holes_result", holes_result)):
        with open(os.path.join(OUT, f"{name}.json"), "w") as fh:
            # NaN is kept on purpose in robust_after (Python's json writes it); the comparison must not trip on it
            json.dump(fn(), fh, indent=1, sort_keys=True)
            fh.write("\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    main()
