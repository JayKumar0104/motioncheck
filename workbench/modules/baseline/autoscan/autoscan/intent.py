"""Interference classification (SPEC 3.1). Every class is an inference (SPEC A2): it records which geometric criteria
held, and the part of the common volume it does not explain is measured exactly (Boolean subtraction) and reported.
Names are never used to decide a class (SPEC A3); a recognised screw only raises the confidence of a thread reading.
"""
from __future__ import annotations

import math

import numpy as np

from . import occ
from .profiles import press_fit_band

AXES = [np.array(v, dtype=float) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]


def _extents(shape, box=None):
    """Exact extents of a shape along the assembly axes: [(lo, hi)] x 3, or None."""
    out = []
    for u in AXES:
        e = occ.extent(shape, u, box)
        if e is None:
            return None
        out.append(e)
    return out


def thickness(shape):
    """The thinnest exact extent of a shape over the assembly axes and its principal axes: (value, axis)."""
    best = None
    cands = list(AXES)
    try:
        _v, _c, mat = occ.volume_props(shape)
        _ev, vec = np.linalg.eigh(mat)
        cands += [occ.unit(vec[:, k]) for k in range(3)]
    except Exception:  # noqa: BLE001
        pass
    seen = []
    for u in cands:
        if any(abs(float(np.dot(u, w))) > 0.9999 for w in seen):
            continue
        seen.append(u)
        e = occ.extent(shape, u)
        if e is None:
            continue
        t = e[1] - e[0]
        if best is None or t < best[0]:
            best = (t, [float(x) for x in u])
    return best


def _hole_axial_range(inv, pr, f, profile):
    """The fit's axial range, extended over the hole's coaxial concave cones that meet it (a lead-in chamfer or a
    countersink at the mouth): material there between the hole radius and the shank radius is the same engagement.
    Material inside the hole radius (a drill point, a flat bottom) is never explained by the extension."""
    concave = inv.solids[pr.j] if f["convex"] == "i" else inv.solids[pr.i]
    o, d = np.asarray(f["axis_o"]), occ.unit(f["axis_d"])
    od = float(np.dot(o, d))
    t0, t1 = f["t0"], f["t1"]
    cos_ax = math.cos(math.radians(profile["coaxial_tol_deg"]))
    changed = True
    cones = []
    for g in concave.fgeom:
        if g.surface != "cone":
            continue
        try:
            from OCP.BRepAdaptor import BRepAdaptor_Surface
            c = BRepAdaptor_Surface(g.face).Cone()
            ax = c.Position()
            cd = occ.unit(occ.xyz(ax.Direction()))
            co = np.asarray(occ.xyz(ax.Location()))
        except Exception:  # noqa: BLE001
            continue
        if abs(float(np.dot(cd, d))) < cos_ax:
            continue
        w = co - o
        if float(np.linalg.norm(w - float(np.dot(w, d)) * d)) > profile["coaxial_tol_mm"]:
            continue
        e = occ.extent(g.face, d)
        if e is not None:
            cones.append((e[0] - od, e[1] - od))
    while changed:
        changed = False
        for a, b in cones:
            if b >= t0 - 0.05 and a <= t1 + 0.05 and (a < t0 or b > t1):
                t0, t1 = min(t0, a), max(t1, b)
                changed = True
    return t0, t1


