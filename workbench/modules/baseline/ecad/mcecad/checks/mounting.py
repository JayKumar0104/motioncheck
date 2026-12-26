"""Mounting holes against standoffs and screws, board support, screw heads and tool access."""
from __future__ import annotations

import math

import numpy as np

from .. import geom2d as g
from .. import occ
from ..registration import kabsch2, mount_axes
from .base import KERNEL, ROOM, CheckResult, Ctx, Finding, Pair, amount, asked, decide, down, judge, first, look, others, proven, r6, scoped, tell, toward, unsure


def _pt(p):
    return [round(float(x), 4) for x in p]


def _axes_near_holes(ctx: Ctx, holes, cfg):
    # mount axes from the enclosure only (bosses, standoffs, pilots); fasteners follow the board and only give the
    # screw diameter (see _shank_and_head)
    obst = ctx.obstacles(("enclosure",), cfg.get("state"))
    n, axes = mount_axes(obst, ctx.normal, angle_tol_deg=float(cfg.get("axis_angle_tol_deg", 2.0)))
    out = {}
    if not axes:
        return out, axes
    nv = np.array(ctx.normal)
    for h in holes:
        c = np.array(ctx.to_asm((h.x, h.y, 0.0)))
        cands = []
        for ax in axes:
            p = np.array(ax.point)
            d = c - p
            d = d - (d @ nv) * nv
            e = float(np.linalg.norm(d))
            if e <= float(cfg.get("search_radius_mm", 2.5)):
                cands.append((e, ax, tuple(-d)))
        cands.sort(key=lambda x: x[0])
        out[h.name] = cands
    return out, axes


def _shank_and_head(ax, hole_r, nv, board_bottom, T):
    """Measured screw on the axis: the largest convex fastener cylinder smaller than the hole that spans the board
    (shank), and the convex cylinder above the board larger than the hole (head)."""
    shank, head = None, None
    for f in ax.features:
        if not f.convex:
            continue
        p0 = np.array(f.point)
        d = np.array(f.axis)
        sgn = 1.0 if float(d @ nv) > 0 else -1.0
        z0 = float(p0 @ nv) + sgn * f.t0
        z1 = float(p0 @ nv) + sgn * f.t1
        lo, hi = min(z0, z1), max(z0, z1)
        if f.radius < hole_r and lo <= board_bottom + 0.01 and hi >= board_bottom + T - 0.01:
            if shank is None or f.radius > shank[0]:
                shank = (f.radius, f.owner, lo, hi)
        if f.radius > hole_r and lo >= board_bottom + T - 0.3:
            if head is None or lo < head[2]:
                head = (f.radius, f.owner, lo, hi)
    return shank, head


def _support_face(ctx, ax, board_bottom, hole_r, obst):
    """Highest planar enclosure face facing the board (+normal) under the board at the axis: an annulus or disc that
    reaches within the hole radius + 0.6 mm of the axis. Returns (height along the normal, solid path) or None."""
    nv = np.array(ctx.normal)
    p = np.array(ax.point)
    p0 = p - (p @ nv) * nv
    best = None
    reach = hole_r + 0.6
    for s in obst:
        if s.role != "enclosure":
            continue
        lo, hi = np.array(s.bbox[:3]), np.array(s.bbox[3:])
        dims = [k for k in range(3) if abs(nv[k]) < 0.5]
        if any(p0[k] < lo[k] - reach or p0[k] > hi[k] + reach for k in dims):
            continue
        for f, c, nn, ar in occ.planar_faces(s.shape):
            if float(np.array(nn) @ nv) < 0.999:
                continue
            h = float(np.array(c) @ nv)
            if h > board_bottom + 0.5 or (best is not None and h <= best[0]):
                continue
            fb = occ.bbox(f)
            q = p0 + h * nv
            if any(q[k] < fb[k] - reach or q[k] > fb[k + 3] + reach for k in dims):
                continue
            if occ.distance(f, occ.vertex(tuple(q)), prove=False).value > reach:
                continue
            from ..registration import _coaxial_circle
            if not _coaxial_circle(f, p0, nv):
                continue
            best = (h, s.path)
    return best


