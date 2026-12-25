"""Connector access through enclosure openings, plug insertion, and board installation / extraction."""
from __future__ import annotations

import math
import os

import numpy as np

from .. import occ
from .base import CheckResult, Ctx, Finding, Pair, amount, decide, down, judge, proven, r6, scoped, tell
from .sweep import sweep

AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}

# Declared plug presets. Every preset is a declaration with its source; confirm against the real cable.
PLUG_PRESETS = {
    "usb_c_overmold_max": {"kind": "rect", "width_mm": 12.35, "height_mm": 6.5, "length_mm": 25.0,
                           "basis": "USB Type-C Cable and Connector Specification: recommended maximum plug overmold "
                                    "12.35 x 6.5 mm (declared preset; confirm with the cable used)"},
}


def _pt(p):
    return [round(float(x), 4) for x in p]


def axis_vector(ctx: Ctx, ref, spec):
    """A mating axis in the board frame from '+x'/'-y' (board frame) or 'fp:+x' (footprint frame)."""
    if isinstance(spec, (list, tuple)):
        v = np.array(spec, float)
        return v / np.linalg.norm(v), "declared (board frame vector)"
    s = str(spec)
    if s.startswith("fp:"):
        fp = ctx.board.footprints[ref]
        v = np.array(AXES[s[3:]], float)
        a = math.radians(fp.rot)
        R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        if fp.side == "bottom":
            v = v * np.array([1, -1, -1])
        return R @ v, f"declared in the footprint frame ({s})"
    return np.array(AXES[s], float), f"declared (board frame {s})"


def infer_axis(ctx: Ctx, ref):
    """Mating direction of an edge connector: from the part's centre toward the nearest board edge it reaches."""
    comp = ctx.components[ref]
    bb = ctx.board.outline.outer.bbox()
    if comp.bodies:
        cb = occ.box_union([b.bbox for b in comp.bodies])
    else:
        poly = comp.region_polygon()
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        cb = (min(xs), min(ys), 0, max(xs), max(ys), 0)
    gaps = {"-x": cb[0] - bb[0], "+x": bb[2] - cb[3], "-y": cb[1] - bb[1], "+y": bb[3] - cb[4]}
    k = min(gaps, key=gaps.get)
    return np.array(AXES[k], float), f"inferred: the part reaches the board's {k} edge ({gaps[k]:+.3f} mm from it)"


def _frame(a, side):
    up = np.array([0, 0, 1.0]) if side == "top" else np.array([0, 0, -1.0])
    lat = np.cross(up, a)
    if np.linalg.norm(lat) < 1e-9:
        lat = np.array([1.0, 0, 0])
    lat /= np.linalg.norm(lat)
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2] = a, lat, up
    return M, lat, up


def _ray_hits(shapes, origin, direction, max_len):
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    best = None
    lin = gp_Lin(gp_Pnt(*origin), gp_Dir(*direction))
    for sh in shapes:
        it = IntCurvesFace_ShapeIntersector()
        it.Load(sh, 1e-6)
        it.Perform(lin, 0.0, max_len)
        if not it.IsDone():
            continue
        for i in range(1, it.NbPnt() + 1):
            w = it.WParameter(i)
            if best is None or w < best:
                best = w
    return best


def opening(name, w, h, gap, play):
    """`gap`: what judge() asks for around the profile: the requirement, the band, the tolerances and the registration, not the requirement alone."""
    return f"enlarge or move the opening in {name} so that a gap of {amount(gap, play == 0)} remains all around the {w:g} x {h:g} mm profile"