def classify(inv, pr, profile, band):
    """Classification of an interfering pair. Returns a dict: class, kind, priority, confidence, criteria, and the
    measured pieces (fits, remainder, insertion, thickness)."""
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    V = pr.volume
    vtol = profile["volume_tol_mm3"]
    out = {"criteria": [], "measured": {}}
    if V is None:
        out.update(cls="unexplained", check="C04", kind="defect", priority=1, confidence="medium")
        out["criteria"].append((pr.error or "volume not measured") + "; the overlap cannot be classified")
        return out
    vmin = min(abs(si.volume or 0.0), abs(sj.volume or 0.0)) or V
    frac = V / vmin if vmin else 1.0
    out["measured"]["fraction_of_smaller"] = frac
    # ---- duplicates and coincident solids (C03)
    same_def = si.definition is not None and si.definition == sj.definition
    if same_def and frac >= profile["duplicate_fraction"]:
        cd = math.dist(si.centroid, sj.centroid) if si.centroid and sj.centroid else None
        out.update(cls="duplicate", check="C03", kind="defect", priority=1, confidence="high")
        out["criteria"].append(f"same definition {si.definition}; common volume {frac:.4%} of the smaller solid"
                               + (f"; centroids {cd:.3g} mm apart" if cd is not None else ""))
        out["measured"]["centroid_distance_mm"] = cd
        return out
    vmax = max(abs(si.volume or 0.0), abs(sj.volume or 0.0)) or V
    frac_big = V / vmax if vmax else 1.0
    out["measured"]["fraction_of_larger"] = frac_big
    if frac_big >= profile["coincident_fraction"] and not pr.contained:
        out.update(cls="coincident", check="C03", kind="defect", priority=1, confidence="high")
        out["criteria"].append(f"different solids sharing {frac_big:.2%} of the larger volume ({frac:.2%} of the "
                               "smaller): they occupy the same space")
        return out
    if si.component == sj.component:
        out.update(cls="intra_component", check="C04", kind="review", priority=3, confidence="high")
        out["criteria"].append(f"both solids belong to component {si.component} (a multi-solid part)")
        return out
    if pr.contained or frac >= 1.0 - 1e-6:
        inner = si if (pr.contained == "i_in_j" or (not pr.contained and abs(si.volume) <= abs(sj.volume))) else sj
        out.update(cls="contained", check="C04", kind="defect", priority=1, confidence="high", inner=inner.key)
        out["criteria"].append(f"{inner.key} lies wholly inside the other solid (point classification and common "
                               f"volume {frac:.4%} of it)")
        return out
    if pr.common is None:
        out.update(cls="unexplained", check="C04", kind="defect", priority=1, confidence="medium")
        out["criteria"].append("the common volume was measured through a Cut after the Common failed (" +
                               (pr.error or "kernel") + "); the overlap is left unclassified")
        return out
    # ---- coaxial cylinder fits
    fits = []
    for c in pr.coaxial:
        if c["gap"] >= 0.0:
            continue
        rcv, rcc = c["r_convex"], c["r_concave"]
        if c["gap"] >= -pr.eff_tol and math.pi * (rcv * rcv - rcc * rcc) * c["overlap"] <= vtol:
            continue    # line-to-line within the contact tolerance, carrying no interference above the volume tolerance
        ratio = rcc / rcv
        D = 2.0 * rcv
        dia_int = 2.0 * (rcv - rcc)
        band_pf = press_fit_band(profile, D)
        if dia_int <= band_pf:
            kind = "press_fit"
        elif profile["thread_ratio_lo"] <= ratio <= profile["thread_ratio_hi"]:
            kind = "thread_engagement"
        elif ratio > profile["thread_ratio_hi"]:
            kind = "cylindrical_fit_ambiguous"
        else:
            continue
        fits.append(dict(c, fit=kind, ratio=ratio, diametral_interference=dia_int, press_band=band_pf))
    if fits:
        remainder_shape, rem = pr.common, V
        for f in fits:
            t0, t1 = _hole_axial_range(inv, pr, f, profile)
            f["t0_hole"], f["t1_hole"] = t0, t1
            o = np.asarray(f["axis_o"]) + (t0 - 0.002) * np.asarray(f["axis_d"])     # axial slack 0.002 each end
            ann = occ.annulus_solid(o, f["axis_d"], f["r_concave"] - 1e-4, f["r_convex"] + 1e-4,
                                    (t1 - t0) + 0.004)
            if ann is None:
                remainder_shape, rem = None, None
                break
            remainder_shape, rem = occ.cut(remainder_shape, ann)
            if rem is None:
                break
        main = max(fits, key=lambda f: f["overlap"] * (f["r_convex"] ** 2 - f["r_concave"] ** 2))
        convex = si if main["convex"] == "i" else sj
        concave = sj if convex is si else si
        screw = inv.screws_by_solid.get(convex.key)
        out["fit"] = {"class": main["fit"], "shank_solid": convex.key, "hole_solid": concave.key,
                      "shank_face": main["fi"] if main["convex"] == "i" else main["fj"],
                      "hole_face": main["fj"] if main["convex"] == "i" else main["fi"],
                      "shank_diameter_mm": 2 * main["r_convex"], "hole_diameter_mm": 2 * main["r_concave"],
                      "ratio": main["ratio"], "diametral_interference_mm": main["diametral_interference"],
                      "press_fit_band_mm": main["press_band"], "axis_point_mm": main["axis_o"],
                      "axis_direction": main["axis_d"], "axial_overlap_mm": main["overlap"],
                      "t0": main["t0"], "t1": main["t1"],
                      "axis_offset_mm": main["axis_offset"],
                      "recognised_screw": bool(screw)}
        out["criteria"].append(
            f"coaxial convex cylinder d {2 * main['r_convex']:.4g} ({convex.key} face "
            f"{out['fit']['shank_face']}) in concave cylinder d {2 * main['r_concave']:.4g} ({concave.key} face "
            f"{out['fit']['hole_face']}), axes {main['axis_offset']:.2g} mm apart, radius ratio {main['ratio']:.3f}, "
            f"diametral interference {main['diametral_interference']:.4g} mm (press-fit band {main['press_band']:.4g})")
        if screw:
            out["criteria"].append(f"{convex.key} is a recognised screw candidate (shank d "
                                   f"{screw.get('shank_diameter_mm')}, head d {screw.get('head_diameter_mm')})")
        if rem is None:
            out.update(cls="unexplained", check="C04", kind="defect", priority=1, confidence="medium")
            out["criteria"].append("the Boolean that separates the fit annulus from the rest failed: the overlap is "
                                   "left unexplained")
            out["measured"]["remainder_volume_mm3"] = None
            return out
        out["measured"]["explained_volume_mm3"] = V - rem
        out["measured"]["remainder_volume_mm3"] = rem
        if rem > vtol:
            out.update(cls="fastener_overrun", check="C04", kind="defect", priority=1, confidence="high")
            info = {"volume_mm3": rem}
            if remainder_shape is not None:
                try:
                    _v, cen, _m = occ.volume_props(remainder_shape)
                    info["centroid_mm"] = list(cen) if cen else None
                    d = np.asarray(main["axis_d"])
                    e = occ.extent(remainder_shape, d)
                    if e is not None:
                        od = float(np.dot(np.asarray(main["axis_o"]), d))
                        r0, r1 = e[0] - od, e[1] - od          # along the hole axis, from the hole face's origin
                        info["axial_range_mm"] = [r0, r1]
                        h0, h1 = main.get("t0_hole", main["t0"]), main.get("t1_hole", main["t1"])
                        info["fit_axial_range_mm"] = [h0, h1]
                        info["beyond_fit_mm"] = max(0.0, h0 - r0, r1 - h1)
                except Exception:  # noqa: BLE001
                    pass
            out["remainder"] = info
            out["criteria"].append(f"{rem:.4g} mm^3 of the overlap lies outside the fit annulus (for example a screw "
                                   "tip past the bottom of its pilot hole, or a shank in solid material)")
            return out
        cls = main["fit"]
        out.update(cls=cls, check="C04", confidence=("high" if (cls == "thread_engagement" and screw) or
                                                     cls == "press_fit" else "medium"))
        if cls in ("thread_engagement", "press_fit"):
            out.update(kind="info", priority=4)
        else:
            out.update(kind="review", priority=3)
        out["criteria"].append("the whole common volume lies in the annulus between the two radii over their axial "
                               f"overlap (remainder {rem:.2g} mm^3 <= {vtol:g})")
        return out
    # ---- shallow planar overlap (also C06)
    shallow = [p for p in pr.planar if p.get("area") and -band <= p["gap"] < -pr.eff_tol]
    if shallow:
        p = max(shallow, key=lambda q: q["area"])
        e = occ.extent(pr.common, p["n"])
        if e is not None and e[1] - e[0] <= band + 1e-6:
            out.update(cls="shallow_planar_overlap", check="C04", also=["C06"], kind="review", priority=3,
                       confidence="high")
            out["planar"] = p
            out["measured"]["overlap_depth_mm"] = e[1] - e[0]
            out["criteria"].append(f"anti-parallel planar faces {si.key}:{p['fi']} and {sj.key}:{p['fj']} overlap "
                                   f"by {-p['gap']:.4g} mm over {p['area']:.4g} mm^2; the common volume is "
                                   f"{e[1] - e[0]:.4g} mm thick along their normal (<= near band {band:g})")
            return out
    # ---- nested insertion
    ins = _insertion(inv, pr, profile)
    if ins is not None:
        out.update(cls="nested_insertion", check="C04", kind="review", priority=2, confidence="medium",
                   insertion=ins)
        out["criteria"].append(
            f"{ins['inserted']} enters {ins['receiver']} along {ins['axis_label']} by {ins['depth_mm']:.4g} mm and its "
            f"whole cross-section there lies inside {ins['receiver']} (common volume equals the inserted part's slab "
            "volume): consistent with a plug in a simplified (solid) receptacle or a pin in a solid block")
        return out
    out.update(cls="unexplained", check="C04", kind="defect", priority=1, confidence="high")
    return out


