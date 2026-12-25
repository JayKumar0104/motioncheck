"""Derive the sealed rc2 addendum answers from cases16_rc2.py by elementary geometry (no CAD kernel, no mccore).
usage: python3 derive16_rc2.py OUT_DIR   (refuses existing answer files)

Keys (in addition to the rc1 keys of answers16.json, same meaning):
  no_interference         no interference event, no volume event, no first or earliest interference; a decision other
                          than FAIL never recommends removing an overlap (C1: never invent material)
  contact                 the contact event (first pose within the distance resolution of contact) is established, its
                          lower end is at or before the last pose that is definitely outside the resolution, i.e. at
                          or before the true distance KEY_CONTACT_OUT = DIST_RES + DIST_NEAR_UNC = 4e-7 mm is reached
                          (C3a: no reading within the resolution can precede it), its witness at or after the pose of
                          true distance 4e-7 and it is no wider than 1e-5 mm
  text                    generic display keys for every move (C3b, C3c): every printed bracket contains the JSON
                          bracket (rounded outward); every printed witness station reads back as the JSON station; an
                          event that is not established is never worded as "first ..." (only witnessed language)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16 as C  # noqa: E402
import cases16_rc2 as C2  # noqa: E402
import derive16 as D  # noqa: E402

KEY_CONTACT_OUT = 4e-7
EXIT = D.EXIT


def comb_volume(g, zfrac=1.0):
    return 4.0 * max(-g, 0.0) * 0.9 * zfrac


def answer(cid, case):
    fam = case["family"]
    text = {"brackets_outward": True, "witness_as_recorded": True, "witnessed_language": True}
    if fam in ("comb_static", "flush"):
        g = case["dims"]["g"]
        a = {"type": "static", "what": case["what"], "gap_mm": g}
        if fam == "flush":
            a.update(decision="FAIL", accept=["FAIL", "UNDECIDED"], undecided_reasons_any=["interpenetration_unresolved"],
                     true_common_volume_mm3=1.8,
                     why="genuine 1.8 mm3 overlap (2 x 3 x 0.3) whose far faces lie 3.65e-7 apart, where the kernel's "
                         "Boolean was measured to return 0: FAIL is the truth; UNDECIDED only with the stated reason")
        elif g < 0:
            a.update(decision="FAIL", accept=["FAIL"], true_common_volume_mm3=comb_volume(g), volume_rel_tol=5e-3,
                     why="genuine interpenetration 0.01 deep at four fingers: 4 x 0.01 x 0.9 x 1 = 0.036 mm3")
        elif g >= 0.011011:
            a.update(decision="PASS", accept=["PASS"], measured_within_mm=[g - D.KEY_DIST_UNC, g + D.KEY_DIST_UNC],
                     no_interference=True, why="0.05 mm separation >= the PASS line 0.01101")
        else:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], no_interference=True,
                     reasons_any=["contact_within_resolution", "interpenetration_unresolved", "measured_inside_band"],
                     why="no overlap (gap %g); the FAIL line is negative and the distance is below the PASS line: "
                         "UNDECIDED; no volume may be claimed (a translated copy enters the four fingers at once)" % g)
        a["exit"] = EXIT[a["decision"]]
        a["accept_exit"] = sorted({EXIT[x] for x in a["accept"]})
        return a
    if cid in ("slice0", "slice0_r3"):
        a = D.static_answer(cid, case)
        a["lower_bound_never_above_mm3"] = 3e-7
        return a
    m = case["move"]
    fl, pl = D.lines(m["F"], m["band"])
    a = {"type": "move", "what": case["what"], "fail_line_mm": fl, "pass_line_mm": pl, "never": ["PASS"], "text": text}
    if fam == "comb_move":
        g, d = case["dims"]["g"], m["dir"]
        if d[2] > 0.5:                          # +Z: the configuration in x, y is kept, z-overlap 1 - s
            if g < 0:
                a.update(decision="FAIL", accept=["FAIL"],
                         first={"kind": "first_interference", "contains_mm": [0.0], "max_width_mm": D.KEY_ENTRY_RES,
                                "pair": ["a", "b"]},
                         why="interpenetrating from the start of the stroke (0.036 mm3 at s = 0)")
            elif g >= 0.011011:
                a.update(decision="PASS", accept=["PASS"], never=[], no_interference=True,
                         why="0.05 mm separation kept along the stroke")
            else:
                a.update(decision="UNDECIDED", accept=["UNDECIDED"], never=["PASS", "FAIL"], no_interference=True,
                         first=None, why="gap %g kept along the stroke, never an overlap: never FAIL, no first or "
                                         "earliest interference" % g)
        elif d[0] < -0.5:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], never=["PASS", "FAIL"], no_interference=True, first=None,
                     why="pulled out of face contact: separation grows, the other side keeps >= 0.3 mm")
        else:
            # pushed +X from face contact: overlap 4 x s x 0.9 for s in (0, 0.3); the 1e-9 cutoff at s = 1e-9 / 3.6
            a.update(decision="FAIL", accept=["FAIL"],
                     first={"kind": "first_interference", "contains_mm": [0.0, 1e-9 / 3.6], "max_width_mm": D.KEY_ENTRY_RES,
                            "pair": ["a", "b"]},
                     why="face contact at s = 0, interpenetration 4 x s x 0.9 for s > 0: first entry at 0+")
    elif fam == "block":
        bx, d, F = case["solids"]["b"][0], m["dir"], m["F"]
        rate = d[0]
        gap0 = (bx[0] - 1.0)                     # x gap at s = 0 (b's near face minus a's far face)
        s_contact = gap0 / rate
        s_star = (gap0 - fl) / rate              # distance along x below the FAIL line
        s_out = (gap0 - KEY_CONTACT_OUT) / rate
        if m["from"] > s_contact - KEY_CONTACT_OUT / rate:
            # starts within 4e-7 of contact: the contact event is at the start
            a["contact"] = {"at_start": True, "s0": m["from"]}
            a["first"] = {"kind": "first_below_fail_line", "contains_mm": [m["from"]], "max_width_mm": D.KEY_ENTRY_RES}
        else:
            a["contact"] = {"s_contact_mm": s_contact, "lower_end_at_most_mm": s_out,
                            "witness_at_least_mm": s_out, "witness_at_most_mm": s_contact + D.KEY_ENTRY_RES,
                            "max_width_mm": D.KEY_ENTRY_RES}
            a["first"] = {"kind": "first_below_fail_line", "contains_mm": [s_star], "max_width_mm": D.KEY_ENTRY_RES}
        if cid == "precontact":
            a["contact"]["astra_station_mm"] = 2.99999985
        if cid == "block":
            a["contact"]["must_cover_mm"] = 2.99999985    # review: reading 1.5e-7 there, within resolution
        a.update(decision="FAIL", accept=["FAIL"], why="distance along x 3 - s (rate %.4f) definitely below the FAIL "
                                                      "line %.9g after s* = %.12g; contact at %.12g" % (rate, fl, s_star,
                                                                                                      s_contact))
        if cid == "block_edge":
            a["no_interference"] = True
            a["why"] += "; coplanar faces y = 1: touch only, never an overlap"
    elif fam == "pad":
        feats = case["dims"]["features"]
        if cid == "lift":
            a.update(decision="PASS", accept=["PASS"], never=[], no_interference=True,
                     why="pad 1 mm above the rail, 0.9 mm above the feature")
        elif not feats:
            a.update(decision="UNDECIDED", accept=["UNDECIDED"], never=["PASS", "FAIL"], no_interference=True, first=None,
                     unresolved_contains=[[["a", "b"], 4.5]],
                     why="sliding touch on a flat rail: never FAIL; sub-resolution contact disclosed")
        else:
            x = feats[0]
            lo, hi = x - 0.04, x + 0.04
            a.update(decision="FAIL", accept=["FAIL"], first=None,
                     earliest={"pair": ["a", "b"], "open_interval_mm": [lo, hi], "rib_box_local": [x, 0.0, 0.0, x + 0.04, 1.0, 0.1],
                               "resolved_lower_end_at_most_mm": lo + D.KEY_PEN_RES},
                     unresolved_contains=[[["a", "b"], lo / 2.0]],
                     why="sliding contact from s = 0, the raised feature overlaps for s in (%.4f, %.4f): earliest "
                         "witnessed there, first entry not established" % (lo, hi))
    a["exit"] = EXIT[a["decision"]]
    a["accept_exit"] = sorted({EXIT[x] for x in a["accept"]})
    return a


def main(argv):
    out = Path(argv[1]).resolve()
    jp, mp = out / "answers16_rc2.json", out / "ANSWERS16_RC2.md"
    if jp.exists() or mp.exists():
        sys.exit("answer files exist: never overwritten")
    ans = {"schema": "motioncheck.analytic16-answers/1-rc2",
           "keys": {"contact_out_mm": KEY_CONTACT_OUT, "dist_res_mm": D.KEY_DIST_RES, "pen_res_mm": D.KEY_PEN_RES,
                    "dist_unc_mm": D.KEY_DIST_UNC, "entry_res_mm": D.KEY_ENTRY_RES, "volume_cutoff_mm3": C.VCUT},
           "cases": {cid: answer(cid, case) for cid, case in C2.CASES.items()}}
    jp.write_text(json.dumps(ans, indent=1, sort_keys=True) + "\n")
    L = ["# Phase 16 rc2 addendum answers (sealed before any run of the rc2 implementation)", "",
         "Derived by derive16_rc2.py from cases16_rc2.py by elementary geometry; no kernel and no mccore was run. Keys as "
         "in ANSWERS16.md plus: no_interference (C1), contact onset at or before the 4e-7 mm pose (C3a), display keys "
         "(C3b, C3c) applied to every move.", "", "| case | what | decision (accepted) | why |", "|---|---|---|---|"]
    for cid, a in ans["cases"].items():
        L.append(f"| {cid} | {a['what']} | {a['decision']} ({', '.join(a['accept'])}) | {a['why']} |")
    mp.write_text("\n".join(L) + "\n")
    print(f"{len(ans['cases'])} cases -> {out}")


if __name__ == "__main__":
    main(sys.argv)