@scoped
def connector(ctx: Ctx, c: dict) -> list:
    """Access path of one external connector through the enclosure, and plug insertion when a plug is declared."""
    out = []
    own_solids = set()
    if "module" in c:
        # a connector that belongs to a plug-in module (no footprint): its body is the selected assembly solids
        from ..geometry import Body, Component
        sel, unmatched = ctx.asm.select_all(c["module"] if isinstance(c["module"], list) else [c["module"]])
        ref = c.get("name", sel[0].name if sel else str(c["module"]))
        if not sel:
            f = Finding(f"connector_access/{ref}", "connector_access", "INCONCLUSIVE", f"{ref}: module not found")
            f.reason("module_not_found", f"no assembly solid matches {c['module']!r}")
            return [f]
        Tinv = np.linalg.inv(ctx.T)
        bodies = []
        for s_ in sel:
            b_ = Body(occ.moved(s_.shape, Tinv), "exact", f"assembly solid {s_.path}")
            b_.bbox = occ.bbox(b_.shape)
            bodies.append(b_)
            own_solids.add(s_.path)
        for s_ in ctx.asm.select_all(c.get("module_body", []))[0]:
            own_solids.add(s_.path)

        class _FP:
            side = "top"
            x = y = 0.0
            pads = []
            lib_id = "module"
        fp = _FP()
        comp = Component(ref, "top", fp, "exact", "module solids", bodies)
    else:
        ref = c["ref"]
        comp = ctx.components.get(ref)
        if comp is None:
            f = Finding(f"connector_access/{ref}", "connector_access", "INCONCLUSIVE", f"{ref}: not on the board")
            f.reason("unknown_ref", f"{ref} is not a footprint of this board")
            return [f]
        fp = ctx.board.footprints[ref]
    T = ctx.board.thickness
    if "axis" in c:
        a, axis_basis = axis_vector(ctx, ref, c["axis"])
    elif "module" in c:
        f = Finding(f"connector_access/{ref}", "connector_access", "INCONCLUSIVE", f"{ref}: no axis")
        f.reason("bad_profile", "a module connector needs a declared axis")
        return [f]
    else:
        a, axis_basis = infer_axis(ctx, ref)
    M, lat, up = _frame(a, fp.side)
    prof = c.get("profile", {})
    base_z = T if fp.side == "top" else 0.0
    exact_bodies = [b for b in comp.bodies if b.evidence in ("exact", "envelope")]
    info = []
    sec_box = None
    if exact_bodies:
        sh = occ.compound([b.shape for b in exact_bodies])
        local = occ.moved(sh, np.linalg.inv(M))
        lb = occ.bbox_tight(local)
        face = lb[3]
        info.append(("measured", f"{ref} mating face from its {comp.evidence} geometry"))
        try:
            sec = occ.plane_section(local, (face - float(c.get("section_depth_mm", 0.3)), 0, 0), (1, 0, 0))
            sec_box = occ.bbox_tight(sec)
        except Exception:  # noqa: BLE001
            sec_box = None
    else:
        lb = None
        face = None
    if "face_mm" in c:
        anchor = np.array([fp.x, fp.y, base_z])
        face = float(anchor @ a) + float(c["face_mm"])
        info.append(("declared", f"mating face {c['face_mm']} mm from {ref}'s anchor along the axis"))
    f = Finding(f"connector_access/{ref}", "connector_access", "PASS", f"{ref}: access through the enclosure",
                subjects={"components": [ref]})
    for k, v in info:
        f.info(k, v)
    f.info("inferred" if axis_basis.startswith("inferred") else "declared", f"mating axis: {axis_basis}")
    if face is None:
        f.verdict = "INCONCLUSIVE"
        what = ("only a courtyard approximation, which cannot locate the mating face" if comp.evidence == "courtyard"
                else "no geometry")
        f.reason("missing_model", f"{ref} has {what}, and no declared face position (face_mm)")
        f.info("missing", f"{ref}: geometry or a declared mating face")
        out.append(f)
        if "plug" in c or c.get("require_plug"):
            g_ = Finding(f"plug_insertion/{ref}", "plug_insertion", "INCONCLUSIVE", f"{ref}: plug insertion",
                         subjects={"components": [ref]})
            g_.reason("missing_model", f"{ref}'s mating face is unknown (no geometry, no face_mm): the plug's seated pose "
                                       f"cannot be placed, so its insertion is not evaluated")
            g_.info("missing", f"{ref}: geometry or a declared mating face")
            out.append(g_)
        return out
    kind = prof.get("kind")
    if kind is None and lb is not None:
        sb = sec_box if sec_box is not None else lb
        w, h = sb[4] - sb[1], sb[5] - sb[2]
        cl, ch = (sb[1] + sb[4]) / 2, (sb[2] + sb[5]) / 2
        kind = "rect"
        f.info("inferred", f"access profile = box of {ref}'s exact section {c.get('section_depth_mm', 0.3)} mm behind its "
                           f"mating face, {w:.3f} x {h:.3f} mm (no profile declared)" if sec_box is not None else
               f"access profile = {ref}'s body box {w:.3f} x {h:.3f} mm (no section; no profile declared)")
        prof_ev = comp.evidence
    else:
        # a declared profile is exact as declared; where it sits along the axis comes from the part's geometry unless
        # face_mm is declared, so the finding is no stronger than that geometry
        prof_ev = "exact" if ("face_mm" in c or comp.evidence == "exact") else comp.evidence
        w = float(prof.get("width_mm", prof.get("diameter_mm", 0)))
        h = float(prof.get("height_mm", prof.get("diameter_mm", 0)))
        anchor = np.array([fp.x, fp.y, base_z])
        if "lateral_mm" in prof and "center_mm" not in prof:
            cl = float(anchor @ lat) + float(prof["lateral_mm"])
        elif sec_box is not None:
            cl = (sec_box[1] + sec_box[4]) / 2
        elif lb is not None:
            cl = (lb[1] + lb[4]) / 2
        else:
            cl = float(anchor @ lat)
        if "center_mm" in prof:
            cb_ = np.linalg.inv(M) @ np.array(list(ctx.to_board(tuple(prof["center_mm"]))) + [1.0])
            cl, ch = float(cb_[1]), float(cb_[2])
            f.info("declared", f"profile centre at assembly {prof['center_mm']}")
        elif "center_height_mm" in prof:
            ch = float(np.array([0, 0, base_z]) @ up) + float(prof["center_height_mm"])
        elif sec_box is not None:
            ch = (sec_box[2] + sec_box[5]) / 2
        elif lb is not None:
            ch = (lb[2] + lb[5]) / 2
        else:
            ch = float(np.array([0, 0, base_z]) @ up) + h / 2
        f.info("declared", f"access profile {kind} {w} x {h} mm ({prof.get('basis', c.get('basis', 'declared'))})")
    if kind == "rect" and (w <= 0 or h <= 0):
        f.verdict = "INCONCLUSIVE"
        f.reason("bad_profile", "the access profile has no size")
        out.append(f)
        return out
    reach = float(c.get("reach_mm", 15.0))
    inset = float(c.get("inset_mm", 0.0))
    if kind == "circle":
        loc = occ.cylinder((face - inset, cl, ch), (1, 0, 0), w / 2, reach + inset)
    else:
        loc = occ.box((face - inset, cl - w / 2, ch - h / 2), (face + reach, cl + w / 2, ch + h / 2))
    prism_b = occ.moved(loc, M)
    prism = occ.moved(prism_b, ctx.T)
    obst = [o for o in ctx.obstacles(("enclosure", "fasteners", "modules"), c.get("state")) if o.path not in own_solids]
    ctx.seen.subject |= set(own_solids)
    req = float(c.get("min_mm", 0.0))
    exact_red, pnorm, desc = ctx.stack(["enclosure_profile", "board_position"])
    u_pass = exact_red + pnorm + ctx.u_reg
    pbb = occ.bbox(prism)
    rows = []
    for ob in obst:
        if occ.box_distance(pbb, ob.bbox) > req + u_pass + 3:
            continue
        d = occ.distance(prism, ob.shape)
        vol, common = 0.0, None
        if d.value < 1e-7:
            vol, common = occ.common_volume(prism, ob.shape)
        rows.append((ob, d, vol, common))
    centre_b = M @ np.array([face, cl, ch, 1.0])
    centre_a = ctx.to_asm(tuple(centre_b[:3]))
    f.location = {"points": [_pt(centre_a)], "axis_assembly": _pt(ctx.board_dir(tuple(a)))}
    f.measured = {"profile": {"kind": kind, "width_mm": r6(w), "height_mm": r6(h)}, "reach_mm": reach,
                  "face_board_frame_mm": r6(face)}
    f.requirement = {"kind": "min_clearance", "value_mm": req, "basis": c.get("basis", "declared")}
    if not rows:
        f.verdict = "INCONCLUSIVE" if c.get("expect_wall", True) else "PASS"
        f.reason("no_wall", f"no enclosure material within {reach} mm along {ref}'s axis: the connector is not behind "
                            f"an enclosure wall (check the axis)")
        out.append(f)
    else:
        # declared tolerances: the prism moves with the board (board float) and the enclosure surfaces may sit enclosure_profile closer
        dec = decide(ctx, [Pair(o.name, o.path, prism, o.shape, d_, v_, exact_red, pnorm, prof_ev in ("exact", "envelope"), prof_ev == "exact", (f"{ref} profile ({prof_ev})",),
                                (o, d_, v_, c_)) for o, d_, v_, c_ in rows], req)
        ob, d, vol, common = dec.pair.row
        dist = d.value
        f.subjects["assembly_solids"] = [ob.path]
        f.measured.update({"clearance_mm": r6(dist), "limit": ob.path, "overlap": vol > occ.VOLUME_EPS})
        if vol > occ.VOLUME_EPS and common is not None:
            # how far the enclosure intrudes into the profile: the shared volume's extent across the axis
            lc = occ.bbox_tight(occ.moved(common, np.linalg.inv(ctx.T @ M)))
            f.measured.update({"overlap_volume_mm3": r6(vol),
                               "intrusion_mm": r6(min(lc[4] - lc[1], lc[5] - lc[2])),
                               "overlap_along_axis_mm": r6(lc[3] - lc[0])})
        f.evidence = {"class": prof_ev, "geometry": [f"access prism of {ref}", f"{ob.path} (STEP B-rep)"]}
        for dd in desc:
            f.info("declared", f"tolerance {dd['tolerance']} {dd['value_mm']}")
        tell(f, dec, desc, ctx, (f"component:{ref}",))
        # opening geometry: exact ray hits at the wall, along the profile's axes
        wall = _ray_hits([o.shape for o in obst], centre_a, ctx.board_dir(tuple(a)), reach + 5)
        if wall is not None:
            mid_b = centre_b[:3] + a * (wall + float(c.get("wall_probe_mm", 0.3)))
            mid_a = ctx.to_asm(tuple(mid_b))
            sides = {}
            for nm, v, half in (("+lateral", lat, w / 2), ("-lateral", -lat, w / 2), ("+up", up, h / 2), ("-up", -up, h / 2)):
                hit = _ray_hits([o.shape for o in obst], mid_a, ctx.board_dir(tuple(v)), 30.0)
                sides[nm] = None if hit is None else r6(hit - half)
            off_l = None if None in (sides["+lateral"], sides["-lateral"]) else r6((sides["+lateral"] - sides["-lateral"]) / 2)
            off_u = None if None in (sides["+up"], sides["-up"]) else r6((sides["+up"] - sides["-up"]) / 2)
            f.measured["opening"] = {"wall_distance_from_face_mm": r6(wall), "side_margins_mm": sides,
                                     "opening_centre_offset_lateral_mm": off_l, "opening_centre_offset_up_mm": off_u,
                                     "method": "exact ray intersections at 0.3 mm into the wall, along the profile axes "
                                               "(measurements on four lines, not a proof; the verdict uses the prism)"}
            if f.verdict != "PASS":
                hint = []
                if off_l and abs(off_l) > 0.01:
                    hint.append(f"the opening centre is {off_l:+.3f} mm off the connector along the board")
                if off_u and abs(off_u) > 0.01:
                    hint.append(f"{off_u:+.3f} mm off normal to the board")
                f.action = opening(ob.name, w, h, req + ctx.band + u_pass, pnorm) + ("; " + ", ".join(hint) if hint else "")
        f.viewer = {"highlight": [f"component:{ref}", f"solid:{ob.path}"], "segments": [f.location["points"][-2:]],
                    "prism": {"profile": [r6(w), r6(h)], "face": r6(face), "reach": reach}}
        out.append(f)
    if "plug" in c or c.get("require_plug"):
        out.append(_plug(ctx, c, ref, a, M, face, cl, ch, obst))
    return out


