"""Derive the sealed Phase 16 analytic answers from the case table (cases16.py). Pure Python arithmetic on the declared
geometry: no CAD kernel, no mccore. Writes answers16.json (machine-readable acceptance keys) and ANSWERS16.md.

usage: python3 derive16.py OUT_DIR   (refuses existing answer files)

Acceptance keys are stated in terms of the analytic truth and of the declared resolution of the pinned kernel
(measured before this file was written, lanes/motion/resolution: Boolean volume 0 for every penetration <= 4.87e-7 mm
and > 0 for every >= 5e-7 mm; no true gap > 2e-7 mm ever read <= 2e-7 mm; away from zero |error| <= 7.6e-10 mm for
|coordinate| <= 1998 mm). The keys allow for that resolution explicitly and nowhere else:
  KEY_DIST_RES   = 2e-7   a kernel reading at or below this is within resolution of contact
  KEY_PEN_RES    = 1e-6   a zero kernel volume excludes only interpenetrations shallower than this
  KEY_DIST_UNC   = 1e-8   |kernel - true| for readings away from zero (decisions closer than this to a line may be
                          the conservative alternative, never the opposite verdict)
  KEY_ENTRY_RES  = 1e-5   the widest bracket accepted for an established first entry
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16 as C  # noqa: E402

KEY_DIST_RES, KEY_PEN_RES, KEY_DIST_UNC, KEY_ENTRY_RES = 2e-7, 1e-6, 1e-8, 1e-5
EXIT = {"PASS": 0, "FAIL": 1, "UNDECIDED": 3}


def lines(F, band):
    return F - band - C.GUARD, F + band + C.GUARD + C.U


def static_answer(cid, case):
    g, F, band = case["dims"]["gap"], case["clearance"]["F"], case["clearance"]["band"]
    fl, pl = lines(F, band)
    pen = max(-g, 0.0)
    gap = max(g, 0.0)
    a = {"type": "static", "what": case["what"], "gap_mm": g, "floor_mm": F, "fail_line_mm": fl, "pass_line_mm": pl,
         "true_distance_mm": gap, "true_common_volume_mm3": pen * 1.0 * 1.0}
    if pen > 0.0:
        a["truth"] = "interference (common volume %.3g mm3 > 1e-9)" % (pen,)
        if pen >= 5e-7:
            a.update(decision="FAIL", accept=["FAIL"], volume_rel_tol=5e-3,
                     why="a penetration at or above the measured Boolean resolution (5e-7) is resolved: FAIL")
        else:
            a.update(decision="FAIL", accept=["FAIL", "UNDECIDED"],
                     undecided_reasons_any=["interpenetration_unresolved"],
                     why="the true answer is FAIL; the penetration lies below the measured Boolean resolution "
                         "(4.87e-7 reads 0), so UNDECIDED is acceptable only with the explicit unresolved-"
                         "interpenetration reason; never PASS")
    elif gap == 0.0:
        if fl > 0:
            a.update(decision="FAIL", accept=["FAIL"], why="touch: distance 0 (within resolution) is definitely below "
                                                         "the positive FAIL line")
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"],
                     reasons_any=["interpenetration_unresolved", "contact_within_resolution"],
                     why="touch with a non-positive FAIL line: no interference exists, contact is within resolution; "
                         "neither FAIL nor PASS")
    else:
        if gap < fl:
            if fl - gap > 2 * KEY_DIST_UNC and (gap > KEY_DIST_RES or fl > 3 * KEY_DIST_RES):
                a.update(decision="FAIL", accept=["FAIL"], why="definitely below the FAIL line (beyond the stated "
                                                              "uncertainty)")
            else:
                a.update(decision="FAIL", accept=["FAIL", "UNDECIDED"],
                         why="below the FAIL line by no more than the stated distance uncertainty: FAIL is the truth, "
                             "UNDECIDED the conservative alternative; never PASS")
        elif gap >= pl:
            a.update(decision="PASS", accept=["PASS"], why="at or above the PASS line")
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"],
                     why="not below the FAIL line (strict) and below the PASS line: never FAIL, never PASS")
            if gap <= KEY_DIST_RES and fl < KEY_DIST_RES * 2:
                a["reasons_any"] = ["contact_within_resolution"]
            elif abs(gap - fl) <= KEY_DIST_UNC:
                a["reasons_any"] = ["within_distance_uncertainty", "measured_inside_band"]
        if gap >= KEY_DIST_RES:
            a["measured_within_mm"] = [gap - KEY_DIST_UNC, gap + KEY_DIST_UNC]
        else:
            a["measured_at_most_mm"] = 2 * KEY_DIST_RES
    a["exit"] = EXIT[a["decision"]]
    a["accept_exit"] = sorted({EXIT[d] for d in a["accept"]})
    return a


def pair_events(case):
    """per (member, obstacle): the first positive-volume interval and the first contact station (boxes)."""
    out = []
    for m in C.members(case):
        for o in case["move"]["obstacles"]:
            iv = [x for x in C.overlap_intervals(case, m, o) if x[1] > case["move"]["from"] and x[0] < case["move"]["to"]]
            out.append({"pair": [m, o], "intervals": [[lo, hi] for lo, hi, _ in iv],
                        "first_interval": ([iv[0][0], iv[0][1]] if iv else None),
                        "first_box": (list(iv[0][2]) if iv else None),
                        "s_contact": C.first_contact(case, m, o)})
    return out


def move_answer(cid, case):
    mvp = case["move"]
    fl, pl = lines(mvp["F"], mvp["band"])
    a = {"type": "move", "what": case["what"], "fail_line_mm": fl, "pass_line_mm": pl, "stroke_mm": [mvp["from"], mvp["to"]],
         "never": ["PASS"]}
    fam = case["family"]
    if fam == "rail":
        pe = pair_events(case)
        a["pairs"] = pe
        hits = [p for p in pe if p["first_interval"]]
        contacts = [p for p in pe if p["s_contact"] is not None]
        sc = min(p["s_contact"] for p in contacts)
        a["contact"] = {"s_contact_mm": sc, "pairs_at_contact": [p["pair"] for p in contacts if p["s_contact"] == sc],
                        "station_window_mm": [sc - 5e-7, sc + KEY_ENTRY_RES], "max_width_mm": KEY_ENTRY_RES,
                        "why": "first pose of true contact (edge/face approach at rate 1); the contact event's lower "
                               "end must not be after it, its witness station within resolution of it"}
        if hits:
            first = min(hits, key=lambda p: p["first_interval"][0])
            lo, hi = first["first_interval"]
            a["earliest"] = {"pair": first["pair"], "open_interval_mm": [lo, hi], "rib_box_local": first["first_box"],
                             "resolved_lower_end_at_most_mm": lo + KEY_PEN_RES,
                             "why": "the first positive-volume interval of the stroke over every pair; the earliest "
                                    "witnessed interpenetration must lie strictly inside it; no later feature may be "
                                    "reported first or earliest"}
            a["later_intervals"] = sorted([iv for p in hits for iv in p["intervals"] if iv[0] >= hi])
            if mvp["F"] - mvp["band"] - C.GUARD > 0:
                sl = min(x for x in (C.first_below(case, m, o, fl) for m in C.members(case) for o in mvp["obstacles"])
                         if x is not None)
                a.update(decision="FAIL", accept=["FAIL"],
                         first={"kind": "first_below_fail_line", "contains_mm": [sl], "max_width_mm": KEY_ENTRY_RES},
                         why="positive FAIL line: the first station below it is reached by a clear approach; the "
                             "first event is established there; contact and volume events are separate later poses")
            else:
                a.update(decision="FAIL", accept=["FAIL"], first=None,
                         unresolved_contains=[[first["pair"], (sc + lo) / 2.0]],
                         why="sliding contact (within resolution) precedes the first rib: the earliest resolved "
                             "interpenetration is witnessed inside the rib interval, but the first entry is not "
                             "established (the contact stretch before it is unresolved)")
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], first=None, earliest=None,
                     unresolved_contains=[[contacts[0]["pair"], (sc + 5.0 - C.T) / 2.0]],
                     never=["PASS", "FAIL"], reasons_any=["unresolved_contact", "incomplete"],
                     why="pure sliding touch: no interference exists; contact within resolution over the stretch: "
                         "never FAIL, never PASS; sub-resolution contact disclosed as unresolved")
    elif fam == "headon":
        a.update(decision="FAIL", accept=["FAIL"])
        if cid == "oblique":
            c = math.cos(math.radians(30.0))
            se = (5.0 - 0.04) / c
            a["first"] = {"kind": "first_interference", "contains_mm": [se, se + C.VCUT / c], "max_width_mm": KEY_ENTRY_RES,
                          "pair": ["a", "b"]}
            a["contact"] = {"s_contact_mm": se, "station_window_mm": [se - 5e-7 / c, se + KEY_ENTRY_RES],
                            "max_width_mm": KEY_ENTRY_RES}
            a["volume_model"] = {"kind": "oblique_slab", "s_entry": se, "rate": c, "area": 1.0}
        elif cid == "curved_headon":
            se, r = 9.0, 0.5
            # circular segment area of depth h times height 1 exceeds 1e-9 mm3 at h* (bisection on the exact formula)
            seg = lambda h: r * r * math.acos((r - h) / r) - (r - h) * math.sqrt(max(0.0, 2 * r * h - h * h))  # noqa: E731
            lo_, hi_ = 0.0, 1e-3
            for _ in range(200):
                mid = (lo_ + hi_) / 2
                lo_, hi_ = (mid, hi_) if seg(mid) <= C.VCUT else (lo_, mid)
            a["first"] = {"kind": "first_interference", "contains_mm": [se, se + hi_], "max_width_mm": KEY_ENTRY_RES,
                          "pair": ["a", "b"]}
            a["contact"] = {"s_contact_mm": se, "station_window_mm": [se - 5e-7, se + KEY_ENTRY_RES],
                            "max_width_mm": KEY_ENTRY_RES}
            a["volume_model"] = {"kind": "cylinder_segment", "s_entry": se, "r": r, "height": 1.0}
            a["cutoff_depth_mm"] = hi_
        else:
            xo = case["solids"]["b"][0][0]
            se = xo - 0.04
            a["first"] = {"kind": "first_interference", "contains_mm": [se, se + C.VCUT], "max_width_mm": KEY_ENTRY_RES,
                          "pair": ["a", "b"]}
            a["contact"] = {"s_contact_mm": se, "station_window_mm": [se - 5e-7, se + KEY_ENTRY_RES],
                            "max_width_mm": KEY_ENTRY_RES}
            a["volume_model"] = {"kind": "boxes"}
        a["why"] = ("head-on entry: every station before the contact is separated by a positive distance; the bracket "
                    "from the last station proven separated to the first resolved interpenetration contains the true "
                    "entry and the 1e-9 mm3 cutoff crossing: first entry established")
    elif fam == "curved_slide":
        a.update(decision="FAIL", accept=["FAIL", "UNDECIDED"], first=None,
                 earliest_if_fail={"pair": ["a", "b"], "open_interval_mm": [1.1, 1.912]},
                 unresolved_why_any=["sweep_unsupported"],
                 why="the moving solid has a cylindrical face that is not parallel to the motion: the swept-volume "
                     "exclusion is not supported, so contact stretches stay unresolved (completeness withheld); a "
                     "witnessed interpenetration (rib, pin centre 1.6..2.412) still FAILs; never PASS, never a first "
                     "entry")
    a["exit"] = EXIT[a["decision"]]
    a["accept_exit"] = sorted({EXIT[d] for d in a["accept"]})
    return a


def main(argv):
    out = Path(argv[1]).resolve()
    jp, mp = out / "answers16.json", out / "ANSWERS16.md"
    if jp.exists() or mp.exists():
        sys.exit("answer files exist: never overwritten (corrections go to a dated ERRATA16 file)")
    ans = {"schema": "motioncheck.analytic16-answers/1",
           "keys": {"dist_res_mm": KEY_DIST_RES, "pen_res_mm": KEY_PEN_RES, "dist_unc_mm": KEY_DIST_UNC,
                    "entry_res_mm": KEY_ENTRY_RES, "volume_cutoff_mm3": C.VCUT, "guard_mm": C.GUARD, "u_mm": C.U},
           "cases": {}, "budget_controls": {}}
    for cid, case in C.CASES.items():
        ans["cases"][cid] = static_answer(cid, case) if case["family"] == "static" else move_answer(cid, case)
    for bid, b in C.BUDGET_CONTROLS.items():
        ans["budget_controls"][bid] = {"case": b["case"], "budgets": b["budgets"], "status": "budget", "never": ["PASS"],
                                       "unresolved_nonempty": True, "first_established": False,
                                       "why": "an exhausted budget is reported with the unresolved remainder, never as "
                                              "clear and never as an established first entry"}
    jp.write_text(json.dumps(ans, indent=1, sort_keys=True) + "\n")
    L = ["# Phase 16 analytic answers (sealed before any run of the new implementation)", "",
         "Derived by derive16.py from the case table cases16.py by elementary geometry (box overlaps and gaps, "
         "circular segment area); no CAD kernel and no mccore code was run to obtain any value. The acceptance keys "
         "allow for the declared kernel resolution (measured beforehand on the pinned kernel, see "
         "lanes/motion/resolution) and nothing else.", "",
         f"Keys: distance resolution {KEY_DIST_RES} mm, penetration resolution {KEY_PEN_RES} mm, distance uncertainty "
         f"away from zero {KEY_DIST_UNC} mm, widest established first-entry bracket {KEY_ENTRY_RES} mm, volume cutoff "
         f"{C.VCUT} mm3 (the rule's), guard {C.GUARD}, u {C.U}.", "",
         "| case | what | decision (accepted) | key facts |", "|---|---|---|---|"]
    for cid, a in ans["cases"].items():
        facts = []
        if a["type"] == "static":
            facts.append(f"gap {a['gap_mm']!r}, FAIL line {a['fail_line_mm']:.9g}, PASS line {a['pass_line_mm']:.9g}")
        else:
            if a.get("earliest"):
                e = a["earliest"]
                facts.append(f"earliest {e['pair'][0]}/{e['pair'][1]} in ({e['open_interval_mm'][0]:.9g}, "
                             f"{e['open_interval_mm'][1]:.9g})")
            if a.get("first"):
                facts.append(f"first {a['first']['kind']} bracket must contain "
                             f"{', '.join(f'{x:.12g}' for x in a['first']['contains_mm'])}")
            elif a["decision"] == "FAIL":
                facts.append("first entry NOT established")
            if a.get("contact"):
                facts.append(f"contact at {a['contact']['s_contact_mm']:.9g}")
        facts.append(a["why"])
        L.append(f"| {cid} | {a['what']} | {a['decision']} ({', '.join(a['accept'])}) | {'; '.join(facts)} |")
    L += ["", "Budget controls (in-process probe with reduced budgets on the generated rail0 geometry): status budget, "
              "never PASS, unresolved intervals reported, no established first entry.", ""]
    mp.write_text("\n".join(L) + "\n")
    print(f"{len(ans['cases'])} cases, {len(ans['budget_controls'])} budget controls -> {out}")


if __name__ == "__main__":
    main(sys.argv)