def _insertion(inv, pr, profile):
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    V = pr.volume
    C = pr.common
    cbox = occ.optimal_box(C)
    cands = list(AXES)
    for g in occ.faces_of(C)[:200]:
        try:
            fg = occ.face_geom(0, g)
        except Exception:  # noqa: BLE001
            continue
        if fg.kind == "plane" and not any(abs(float(np.dot(fg.n, w))) > 0.9998 for w in cands):
            cands.append(fg.n)
    best = None
    center = (cbox[:3] + cbox[3:]) / 2.0
    big = float(np.linalg.norm(np.maximum(si.box[3:], sj.box[3:]) - np.minimum(si.box[:3], sj.box[:3]))) + 10.0
    for u in cands[:8]:
        e = occ.extent(C, u, cbox)
        if e is None:
            continue
        depth = e[1] - e[0]
        e1, e2 = occ.perp_frame(u)
        c1, c2 = occ.extent(C, e1, cbox), occ.extent(C, e2, cbox)
        if c1 is None or c2 is None:
            continue
        cross = min(c1[1] - c1[0], c2[1] - c2[0])
        if depth < max(0.5, 0.25 * cross):
            continue
        slab = occ.slab_solid(u, e[0] - 1e-4, e[1] + 1e-4, center, big)
        for x, y in ((si, sj), (sj, si)):
            _s, vs = occ.common(x.shape, slab)
            if vs is None:
                continue
            if abs(vs - V) <= max(1e-3 * V, 10 * profile["volume_tol_mm3"]):
                ex = occ.extent(x.shape, u, x.box)
                if ex is None:
                    continue
                beyond_hi = ex[1] > e[1] + 1e-3
                beyond_lo = ex[0] < e[0] - 1e-3
                if beyond_hi and not beyond_lo:
                    removal = [float(v) for v in u]
                elif beyond_lo and not beyond_hi:
                    removal = [float(-v) for v in u]
                else:
                    removal = None
                cand = {"inserted": x.key, "receiver": y.key, "axis": [float(v) for v in u],
                        "axis_label": _label(u), "depth_mm": depth, "cross_section_min_mm": cross,
                        "removal_direction": removal, "slab_volume_mm3": vs}
                if best is None or depth > best["depth_mm"]:
                    best = cand
    return best


def _label(u):
    names = {(1, 0, 0): "+X", (-1, 0, 0): "-X", (0, 1, 0): "+Y", (0, -1, 0): "-Y", (0, 0, 1): "+Z", (0, 0, -1): "-Z"}
    r = tuple(int(round(x)) for x in u)
    if r in names and np.allclose(u, r, atol=1e-6):
        return names[r]
    return "(" + ", ".join(f"{x:.3f}" for x in u) + ")"


label = _label