def fit(name, hole_d, screw_d, e, dvec, min_rad, band, u_pass, head_d=None, refit=False):
    """What gives the screw the room that a PASS takes (judge: radial - u_pass >= min_rad + band; radial = r_hole - r_screw - e), or "" when it has it.
    To move the mount onto the axis gives e and no more: a hole that is too small for the screw has to be enlarged as well. To enlarge it alone is a way only
    while the head of the screw stays larger than the hole. `refit`: the board is placed by these holes, and they do not fit the mounts exactly. Then one mount that is moved
    moves the board, and with it the offset of every hole, so what a move gives is not known; the diameter of a hole does not move the board."""
    centred = hole_d / 2 - screw_d / 2
    need = min_rad + band + u_pass
    short = need - (centred - e)
    if short <= 0:
        return ""
    ways, more = [], ""
    if refit:
        more = (". The board is placed by its holes here, and their pattern does not fit the mounts: to move one mount or hole changes the offsets of all, so no amount is known for "
                "that; the hole with the largest offset is the first to look at")
    elif e > 5e-4:
        length = f"{e:.6f}".rstrip("0")
        length += "0" * max(0, 3 - len(length.split(".")[1]))
        move = f"move the mount under {name} by {length} mm along {[x + 0.0 for x in r6(list(dvec))]} (assembly frame), or the hole as much the other way"
        if centred - need >= KERNEL:
            ways.append(move)
        else:
            ways.append(move + f", and enlarge the hole by {amount(2 * (need - centred + KERNEL))} as well")
    wide = math.ceil(round((hole_d + 2 * (short + KERNEL)) * 1000, 6)) / 1000
    if head_d is not None and wide >= head_d:
        more = f" (to enlarge the hole alone is no way: it would have to be Ø{wide:.3f}, and the screw head is Ø{head_d:g})" + more
    else:
        ways.append(("without that " if ways and " as well" in ways[0] else "") + f"enlarge the hole by {amount(2 * short)} to Ø{wide:.3f}"
                    + ("" if head_d is not None else ", as long as the screw head stays larger than the hole"))
    return ("; or ".join(ways) + more + ROOM).lstrip(" .")


def _not_there(res, board, names):
    """A finding for every hole that the project names and the board does not have: it would be left out without a word."""
    for n in dict.fromkeys(names):
        if not any(n in (h.name, h.ref) for h in board.holes):
            f = Finding(f"{res.check}/{n}", res.check, "INCONCLUSIVE", f"{n}: not on the board", subjects={"holes": [n]})
            f.reason("unknown_ref", f"{n} is no hole of this board, so nothing was looked at there")
            res.findings.append(f)