def _plug(ctx, c, ref, a, M, face, cl, ch, obst):
    p = dict(c.get("plug") or {})
    f = Finding(f"plug_insertion/{ref}", "plug_insertion", "PASS", f"{ref}: plug insertion", subjects={"components": [ref]})
    if not p:
        f.verdict = "INCONCLUSIVE"
        f.reason("plug_geometry_missing", f"no plug geometry declared for {ref}: insertion clearance is not evaluated")
        f.info("missing", f"{ref}: plug geometry (declare plug = {{...}} or a STEP)")
        return f
    if "preset" in p:
        base = PLUG_PRESETS.get(p["preset"])
        if base is None:
            f.verdict = "INCONCLUSIVE"
            f.reason("unknown_preset", f"unknown plug preset {p['preset']!r}")
            return f
        p = {**base, **{k: v for k, v in p.items() if k != "preset"}}
    gap = float(p.get("seat_gap_mm", 0.0))
    L = float(p.get("length_mm", 20.0))
    travel = float(p.get("travel_mm", c.get("reach_mm", 15.0)))
    if "step" in p and p.get("frame") == "assembly":
        import fnmatch
        sf = occ.load_step(p["step"])
        pick = [x.shape for x in sf.solids if not p.get("select") or fnmatch.fnmatchcase(x.name, p["select"])
                or fnmatch.fnmatchcase(x.path, p["select"])]
        if not pick:
            f.verdict = "INCONCLUSIVE"
            f.reason("plug_geometry_missing", f"no solid {p.get('select')!r} in {p['step']}")
            return f
        plug = occ.compound(pick) if len(pick) > 1 else pick[0]
        f.info("declared", f"plug gauge {p.get('select')} from {os.path.basename(p['step'])}, drawn at its seated pose in the "
                           f"assembly frame ({p.get('basis', 'declared')})")
        req = float(p.get("min_mm", c.get("plug_min_mm", 0.0)))
        travel = float(p.get("travel_mm", c.get("reach_mm", 15.0)))
        f.requirement = {"kind": "min_clearance_along_insertion", "value_mm": req, "travel_mm": travel,
                         "basis": p.get("basis", "declared")}
        da = ctx.board_dir(tuple(a))
        return _plug_sweep(ctx, f, plug, obst, da, travel, req, c, ref)
    if "step" in p:
        shp = occ.load_model_shape(p["step"])
        P = occ.mat_translate(p.get("translate", (0, 0, 0)))
        rx, ry, rz = p.get("rotate_deg", (0, 0, 0))
        P = P @ occ.mat_rot_axis((0, 0, 1), rz) @ occ.mat_rot_axis((0, 1, 0), ry) @ occ.mat_rot_axis((1, 0, 0), rx)
        # plug frame: x along the mating axis pointing out of the receptacle, origin at the overmold front face centre
        loc = occ.moved(shp, occ.mat_translate((face + gap, cl, ch)) @ P)
        f.info("declared", f"plug model {p['step']}")
    elif p.get("kind") == "circle":
        loc = occ.cylinder((face + gap, cl, ch), (1, 0, 0), float(p["diameter_mm"]) / 2, L)
        f.info("declared", f"plug overmold Ø{p['diameter_mm']} x {L} mm ({p.get('basis', 'declared')})")
    else:
        w, h = float(p["width_mm"]), float(p["height_mm"])
        loc = occ.box((face + gap, cl - w / 2, ch - h / 2), (face + gap + L, cl + w / 2, ch + h / 2))
        f.info("declared", f"plug overmold {w} x {h} x {L} mm ({p.get('basis', 'declared')})")
    plug_b = occ.moved(loc, M)
    plug = occ.moved(plug_b, ctx.T)
    req = float(p.get("min_mm", c.get("plug_min_mm", 0.0)))
    f.requirement = {"kind": "min_clearance_along_insertion", "value_mm": req, "seat_gap_mm": gap, "travel_mm": travel,
                     "basis": p.get("basis", "declared")}
    da = ctx.board_dir(tuple(a))
    return _plug_sweep(ctx, f, plug, obst, da, travel, req, c, ref)


