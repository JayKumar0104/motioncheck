"""C03 duplicates, C04 interference, C05 clearance, C06 near-coincident surfaces, C12 connectivity (SPEC 3, 3.1)."""
from __future__ import annotations

import math

import numpy as np

from .. import intent, occ
from ..findings import measured
from ..progress import Cancelled
from ..spatial import nearest_by_box


def _mid(a, b):
    return [(x + y) / 2.0 for x, y in zip(a, b)] if a and b else None


def _faces(inv, pr, fi=None, fj=None):
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    out = []
    for s, idxs in ((si, fi if fi is not None else (pr.sup_i or [])), (sj, fj if fj is not None else (pr.sup_j or []))):
        for k in idxs[:6]:
            g = s.fgeom[k - 1]
            out.append({"solid": s.key, "face_index": int(k), "surface": g.surface})
    return out


def run_interference(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    band = P["near_band_mm"]
    inter = [pr for pr in ctx.pairs.values() if pr.status == "interfering"]
    ctx.progress.begin("interference", "Classifying interference (fits, threads, insertions, overlaps)",
                       planned=len(inter))
    try:
        for pr in inter:
            ctx.control.check()
            try:
                c = intent.classify(inv, pr, P, band)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001 - reported as an unexplained interference with the error
                c = {"cls": "unexplained", "check": "C04", "kind": "defect", "priority": 1, "confidence": "medium",
                     "criteria": [f"classification failed ({type(e).__name__}: {e}); left unexplained"],
                     "measured": {}}
            ctx.classes[(pr.i, pr.j)] = c
            _interference_finding(ctx, pr, c)
            ctx.progress.tick()
        # pairs the kernel could not decide (failed, disagreeing or contradicted Booleans): named, never dropped
        for pr in sorted((p for p in ctx.pairs.values() if p.status == "unresolved"), key=lambda p: (p.i, p.j)):
            si, sj = inv.solids[pr.i], inv.solids[pr.j]
            F.add("C04", "interference_unresolved", "coverage", f"{si.label} and {sj.label}: overlap not decided",
                  f"Whether {si.key} and {sj.key} overlap could not be decided: {pr.error}. An interference between "
                  "them may be missed.", [si.ref("part"), sj.ref("part")],
                  location=None if pr.p_i is None else [float(x) for x in pr.p_i],
                  witness={"query": "pair_unresolved", "a": si.key, "b": sj.key, "error": pr.error},
                  evidence="unresolved", confidence="high", priority=2,
                  action="Inspect the two parts in CAD; re-export if the geometry is damaged.",
                  key=(si.key, sj.key, "unresolved"))
    except Cancelled:
        ctx.progress.end("partial", note="stopped: " + (ctx.control.reason or "cancelled"))
        raise
    ctx.progress.end()


def up(v, places=3):
    """An amount that has to be enough, as it is written: rounded up, after 2e-6 mm for the kernel. To nearest, it left the finding where it was."""
    return math.ceil(round((v + 2e-6) * 10 ** places, 6)) / 10 ** places


ACTIONS = {
    "duplicate": "Delete one copy in CAD (the same part is placed twice at one position): it doubles the bill of "
                 "materials and makes every check on it ambiguous.",
    "coincident": "Two different parts occupy the same space: remove the obsolete one or move it to its real place.",
    "contained": "One part lies wholly inside another: check whether it is a leftover, a misplaced part, or a "
                 "deliberately embedded insert (confirm intended interference if so).",
    "thread_engagement": "None if the hole is meant to be threaded or thread-formed: the screw is drawn at its major "
                         "diameter in a smaller hole. Check the hole diameter against the screw's tap-drill or "
                         "pilot size.",
    "press_fit": "None if a press fit is intended: check the interference against the fit's specification.",
    "cylindrical_fit_ambiguous": "Decide whether this is a press fit (check the interference) or a modelling error "
                                 "(make the shank smaller or the hole larger).",
    "fastener_overrun": "The fastener reaches past its hole into solid material: use a shorter fastener or make the "
                        "hole longer.",
    "shallow_planar_overlap": "Two faces meant to touch overlap slightly: move one part by the overlap depth so they "
                              "meet exactly (or confirm the overlap, e.g. a crush rib).",
    "nested_insertion": "If this is a mated connector or a pin modelled in a simplified (solid) receptacle, confirm "
                        "it as intended interference; otherwise take the inserted part out.",
    "intra_component": "Bodies of one multi-solid part overlap: unite them in CAD or check that the part's bodies "
                       "are modelled as intended.",
    "unexplained": "Remove the overlap: move or resize one part until the two share no volume, or confirm that the "
                   "interference is intended. The thickness shown is that of the shared volume: how far a part has to "
                   "move can be more.",
}


def _action(cls, c):
    """The action of an interference, with the amount where one is known that is enough: past the end of a hole, or out of a receptacle."""
    past, ins = (c.get("remainder") or {}).get("beyond_fit_mm"), c.get("insertion") or {}
    if cls == "fastener_overrun" and past:
        return (f"The fastener reaches past its hole into solid material: use one that is at least {up(past):.3f} mm shorter, or make the hole longer by at "
                "least as much if the part has the depth for it.")
    if cls == "nested_insertion" and ins.get("removal_direction"):
        return ("If this is a mated connector or a pin modelled in a simplified (solid) receptacle, confirm it as intended interference; otherwise move the "
                f"inserted part out by at least {up(ins['depth_mm']):.3f} mm toward {intent.label(np.array(ins['removal_direction']))}.")
    return ACTIONS[cls]


TITLES = {
    "duplicate": "{a} and {b} are duplicate copies at the same position",
    "coincident": "{a} and {b} occupy the same space",
    "contained": "{a} and {b}: one lies wholly inside the other",
    "thread_engagement": "{a} engages {b} as a modelled thread",
    "press_fit": "{a} is press-fitted in {b}",
    "cylindrical_fit_ambiguous": "{a} and {b}: cylindrical interference fit (press fit or error?)",
    "fastener_overrun": "{a} runs past its hole into {b}",
    "shallow_planar_overlap": "{a} and {b} overlap slightly at mating faces",
    "nested_insertion": "{a} and {b}: one is inserted into the other (connector or pin in a solid model?)",
    "intra_component": "bodies {a} and {b} of one part overlap",
    "unexplained": "{a} interferes with {b}",
}


def _interference_finding(ctx, pr, c):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    si, sj = inv.solids[pr.i], inv.solids[pr.j]
    cls = c["cls"]
    loc = None
    cbox = None
    if pr.common is not None:
        try:
            _v, cen, _m = occ.volume_props(pr.common)
            loc = list(cen) if cen else None
            cbox = [float(x) for x in occ.optimal_box(pr.common)]
        except Exception:  # noqa: BLE001
            pass
    mv = [measured("common volume", pr.volume, "mm^3")]
    m = c.get("measured", {})
    if cls == "unexplained" and pr.common is not None:
        th = intent.thickness(pr.common)
        if th:
            m["overlap_thickness_mm"] = th[0]
            c["thinnest_axis"] = th[1]
    for k, unit_ in (("overlap_thickness_mm", "mm"), ("overlap_depth_mm", "mm"), ("remainder_volume_mm3", "mm^3"),
                     ("explained_volume_mm3", "mm^3"), ("fraction_of_smaller", "ratio"),
                     ("centroid_distance_mm", "mm")):
        if m.get(k) is not None:
            mv.append(measured(k.replace("_mm3", "").replace("_mm", "").replace("_", " "), m[k], unit_))
    fit = c.get("fit")
    if fit:
        mv += [measured("shank diameter", fit["shank_diameter_mm"], "mm"),
               measured("hole diameter", fit["hole_diameter_mm"], "mm"),
               measured("diametral interference", fit["diametral_interference_mm"], "mm"),
               measured("radius ratio hole/shank", fit["ratio"], "ratio")]
    rem = c.get("remainder")
    if rem and rem.get("beyond_fit_mm") is not None:
        mv.append(measured("overrun beyond the fit", rem["beyond_fit_mm"], "mm"))
    ins = c.get("insertion")
    if ins:
        mv += [measured("insertion depth", ins["depth_mm"], "mm")]
    roles = ("part", "counterpart")
    comps = [si.ref(roles[0]), sj.ref(roles[1])]
    if fit:
        comps = [inv.by_key[fit["shank_solid"]].ref("fastener_or_pin"), inv.by_key[fit["hole_solid"]].ref("holder")]
    if ins:
        comps = [inv.by_key[ins["inserted"]].ref("inserted"), inv.by_key[ins["receiver"]].ref("receiver")]
    faces = _faces(inv, pr)
    if fit:
        faces = [{"solid": fit["shank_solid"], "face_index": fit["shank_face"], "surface": "cylinder"},
                 {"solid": fit["hole_solid"], "face_index": fit["hole_face"], "surface": "cylinder"}]
    if c.get("planar"):
        faces = _faces(inv, pr, [c["planar"]["fi"]], [c["planar"]["fj"]])
    witness = {"query": "boolean_common", "a": si.key, "b": sj.key, "pose": "CAD", "volume_mm3": pr.volume,
               "common_bbox_mm": cbox, "replay": f"autoscan replay SCAN.json --finding ID"}
    if pr.frame is not None:
        witness["aligned_frame"] = {"origin_mm": pr.frame[0], "axis": pr.frame[1], "x": pr.frame[2]}
    if pr.proof and pr.volume is None:
        witness = {"query": "point_inside", "a": si.key, "b": sj.key, "pose": "CAD", **pr.proof}
        loc = pr.proof["point_mm"]
    vtxt = f"{pr.volume:.4g} mm^3" if pr.volume is not None else "a volume the Boolean failed to measure"
    explanation = (f"{si.key} and {sj.key} share {vtxt} at the CAD pose"
                   + (" (exact Boolean)" if pr.volume is not None else "")
                   + (f", centred near ({loc[0]:.3f}, {loc[1]:.3f}, {loc[2]:.3f})" if loc else "") + ". "
                   + (f"Kernel: {pr.kernel_note}. " if pr.kernel_note else "")
                   + " ".join(c.get("criteria", [])))
    if cls == "unexplained" and m.get("overlap_thickness_mm") is not None:
        ax = c.get("thinnest_axis")
        explanation += (f" The overlap is {m['overlap_thickness_mm']:.4g} mm thick at its thinnest, along "
                        f"{intent.label(np.array(ax))}.")
    assumptions = []
    evidence = "exact_measurement"
    needs, user_input = False, None
    if cls in ("thread_engagement", "press_fit", "cylindrical_fit_ambiguous", "nested_insertion",
               "shallow_planar_overlap", "intra_component"):
        evidence = "inferred_intent"
    if cls == "thread_engagement":
        assumptions.append("a fastener drawn at its nominal (major) diameter in a tap-drill or pilot hole is the usual "
                           "way to model a thread; the thread itself is not modelled or checked")
    if cls == "press_fit":
        assumptions.append(f"a diametral interference within {fit['press_fit_band_mm']:.4g} mm "
                           f"(press-fit band {P['press_fit_a']:g} D + {P['press_fit_b_mm']:g} mm) is read as a press fit")
    if cls == "nested_insertion":
        needs, user_input = True, ("Is this a mated connector or a pin in a simplified solid model? Confirm the "
                                   "intended interference (proposal) or fix the geometry.")
    if cls == "cylindrical_fit_ambiguous":
        needs, user_input = True, "Is a press fit intended here, and with what interference?"
    la, lb = comps[0]["label"], comps[1]["label"]
    if la == lb:
        la, lb = si.path.rsplit("/", 1)[-1], sj.path.rsplit("/", 1)[-1]
    title = TITLES[cls].format(a=la, b=lb)
    score = float(pr.volume or 0.0) if cls in ("unexplained", "contained") else float(m.get("remainder_volume_mm3") or 0)
    f = F.add(c["check"], cls, c["kind"], title, explanation, comps, faces=faces, location=loc, witness=witness,
              measured_values=mv, thresholds=[P.threshold("volume_tol_mm3"), P.threshold("contact_tol_mm")],
              assumptions=assumptions, evidence=evidence, confidence=c["confidence"], priority=c["priority"],
              action=_action(cls, c), needs_user_input=needs, user_input=user_input, key=(),
              also=c.get("also", ()), score=score,
              extra={"interference": {k: v for k, v in c.items() if k not in ("measured", "criteria")}})
    c["finding"] = f["id"]


# --------------------------------------------------------------------------------------------- clearance and C06

def run_clearance(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    if P["static_clearance_mm"] <= 0:
        _closest_approaches(ctx)
    T = P["static_clearance_mm"]
    band = P["near_band_mm"]
    near = [pr for pr in ctx.pairs.values() if pr.status in ("near", "touching", "interfering")]
    ctx.progress.begin("clearance", "Clearance, fits and near-coincident surfaces", planned=len(near))
    explained = getattr(ctx, "floating_pairs", {})
    for pr in near:
        ctx.progress.tick()
        si, sj = inv.solids[pr.i], inv.solids[pr.j]
        if (pr.i, pr.j) in explained:
            continue        # this gap is the floating part's gap: reported once, by C12
        # coaxial clearance fits: a relationship, not a finding
        fit_gaps = [c for c in pr.coaxial if c["gap"] > pr.eff_tol]
        explained_by_fit = False
        if pr.status == "near" and fit_gaps:
            sup_i, sup_j = set(pr.sup_i or []), set(pr.sup_j or [])
            for c in fit_gaps:
                if abs(c["gap"] - pr.distance) <= 1e-6 + pr.eff_tol and c["fi"] in sup_i and c["fj"] in sup_j:
                    explained_by_fit = True
        for c in fit_gaps:
            cv, cc = (si, sj) if c["convex"] == "i" else (sj, si)
            ctx.fits.append({"shank_or_pin": cv.key, "hole": cc.key, "radial_gap_mm": c["gap"],
                             "diameters_mm": [2 * c["r_convex"], 2 * c["r_concave"]],
                             "axis_point_mm": c["axis_o"], "axis_direction": c["axis_d"],
                             "is_closest_approach": explained_by_fit})
        # near-coincident coaxial cylinders (SPEC 3 C06): a radial gap inside the near band
        ncc = [c for c in pr.coaxial if pr.eff_tol < c["gap"] <= band]
        if ncc:
            c = min(ncc, key=lambda x: x["gap"])
            cv, cc = (si, sj) if c["convex"] == "i" else (sj, si)
            fcv, fcc = (c["fi"], c["fj"]) if c["convex"] == "i" else (c["fj"], c["fi"])
            F.add("C06", "near_coincident_cylinder", "review",
                  f"{cv.label} sits in {cc.label} with a {c['gap']:.4g} mm radial gap",
                  f"A convex cylinder of {cv.key} (d {2 * c['r_convex']:.5g}) lies coaxially in a concave cylinder of "
                  f"{cc.key} (d {2 * c['r_concave']:.5g}) over {c['overlap']:.4g} mm of length with a radial gap of "
                  f"{c['gap']:.4g} mm (exact surface parameters). A gap this small is either a deliberate slip or "
                  "running fit, or an intended contact or press fit modelled imprecisely.",
                  [cv.ref("pin_or_shaft"), cc.ref("bore")],
                  faces=[{"solid": cv.key, "face_index": int(fcv), "surface": "cylinder"},
                         {"solid": cc.key, "face_index": int(fcc), "surface": "cylinder"}],
                  location=c["axis_o"],
                  witness={"query": "coaxial_gap", "shaft": cv.key, "bore": cc.key, "shaft_face": int(fcv),
                           "bore_face": int(fcc), "radial_gap_mm": c["gap"]},
                  measured_values=[measured("radial gap", c["gap"], "mm"),
                                   measured("diametral clearance", 2 * c["gap"], "mm"),
                                   measured("engaged length", c["overlap"], "mm")],
                  thresholds=[P.threshold("near_band_mm"), P.threshold("contact_tol_mm")],
                  assumptions=["a coaxial radial gap this small is read as a fit that needs confirming"],
                  evidence="exact_measurement", confidence="high", priority=3,
                  action="Confirm the fit: a slip or running fit is fine; if a press fit or contact is intended, model "
                         "the shaft at the hole's diameter (or the specified interference).",
                  needs_user_input=True, user_input="Is this a slip or running fit?", key=(fcv, fcc),
                  score=1.0 / (1.0 + c["gap"] * 100))
            if pr.status == "near" and abs(c["gap"] - pr.distance) <= 1e-6 + pr.eff_tol:
                continue
        # near-coincident planar face pairs
        nc = [p for p in pr.planar if p.get("area") and pr.eff_tol < p["gap"] <= band]
        if nc:
            p = max(nc, key=lambda q: q["area"])
            cls = "near_coincident_gap" if pr.status == "near" else "secondary_seat_gap"
            what = ("do not touch anywhere: the closest faces" if pr.status == "near" else
                    "touch elsewhere, but these faces")
            loc = p.get("point")
            F.add("C06", cls, "review",
                  f"{si.label} and {sj.label}: parallel faces {p['gap']:.4g} mm apart",
                  f"{si.key} and {sj.key} {what} are parallel planes {p['gap']:.4g} mm apart over an overlapping area of "
                  f"{p['area']:.4g} mm^2 (exact face Boolean). A gap this small usually means an intended contact "
                  "modelled imprecisely (for example a part floating just above its seat), which hides support and "
                  "stack-up errors." + (f" {len(nc)} such face pairs." if len(nc) > 1 else ""),
                  [si.ref("part"), sj.ref("counterpart")], faces=_faces(inv, pr, [q["fi"] for q in nc],
                                                                         [q["fj"] for q in nc]),
                  location=loc, witness={"query": "face_gap", "a": si.key, "b": sj.key, "face_a": p["fi"],
                                         "face_b": p["fj"], "gap_mm": p["gap"], "area_mm2": p["area"]},
                  measured_values=[measured("face gap", p["gap"], "mm"), measured("overlap area", p["area"], "mm^2")],
                  thresholds=[P.threshold("near_band_mm"), P.threshold("contact_tol_mm")],
                  assumptions=["parallel faces this close are read as an intended contact"],
                  evidence="exact_measurement", confidence="high", priority=3,
                  action="If the faces are meant to touch, move the part by the gap so they meet exactly; if a gap is "
                         "intended, open it to a real clearance.",
                  key=(p["fi"], p["fj"]), score=p["area"])
            if pr.status == "near":
                continue
        if pr.status != "near" or explained_by_fit or T <= 0:
            continue
        d = pr.distance
        if d >= T:
            continue
        if d <= band and nc:
            continue
        loc = _mid(pr.p_i, pr.p_j)
        F.add("C05", "below_screening_clearance", "review",
              f"{si.label} is {d:.3f} mm from {sj.label} (screening {T:g} mm)",
              f"The measured distance between {si.key} and {sj.key} is {d:.4g} mm at the CAD pose, below the "
              f"profile's screening clearance of {T:g} mm ({P.name}). The screening value is an assumption, not a "
              "requirement: confirm the real requirement for this pair.",
              [si.ref("part"), sj.ref("counterpart")], faces=_faces(inv, pr), location=loc,
              witness={"query": "exact_distance", "a": si.key, "b": sj.key, "pose": "CAD", "distance_mm": d,
                       "points_mm": [list(pr.p_i), list(pr.p_j)]},
              measured_values=[measured("minimum distance", d, "mm"), measured("deficit", T - d, "mm")],
              thresholds=[P.threshold("static_clearance_mm")],
              assumptions=[f"screening clearance {T:g} mm from profile {P.name}: {P.basis.get('static_clearance_mm')}"],
              evidence="screening_threshold", confidence="high", priority=3,
              action=(f"Increase the gap by at least {up(T - d):.3f} mm at the marked point (move {sj.label} toward "
                      f"{intent.label(occ.unit(np.asarray(pr.p_j, float) - np.asarray(pr.p_i, float)))}, or trim either face), "
                      "or confirm a smaller requirement for this pair (proposal)."),
              needs_user_input=True, user_input="What clearance does this pair need?",
              key=(), score=(T - d) / T)
    ctx.progress.end()


# --------------------------------------------------------------------------------------------- C12 connectivity

def run_connectivity(ctx):
    inv, F = ctx.inv, ctx.F
    n = len(inv.solids)
    ctx.progress.begin("connectivity", "Contact graph: floating and disconnected components", planned=1)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for idxs in inv.components.values():
        for k in idxs[1:]:
            union(idxs[0], k)
    unresolved_links = []
    for pr in ctx.pairs.values():
        if pr.status in ("touching", "interfering"):
            union(pr.i, pr.j)
        elif pr.status == "unresolved":
            unresolved_links.append(pr)
    islands = {}
    for i in range(n):
        islands.setdefault(find(i), []).append(i)
    if len(islands) <= 1:
        ctx.progress.tick()
        ctx.progress.end(note="every solid is connected to every other through contacts")
        return
    vol = lambda isl: sum(abs(inv.solids[k].volume or 0.0) for k in isl)  # noqa: E731
    ordered = sorted(islands.values(), key=lambda isl: (-vol(isl), min(isl)))
    main = ordered[0]
    boxes = np.array([s.box for s in inv.solids])
    for isl in ordered[1:]:
        members = set(isl)
        unres = [pr for pr in unresolved_links if (pr.i in members) != (pr.j in members)]
        # nearest exact gap to the rest
        best = None
        for pr in ctx.pairs.values():
            if (pr.i in members) != (pr.j in members) and pr.status == "near" and pr.distance is not None:
                if best is None or pr.distance < best[0]:
                    best = (pr.distance, pr.i if pr.i not in members else pr.j, pr)
        if best is None:
            cands = []
            for k in isl:
                cands += [(j, g) for j, g in nearest_by_box(k, boxes, members, k=3)]
            cands.sort(key=lambda t: t[1])
            for j, _g in cands[:4]:
                for k in isl:
                    r = occ.distance(inv.solids[k].shape, inv.solids[j].shape, multithread=True)
                    if r is not None and (best is None or r.value < best[0]):
                        best = (r.value, j, None, r, k)
        comps = sorted({inv.solids[k].component for k in isl})
        label = ", ".join(inv.solids[inv.components[c][0]].leaf.node_path.rsplit("/", 1)[-1] for c in comps[:4])
        refs = [inv.solids[inv.components[c][0]].ref("floating") for c in comps[:12]]
        gap = best[0] if best else None
        if unres:
            F.add("C12", "connection_unresolved", "coverage", f"{label}: contact with the rest unresolved",
                  "The only possible contacts between this group and the rest could not be measured (a kernel query "
                  "failed), so whether it is supported is unknown.", refs, evidence="unresolved", confidence="high",
                  priority=2, action="Inspect the contact in CAD; re-export if the geometry is damaged.",
                  key=tuple(comps))
            continue
        near_txt = ""
        loc = None
        other = None
        if best:
            other = inv.solids[best[1]]
            near_txt = f" The nearest other part is {other.key}, {gap:.4g} mm away (measured)."
            pr = best[2] if len(best) > 2 else None
            if pr is not None and pr.p_i:
                loc = _mid(pr.p_i, pr.p_j)
        cls = "floating" if len(comps) == 1 else "disconnected_group"
        nc_txt = ""
        if best and len(best) > 2 and best[2] is not None:
            prb = best[2]
            ctx.__dict__.setdefault("floating_pairs", {})[(prb.i, prb.j)] = True
            ncs = [p for p in prb.planar if p.get("area") and prb.eff_tol < p["gap"] <= ctx.profile["near_band_mm"]]
            if ncs:
                q = max(ncs, key=lambda x: x["area"])
                nc_txt = (f" The nearest faces are parallel planes {q['gap']:.4g} mm apart over {q['area']:.4g} mm^2: "
                          "probably an intended contact modelled with a small gap (near-coincident surfaces).")
        F.add("C12", cls, "review",
              (f"{label} touches no other part" if len(comps) == 1 else f"{len(comps)} components ({label}...) are not "
               "connected to the rest"),
              (f"{'This component' if len(comps) == 1 else 'This group'} has no contact or overlap with any part of "
               f"the main assembly ({len(main)} solids): in the model it floats.{near_txt}{nc_txt} Real parts are held "
               "by something: a modelling gap, a missing part (screw, spring, adhesive, cable) or a misplaced part."),
              refs + ([other.ref("nearest")] if other else []), location=loc,
              witness={"query": "contact_graph", "island": [inv.solids[k].key for k in isl][:40],
                       "nearest": other.key if other else None, "gap_mm": gap},
              measured_values=([measured("gap to nearest part", gap, "mm")] if gap is not None else []),
              thresholds=[ctx.profile.threshold("contact_tol_mm")],
              assumptions=["a part in contact with nothing is unsupported in the model"],
              also=("C06",) if nc_txt else (),
              evidence="exact_measurement", confidence="high", priority=2,
              action="Close the gap to the part that should hold it, add the missing support, or confirm that it is "
                     "held by something not modelled.",
              needs_user_input=True, user_input="What holds this part in place?", key=tuple(comps),
              score=1.0 / (1.0 + (gap or 0.0)))
    ctx.progress.tick()
    ctx.progress.end(note=f"{len(islands)} connected groups; main group {len(main)} solids")


def _closest_approaches(ctx, n=10):
    """Profiles without a clearance value (geometry-only) list the closest approaches as information (SPEC 4)."""
    inv, F = ctx.inv, ctx.F
    near = sorted((pr for pr in ctx.pairs.values() if pr.status == "near" and pr.distance is not None),
                  key=lambda pr: (pr.distance, pr.i, pr.j))[:n]
    for pr in near:
        si, sj = inv.solids[pr.i], inv.solids[pr.j]
        F.add("C05", "closest_approach", "info", f"{si.label} is {pr.distance:.4g} mm from {sj.label}",
              f"One of the {n} closest approaches between parts that do not touch: {pr.distance:.6g} mm (measured). The "
              "profile has no clearance value, so this is information only.",
              [si.ref("part"), sj.ref("counterpart")], faces=_faces(inv, pr), location=_mid(pr.p_i, pr.p_j),
              witness={"query": "exact_distance", "a": si.key, "b": sj.key, "pose": "CAD", "distance_mm": pr.distance,
                       "points_mm": [list(pr.p_i), list(pr.p_j)]},
              measured_values=[measured("minimum distance", pr.distance, "mm")],
              evidence="exact_measurement", confidence="high", priority=4,
              action="None required; declare a clearance requirement if this gap matters.", key=("closest",))
