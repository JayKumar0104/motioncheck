"""C07 openings, C08 mounting-hole misalignment, C09 fastener and tool access (SPEC section 3).

Holes, screws and coaxial hole groups come from the Workbench's feature recognizer (inventory.recognize_features).
Corridors are exact B-rep cylinders; blocking is an exact Boolean common volume; the first-hit distance is the exact
extent of that common volume along the corridor axis.
"""
from __future__ import annotations

import math

import numpy as np

from .. import occ
from ..findings import measured
from ..progress import Cancelled


SMALL_HOLE_MM = 1.6


def _hole_mouths(h):
    """[(point, outward unit direction, side)] for the open ends of a recognised hole."""
    d = np.asarray(h["axis_direction"], dtype=float)
    e = np.asarray(h["entry_point_mm"], dtype=float)
    out = [(e, -d, "entry")]
    if h.get("kind") == "through" and h.get("depth_mm"):
        out.append((e + float(h["depth_mm"]) * d, d, "exit"))
    return out


def _axial_interval(h, o, d):
    """The hole's axial interval projected on the line (o, d)."""
    hd = np.asarray(h["axis_direction"], dtype=float)
    e = np.asarray(h["entry_point_mm"], dtype=float)
    a = float(np.dot(e - o, d))
    b = float(np.dot(e + float(h.get("depth_mm") or 0.0) * hd - o, d))
    return min(a, b), max(a, b)


def _interface_mouths(inv, profile):
    """{(hole id, side)} for hole ends that face another member of the same coaxial hole group within the stack
    gap: an internal interface of a fastened stack (a clearance hole over a tapped hole), not an opening."""
    out = set()
    gap = profile["stack_gap_mm"]
    for g in (inv.features or {}).get("hole_groups", []):
        mem = g.get("members", [])
        hole_by_id = {h["id"]: h for hs in inv.holes_by_solid.values() for h in hs}
        for m in mem:
            h = hole_by_id.get(m["hole"])
            if h is None:
                continue
            gd = occ.unit(g["axis_direction"])
            hd = occ.unit(h["axis_direction"])
            same = float(np.dot(gd, hd)) > 0
            for n in mem:
                if n is m or n["solid"] == m["solid"]:
                    continue
                # m's ends along the group axis: s0 (towards -axis) and s1
                if abs(n["s0_mm"] - m["s1_mm"]) <= gap or (n["s0_mm"] <= m["s1_mm"] <= n["s1_mm"]):
                    out.add((h["id"], "exit" if same else "entry"))
                if abs(n["s1_mm"] - m["s0_mm"]) <= gap or (n["s0_mm"] <= m["s0_mm"] <= n["s1_mm"]):
                    out.add((h["id"], "entry" if same else "exit"))
    return out


def _screw_index(inv):
    rep = inv.features or {}
    hole_screw = {}
    for g in rep.get("hole_groups", []):
        for m in g.get("members", []):
            if g.get("screw"):
                hole_screw[m["hole"]] = g["screw"]
    return hole_screw


# ------------------------------------------------------------------------------------------------- C08