def mounting(ctx: Ctx, cfg: dict) -> CheckResult:
    """Each mounting hole against the mount on its axis: axis offset, radial clearance for the screw, seating gap."""
    min_rad = float(cfg.get("min_radial_mm", 0.05))
    seat_tol = float(cfg.get("seat_tolerance_mm", 0.05))
    res = CheckResult("mounting", "Mounting holes against standoffs, bosses and screws", requirement={
        "kind": "hole_fit", "min_radial_clearance_mm": min_rad, "seat_tolerance_mm": seat_tol,
        "screw_diameter_mm": cfg.get("screw_diameter_mm"), "basis": cfg.get("basis", "declared")})
    b = ctx.board
    holes = [h for h in b.holes if h.kind == "mounting"]
    if cfg.get("holes") or cfg.get("required"):
        if cfg.get("holes"):
            holes = [h for h in b.holes if h.name in cfg["holes"] or h.ref in cfg["holes"]]
        _not_there(res, b, [*cfg.get("holes", []), *cfg.get("required", [])])
    if not holes:
        res.notes.append("the board has no mounting holes")
        return res
    near, axes = _axes_near_holes(ctx, holes, cfg)
    obst = ctx.obstacles(("enclosure", "fasteners"), cfg.get("state"))
    nv = np.array(ctx.normal)
    board_bottom = float(np.array(ctx.to_asm((holes[0].x, holes[0].y, 0.0))) @ nv)
    T = b.thickness
    pos_tol = float(ctx.tol.get("hole_position_mm", 0.0) or 0.0)
    dia_tol = float(ctx.tol.get("hole_diameter_mm", 0.0) or 0.0)
    mount_tol = float(ctx.tol.get("mount_position_mm", 0.0) or 0.0)
    fits = []
    for h in holes:
        cands = near.get(h.name, [])
        f = Finding(f"mounting/{h.name}", res.check, "PASS", f"{h.name} (Ø{h.diameter:g})", subjects={"holes": [h.name]})
        f.info("measured", f"{h.name}: Ø{h.diameter} at KiCad ({h.x:.3f}, {-h.y:.3f}) from the board file")
        f.info("inferred", f"{h.name} is a mounting hole ({h.kind_basis})")
        c_asm = ctx.to_asm((h.x, h.y, 0.0))
        f.location = {"points": [_pt(c_asm)], "board_xy": [round(h.x, 4), round(-h.y, 4)]}
        f.viewer = {"highlight": [f"hole:{h.name}"], "markers": [_pt(c_asm)]}
        if not cands:
            f.verdict = "INCONCLUSIVE"
            f.reason("no_partner", f"no standoff, boss or screw axis within {cfg.get('search_radius_mm', 2.5)} mm of "
                                   f"{h.name}" + ("; declared required" if h.name in cfg.get("required", []) else ""))
            if h.name in cfg.get("required", []):
                f.verdict = "FAIL"
                f.reason("missing_mount", f"{h.name} is declared required but nothing in the enclosure mounts it")
            res.findings.append(f)
            continue
        e, ax, dvec = cands[0]
        if len(cands) > 1 and cands[1][0] - e < 0.2:
            f.verdict = "INCONCLUSIVE"
            f.reason("ambiguous_partner", f"two mount axes within 0.2 mm of each other near {h.name}: "
                                          f"{', '.join(c[1].owners[0] for c in cands[:2])}")
            res.findings.append(f)
            continue
        hole_r = h.diameter / 2
        fast = ctx.obstacles(("fasteners",), cfg.get("state"))
        _, faxes = mount_axes(fast, ctx.normal, angle_tol_deg=2.0) if fast else (None, [])
        hc = np.array(ctx.to_asm((h.x, h.y, 0.0)))
        fax = [a_ for a_ in faxes if np.linalg.norm((hc - np.array(a_.point)) - ((hc - np.array(a_.point)) @ nv) * nv) <= hole_r]
        shank, head = _shank_and_head(fax[0], hole_r, nv, board_bottom, T) if fax else (None, None)
        if fax:
            f.info("measured", f"screw on the hole axis: {', '.join(fax[0].owners)}")
        if cfg.get("screw_diameter_mm"):
            ds = float(cfg["screw_diameter_mm"])
            f.info("declared", f"screw diameter {ds} mm ({cfg.get('basis', 'declared')})")
            if shank and abs(2 * shank[0] - ds) > 0.05:
                f.reason("screw_mismatch", f"the modeled screw on the axis is Ø{2 * shank[0]:.3f}, the declared screw "
                                           f"Ø{ds}; the declared value is used")
        elif shank:
            ds = 2 * shank[0]
            f.info("measured", f"screw shank Ø{ds:.3f} from {shank[1]}")
        else:
            ds = None
            f.info("missing", "screw diameter (declare screw_diameter_mm or model the screw)")
        sup = _support_face(ctx, ax, board_bottom, hole_r, obst)
        seat_gap = None if sup is None else board_bottom - sup[0]
        radial = None if ds is None else hole_r - ds / 2 - e
        worst = None if radial is None else radial - pos_tol / 2 - dia_tol / 2 - mount_tol / 2
        f.measured = {"axis_offset_mm": r6(e), "offset_vector_assembly": r6(list(dvec)), "screw_diameter_mm": r6(ds),
                      "radial_clearance_mm": r6(radial), "seating_gap_mm": r6(seat_gap),
                      "support": sup[1] if sup else None, "mount_axis_parts": ax.owners,
                      "mount_radii_mm": ax.radii()}
        f.subjects["assembly_solids"] = ax.owners
        f.tolerance = {"hole_position_mm": pos_tol, "hole_diameter_mm": dia_tol, "mount_position_mm": mount_tol,
                       "worst_radial_clearance_mm": r6(worst)}
        f.evidence = {"class": "exact", "geometry": ["hole from the board file", "mount axis from STEP cylinders"]}
        f.info("measured", f"mount axis from {', '.join(ax.owners)}")
        if radial is None:
            f.verdict = "INCONCLUSIVE"
            f.reason("screw_unknown", "no screw diameter: the radial clearance cannot be evaluated")
        else:
            judge(f, radial, min_rad, True, True, u_pass=(radial - worst) + ctx.u_reg, u_reg=ctx.u_reg, band=ctx.band)
            if f.verdict == "FAIL":
                f.measured["decides"] = {"quantity": "screw_room", "value_mm": r6(radial), "limit_mm": min_rad, "sense": "min"}
                f.reason("hole_misaligned", f"{h.name} is {e:.3f} mm off the mount axis; with a Ø{ds:g} screw the radial "
                                            f"clearance is {radial:.3f} mm (required {min_rad} mm)")
            elif f.verdict == "INCONCLUSIVE" and worst is not None and worst < min_rad <= radial:
                f.reason("tolerance_unresolved", f"nominal radial clearance {radial:.3f} mm, worst case "
                                                 f"{worst:.3f} mm with the declared position and diameter tolerances")
            if f.verdict != "PASS":
                heads = [x for x in (cfg.get("head_diameter_mm"), 2 * head[0] if head else None) if x]
                f.action = fit(h.name, h.diameter, ds, e, dvec, min_rad, ctx.band, (radial - worst) + ctx.u_reg, min(heads) if heads else None,
                               refit=ctx.reg.method == "holes" and ctx.u_reg > 1e-6)
        if seat_gap is not None and abs(seat_gap) > seat_tol + ctx.u_reg:
            seat = f.verdict != "FAIL" or f.margin_mm is None or seat_tol - abs(seat_gap) < f.margin_mm
            if seat:
                # the seat decides, by itself or because it misses its limit by more: the margin and the limit are its own then, not those of the room that the screw has (C-E3: +0.25 beside FAIL)
                f.margin_mm = seat_tol - abs(seat_gap)
                f.requirement = {"kind": "seating_gap", "max_mm": seat_tol, "basis": cfg.get("basis", "declared")}
                f.measured["decides"] = {"quantity": "seating_gap", "value_mm": r6(abs(seat_gap)), "limit_mm": seat_tol, "sense": "max"}
                f.location["points"] = [_pt(c_asm), _pt(np.array(c_asm) - nv * seat_gap)]        # the board's bottom at the hole, and the height of its support there
            f.verdict = "FAIL"
            if seat_gap > 0:
                f.reason("not_seated", f"the board's bottom face is {seat_gap:.3f} mm above the support face of "
                                       f"{sup[1]} at {h.name} (tolerance {seat_tol} mm)")
                f.action = (f.action + "; " if f.action else "") + f"raise the support at {h.name} by {seat_gap:.3f} mm"
            else:
                f.reason("support_penetrates", f"the support at {h.name} reaches {-seat_gap:.3f} mm into the board")
                f.action = (f.action + "; " if f.action else "") + f"lower the support at {h.name} by {-seat_gap:.3f} mm"
            if seat:
                f.reasons.insert(0, f.reasons.pop())                 # what decides is said first
        elif seat_gap is not None and abs(seat_gap) > 1e-4 and abs(seat_gap) + ctx.u_reg > seat_tol + KERNEL:      # (a board that was placed on its supports touches them: its height isn't what the residuals of the holes leave open)
            if f.verdict == "PASS":
                f.verdict = "INCONCLUSIVE"
            f.reason("registration_uncertain", f"whether the board is seated at {h.name} within {seat_tol} mm is not certain: {abs(seat_gap):.4f} mm, and the registration may be off by {ctx.u_reg:.4f} mm")
        elif seat_gap is None:
            f.reason("no_support_face", "no support face found under the hole (the board may rest elsewhere): the "
                                        "seating part of the requirement is unverified")
            if cfg.get("require_seat", True) and f.verdict == "PASS":
                f.verdict = "INCONCLUSIVE"
        res.findings.append(f)
        fits.append((h, np.array(ax.point)))
    # pattern fit: could a rigid in-plane shift and rotation of the board centre every hole on its mount?
    if len(fits) >= 2:
        u = np.array(occ.apply_dir(ctx.T, (1, 0, 0)))
        v = np.array(occ.apply_dir(ctx.T, (0, 1, 0)))
        A = np.array([[h.x, h.y] for h, _ in fits])
        B = []
        for h, p in fits:
            q = np.array(ctx.to_asm((0, 0, 0)))
            B.append([float((p - q) @ u), float((p - q) @ v)])
        B = np.array(B)
        R, t = kabsch2(A, B)
        resid = np.linalg.norm(A @ R.T + t - B, axis=1)
        ang = math.degrees(math.atan2(R[1, 0], R[0, 0]))
        res.summary["pattern_fit"] = {"best_rigid_shift_board_frame_mm": r6(list(t)), "best_rotation_deg": r6(ang),
                                      "residual_after_fit_mm": {h.name: r6(float(r)) for (h, _), r in zip(fits, resid)},
                                      "note": "least-squares rigid fit of the hole pattern to the mount axes; residuals "
                                              "below the radial clearance mean every screw fits at that board position"}
    return res


