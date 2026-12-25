"""Mounting-hole alignment check: pairing, measurement and verdicts (SPEC.md sections 3-6)."""
from __future__ import annotations

import math
import time

import numpy as np
from ..step_loader import bbox, limits, load_steps

from . import advice
from . import geometry as G

VERSION = "0.1"
OVERLAP_VOL_EPS = 1e-4   # mm^3, SPEC 5


def _r(x, k=6):
    return None if x is None else round(float(x), k)


def _xyz(p):
    return [round(float(c), 5) for c in p]


def classify_max(x, limit, delta):
    """x must be <= limit."""
    if x <= limit - delta:
        return "clear"
    return "violation" if x > limit + delta else "indeterminate"


def classify_min(x, limit, delta):
    """x must be >= limit."""
    if x >= limit + delta:
        return "clear"
    return "violation" if x < limit - delta else "indeterminate"


def _select(asm, patterns, what):
    try:
        hit = asm.select(patterns, what=what)
    except SystemExit as e:          # the loader reports an unmatched selector this way
        raise SelectorError(str(e.code if e.code is not None else e)) from None
    except Exception as e:           # any future selector error type
        raise SelectorError(f"{type(e).__name__}: {e}") from None
    if not hit:
        raise SelectorError(f"{what} selector {patterns} matched no solid")
    return hit


class SelectorError(Exception):
    pass


def _bbox_hits(shape_a_limits, shape):
    a, b = shape_a_limits, limits(bbox(shape))
    return all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))


# ---------------------------------------------------------------- pairing

def _side_candidates(rule, groups, n_b, P, r_b):
    """Partner candidates for one side (u fixed). Returns (candidates, near_but_not_partner)."""
    cands, near = [], []
    for g in groups:
        th = G.angle_between_axes(n_b, g["dir"])
        if math.degrees(th) > rule.pair_angle_deg:
            continue
        e_seat = G.line_dist(P["P"], g["point"], g["dir"])
        if e_seat > rule.search_radius:
            continue
        u = P["u"]
        internal, pins, support = [], [], False
        for m in g["members"]:
            ts = sorted(float(np.dot(ep - P["P"], u)) for ep in m["end_pts"])
            lo, hi = ts
            if m["internal"]:
                if hi > 1e-6 and lo <= rule.search_depth:
                    internal.append((m, lo, hi))
                    support = True
            elif m["r"] < r_b:
                if hi > -1e-6 and lo < -1e-6:      # reaches the seating plane and enters the board
                    pins.append((m, lo, hi))
            elif hi > 1e-6 and lo <= rule.search_depth:
                support = True                     # boss wall continuing beyond the seat on this side
        entry = {"group": g, "e_seat": e_seat, "theta": th, "internal": internal, "pins": pins,
                 "support": support}
        (cands if internal or pins else near).append(entry)
    return cands, near


def _board_hole_frames(feat, side_sign):
    a, n = feat["point"], feat["dir"]
    E0, E1 = feat["end_pts"]
    u = side_sign * n
    P, Q = (E1, E0) if side_sign > 0 else (E0, E1)
    return {"u": u, "P": P, "Q": Q, "sign": side_sign}


