"""Narrow phase: exact pair analysis shared by interference, clearance, contact, near-coincident and connectivity
checks (SPEC section 3, first paragraph).

For a candidate pair (boxes within the query radius R) the boundary distance is measured exactly on the faces that
can be within R of the other solid (face box against solid box). That subset distance equals the full boundary
distance whenever the latter is <= R (a closest point lies on a face whose box is within R of the other solid's box)
and is never smaller. A solid wholly inside another has no boundary contact, so overlapping boxes are also checked by
point classification. At or below the effective contact tolerance an exact Boolean decides touching versus
interfering. Any failed query leaves the pair `unresolved` (SPEC A5).
"""
from __future__ import annotations

import math

import numpy as np

from . import occ
from .progress import Cancelled
from .spatial import candidate_pairs


class Pair:
    __slots__ = ("i", "j", "box_gap", "status", "distance", "p_i", "p_j", "sup_i", "sup_j", "eff_tol", "volume",
                 "common", "contained", "error", "planar", "coaxial", "contact_kind", "near_faces", "n_faces",
                 "proof", "kernel_note", "frame")

    def __init__(self, i, j, box_gap):
        self.i, self.j, self.box_gap = i, j, box_gap
        self.status = None            # far | near | touching | interfering | unresolved
        self.distance = None
        self.p_i = self.p_j = None
        self.sup_i = self.sup_j = None  # face indices supporting the closest points
        self.eff_tol = None
        self.volume = None
        self.common = None
        self.contained = None         # "i_in_j" | "j_in_i" | None
        self.error = None
        self.planar = []              # planar face pairs within the near band (contact, gap or overlap)
        self.coaxial = []             # coaxial convex/concave cylinder pairs
        self.contact_kind = None      # planar | cylindrical | edge_or_point (touching pairs)
        self.near_faces = None
        self.n_faces = (0, 0)
        self.proof = None             # exact point witness when the Boolean failed (volume not measured)
        self.kernel_note = None       # how an aligned-frame recheck decided the volume, when it did
        self.frame = None             # (origin, axis, x) of that recheck, for the witness and replay

    def other(self, k):
        return self.j if k == self.i else self.i


def _cull(s, other_box, radius):
    if not len(s.faces):
        return []
    fb = s.face_boxes
    d = np.maximum(0.0, np.maximum(fb[:, :3] - other_box[3:], other_box[:3] - fb[:, 3:]))
    g = np.sqrt(np.sum(d * d, axis=1))
    return [int(k) for k in np.nonzero(g <= radius)[0]]       # 0-based face positions