def _plug_sweep(ctx, f, plug, obst, da, travel, req, c, ref):
    """Nominal sweep first (a violation there is a demonstrated FAIL); then, when tolerances are declared, a sweep at
    the requirement plus the tolerance stack (the plug follows the board's float; enclosure surfaces may sit closer)
    that must certify for PASS."""
    exact_red, pnorm, desc = ctx.stack(["enclosure_profile", "board_position"])
    u_pass = exact_red + pnorm + ctx.u_reg
    tb = float(c.get("time_budget_s", 300))
    sw = sweep([(f"{ref} plug", plug, "exact")], list(obst), da, 0.0, travel, req, band=ctx.band, time_budget=tb)
    wit = [pr for pr in sw.pairs if pr.witness]
    unres = [pr for pr in sw.pairs if pr.unresolved]
    lows = [pr.lower for pr in sw.pairs]
    f.measured = {"evaluations": sw.evaluations, "seconds": sw.seconds,
                  "min_distance_mm": r6(min((pr.min_seen for pr in sw.pairs), default=math.inf)),
                  "proved_lower_bound_mm": None if None in lows else down(min(lows, default=math.inf)),
                  "note": "min_distance is the smallest evaluated exact distance: between two evaluated poses the plug can be closer. "
                          "proved_lower_bound holds at every pose of the stroke; it is null when a stretch of it was not settled"}
    f.evidence = {"class": "exact", "geometry": ["declared plug geometry", "enclosure STEP solids"],
                  "method": "certified straight-line sweep (Lipschitz bound on exact distances)"}
    f.tolerance = {"stack": desc, "requirement_net_of_tolerances_mm": r6(req + u_pass)}
    for dd in desc:
        f.info("declared", f"tolerance {dd['tolerance']} {dd['value_mm']}")
    if wit:
        w0 = min(wit, key=lambda pr: pr.witness["s"])
        f.verdict = "FAIL"
        f.reason("plug_blocked", f"the plug body comes within {w0.witness['distance']:.4f} mm of {w0.obstacle} "
                                 f"{w0.witness['s']:.3f} mm out from the seated pose (required {req} mm)")
        f.location = {"points": [_pt(w0.witness["p1"]), _pt(w0.witness["p2"])], "stroke_from_seat_mm": r6(w0.witness["s"])}
        f.subjects["assembly_solids"] = [w0.obstacle]
        if w0.witness["s"] <= 1e-9:
            ob = next(o for o in obst if o.path == w0.obstacle)
            vol, common = occ.common_volume(plug, ob.shape)
            if vol > occ.VOLUME_EPS:
                f.measured["seated_overlap_volume_mm3"] = r6(vol)
                Tl = np.linalg.inv(ctx.T)
                cb_ = occ.bbox_tight(occ.moved(common, Tl))
                ax_b = np.abs(np.array(occ.apply_dir(Tl, tuple(da))))
                k_ = int(np.argmax(ax_b))
                f.measured["seated_intrusion_along_axis_mm"] = r6(cb_[k_ + 3] - cb_[k_])
                f.reason("interference", f"at the seated pose the plug body shares {vol:.3f} mm3 with {ob.name}: the plug "
                                         f"cannot seat")
        f.action = f"open the enclosure around {ref}'s opening near {_pt(w0.witness['p2'])}, or recess the connector"
        return f
    if unres:
        f.verdict = "INCONCLUSIVE"
        f.reason("coverage_gap", f"{sum(len(p.unresolved) for p in unres)} stretch(es) of the stroke unresolved "
                                 f"(near the requirement or budget exhausted" + "".join(f"; {p.obstacle}: {p.why}" for p in unres[:3] if p.why) + ")")
        return f
    if u_pass > 0:
        sw2 = sweep([(f"{ref} plug", plug, "exact")], list(obst), da, 0.0, travel, req + u_pass, band=ctx.band,
                    time_budget=tb)
        if any(pr.witness or pr.unresolved for pr in sw2.pairs):
            w1 = min((pr for pr in sw2.pairs if pr.witness), key=lambda pr: pr.witness["distance"], default=None)
            f.verdict = "INCONCLUSIVE"
            f.reason("tolerance_unresolved", f"clear by {req} mm at the nominal pose, but not by {req + u_pass:.4f} mm "
                                             f"(requirement plus the tolerance stack)"
                     + (f": {w1.witness['distance']:.4f} mm to {w1.obstacle}, {w1.witness['s']:.3f} mm out from the seated pose" if w1 else ""))
            if w1:                                                         # the pair and the place that it is about
                f.location = {"points": [_pt(w1.witness["p1"]), _pt(w1.witness["p2"])], "stroke_from_seat_mm": r6(w1.witness["s"])}
                f.subjects["assembly_solids"] = [w1.obstacle]
            return f
    f.reason("certified", f"clearance >= {req} mm" + (f" net of the declared tolerances ({u_pass:.4f} mm)" if u_pass else "")
             + f" proved over the whole {travel} mm stroke ({sw.evaluations} exact evaluations)")
    return f