def _measure(rule, hole, feat, cand, frames, board_leaf, mating_leaves):
    g = cand["group"]
    r_b = feat["r"]
    r_s = rule.screw_d / 2
    thk = feat["t"][1] - feat["t"][0]
    P, Q = frames["P"], frames["Q"]
    e_seat = G.line_dist(P, g["point"], g["dir"])
    e_back = G.line_dist(Q, g["point"], g["dir"])
    e = max(e_seat, e_back)
    theta = math.degrees(cand["theta"])
    has_hole = bool(cand["internal"])
    r_m = min(m["r"] for m, _, _ in cand["internal"]) if has_hole else None
    r_p = max((m["r"] for m, _, _ in cand["pins"]), default=0.0)
    passing = max(r_s if has_hole else 0.0, r_p)
    c = r_b - passing - e
    if not has_hole:
        fit = "pin"
    elif r_p > 0:
        fit = "pin+hole"
    else:
        fit = "pilot" if r_m < r_s else "clearance"
    float_bound = None
    if has_hole and r_m >= r_s and r_p == 0:
        a, b = r_b - r_s, r_m - r_s
        float_bound = min(a, b, (a + b - e) / 2)
    engagement_depth = None
    if has_hole:
        ctrl = [(lo, hi) for m, lo, hi in cand["internal"] if abs(m["r"] - r_m) <= G.R_TOL]
        engagement_depth = max(hi - max(lo, 0.0) for lo, hi in ctrl)
    foot = g["point"] + float(np.dot(P - g["point"], g["dir"])) * g["dir"]
    foot_far = g["point"] + float(np.dot(Q - g["point"], g["dir"])) * g["dir"]

    # seating (SPEC 4): only mating solids whose box reaches the probe cylinder
    R = r_b + rule.seat_annulus
    t_from, t_to = -(thk + 1.0), rule.search_depth
    ends = [P + t_from * frames["u"], P + t_to * frames["u"]]
    lo3 = np.minimum(*ends) - R
    hi3 = np.maximum(*ends) + R
    region = tuple(lo3) + tuple(hi3)
    near = [lf.shape for lf in mating_leaves if _bbox_hits(region, lf.shape)]
    seat = G.seating(board_leaf.shape, near, P, frames["u"], r_b, rule.seat_annulus, thk,
                     rule.search_depth)

    d, ad = rule.band, rule.angle_band_deg
    tests = {
        "angle": classify_max(theta, rule.max_angle_deg, ad),
        "offset": classify_max(e, rule.max_offset, d),
        "clearance": classify_min(c, rule.min_clearance, d),
    }
    reasons = []
    if seat["gap_mm"] is None:
        tests["seating_gap"] = "indeterminate"
        tests["seating_interference"] = "indeterminate"
        reasons.append("no_seat_found")
    else:
        gp, gl = seat["gap_mm"], seat["gap_lower_bound_mm"]
        if gp <= rule.max_gap - d:
            tests["seating_gap"] = "clear"
        elif gl is not None and gl > rule.max_gap + d:
            tests["seating_gap"] = "violation"
        else:
            tests["seating_gap"] = "indeterminate"
        ov = seat["overlap_volume_mm3"] or 0.0
        tests["seating_interference"] = "violation" if (gp < -d or ov > OVERLAP_VOL_EPS) else "clear"
    hole.update({
        "partner": {
            "parts": sorted({m["part"] for m in g["members"]}),
            "axis_point_at_seat_xyz": _xyz(foot), "axis": _xyz(g["dir"]),
            "internal_radii": sorted({_r(m["r"]) for m, _, _ in cand["internal"]}),
            "pin_radii": sorted({_r(m["r"]) for m, _, _ in cand["pins"]}),
            "other_coaxial_radii": sorted({_r(m["r"]) for m in g["members"]
                                           if all(m is not x for x, _, _ in cand["internal"] + cand["pins"])}),
            "r_m": _r(r_m), "r_p": _r(r_p), "fit": fit,
            "radial_engagement_mm": _r(r_s - r_m) if fit == "pilot" else None,
            "engagement_depth_mm": _r(engagement_depth),
        },
        "angle_deg": _r(theta), "offset_mm": _r(e), "offset_seat_mm": _r(e_seat),
        "offset_vector_seat_xyz": _xyz(foot - P),       # partner axis minus board-hole axis, at the seat
        "offset_far_face_mm": _r(e_back),
        "offset_vector_far_xyz": _xyz(foot_far - Q),    # the same at the far face (phase 3 tolerances)
        "clearance_mm": _r(c),
        "clearance_formula": f"c = r_b - max({'r_s' if has_hole else ''}{', ' if has_hole and r_p else ''}{'r_p' if r_p else ''}) - e"
                             f" = {_r(r_b)} - {_r(passing)} - {_r(e)}",
        "float_bound_mm": _r(float_bound),
        "seating": {k: (_r(v) if isinstance(v, float) else v) for k, v in seat.items()},
        "tests": tests,
    })
    return reasons