def _probe_points(s, face_positions, limit=24):
    """Points on the solid's boundary near the other solid: the vertices of its nearby faces (exact B-rep points). A
    boundary point strictly inside the other solid proves a positive common volume."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    out, seen = [], set()
    for k in face_positions[:40]:
        e = TopExp_Explorer(s.faces[k], TopAbs_VERTEX)
        while e.More():
            p = BRep_Tool.Pnt_s(occ._vertex(e.Current()))
            key = (round(p.X(), 6), round(p.Y(), 6), round(p.Z(), 6))
            if key not in seen:
                seen.add(key)
                out.append(key)
            e.Next()
            if len(out) >= limit:
                return out
    return out


def contact_frame(si, sj, sup_i, sup_j, p):
    """An axis of the geometry at a contact, in which a Boolean at or below the tolerance is rechecked
    (occ.common_decided): the axis of a cylinder face supporting the closest points (origin: the contact point's
    projection on it), else, when another curved face is at the contact, the principal axes of the smaller solid.
    None when every supporting face is planar: no recheck."""
    curved = False
    p = np.asarray(p if p is not None else si.centroid, dtype=float)
    for s, sup in ((si, sup_i), (sj, sup_j)):
        for k in sup or ():
            g = s.fgeom[k - 1]
            if g.kind == "cylinder" and g.d is not None:
                return (g.o + float(np.dot(p - g.o, g.d)) * g.d, g.d, None)
            if g.kind != "plane":
                curved = True
    if not curved:
        return None
    small = si if abs(si.volume or 0.0) <= abs(sj.volume or 0.0) else sj
    if small.axes is None or small.centroid is None:
        return None
    return (np.asarray(small.centroid, dtype=float), np.asarray(small.axes[0], dtype=float),
            np.asarray(small.axes[1], dtype=float))


def analyze_pair(inv, i, j, box_gap, radius, profile, band):
    si, sj = inv.solids[i], inv.solids[j]
    pr = Pair(i, j, box_gap)
    tol = max(profile["contact_tol_mm"], (si.tolerance or 0.0) + (sj.tolerance or 0.0))
    pr.eff_tol = tol
    fi = _cull(si, sj.box, radius)
    fj = _cull(sj, si.box, radius)
    pr.n_faces = (len(fi), len(fj))
    pr.near_faces = (fi, fj)
    d = math.inf
    if fi and fj:
        res = occ.distance(occ.compound([si.faces[k] for k in fi]), occ.compound([sj.faces[k] for k in fj]),
                           all_solutions=True)
        if res is None:
            pr.status, pr.error = "unresolved", "exact distance query failed"
            return pr
        d = res.value
        pr.p_i, pr.p_j = res.p1, res.p2
        si_faces, sj_faces = set(), set()
        for k1, sh1, k2, sh2, _q1, _q2 in res.supports[:8]:
            si_faces.update(si.findex.faces_of_support(k1, sh1))
            sj_faces.update(sj.findex.faces_of_support(k2, sh2))
        pr.sup_i, pr.sup_j = sorted(si_faces), sorted(sj_faces)
    pr.distance = d
    overlap_boxes = occ.boxes_overlap(si.box, sj.box)
    if d > tol and overlap_boxes:
        # containment without boundary contact
        for a, b, tag in ((si, sj, "i_in_j"), (sj, si, "j_in_i")):
            p = occ.a_point(a.shape)
            if p is None:
                continue
            c = occ.classify(b.shape, p)
            if c == "unknown":
                pr.status, pr.error = "unresolved", (
                    f"point classification of {a.key} in {b.key} failed" if occ.trusted(b.shape) else
                    f"{b.key} is an open shell or inside-out, so whether {a.key} lies inside it cannot be decided")
                return pr
            if c == "in":
                pr.contained = tag
                break
    if d <= tol or pr.contained:
        frame = contact_frame(si, sj, pr.sup_i, pr.sup_j, pr.p_i) if not pr.contained else None
        shp, vol, note = occ.common_decided(si.shape, sj.shape, profile["volume_tol_mm3"], frame,
                                            label=f"pair {si.key} / {sj.key}")
        pr.kernel_note = note
        if vol is None:
            pr.status, pr.error = "unresolved", (note or "Boolean common failed, or independent recomputations of "
                                                         "the common volume disagreed")
            return pr
        if note:
            pr.frame = [[float(x) for x in frame[0]], [float(x) for x in frame[1]],
                        None if frame[2] is None else [float(x) for x in frame[2]]]
        pr.volume = vol
        if vol > profile["volume_tol_mm3"]:
            pr.status, pr.common = "interfering", shp
            if pr.distance == math.inf:
                pr.distance = 0.0
        else:
            if pr.contained:
                # classified inside but no common volume: inconsistent kernel answers
                pr.status, pr.error = "unresolved", "point classification says contained, Boolean says no volume"
                return pr
            # boundary vertices strictly inside the other solid show an overlap, but a point proves no volume above
            # the tolerance (a corner can poke in by 0.02 mm with a negligible volume): recorded, never a verdict
            deep = occ.points_inside(_probe_points(si, fi), sj.shape) + \
                occ.points_inside(_probe_points(sj, fj), si.shape)
            if deep and vol <= 1e-9:
                # a boundary vertex strictly inside the other solid means a positive common volume: a zero from every
                # Boolean is contradicted, and the volume is unknown (withheld, never read as zero)
                occ.STATS["unresolved"] += 1
                pr.status, pr.error = "unresolved", (f"every Boolean returned zero, but the boundary vertex "
                                                     f"{[round(float(x), 4) for x in deep[0]]} lies strictly inside the "
                                                     "other solid: the common volume is withheld")
                return pr
            if deep:
                pr.proof = {"note": f"{len(deep)} boundary vertex(es) lie strictly inside the other solid; the Boolean "
                                    f"volume {vol:.3g} mm^3 is at or below the {profile['volume_tol_mm3']:g} mm^3 "
                                    "tolerance, so the pair is classed as touching", "point_mm": list(deep[0])}
            pr.status = "touching"
    elif d <= radius:
        pr.status = "near"
    else:
        pr.status = "far"
    if pr.status in ("touching", "interfering") or (pr.status == "near" and d <= max(band, radius)):
        _face_pairs(inv, pr, fi, fj, band, profile)
    if pr.status == "touching":
        pr.contact_kind = ("planar" if any(abs(p["gap"]) <= tol and p["area"] > 0 for p in pr.planar) else
                           "cylindrical" if any(abs(c["gap"]) <= tol and c["overlap"] > 0 for c in pr.coaxial) else
                           "edge_or_point")
    return pr


def _face_pairs(inv, pr, fi, fj, band, profile):
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    gi = [si.fgeom[k] for k in fi]
    gj = [sj.fgeom[k] for k in fj]
    cos_par = math.cos(math.radians(profile["parallel_tol_deg"]))
    gmax = max(band, pr.eff_tol)
    pl_j = [g for g in gj if g.kind == "plane"]
    if pl_j:
        bj = np.array([g.box for g in pl_j])
        for ga in gi:
            if ga.kind != "plane":
                continue
            d = np.maximum(0.0, np.maximum(bj[:, :3] - ga.box[3:], ga.box[:3] - bj[:, 3:]))
            close = np.sqrt(np.sum(d * d, axis=1)) <= gmax + pr.eff_tol
            for gb, ok in zip(pl_j, close):
                if not ok or float(np.dot(ga.n, gb.n)) > -cos_par:
                    continue
                gap = (-gb.off) - ga.off           # along ga.n (outward from i): > 0 gap, < 0 overlap
                if abs(gap) > gmax:
                    continue
                moved = occ.translated(gb.face, ga.n, -gap)
                shp, _ = occ.common(ga.face, moved)
                a, pt = occ.area_and_centre(shp) if shp is not None else (None, None)
                if a is None:
                    pr.planar.append({"fi": ga.idx, "fj": gb.idx, "n": [float(x) for x in ga.n], "gap": gap,
                                      "area": None, "point": None, "error": "face Boolean failed"})
                    continue
                if a <= 1e-9:
                    continue
                pr.planar.append({"fi": ga.idx, "fj": gb.idx, "n": [float(x) for x in ga.n], "gap": gap,
                                  "area": a, "point": pt})
    cy_i = [g for g in gi if g.kind == "cylinder"]
    cy_j = [g for g in gj if g.kind == "cylinder"]
    if cy_i and cy_j:
        tol_mm = profile["coaxial_tol_mm"]
        cos_ax = math.cos(math.radians(profile["coaxial_tol_deg"]))
        for ga in cy_i:
            for gb in cy_j:
                if ga.convex == gb.convex:
                    continue
                c = abs(float(np.dot(ga.d, gb.d)))
                if c < cos_ax:
                    continue
                w = gb.o - ga.o
                off = float(np.linalg.norm(w - float(np.dot(w, ga.d)) * ga.d))
                if off > tol_mm:
                    continue
                cv, cc = (ga, gb) if ga.convex else (gb, ga)
                gap = cc.r - cv.r
                # axial overlap in the concave face's frame
                t_cc = sorted((cc.z0, cc.z1))
                a0 = float(np.dot(cv.o + cv.z0 * cv.d - cc.o, cc.d))
                a1 = float(np.dot(cv.o + cv.z1 * cv.d - cc.o, cc.d))
                lo, hi = max(min(a0, a1), t_cc[0]), min(max(a0, a1), t_cc[1])
                ov = hi - lo
                if ov <= 1e-9:
                    continue
                pr.coaxial.append({"convex": "i" if ga.convex else "j", "fi": ga.idx, "fj": gb.idx,
                                   "r_convex": cv.r, "r_concave": cc.r, "gap": gap, "axis_offset": off,
                                   "axis_o": [float(x) for x in cc.o], "axis_d": [float(x) for x in cc.d],
                                   "t0": lo, "t1": hi, "overlap": ov})


def run(inv, profile, progress, control):
    """Stage 'pairs': broad phase then exact narrow phase. Returns (pairs dict {(i, j): Pair}, radius)."""
    band = profile["near_band_mm"]
    radius = max(profile["static_clearance_mm"], band) + 0.05
    boxes = np.array([s.box for s in inv.solids]).reshape(-1, 6)
    progress.begin("broadphase", "Broad phase (sort-and-sweep over conservative boxes)", planned=1)
    cands = candidate_pairs(boxes, radius)
    progress.tick()
    progress.end(note=f"{len(cands)} candidate pairs within {radius:g} mm by conservative boxes, of "
                      f"{len(inv.solids) * (len(inv.solids) - 1) // 2} possible")
    pairs = {}
    progress.begin("pairs", "Exact pair analysis (distance, contact, interference)", planned=len(cands))
    try:
        for i, j, g in cands:
            control.check()
            try:
                pr = analyze_pair(inv, i, j, g, radius, profile, band)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001 - one pair's failure is recorded and counted, never silent
                pr = Pair(i, j, g)
                pr.status, pr.error = "unresolved", f"{type(e).__name__}: {e}"
            pairs[(i, j)] = pr
            progress.tick(unresolved=1 if pr.status == "unresolved" else 0)
    except Cancelled:
        progress.end("partial", note="stopped: " + (control.reason or "cancelled"))
        return pairs, radius, False
    progress.end()
    return pairs, radius, True


def pair_json(inv, pr):
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    d = {"a": si.key, "b": sj.key, "status": pr.status,
         "distance_mm": None if pr.distance in (None, math.inf) else pr.distance,
         "contact_tolerance_mm": pr.eff_tol}
    if pr.volume is not None:
        d["common_volume_mm3"] = pr.volume
    if pr.contained:
        d["contained"] = {"i_in_j": f"{si.key} inside {sj.key}", "j_in_i": f"{sj.key} inside {si.key}"}[pr.contained]
    if pr.contact_kind:
        d["contact"] = pr.contact_kind
        areas = [p["area"] for p in pr.planar if p.get("area") and abs(p["gap"]) <= pr.eff_tol]
        if areas:
            d["contact_area_mm2"] = sum(areas)
    if pr.error:
        d["error"] = pr.error
    if pr.proof:
        d["note"] = pr.proof.get("note")
    if pr.kernel_note:
        d["kernel_note"] = pr.kernel_note
    return d