def support(ctx: Ctx, cfg: dict, mount_res: CheckResult) -> CheckResult:
    res = CheckResult("support", "Board support: seated supports, stability and overhang", requirement={
        "kind": "support", "min_supports": int(cfg.get("min_supports", 3)), "basis": cfg.get("basis", "declared")})
    b = ctx.board
    pts, unknown = [], []
    for f in mount_res.findings:
        m = f.measured or {}
        h = next((h for h in b.holes if h.name == (f.subjects.get("holes") or [None])[0]), None)
        if h is None:
            continue
        if m.get("seating_gap_mm") is not None and abs(m["seating_gap_mm"]) <= float(cfg.get("seat_tolerance_mm", 0.05)):
            pts.append((h.x, h.y, h.name))
        elif m.get("seating_gap_mm") is None:
            unknown.append(h.name)
    for extra in cfg.get("extra_supports", []):
        pts.append((float(extra[0]), -float(extra[1]), "declared"))
    ow = b.outline.outer
    poly = ow.points(0.05)

    def moments(pp):
        a_ = g.polygon_area(pp)
        sx = sum((pp[i][0] + pp[(i + 1) % len(pp)][0]) * (pp[i][0] * pp[(i + 1) % len(pp)][1] - pp[(i + 1) % len(pp)][0] * pp[i][1]) for i in range(len(pp))) / 6
        sy = sum((pp[i][1] + pp[(i + 1) % len(pp)][1]) * (pp[i][0] * pp[(i + 1) % len(pp)][1] - pp[(i + 1) % len(pp)][0] * pp[i][1]) for i in range(len(pp))) / 6
        return abs(a_), sx * (1 if a_ >= 0 else -1), sy * (1 if a_ >= 0 else -1)
    A, Sx, Sy = moments(poly)
    for cut_ in b.outline.cutouts:            # area centroid of the board: the outline minus its cutouts
        a2, sx2, sy2 = moments(cut_.points(0.05))
        A, Sx, Sy = A - a2, Sx - sx2, Sy - sy2
    cx, cy = Sx / A, Sy / A
    f = Finding("support/board", res.check, "PASS", f"{len(pts)} seated supports", subjects={"holes": [p[2] for p in pts]})
    f.evidence = {"class": "exact", "geometry": ["support faces at the mounting holes (mounting check)"]}
    f.info("measured", "support contacts from the mounting check's seating gaps")
    f.info("inferred", "board centre of mass taken at the board's area centroid, cutouts removed (components not weighed)")
    hull = g.convex_hull([(x, y) for x, y, _ in pts]) if len(pts) >= 3 else []
    inside = len(hull) >= 3 and g.point_in_polygon((cx, cy), hull)
    margin = None
    if len(hull) >= 3:
        margin = min(g.seg_point_distance((cx, cy), hull[i], hull[(i + 1) % len(hull)]) for i in range(len(hull)))
        if not inside:
            margin = -margin
    over = max(min(math.hypot(p[0] - x, p[1] - y) for x, y, _ in pts) for p in poly[::max(1, len(poly) // 400)]) if pts else None
    f.measured = {"seated_supports": len(pts), "centroid_board_xy": [round(cx, 4), round(-cy, 4)],
                  "centroid_margin_mm": r6(margin), "max_distance_to_a_support_mm": r6(over),
                  "support_polygon_kicad": [[round(x, 4), round(-y, 4)] for x, y in hull]}
    need = int(cfg.get("min_supports", 3))
    if len(pts) < need and len(pts) + len(unknown) >= need:
        f.verdict = "INCONCLUSIVE"
        f.reason("seating_unknown", f"{len(pts)} seated support(s) measured; the seating at {', '.join(unknown)} is "
                                    f"unknown (no support face found)")
    elif len(pts) < need:
        f.verdict = "FAIL"
        f.reason("unsupported", f"{len(pts)} seated support(s); {need} required for a stable board")
        f.action = "seat the board on at least three non-collinear supports"
    elif not inside:
        f.verdict = "FAIL"
        f.reason("unstable", f"the board's centroid lies {abs(margin or 0):.3f} mm outside its support polygon")
        f.action = "add a support beyond the centroid"
    else:
        f.reason("stable", f"centroid {margin:.3f} mm inside the support polygon; farthest board point "
                           f"{over:.3f} mm from a support")
    levers = {}
    for c in cfg.get("connectors", []):
        fp = b.footprints.get(c)
        if fp and pts:
            levers[c] = r6(min(math.hypot(fp.x - x, fp.y - y) for x, y, _ in pts))
    if levers:
        f.measured["connector_lever_arm_mm"] = levers
    res.findings.append(f)
    return res


@scoped
def screw_access(ctx: Ctx, cfg: dict) -> CheckResult:
    """Screw head and driver envelopes at each mounting hole against components and the enclosure in the service state."""
    req = float(cfg.get("min_mm", 0.1))
    res = CheckResult("screw_access", "Screw heads and driver access", requirement={
        "kind": "min_clearance", "value_mm": req, "head_diameter_mm": cfg.get("head_diameter_mm"),
        "head_height_mm": cfg.get("head_height_mm"), "tool_diameter_mm": cfg.get("tool_diameter_mm"),
        "tool_length_mm": cfg.get("tool_length_mm"), "state": cfg.get("state"), "basis": cfg.get("basis", "declared")})
    b = ctx.board
    holes = [h for h in b.holes if h.kind == "mounting"]
    if cfg.get("holes"):
        holes = [h for h in b.holes if h.name in cfg["holes"] or h.ref in cfg["holes"]]
        _not_there(res, b, cfg["holes"])
    T = b.thickness
    side = cfg.get("entry", "top")
    hd, hh = cfg.get("head_diameter_mm"), cfg.get("head_height_mm")
    td, tl = cfg.get("tool_diameter_mm"), cfg.get("tool_length_mm")
    obst = ctx.obstacles(("enclosure", "modules"), cfg.get("state"))
    for h in holes:
        z0 = T if side == "top" else 0.0
        sgn = 1.0 if side == "top" else -1.0
        envs = []
        if hd and hh:
            envs.append(("head", occ.cylinder((h.x, h.y, z0 if sgn > 0 else z0 - hh), (0, 0, 1), hd / 2, hh)))
        if td and tl:
            zt = z0 + (hh or 0) * sgn
            envs.append(("tool", occ.cylinder((h.x, h.y, zt if sgn > 0 else zt - tl), (0, 0, 1), td / 2, tl)))
        if not envs:
            res.notes.append("declare head_diameter_mm/head_height_mm and/or tool_diameter_mm/tool_length_mm")
            break
        # the envelope sits on the hole: against the enclosure it shares the board's float and the enclosure
        # profile; against parts on the same board only their profile matters
        red_e, pn_e, desc_e = ctx.stack(["enclosure_profile", "board_thickness", "board_position"])
        red_c, pn_c, desc_c = ctx.stack(["component_profile"])
        far_e, far_c = look(ctx, req, red_e, pn_e, 2.0), look(ctx, req, red_c, pn_c, 2.0)
        for kind, env_b in envs:
            env = occ.moved(env_b, ctx.T)
            ebb = occ.bbox(env)
            rows, beyond, radius = [], math.inf, (hd if kind == "head" else td) / 2
            for ref, comp in ctx.components.items():
                if comp.evidence in ("none",):
                    continue
                if comp.evidence == "missing":
                    rp = comp.region_polygon()
                    if rp and comp.side == side:
                        near_ = 0.0 if g.point_in_polygon((h.x, h.y), rp) else min(g.seg_point_distance((h.x, h.y), rp[i], rp[(i + 1) % len(rp)]) for i in range(len(rp)))
                        if near_ - radius < asked(ctx, req, red_c, pn_c) + 1.0:
                            rows.append((None, ref, comp, None, None))
                        else:
                            beyond = min(beyond, near_ - radius - red_c)
                    continue
                for body, shp in ctx.bodies(ref):
                    away = occ.box_distance(body.abox, ebb)
                    if away > far_c:
                        beyond = min(beyond, away - red_c - pn_c)
                        continue
                    d = occ.distance(env, shp)
                    rows.append((d, ref, comp, body, shp))
            for ob in obst:
                away = occ.box_distance(ob.bbox, ebb)
                if away > far_e:
                    beyond = min(beyond, away - red_e - pn_e)
                    continue
                d = occ.distance(env, ob.shape)
                rows.append((d, ob.path, None, None, ob.shape))
            shared = {id(r_[4]): occ.common_volume(env, r_[4])[0] for r_ in rows if r_[0] is not None and r_[0].value <= 1e-6}          # at a distance of 0 they touch or overlap
            st_tag = f"{cfg['state']}/" if cfg.get("state") and cfg.get("_multi") else ""
            f = Finding(f"screw_access/{st_tag}{h.name}/{kind}", res.check, "PASS",
                        f"{h.name} {kind} envelope" + (f" ({cfg['state']})" if st_tag else ""), subjects={"holes": [h.name]})
            f.info("declared", f"{kind} envelope: " + (f"Ø{hd} x {hh} mm" if kind == "head" else f"Ø{td} x {tl} mm")
                   + f" ({cfg.get('basis', 'declared')}); entry from the {side}")
            if cfg.get("state"):
                f.info("declared", f"assembly state {cfg['state']!r} (parts absent: "
                                   f"{', '.join(ctx.project.states.get(cfg['state'], {}).get('absent', []))})")
            missing = [r for r in rows if r[0] is None]
            real = [r for r in rows if r[0] is not None]
            if real:
                # (each obstacle has its own play: a part on the board moves with the hole, the enclosure does not)
                dec = decide(ctx, [Pair(r_[1], r_[1] if r_[2] is None else f"component:{r_[1]}", env, r_[4], r_[0], shared.get(id(r_[4]), 0.0), red_e if r_[2] is None else red_c, pn_e if r_[2] is None else pn_c,
                                        r_[3] is None or r_[3].evidence in ("exact", "envelope"), r_[3] is None or r_[3].evidence == "exact", (r_[1],), r_) for r_ in real], req, beyond)
                d, who, comp, body, _shp = dec.pair.row
                f.measured = {"kind": "exact_distance", "value_mm": r6(d.value), "limit": who, "overlap": shared.get(id(_shp), 0.0) > occ.VOLUME_EPS}
                f.location = {}
                f.evidence = {"class": "exact" if comp is None else body.evidence, "geometry": [f"declared {kind} envelope", who]}
                tell(f, dec, desc_e if comp is None else desc_c, ctx)
                if f.verdict != "PASS":
                    lack = dec.lacks(ctx, req)
                    if lack and lack[0].seen is not None:
                        f.action = first(lack[0]) + unsure(lack[0]) + others(lack)
                    elif lack and lack[0].need is None:
                        f.action = (f"{lack[0].who} enters or touches the {kind} envelope at {h.name}: take it out, so that a gap of {amount(lack[0].gap, lack[0].least)} "
                                    f"remains") + others(lack)
                    elif lack:
                        f.action = (first(lack[0]) + f"{lack[0].who} has to give way to the {kind} envelope at {h.name} by {amount(lack[0].need, lack[0].least)} toward "
                                    f"{toward(lack[0].way)}") + others(lack)
                f.subjects["limit"] = who
                f.viewer = {"highlight": [f"hole:{h.name}"], "segments": [f.location["points"][-2:]]}
            else:
                f.reason("clear", f"nothing within {down(min(far_e, far_c), 1)} mm of the {kind} envelope as drawn")
                f.evidence = {"class": "exact"}
            for _, ref, comp, *_ in missing:
                if f.verdict == "PASS":
                    f.verdict = "INCONCLUSIVE"
                f.reason("missing_model", f"{ref} has no geometry and its region is within {asked(ctx, req, red_c, pn_c) + 1.0:.3f} mm of the "
                                          f"{kind} envelope")
                f.info("missing", f"{ref}: geometry")
            res.findings.append(f)
    return res