def _status(tests, reasons):
    if any(v == "violation" for v in tests.values()):
        return "FAIL", [f"{k}_violation" for k, v in tests.items() if v == "violation"]
    ind = [k for k, v in tests.items() if v == "indeterminate"]
    if reasons or ind:
        skip = {"seating_gap", "seating_interference"} if "no_seat_found" in reasons else set()
        return "INCONCLUSIVE", reasons + [f"near_threshold:{k}" for k in ind if k not in skip]
    return "PASS", []


# ---------------------------------------------------------------- main entry

def run_rule(rule, progress=lambda m: None, asm=None):
    """`asm` reuses an already loaded scene (a phase-3 project loads its inputs once)."""
    t0 = time.time()
    res = {"tool": "holecheck", "version": VERSION,
           "rule": {"path": rule.path, "sha256": rule.sha256, "name": rule.name},
           "parameters": {
               "screw_diameter_mm": rule.screw_d, "r_s": rule.screw_d / 2,
               "hole_diameter_range_mm": list(rule.hole_range), "expected_holes": rule.expected_holes,
               "search_radius_mm": rule.search_radius, "search_depth_mm": rule.search_depth,
               "pair_angle_deg": rule.pair_angle_deg, "side": rule.side,
               "min_radial_clearance_mm": rule.min_clearance, "max_offset_mm": rule.max_offset,
               "max_angle_deg": rule.max_angle_deg, "max_seating_gap_mm": rule.max_gap,
               "band_mm": rule.band, "angle_band_deg": rule.angle_band_deg,
               "seat_annulus_mm": rule.seat_annulus},
           "assembly": None, "holes": [], "ignored_openings": [], "unpaired_mating_axes": None}

    def finish(verdict, reasons, counts):
        res.update(verdict=verdict, reasons=sorted(set(reasons)), seconds=round(time.time() - t0, 2))
        res["summary"] = advice.summarize(res, rule, counts)   # actionable block (see advice.py)
        return res

    try:
        asm = asm if asm is not None else load_steps(rule.assembly)
    except (Exception, SystemExit) as e:
        return finish("INCONCLUSIVE", ["evaluation_failure"], f"STEP load failed: {e}")
    res["assembly"] = {"source": asm.source, "sha256": asm.sha256, "load_check": asm.load_check}
    try:
        boards = _select(asm, rule.board, "board")
        mating = _select(asm, rule.mating, "mating")
    except SelectorError as e:
        res["selector_error"] = str(e)
        return finish("INCONCLUSIVE", ["evaluation_failure", "selector_error"], f"selector error: {e}")
    shared = sorted({b.path for b in boards} & {m.path for m in mating})
    if shared:
        res["selector_error"] = f"board and mating selections share solid(s) {shared}"
        return finish("INCONCLUSIVE", ["evaluation_failure", "selector_error"], res["selector_error"])
    res["board_parts"] = [b.path for b in boards]
    res["mating_parts"] = [m.path for m in mating]
    progress(f"board {res['board_parts']}; mating {len(mating)} solid(s)")

    # mating features (SPEC 2.3)
    mfeats = []
    for lf in mating:
        mfeats.extend(G.cylinder_features(lf.shape, lf.path))
    groups = G.group_coaxial([f for f in mfeats if f["full"]])
    partial = [f for f in mfeats if not f["full"]]

    # board candidates (SPEC 2.2)
    cands = []
    for lf in boards:
        try:
            n, openings = G.board_openings(lf.shape)
            bfeats = [f for f in G.cylinder_features(lf.shape, lf.path) if f["internal"] and f["full"]]
        except Exception as e:
            res["board_error"] = f"{lf.path}: {e}"
            return finish("INCONCLUSIVE", ["evaluation_failure"], res["board_error"])
        for op in openings:
            if rule.hole_range[0] - 1e-9 <= op["size"] <= rule.hole_range[1] + 1e-9:
                cands.append((lf, n, op, bfeats))
            else:
                res["ignored_openings"].append({"board_part": lf.path, "shape": op["shape"],
                                                "size_mm": _r(op["size"]),
                                                "center_xyz": _xyz(op["openings"][0])})
    cands.sort(key=lambda c: tuple(round(float(x), 3) for x in c[2]["center"]))

    used_groups = set()
    holes = []
    for k, (lf, n, op, bfeats) in enumerate(cands, 1):
        hole = {"id": f"H{k}", "board_part": lf.path, "shape": op["shape"], "size_mm": _r(op["size"]),
                "opening_centers_xyz": [_xyz(c) for c in op["openings"]]}
        holes.append(hole)
        reasons = []
        try:
            if op["shape"] != "round":
                hole.update(status="INCONCLUSIVE", reasons=["unsupported_hole_shape"], tests={})
                if op["shape"] == "slot":
                    hole["slot_length_mm"] = _r(op["length"])
                continue
            feat = next((f for f in bfeats if abs(f["r"] - op["r"]) <= G.COAX_TOL
                         and G.line_dist(op["center"], f["point"], f["dir"]) <= G.COAX_TOL), None)
            if feat is None:
                hole.update(status="INCONCLUSIVE", reasons=["non_cylindrical_wall"], tests={})
                continue
            hole["board_hole"] = {"axis": _xyz(feat["dir"]), "radius": _r(feat["r"]),
                                  "span_end_xyz": [_xyz(p) for p in feat["end_pts"]],
                                  "thickness_mm": _r(feat["t"][1] - feat["t"][0])}
            hole["_feat"] = feat
            signs = [1.0, -1.0]
            if rule.side is not None:
                s = float(np.dot(feat["dir"], rule.side))
                signs = [1.0 if s >= 0 else -1.0]
            found, nearby = [], []
            for s in signs:
                fr = _board_hole_frames(feat, s)
                c_s, near_s = _side_candidates(rule, groups, feat["dir"], fr, feat["r"])
                found += [(s, fr, c) for c in c_s]
                nearby += [c for c in near_s if all(c["group"] is not x["group"] for x in nearby)]
            # A pin (or a modelled screw shank) through the board qualifies on both sides. For the
            # same mating axis keep the side with an internal hole beyond the seat; failing that,
            # the side with a boss wall beyond the seat. Unresolved stays ambiguous.
            for gid in {id(c["group"]) for _, _, c in found}:
                same = [f for f in found if id(f[2]["group"]) == gid]
                if len(same) != 2:
                    continue
                for key in (lambda c: bool(c["internal"]), lambda c: c["support"]):
                    flags = [key(f[2]) for f in same]
                    if flags.count(True) == 1:
                        found.remove(same[flags.index(False)])
                        break
            hole["candidates"] = [{"side": "+axis" if s > 0 else "-axis",
                                   "axis_point_xyz": _xyz(c["group"]["point"]),
                                   "offset_at_seat_mm": _r(c["e_seat"]),
                                   "parts": sorted({m["part"] for m in c["group"]["members"]})}
                                  for s, fr, c in found]
            if not found:
                fr = _board_hole_frames(feat, signs[0])
                hole["nearby_partial_cylinders"] = [
                    {"part": f["part"], "r": _r(f["r"]), "internal": f["internal"],
                     "angular_span_deg": _r(math.degrees(f["uspan"]), 3)}
                    for f in partial if G.line_dist(fr["P"], f["point"], f["dir"]) <= rule.search_radius
                    or G.line_dist(fr["Q"], f["point"], f["dir"]) <= rule.search_radius]
                hole["nearby_axes_without_hole_or_pin"] = [
                    {"axis_point_xyz": _xyz(c["group"]["point"]),
                     "radii": sorted({_r(m["r"]) for m in c["group"]["members"]})} for c in nearby]
                hole.update(status="INCONCLUSIVE", reasons=["unpaired"], tests={})
                continue
            if len(found) > 1:
                hole.update(status="INCONCLUSIVE", reasons=["ambiguous"], tests={})
                continue
            s, fr, cand = found[0]
            used_groups.add(id(cand["group"]))
            hole["side"] = "+axis" if s > 0 else "-axis"
            hole["center_seat_xyz"] = _xyz(fr["P"])
            hole["board_hole"]["center_seat_xyz"] = _xyz(fr["P"])
            hole["_sign_dir"] = fr["u"]
            reasons = _measure(rule, hole, feat, cand, fr, lf, mating)
            st, rs = _status(hole["tests"], reasons)
            hole.update(status=st, reasons=rs)
        except Exception as e:  # kernel or geometry failure on this hole
            hole.update(status="INCONCLUSIVE", reasons=["evaluation_failure"], error=f"{type(e).__name__}: {e}",
                        tests=hole.get("tests", {}))

    # report a seat-side centre for holes that were not measured, using the side the paired holes use
    sides = [h["_sign_dir"] for h in holes if "_sign_dir" in h]
    ref_u = np.array(rule.side) if rule.side is not None else (sides[0] if sides else None)
    for h in holes:
        if "center_seat_xyz" in h or ref_u is None:
            continue
        if "_feat" in h:
            ends = h["_feat"]["end_pts"]
            h["center_seat_xyz"] = _xyz(max(ends, key=lambda p: float(np.dot(p, ref_u))))
        else:
            h["center_seat_xyz"] = max(h["opening_centers_xyz"], key=lambda p: float(np.dot(p, ref_u)))
    # names: the mount label from nearby solid names (e.g. H3), else "hole at (x, y)"
    advice.name_holes(holes, asm, res["board_parts"], rule)
    for h in holes:
        h.pop("_feat", None)
        h.pop("_sign_dir", None)
    res["holes"] = holes
    res["unpaired_mating_axes"] = [
        {"axis_point_xyz": _xyz(g["point"]), "axis": _xyz(g["dir"]),
         "internal_radii": sorted({_r(m["r"]) for m in g["members"] if m["internal"]}),
         "parts": sorted({m["part"] for m in g["members"]})}
        for g in groups if id(g) not in used_groups and any(m["internal"] for m in g["members"])]

    # verdict (SPEC 6)
    reasons = []
    if not asm.load_check.get("ok", False):
        reasons.append("evaluation_failure")
    if not holes:
        reasons.append("no_holes_found")
    if rule.expected_holes is not None and len(holes) != rule.expected_holes:
        reasons.append("hole_count_mismatch")
    for h in holes:
        if h["status"] == "INCONCLUSIVE":
            reasons += [r.split(":")[0] for r in h["reasons"]]
    failed = [h["id"] for h in holes if h["status"] == "FAIL"]
    counts = {s: sum(h["status"] == s for h in holes) for s in ("PASS", "FAIL", "INCONCLUSIVE")}
    summary = f"{len(holes)} candidate hole(s): {counts}"
    if failed and asm.load_check.get("ok", False):
        return finish("FAIL", [f"{h['id']}:{r}" for h in holes if h["id"] in failed for r in h["reasons"]],
                      summary + f"; FAIL witness {failed}")
    if failed:
        reasons.append("fail_witness_unreliable_placement")
    if reasons:
        return finish("INCONCLUSIVE", reasons, summary)
    return finish("PASS", [], summary)