def run_alignment(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    holes = [h for hs in inv.holes_by_solid.values() for h in hs if h.get("diameter_mm")]
    ctx.progress.begin("alignment", "Mounting-hole alignment between stacked parts", planned=len(holes))
    if inv.features is None:
        ctx.progress.end("skipped", note="feature recognition unavailable")
        return
    hole_screw = _screw_index(inv)
    cos_par = math.cos(math.radians(P["axis_parallel_tol_deg"]))
    tol = P["alignment_tol_mm"]
    gapmax = P["stack_gap_mm"]
    n = len(holes)
    dirs = np.array([occ.unit(h["axis_direction"]) for h in holes]) if n else np.zeros((0, 3))
    pts = np.array([h["axis_point_mm"] for h in holes], dtype=float) if n else np.zeros((0, 3))
    for a in range(n):
        ctx.progress.tick()
        ha = holes[a]
        for b in range(a + 1, n):
            hb = holes[b]
            if ha["solid"] == hb["solid"]:
                continue
            c = abs(float(np.dot(dirs[a], dirs[b])))
            if c < cos_par:
                continue
            d = dirs[a]
            w = pts[b] - pts[a]
            off = float(np.linalg.norm(w - float(np.dot(w, d)) * d))
            ra, rb = ha["diameter_mm"] / 2.0, hb["diameter_mm"] / 2.0
            if off > max(ra, rb):
                continue
            ia = _axial_interval(ha, pts[a], d)
            ib = _axial_interval(hb, pts[a], d)
            axial_gap = max(ib[0] - ia[1], ia[0] - ib[1], 0.0)
            if axial_gap > gapmax:
                continue
            angle = math.degrees(math.acos(min(1.0, c)))
            if off <= tol and angle <= P["coaxial_tol_deg"]:
                ctx.relationships.append({"kind": "aligned_holes", "holes": [ha["id"], hb["id"]], "offset_mm": off})
                continue
            if off <= tol:
                continue
            small, big = sorted((ra, rb))
            passage = 2 * small if off + small <= big else (ra + rb - off)
            screw_key = hole_screw.get(ha["id"]) or hole_screw.get(hb["id"])
            sc = inv.screws_by_solid.get(screw_key) if screw_key else None
            shank = sc.get("shank_diameter_mm") if sc else None
            sa, sb = inv.by_key[ha["solid"]], inv.by_key[hb["solid"]]
            ctx.misaligned_holes.update([ha["id"], hb["id"]])
            for h1, other in ((ha, sb.key), (hb, sa.key)):
                ctx.misaligned_partners.setdefault(h1["id"], set()).update({other} | ({screw_key} if screw_key else set()))
            blocked_txt = ""
            if shank:
                blocked_txt = (f" The free straight passage through both is {passage:.4g} mm, "
                               + ("smaller than" if passage < shank else "still at least")
                               + f" the shank of {screw_key} (d {shank:g}).")
            loc = [float(x) for x in (pts[a] + pts[b]) / 2.0]
            comps = [sa.ref("hole_part"), sb.ref("hole_part")] + ([inv.by_key[screw_key].ref("fastener")]
                                                                   if screw_key in inv.by_key else [])
            conf = "high" if (sc or (1.0 <= min(ra, rb) * 2 <= 12.0 and ha.get("shape") == hb.get("shape") == "round")) \
                else "medium"
            f = F.add("C08", "hole_offset", "review",
                      f"holes in {sa.label} and {sb.label} are {off:.3f} mm off-axis",
                      f"{ha['id']} (d {2 * ra:.4g}) and {hb['id']} (d {2 * rb:.4g}) are on parallel axes "
                      f"(angle {angle:.3g} deg), stacked within {axial_gap:.3g} mm along the axis, and overlap in "
                      f"projection, but their axes are {off:.4g} mm apart: they look meant to be coaxial "
                      f"(a mounting or fastener hole pair).{blocked_txt}",
                      comps, faces=[{"solid": ha["solid"], "face_index": int(ha["faces"][0]), "surface": "cylinder"},
                                    {"solid": hb["solid"], "face_index": int(hb["faces"][0]), "surface": "cylinder"}],
                      location=loc,
                      witness={"query": "hole_axes", "hole_a": ha["id"], "hole_b": hb["id"],
                               "axis_a": {"point_mm": list(pts[a]), "direction": list(dirs[a])},
                               "axis_b": {"point_mm": list(pts[b]), "direction": list(dirs[b])}},
                      measured_values=[measured("axis offset", off, "mm"), measured("axis angle", angle, "deg"),
                                       measured("free passage diameter", passage, "mm"),
                                       measured("axial gap", axial_gap, "mm")]
                      + ([measured("fastener shank diameter", shank, "mm")] if shank else []),
                      thresholds=[P.threshold("alignment_tol_mm"), P.threshold("stack_gap_mm")],
                      assumptions=["two holes of stacked parts that overlap in projection are meant to be coaxial "
                                   "(inferred from geometry; not declared)"],
                      evidence="inferred_intent", confidence=conf, priority=2 if conf == "high" else 3,
                      action=(f"Move one hole (or its part) by {off:.3f} mm so the axes coincide"
                              + (f"; the fastener {screw_key} cannot pass straight" if shank and passage < shank else "")
                              + ", or confirm the offset is intended."),
                      needs_user_input=True, user_input="Are these holes meant to be coaxial?",
                      key=(ha["id"], hb["id"]), score=off)
            # link to the interference of the fastener with either part (the usual symptom)
            if screw_key:
                for (i, j), c2 in ctx.classes.items():
                    keys = {inv.solids[i].key, inv.solids[j].key}
                    if screw_key in keys and (sa.key in keys or sb.key in keys) and c2.get("finding"):
                        F.link(f, F.get(c2["finding"]))
    ctx.progress.end()


# ------------------------------------------------------------------------------------------------- corridors

def _may_intersect(cyl, cbox, s, eps=1e-6):
    """False only when the solid provably does not meet the cylinder: no face of it reaches the cylinder's box and the
    cylinder's box is not inside the solid's box, or the exact distance from its nearby faces is positive and the
    cylinder is not inside the solid (point classification, needed only when its box lies inside the solid's box)."""
    fb = s.face_boxes
    if not len(fb):
        return True
    near = np.all(fb[:, :3] <= cbox[3:] + eps, axis=1) & np.all(fb[:, 3:] >= cbox[:3] - eps, axis=1)
    idx = np.nonzero(near)[0]
    enclosed = bool(np.all(cbox[:3] >= s.box[:3]) and np.all(cbox[3:] <= s.box[3:]))
    if len(idx):
        d = occ.distance(cyl, occ.compound([s.faces[int(k)] for k in idx]), multithread=False)
        if d is None or d.value <= eps:
            return True
    if not enclosed:
        return False
    return occ.classify(s.shape, occ.a_point(cyl)) != "out"


class Hit(tuple):
    """(solid, volume, first_hit_mm, common_bbox) of a corridor blocker, with .note (how the kernel decided, when a
    recheck did) and .first_bound (a proven upper bound on the first hit when the hit itself was not measured)."""

    def __new__(cls, solid, vol, first, bbox, note=None, first_bound=None):
        t = super().__new__(cls, (solid, vol, first, bbox))
        t.note, t.first_bound = note, first_bound
        return t

    def reach(self):
        """The measured first hit, else its proven upper bound, else None."""
        return self[2] if self[2] is not None else self.first_bound


def corridor_frame(start, out):
    """The aligned frame in which a corridor Boolean is rechecked: origin at the corridor's start, z along its axis."""
    return (np.asarray(start, dtype=float), occ.unit(out), None)


def _corridor_blockers(ctx, start, out, radius, length, exclude):
    """Solids with common volume > tolerance in the corridor cylinder. Returns ([Hit(solid, volume, first_hit_mm,
    common_bbox)], errors). Volumes come from occ.common_checked: two general frames, rechecked in frames aligned with
    the corridor when at or below the tolerance, and a zero contradicted by exact interior points is never read as
    zero (a proof gives volume None and a first-hit bound; a bare contradiction is an error)."""
    inv, P = ctx.inv, ctx.profile
    cyl = occ.cylinder_solid(start, out, radius, length)
    cbox = occ.outer_box(cyl)
    samples = occ.cylinder_samples(start, out, radius, length)
    o_c = np.asarray(start, dtype=float)
    d_c = occ.unit(out)

    def depth_in_cyl(q):
        """Exact distance from an interior point to the corridor cylinder's boundary (analytic)."""
        w = np.asarray(q, dtype=float) - o_c
        t = float(np.dot(w, d_c))
        rho = float(np.linalg.norm(w - t * d_c))
        return max(0.0, min(radius - rho, t, length - t))
    found, errors = [], []
    s0 = float(np.dot(start, out))
    frame = corridor_frame(start, out)
    for s in inv.solids:
        if s.key in exclude:
            continue
        if not occ.boxes_overlap(s.box, cbox):
            continue
        if not _may_intersect(cyl, cbox, s):
            continue
        shp, vol, proof, note = occ.common_checked(cyl, s.shape, samples, depth_in_cyl, P["volume_tol_mm3"],
                                                   frame=frame, label=f"corridor r {radius:.4g} from "
                                                   f"{[round(float(x), 4) for x in start]} against {s.key}")
        if proof:
            # proven above the tolerance, volume not measured: the ball's nearest point bounds the first hit
            q = np.asarray(proof["point_mm"], dtype=float)
            bound = max(0.0, float(np.dot(q - o_c, d_c)) - proof["ball_radius_mm"]) + 0.0
            found.append(Hit(s, None, None, None, note=proof["note"], first_bound=bound))
            ctx.__dict__.setdefault("kernel_proofs", []).append({"corridor_start_mm": [float(x) for x in start],
                                                                "solid": s.key, **proof})
            continue
        if vol is None:
            errors.append(s.key)
            if note:
                ctx.__dict__.setdefault("kernel_notes", []).append({"corridor_start_mm": [float(x) for x in start],
                                                                   "solid": s.key, "note": note})
            continue
        if vol <= P["volume_tol_mm3"]:
            continue
        if shp is None:            # volume known only through a Cut (kernel disagreement): no shape to measure
            found.append(Hit(s, vol, None, None, note=note))
            continue
        e = occ.extent(shp, out)
        first = max(0.0, e[0] - s0) + 0.0 if e else None     # never "-0": a hit at the start is 0
        found.append(Hit(s, vol, first, [float(x) for x in occ.optimal_box(shp)], note=note))
    found.sort(key=lambda t: (t.reach() if t.reach() is not None else 1e9, t[0].key))
    return found, errors


def _bore_occupants(ctx, h):
    """Solids that reach into the hole's own bore (a wire, pin, lead, shaft or fastener passing through or sitting in
    it): exact Boolean of each nearby solid with the bore cylinder (hole radius - 0.01 mm, entry to bottom or exit)."""
    inv, P = ctx.inv, ctx.profile
    r = h["diameter_mm"] / 2.0 - 0.01
    depth = float(h.get("depth_mm") or 0.0)
    if r <= 0.01 or depth <= 0.02:
        return set()
    d = occ.unit(h["axis_direction"])
    e = np.asarray(h["entry_point_mm"], dtype=float)
    o, length = e + 0.005 * d, depth - 0.01
    bore = occ.cylinder_solid(o, d, r, length)
    bb = occ.outer_box(bore)
    samples = None
    out = set()
    for s in inv.solids:
        if s.key == h["solid"] or not occ.boxes_overlap(s.box, bb):
            continue
        if not _may_intersect(bore, bb, s):
            continue
        # decided like a corridor (lane Q FF4: for a pin tilted 0.069 degrees in a rotated file 11 m out, the general
        # and the aligned frames all returned zero for about 560 mm^3, so the pin was blamed for covering the hole it
        # fills): verified, rechecked in the hole's own frame, then exact interior points of the bore; a ball inside
        # both proves an occupant, and a contradicted zero is withheld, never read as an empty bore
        if samples is None:
            samples = occ.cylinder_samples(o, d, r, length)

        def depth_in_bore(q, o=o, d=d, r=r, length=length):
            w = np.asarray(q, dtype=float) - o
            t = float(np.dot(w, d))
            return max(0.0, min(r - float(np.linalg.norm(w - t * d)), t, length - t))
        shp, vol, proof, note = occ.common_checked(bore, s.shape, samples, depth_in_bore, P["volume_tol_mm3"],
                                                   frame=(o, d, None), label=f"bore of {h['id']} against {s.key}")
        if proof:
            ctx.__dict__.setdefault("kernel_proofs", []).append({"bore_of": h["id"], "solid": s.key, **proof})
        elif vol is None:
            ctx.__dict__.setdefault("bore_unresolved", {}).setdefault(h["id"], {})[s.key] = \
                note or "the Boolean failed or its recomputations disagreed"
            out.add(s.key)          # never read as an empty bore; run_openings reports the hole as undecided
            continue
        elif vol <= P["volume_tol_mm3"]:
            continue
        # it reaches into the bore: an occupant only if it engages or passes through the hole (lane Q round 5: a
        # bracket's fin poking 0.04 mm into the bore hid the obstruction its arm makes 20 mm above); any other
        # intrusion stays a possible blocker of the hole's corridor
        if _engages(h, s, o, d, length, shp):
            out.add(s.key)
        else:
            ctx.__dict__.setdefault("bore_intruders", {}).setdefault(h["id"], set()).add(s.key)
    return out


def _engages(h, s, o, d, length, shp):
    """A solid reaching into a hole's bore engages or passes through it (a fastener, pin, pipe, lead, wire or locating
    stub) when: (a) a convex cylinder of it is nearly coaxial with the hole (axes within 2 degrees, its axis within
    the radial room plus 0.05 mm of the hole axis, radius at most 1.5 x the hole's, so threads count) and reaches into
    the bore; or (b) its overlap with the bore spans at least 80 % of the bore's length; or (c) the hole's axis lies
    strictly inside it at 3 or more of 9 points along the bore (exact classification). A fin or a corner poking in
    from the side does none of these."""
    R = h["diameter_mm"] / 2.0
    cos2 = math.cos(math.radians(2.0))
    for g in s.fgeom:
        if g.kind != "cylinder" or not g.convex or g.d is None or g.z0 is None or g.z1 is None:
            continue
        if g.r > 1.5 * R or abs(float(np.dot(g.d, d))) < cos2:
            continue
        ends = [g.o + u * g.d for u in (g.z0, g.z1)]
        room = max(R - g.r, 0.0) + 0.05
        if max(float(np.linalg.norm((p - o) - float(np.dot(p - o, d)) * d)) for p in ends) > room:
            continue
        t = sorted(float(np.dot(p - o, d)) for p in ends)
        if min(t[1], length) - max(t[0], 0.0) > 1e-6:
            return True
    if shp is not None:
        e = occ.extent(shp, d)
        if e is not None and e[1] - e[0] >= 0.8 * length:
            return True
    pts = [o + (k + 0.5) / 9.0 * length * d for k in range(9)]
    return sum(1 for q in pts if occ.depth_inside(q, s.shape) > 0.0) >= 3


def _feeders(ctx, h):
    """Solids carrying a convex cylinder coaxial with the hole and no wider than it (a lead, pin, shaft or fastener
    aimed at the hole): they are what goes into it, not what blocks it."""
    inv, P = ctx.inv, ctx.profile
    o = np.asarray(h["axis_point_mm"], dtype=float)
    d = occ.unit(h["axis_direction"])
    r = h["diameter_mm"] / 2.0
    cos_ax = math.cos(math.radians(P["coaxial_tol_deg"]))
    reach = P["corridor_length_mm"] + float(h.get("depth_mm") or 0.0)
    out = set()
    for s in inv.solids:
        if s.key == h["solid"]:
            continue
        c = (s.box[:3] + s.box[3:]) / 2.0
        if float(np.linalg.norm(c - o)) > reach + float(np.linalg.norm(s.box[3:] - s.box[:3])):
            continue
        for g in s.fgeom:
            if g.kind != "cylinder" or not g.convex or g.r > r + P["contact_tol_mm"]:
                continue
            if abs(float(np.dot(g.d, d))) < cos_ax:
                continue
            w = g.o - o
            if float(np.linalg.norm(w - float(np.dot(w, d)) * d)) <= P["coaxial_tol_mm"]:
                out.add(s.key)
                break
    return out


def _occupants(ctx, h):
    """Solids with a convex cylinder coaxial with the hole (a fastener or pin sitting in it), plus any solid reaching
    into the bore."""
    inv, P = ctx.inv, ctx.profile
    hs = inv.by_key[h["solid"]]
    faces = set(int(k) for k in h["faces"])
    occ_keys = set(_bore_occupants(ctx, h))
    for pr in ctx.pairs.values():
        if hs.idx not in (pr.i, pr.j):
            continue
        for c in pr.coaxial:
            hole_is_i = (hs.idx == pr.i)
            concave_face = c["fj"] if c["convex"] == "i" else c["fi"]
            concave_on_hole_solid = (c["convex"] == "j") == hole_is_i
            if concave_on_hole_solid and concave_face in faces:
                other = inv.solids[pr.j if hole_is_i else pr.i]
                occ_keys.add(other.key)
    return occ_keys


def run_openings(ctx):
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    holes = [h for hs in inv.holes_by_solid.values() for h in hs if h.get("diameter_mm")]
    ctx.progress.begin("openings", "Opening access corridors (holes)", planned=len(holes))
    if inv.features is None:
        ctx.progress.end("skipped", note="feature recognition unavailable")
        return
    hole_screw = _screw_index(inv)
    interfaces = _interface_mouths(inv, P)
    tool_blockers = getattr(ctx, "tool_blockers", {})
    stack_partners = {}
    for g in (inv.features or {}).get("hole_groups", []):
        sols = {m["solid"] for m in g.get("members", [])} | ({g["screw"]} if g.get("screw") else set())
        for m in g.get("members", []):
            stack_partners.setdefault(m["hole"], set()).update(sols - {m["solid"]})
    L = P["corridor_length_mm"]
    zone = P["mouth_zone_mm"]
    try:
        for h in holes:
            ctx.control.check()
            ctx.progress.tick()
            r = h["diameter_mm"] / 2.0 - 0.01
            if r <= 0.01:
                continue
            depth = float(h.get("depth_mm") or 0.0)
            if h.get("kind") != "through" and depth < max(0.5, 0.2 * h["diameter_mm"]) and depth < 1.0:
                continue        # a shallow recess (a 0.1 mm pocket), not an opening
            fillers = _bore_occupants(ctx, h)
            undecided = (getattr(ctx, "bore_unresolved", {}) or {}).get(h["id"])
            if undecided:
                F.add("C07", "access_unresolved", "coverage", f"access to hole {h['id']} unresolved",
                      f"Whether {', '.join(sorted(undecided)[:5])} fills the bore of {h['id']} could not be decided: "
                      f"{next(iter(undecided.values()))}. The hole's access is not decided.",
                      [inv.by_key[h["solid"]].ref("hole_part")], evidence="unresolved", confidence="high",
                      priority=3, action="Inspect in CAD.", key=(h["id"], "bore_unresolved"))
                continue
            if fillers:
                ctx.relationships.append({"kind": "hole_access", "hole": h["id"], "mouths": {"filled_by":
                                                                                             sorted(fillers)}})
                continue        # a part passes through the hole (fastener, pin, pipe, lead): not an open passage
            intruders = sorted((getattr(ctx, "bore_intruders", {}) or {}).get(h["id"], ()))
            exclude = set(_occupants(ctx, h)) | stack_partners.get(h["id"], set()) | _feeders(ctx, h)
            if hole_screw.get(h["id"]):
                exclude.add(hole_screw[h["id"]])
            mouths = []
            unresolved = []
            for p, out, side in _hole_mouths(h):
                if (h["id"], side) in interfaces:
                    mouths.append({"side": side, "point": p, "out": out, "status": "interface", "blockers": []})
                    continue
                start = p + 0.002 * out
                found, errs = _corridor_blockers(ctx, start, out, r, L, exclude)
                unresolved += errs
                status = "open"
                if found:
                    reach = found[0].reach()
                    if reach is not None and reach <= zone:
                        status = "covered"
                    elif found[0][2] is not None:
                        status = "obstructed"
                    else:
                        status = "blocked"      # material proven in the corridor; its distance not measured
                mouths.append({"side": side, "point": p, "out": out, "status": status, "blockers": found})
            ctx.relationships.append({"kind": "hole_access", "hole": h["id"],
                                      "mouths": {m["side"]: m["status"] for m in mouths},
                                      **({"intruded_by": intruders} if intruders else {})})
            if unresolved:
                F.add("C07", "access_unresolved", "coverage", f"access to hole {h['id']} unresolved",
                      f"Boolean queries failed, disagreed or were contradicted by exact points for "
                      f"{', '.join(unresolved[:5])}; the hole's access is not decided (see "
                      "coverage.kernel_verification.withheld).",
                      [inv.by_key[h["solid"]].ref("hole_part")], evidence="unresolved", confidence="high",
                      priority=3, action="Inspect in CAD.", key=(h["id"], "unresolved"))
            mouths_open = [m for m in mouths if m["status"] != "interface"]
            if not mouths_open:
                continue
            mouths = mouths_open
            statuses = [m["status"] for m in mouths]
            covered = [m for m in mouths if m["status"] == "covered"]
            if all(st == "open" for st in statuses):
                continue
            # the same blocker already blocks the tool path of the fastener in this hole's stack: one condition,
            # reported once by C09
            scr = hole_screw.get(h["id"])
            if scr and all(b[0].key in tool_blockers.get(scr, set()) for m in mouths for b in m["blockers"][:1]):
                continue
            hs = inv.by_key[h["solid"]]
            if all(st == "covered" for st in statuses):
                cls, pri, what = "enclosed_opening", 2, "every open end of the hole is covered"
            elif covered:
                cls, pri, what = "covered_mouth", 3, f"the {covered[0]['side']} end of the hole is covered"
            else:
                obs = [m for m in mouths if m["status"] in ("obstructed", "blocked")]
                cls, pri = "obstructed_mouth", 3
                what = ("its only open end has material in the access corridor" if len(mouths) == 1 else
                        f"the {obs[0]['side']} end has material in the access corridor")
            small = h["diameter_mm"] < SMALL_HOLE_MM
            kind = "info" if small else "review"
            if small:
                pri = 4
            if h["id"] in ctx.misaligned_holes:
                continue            # the hole's stack is broken by a C08 misalignment: reported once, there
            m0 = covered[0] if covered else next(m for m in mouths if m["status"] != "open")
            b0 = m0["blockers"][0]
            blk = sorted({b[0].key for m in mouths for b in m["blockers"]})
            linked_c08 = h["id"] in ctx.misaligned_holes
            comps = [hs.ref("hole_part")] + [inv.by_key[k].ref("blocker") for k in blk[:6]]
            f = F.add("C07", cls, kind,
                      f"hole in {hs.label} (d {h['diameter_mm']:.3g}): {what} by {b0[0].label}",
                      f"{h['id']} ({h.get('kind')}, d {h['diameter_mm']:.4g}) in {hs.key}: {what}. A corridor of "
                      f"the hole's diameter (less 0.01 mm) along its axis meets {b0[0].key} "
                      + (f"{b0[2]:.3g} mm from the " if b0[2] is not None else
                         (f"at most {b0.first_bound:.3g} mm (distance not measured) from the "
                          if b0.first_bound is not None else "(distance not measured) from the "))
                      + f"{m0['side']} mouth ("
                      + (f"{b0[1]:.4g} mm^3 inside the corridor" if b0[1] is not None else
                         "material proven inside the corridor by exact point classification; its volume was not "
                         "measured because the Boolean failed")
                      + "). "
                      + (f"Kernel: {b0.note}. " if b0.note else "")
                      + ("Fasteners or pins sitting in the hole are not counted as blockers. " if exclude else "")
                      + ("This hole is also part of a misaligned hole pair (C08). " if linked_c08 else ""),
                      comps, faces=[{"solid": h["solid"], "face_index": int(k), "surface": "cylinder"}
                                    for k in h["faces"][:2]],
                      location=[float(x) for x in m0["point"]],
                      witness={"query": "corridor_common", "hole": h["id"],
                         "start_mm": [float(x) for x in np.asarray(m0["point"]) + 0.002 * np.asarray(m0["out"])],
                               "direction": [float(x) for x in m0["out"]], "radius_mm": r, "length_mm": L,
                               "blocker": b0[0].key, "volume_mm3": b0[1], "first_hit_mm": b0[2],
                               "first_hit_bound_mm": b0.first_bound, "common_bbox_mm": b0[3]},
                      measured_values=[measured("distance from mouth to blocking material", b0[2], "mm"),
                                       measured("blocking volume in corridor", b0[1], "mm^3"),
                                       measured("hole diameter", h["diameter_mm"], "mm")],
                      thresholds=[P.threshold("mouth_zone_mm"), P.threshold("corridor_length_mm")],
                      assumptions=["an opening needs a straight corridor of its own diameter along its axis "
                                   "(a fastener, tool, cable or airflow path)"]
                      + ([f"holes under {SMALL_HOLE_MM:g} mm are usually component lead holes, vias or vents: "
                          "listed as information"] if small else []),
                      evidence="exact_measurement", confidence="high" if cls != "obstructed_mouth" else "medium",
                      priority=pri,
                      action=("Cut a matching opening in the covering part, move it, or confirm that the hole is "
                              "deliberately closed (for example a blind locating feature)."),
                      needs_user_input=cls != "enclosed_opening",
                      user_input="Does this opening need to be reachable from this side?",
                      key=(h["id"],), score=1.0 / (1.0 + (b0.reach() or 0.0)))
            if linked_c08:
                for g in F.items:
                    if g["check"] == "C08" and h["id"] in (g["witness"] or {}).values():
                        F.link(f, g)
    except Cancelled:
        ctx.progress.end("partial", note="stopped: " + (ctx.control.reason or "cancelled"))
        raise
    ctx.progress.end()


def run_tool_access(ctx, removable_first=None):
    """C09. removable_first: {solid key: True} for units the restricted removal analysis can take off while the
    fastener is still in place (computed by the motion stage when it ran; else None)."""
    inv, P, F = ctx.inv, ctx.profile, ctx.F
    screws = list(inv.screws_by_solid.values())
    groups = (inv.features or {}).get("hole_groups", [])
    ctx.progress.begin("tool_access", "Fastener tool access", planned=len(screws) + len(groups))
    if inv.features is None:
        ctx.progress.end("skipped", note="feature recognition unavailable")
        return
    L = P["tool_length_mm"]
    try:
        for sc in screws:
            ctx.control.check()
            ctx.progress.tick()
            s = inv.by_key.get(sc["solid"])
            hd = sc.get("head_diameter_mm") or sc.get("shank_diameter_mm")
            top = sc.get("head_top_point_mm") or sc.get("axis_point_mm")
            if s is None or not hd or not top:
                continue
            out = -occ.unit(sc["axis_direction"])
            rad = hd / 2.0 + P["tool_margin_mm"]
            start = np.asarray(top, dtype=float) + 0.002 * out
            found, errs = _corridor_blockers(ctx, start, out, rad, L, {s.key})
            inner_keys = set()
            if found:
                inner, errs2 = _corridor_blockers(ctx, start, out, hd / 2.0 - 0.01, L,
                                                  {s.key} | {k.key for k in inv.solids if k.key not in
                                                            {b[0].key for b in found}})
                inner_keys = {b[0].key for b in inner}
                errs = errs + errs2
            near_lim = max(5.0, 2.0 * hd)
            ctx.relationships.append({"kind": "tool_access", "fastener": s.key,
                                      "blockers": [{"solid": b[0].key, "first_hit_mm": b[2],
                                                    "first_hit_bound_mm": b.first_bound} for b in found]})
            ctx.__dict__.setdefault("tool_blockers", {})[s.key] = {b[0].key for b in found}
            if errs:
                F.add("C09", "access_unresolved", "coverage", f"tool access to {s.label} unresolved",
                      f"Boolean queries failed, disagreed or were contradicted by exact points for "
                      f"{', '.join(errs[:5])} (see coverage.kernel_verification.withheld).", [s.ref("fastener")],
                      evidence="unresolved", confidence="high", priority=3, action="Inspect in CAD.",
                      key=(sc["id"], "unresolved"))
            if not found:
                continue
            for hit in found:
                b, vol, first, bb = hit
                reach = hit.reach()
                near = reach is not None and reach <= near_lim
                rem = bool(removable_first and removable_first.get(b.key))
                in_head = b.key in inner_keys
                if near and in_head:
                    cls, kind, pri = "tool_blocked_near_head", "review", 2
                elif near:
                    cls, kind, pri = "tool_tight", "review", 3
                elif rem:
                    cls, kind, pri = "tool_needs_removal_first", "info", 4
                else:
                    cls, kind, pri = "tool_blocked", "review", 3
                text = {"tool_blocked_near_head": "a straight tool cannot reach the head",
                        "tool_tight": "only a tool no wider than the head fits",
                        "tool_needs_removal_first": f"{b.label} must come off before a tool can reach it",
                        "tool_blocked": "a straight tool is blocked on its way to the head"}[cls]
                F.add("C09", cls, kind, f"{s.label}: {text} ({b.label})",
                      f"A tool corridor of diameter {2 * rad:.3g} mm (head d {hd:g} + 2 x {P['tool_margin_mm']:g} mm) "
                      f"along {s.key}'s axis above its head meets {b.key} "
                      + (f"{first:.3g} mm above the head top " if first is not None else
                         (f"at most {reach:.3g} mm above the head top (distance not measured) " if reach is not None
                          else "(distance not measured) "))
                      + (f"({vol:.4g} mm^3 inside the corridor, exact Boolean)." if vol is not None else
                         "(material proven inside the corridor by exact point classification; volume not measured).")
                      + (f" Kernel: {hit.note}." if hit.note else "")
                      + (f" Material this close to the head (within {near_lim:g} mm) is usually a neighbouring part, "
                         "not a cover." if near else "")
                      + (" It lies only in the margin ring outside the head's own diameter: a tool no wider than "
                         "the head (a bit or key in a counterbore) still fits." if cls == "tool_tight" else "")
                      + (f" {b.key} can be removed first by a straight move (removal analysis), so this is a service "
                         "step, not a blockage." if rem and not near else ""),
                      [s.ref("fastener"), b.ref("blocker")], location=[float(x) for x in start],
                      witness={"query": "corridor_common", "fastener": s.key, "start_mm": list(start),
                               "direction": [float(x) for x in out], "radius_mm": rad, "length_mm": L,
                               "blocker": b.key, "volume_mm3": vol, "first_hit_mm": first,
                               "first_hit_bound_mm": hit.first_bound, "common_bbox_mm": bb},
                      measured_values=[measured("distance above the head", first, "mm"),
                                       measured("blocking volume in corridor", vol, "mm^3"),
                                       measured("tool corridor diameter", 2 * rad, "mm")],
                      thresholds=[P.threshold("tool_margin_mm"), P.threshold("tool_length_mm")],
                      assumptions=["a straight tool (driver or wrench) along the fastener axis, head diameter plus the "
                                   "profile's margin per side",
                                   f"material within {near_lim:g} mm above the head is read as a fixed neighbour"],
                      evidence="exact_measurement", confidence="high" if near else "medium", priority=pri,
                      action=("Move the obstacle out of the tool corridor, use a different fastener orientation, or "
                              "confirm a tool that fits (proposal: tool_approach requirement)." if kind == "review"
                              else f"Note the service order: remove {b.label} first."),
                      needs_user_input=kind == "review", user_input="Which tool is used, and is this obstacle removed "
                                                                    "before the fastener?",
                      key=(sc["id"], b.key), score=1.0 / (1.0 + (reach or 0.0)))
        # hole groups that look like a fastened joint without a modelled fastener
        hole_by_id = {h["id"]: h for hs in inv.holes_by_solid.values() for h in hs}
        for g in groups:
            ctx.progress.tick()
            if g.get("screw") or len({m["solid"] for m in g.get("members", [])}) < 2:
                continue
            if any(_feeders(ctx, hole_by_id[m["hole"]]) or _bore_occupants(ctx, hole_by_id[m["hole"]])
                   for m in g["members"] if m["hole"] in hole_by_id):
                continue        # a pin or dowel sits in the joint: fastened by it
            mem = g["members"]
            sols = sorted({m["solid"] for m in mem})
            F.add("C09", "joint_without_fastener", "info",
                  f"coaxial holes in {', '.join(inv.by_key[k].label for k in sols[:3])}: no fastener modelled",
                  f"Hole group {g['id']}: {len(mem)} coaxial holes in {len(sols)} parts (diameters "
                  f"{', '.join(f'{m['diameter_mm']:.3g}' for m in mem)}) form a fastened-joint pattern, but no fastener "
                  "is modelled in it. Fine for a drawing-level model; a missing fastener also escapes interference "
                  "and access checks.",
                  [inv.by_key[k].ref("hole_part") for k in sols], location=g.get("axis_point_mm"),
                  witness={"query": "hole_group", "group": g["id"]},
                  measured_values=[measured("holes", len(mem), "count")],
                  assumptions=["coaxial holes through stacked parts indicate a fastened joint (inferred)"],
                  evidence="inferred_intent", confidence="medium", priority=4,
                  action="Add the fastener to the model if it matters for checks or the bill of materials.",
                  key=(g["id"],))
    except Cancelled:
        ctx.progress.end("partial", note="stopped: " + (ctx.control.reason or "cancelled"))
        raise
    ctx.progress.end()