def connector_checks(ctx: Ctx, conns: list) -> tuple:
    acc = CheckResult("connector_access", "Connector alignment with enclosure openings")
    plug = CheckResult("plug_insertion", "Plug insertion clearance (declared plug geometry)")
    for c in conns:
        for f in connector(ctx, c):
            (plug if f.check == "plug_insertion" else acc).findings.append(f)
    return acc, plug


@scoped
def install(ctx: Ctx, cfg: dict) -> CheckResult:
    """The populated board moved out of (or into) the enclosure along a declared straight path."""
    req = float(cfg.get("min_mm", 0.0))
    res = CheckResult("install", "Board installation / extraction along a declared direction", requirement={
        "kind": "min_clearance_along_path", "value_mm": req, "travel_mm": cfg.get("travel_mm"), "state": cfg.get("state"),
        "basis": cfg.get("basis", "declared")})
    if "direction" in cfg:
        dv = np.array(cfg["direction"], float)
        d_asm = tuple(dv / np.linalg.norm(dv))
        dsrc = "declared (assembly frame)"
    else:
        dv = np.array(AXES[cfg.get("board_direction", "+z")], float)
        d_asm = ctx.board_dir(tuple(dv))
        dsrc = f"declared (board frame {cfg.get('board_direction', '+z')})"
    travel = float(cfg.get("travel_mm", 30.0))
    s_free = float(cfg.get("seat_free_mm", req + 0.05))
    moving = [("board", ctx.board_solid, "exact")]
    missing = []
    approx = []
    for ref, comp in sorted(ctx.components.items()):
        if comp.evidence == "none":
            continue
        if comp.evidence == "missing":
            missing.append(ref)
            continue
        for body, shp in ctx.bodies(ref):
            moving.append((f"{ref}", shp, body.evidence))
            if body.evidence != "exact":
                approx.append(ref)
    mods, unmatched = ctx.asm.select_all(cfg.get("modules_ride", []))
    for m in mods:
        moving.append((f"module {m.name}", m.shape, "exact"))
    riding = {m.path for m in mods}
    obst = [o for o in ctx.obstacles(("enclosure",), cfg.get("state")) if o.path not in riding]
    ctx.seen.subject |= riding
    excl = set(cfg.get("ignore", []))
    if excl:
        sel, _ = ctx.asm.select_all(list(excl))
        ids = {s.path for s in sel}
        ctx.leave_out(ids - riding, "left out by ignore of [checks.install]")
        obst = [o for o in obst if o.path not in ids]
    sw = sweep(moving, obst, d_asm, s_free, s_free + travel, req, band=ctx.band,
               time_budget=float(cfg.get("time_budget_s", 900)))
    f = Finding("install/path", res.check, "PASS", f"populated board along {_pt(d_asm)} over {travel} mm",
                subjects={"components": sorted({m[0] for m in moving if m[0] != 'board'})})
    f.info("declared", f"direction {dsrc}; travel {travel} mm; state {cfg.get('state')!r}; the first {s_free} mm from "
                       f"the seat are not checked for clearance (supports touch there; overlap at the seat is the "
                       f"board_interference check)")
    f.evidence = {"class": "exact" if not approx else "envelope", "method": "certified straight-line sweep",
                  "moving_bodies": len(moving), "obstacles": [o.path for o in obst]}
    f.measured = {"evaluations": sw.evaluations, "seconds": sw.seconds,
                  "min_distance_mm": r6(min((p.min_seen for p in sw.pairs), default=math.inf))}
    fails = [p for p in sw.pairs if p.witness and p.evidence == "exact"]
    env = [p for p in sw.pairs if p.witness and p.evidence != "exact"]
    unres = [p for p in sw.pairs if p.unresolved]
    if fails:
        w0 = min(fails, key=lambda p: p.witness["s"])
        f.verdict = "FAIL"
        f.reason("blocked", f"{w0.moving} comes within {w0.witness['distance']:.4f} mm of {w0.obstacle} at "
                            f"{w0.witness['s']:.3f} mm along the path (required {req} mm)")
        f.location = {"points": [_pt(w0.witness["p1"]), _pt(w0.witness["p2"])], "stroke_mm": r6(w0.witness["s"])}
        f.subjects["assembly_solids"] = [w0.obstacle]
        f.action = f"clear {w0.obstacle} from {w0.moving}'s path near {_pt(w0.witness['p2'])}, or change the direction"
        f.measured["blocking"] = [{"moving": p.moving, "obstacle": p.obstacle, "s": r6(p.witness["s"]),
                                   "distance_mm": r6(p.witness["distance"])} for p in fails[:20]]
    else:
        if env:
            f.verdict = "INCONCLUSIVE"
            f.reason("envelope_overlap", f"{len(env)} envelope or courtyard bodies come within the requirement: "
                     + ", ".join(sorted({p.moving for p in env}))[:300])
        if unres:
            f.verdict = "INCONCLUSIVE"
            f.reason("coverage_gap", f"{len(unres)} pair(s) with unresolved stretches (near the requirement or budget"
                     + "".join(f"; {p.moving} and {p.obstacle}: {p.why}" for p in unres[:3] if p.why) + ")")
    if missing:
        if f.verdict == "PASS":
            f.verdict = "INCONCLUSIVE"
        f.reason("missing_model", f"{len(missing)} part(s) without geometry are not in the sweep: {', '.join(missing)}")
        for r in missing:
            f.info("missing", f"{r}: geometry")
    if f.verdict == "PASS":
        f.reason("certified", f"clearance >= {req} mm proved over the whole path ({sw.evaluations} exact evaluations)")
    res.findings.append(f)
    return res
