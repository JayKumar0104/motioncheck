"""Static checks at the installed pose: board interference, perimeter clearance, component clearance (lid, underside,
enclosure features), available height over parts without geometry, and keepouts."""
from __future__ import annotations

import math

import numpy as np

from .. import geom2d as g
from .. import occ
from ..errors import SetupError
from ..geometry import Body
from .base import BAND, CheckResult, Ctx, Finding, Pair, amount, asked, decide, down, first, judge, look, near, others, r6, scoped, settle, tell, toward, unsure, up


ON_PARTS = ["enclosure_profile", "component_profile", "board_thickness", "board_position"]      # what comes off the gap between a part on the board and the enclosure


def _pt(p):
    return [round(float(x), 4) for x in p]


# ---------------------------------------------------------------------------------------------- board interference
@scoped
def board_interference(ctx: Ctx, cfg: dict) -> CheckResult:
    res = CheckResult("board_interference", "Board against the enclosure (no shared volume; contact allowed)",
                      requirement={"kind": "no_interference", "volume_threshold_mm3": occ.VOLUME_EPS,
                                   "basis": "contact at supports is allowed; shared volume is interference"})
    if ctx.board_solid is None:
        res.error = "no board solid"
        return res
    obst = ctx.obstacles(("enclosure", "fasteners", "modules"), cfg.get("state"))
    bb = occ.bbox(ctx.board_solid)
    contacts = []
    for ob in obst:
        if occ.box_distance(bb, ob.bbox) > 0.01:
            continue
        d = occ.distance(ctx.board_solid, ob.shape)
        if d.value > 1e-4 and d.least:                       # (that nothing is closer than 0 says nothing)
            continue
        vol, common = occ.common_volume(ctx.board_solid, ob.shape)
        f = Finding(f"board_interference/{ob.path}", res.check, "PASS", f"board vs {ob.name}",
                    subjects={"board": [ctx.board.identity()["title"] or "board"], "assembly_solids": [ob.path]})
        f.evidence = {"class": "exact", "geometry": ["board solid from the KiCad outline (exact)", f"{ob.path} (STEP B-rep)"]}
        f.info("measured", "board outline, holes and thickness from the board file")
        f.info("measured", f"{ob.path}: STEP solid")
        f.measured = {"kind": "common_volume_mm3", "value": r6(vol), "distance_mm": r6(d.value)}
        f.location = {"points": [_pt(d.p1), _pt(d.p2)]}
        f.viewer = {"highlight": ["board", f"solid:{ob.path}"], "markers": [_pt(d.p1)]}
        if vol > occ.VOLUME_EPS:
            cb = occ.bbox(common)
            depth = min(cb[3] - cb[0], cb[4] - cb[1], cb[5] - cb[2])
            cbb = [ctx.to_board(c) for c in ((cb[0], cb[1], cb[2]), (cb[3], cb[4], cb[5]))]
            zlo, zhi = min(cbb[0][2], cbb[1][2]), max(cbb[0][2], cbb[1][2])
            T = ctx.board.thickness
            at_face = (zhi >= T - 1e-6 and zlo >= T - 0.25) or (zlo <= 1e-6 and zhi <= 0.25)
            if ob.role == "fasteners" and at_face and depth <= 0.25:
                f.verdict = "INCONCLUSIVE"
                side = "top" if zlo >= T - 0.25 else "bottom"
                f.reason("fastener_seat_mismatch", f"{ob.name} is modeled {depth:.4f} mm into the board's {side} face "
                         f"({vol:.4f} mm3): it seats {depth:.4f} mm further out on the real {T} mm board (e.g. an MCAD "
                         f"model built on KiCad's 1.51 mm exported substrate); clearances above it are that much smaller")
                lb = occ.bbox_tight(occ.moved(common, np.linalg.inv(ctx.T)))          # along the board's normal, as it stands
                f.action = f"move {ob.name} {up(lb[5] - lb[2], 4):.4f} mm out of the board face in the MCAD model and re-check what is above it"
                f.location["overlap_bbox"] = [round(v, 4) for v in cb]
                res.findings.append(f)
                continue
            judge(f, 0.0, 0.0, True, True, u_reg=ctx.u_reg, overlap=True)
            if f.verdict == "FAIL":
                f.reason("interference", f"the board shares {vol:.4f} mm3 with {ob.name} (smallest extent of the shared "
                                         f"volume {depth:.4f} mm)")
                f.action = f"remove the overlap between the board edge/face and {ob.name} near {_pt(d.p1)}"
            f.location["overlap_bbox"] = [round(v, 4) for v in cb]
        elif d.value > 1e-4:
            f.verdict = "INCONCLUSIVE"
            f.reason("not_proven", f"no contact with {ob.name} was found, and that there is none is not proven: {d.why}")
        else:
            f.verdict = "PASS"
            contacts.append(ob.path)
            f.reason("contact", f"the board touches {ob.name} without shared volume (a support or a stop)")
        res.findings.append(f)
    if not res.findings:
        f = Finding("board_interference/none", res.check, "PASS", "board clear of every enclosure part")
        f.evidence = {"class": "exact", "geometry": ["board solid (exact)", f"{len(obst)} enclosure solids"]}
        f.reason("clear", "no enclosure solid touches or overlaps the board as drawn (this check does not move the board through its play)")
        res.findings.append(f)
    res.summary = {"contacts": contacts, "obstacles_considered": len(obst)}
    return res


# ------------------------------------------------------------------------------------------------- perimeter
@scoped
def perimeter(ctx: Ctx, cfg: dict) -> CheckResult:
    req = float(cfg.get("min_mm", 0.0))
    res = CheckResult("perimeter", "Board edge to enclosure, in the board's thickness band",
                      requirement={"kind": "min_clearance", "value_mm": req, "basis": cfg.get("basis", "declared")})
    b = ctx.board
    if not b.outline.usable:
        res.error = "board outline unusable"
        return res
    eps, skin = 0.02, 1e-3
    T = b.thickness
    # material of every obstacle inside the board's thickness band (board frame slab, moved to the assembly)
    bb = b.outline.outer.bbox()
    exact_red, pnorm, desc = ctx.stack(["board_outline", "enclosure_profile", "board_position"])
    u_pass = exact_red + pnorm + ctx.u_reg
    margin = max(float(cfg.get("search_mm", 15.0)), look(ctx, req, exact_red, pnorm))
    # The band goes up and down with the board. A PASS rests on everything that can come into it: the play across the board, the registration, and what the profile and the thickness may be off.
    tz = ctx.placement_vec()[1][2]
    grow = tz + ctx.u_reg + ctx.stack(["enclosure_profile", "board_thickness"])[0]

    def slab(lo, hi):
        return occ.moved(occ.box((bb[0] - margin, bb[1] - margin, lo), (bb[2] + margin, bb[3] + margin, hi)), ctx.T)
    plan = occ.moved(occ.prism(occ.planar_face(occ.wire_from_loop(b.outline.outer.ccw())), (0, 0, T + 2 * grow + 2)), ctx.T @ occ.mat_translate((0.0, 0.0, -grow - 1)))

    def in_band(shape, z=0.0, more=0.0):
        """What of a shape is beside the board, from one of its faces to the other. In the outermost 0.02 mm at each face what reaches under or over the board does not count: that is what it rests on,
        or what lies on it, a hair off its place (board_interference looks at that)."""
        some = [occ.common_volume(shape, slab(eps - more + z, T - eps + more + z))]
        for lo, hi in ((skin - more + z, eps - more + z), (T - eps + more + z, T - skin + more + z)):
            vol, sh = occ.common_volume(shape, slab(lo, hi))
            if vol > 1e-6:
                some += [(occ.volume(x), x) for x in occ.solids(sh) if occ.common_volume(x, plan)[0] <= 1e-9]
        some = [x for v, x in some if v > 1e-6]
        return None if not some else some[0] if len(some) == 1 else occ.compound(some)
    sbb = occ.bbox(slab(skin - grow, T - skin + grow))
    obst = ctx.obstacles(("enclosure", "modules"), cfg.get("state"))
    seats = _seats(ctx, obst, grow) if grow else {}
    sliced = []
    for ob in obst:
        if occ.box_distance(sbb, ob.bbox) > 0:
            continue
        shape = ob.shape
        for seat in seats.get(ob.path, ()):
            shape = occ.cut(shape, seat)
        sh = in_band(shape, more=grow)
        if sh is not None:
            sliced.append((ob, sh))
    parts = {}

    def there(face, k, sh):
        """shift -> the distance to what is in the band at that shift (None: nothing)."""
        def at(s):
            z = round(float(np.array(s) @ np.array(ctx.normal)), 9)
            if (k, z) not in parts:
                parts[k, z] = in_band(sh, z)
            return None if parts[k, z] is None else occ.distance(occ.moved(face, occ.mat_translate(s)), parts[k, z])
        return at
    loops = [("outline", b.outline.outer)] + [(f"cutout {i + 1}", c) for i, c in enumerate(b.outline.cutouts)]
    worst = None

    def upright(more):
        return {(lname, k): occ.moved(occ.prism(occ.prim_wire(prim, skin - more), (0, 0, T - 2 * skin + 2 * more)), ctx.T) for lname, lp in loops for k, prim in enumerate(lp.prims)}
    edges = upright(0.0)
    tall = upright(grow) if grow else edges                                               # as high as the edge can be at all: what comes beside it anywhere is as far as it is to the side
    whole = occ.compound(list(tall.values()))
    for lname, lp in loops:
        for k, prim in enumerate(lp.prims):
            face = edges[lname, k]
            rows = []
            for _ob, sh in sliced:
                rows.append((occ.distance(tall[lname, k], sh, prove=False), tall[lname, k], sh))
            if not rows:
                continue
            rows = settle(rows, asked(ctx, req, exact_red, pnorm) + 1e-9)
            dec = decide(ctx, [Pair(o.name, o.path, tall[lname, k], sh_, r_[0], red=exact_red, play=pnorm, row=o, whole=whole, check=there(face, n_, sh_) if grow else None)
                               for n_, ((o, sh_), r_) in enumerate(zip(sliced, rows))], req, margin - exact_red - pnorm)
            ob, d = dec.pair.row, dec.pair.d
            if grow:                                                                      # (what is in the band as drawn)
                d = dec.pair.check((0.0, 0.0, 0.0))
            gap = math.inf if d is None else d.value
            mid = prim.sample(0.05)[len(prim.sample(0.05)) // 2]
            f = Finding(f"perimeter/{lname}/{k + 1}", res.check, "PASS",
                        f"{lname} edge {k + 1} ({prim.kind}) to {ob.name}",
                        subjects={"board_edge": f"{lname} #{k + 1}", "assembly_solids": [ob.path]})
            f.measured = {"kind": "exact_distance_in_thickness_band", "value_mm": r6(gap), "overlap": None if gap <= 1e-6 else False}      # (a face has no volume to share; null: nothing is in the band as drawn)
            f.location = {"board_xy": [round(mid[0], 4), round(mid[1], 4)]}
            f.evidence = {"class": "exact", "geometry": ["board edge face from the KiCad outline", f"{ob.path} sliced to the "
                                                         f"board thickness band"]}
            f.info("measured", "board outline from the board file")
            f.info("measured", f"{ob.path}: STEP solid")
            f.info("declared", f"requirement {req} mm ({cfg.get('basis', 'declared')})")
            for dd in desc:
                f.info("declared", f"tolerance {dd['tolerance']} {dd['value_mm']}")
            tell(f, dec, desc, ctx)
            if f.verdict != "PASS":
                lack = dec.lacks(ctx, req)
                if lack and lack[0].seen is not None:
                    f.action = first(lack[0]) + unsure(lack[0]) + others(lack)
                elif lack and lack[0].need is None:
                    x = lack[0]
                    f.action = (f"the enclosure reaches the board edge at {_pt(x.at)}, and how far it reaches over it is not measured here: take it back, so that a gap of "
                                f"{amount(x.gap, x.least)} remains") + others(lack)
                elif lack:
                    x = lack[0]
                    f.action = (first(x) + f"open the enclosure at {_pt(x.at)} by {amount(x.need, x.least)} toward {toward(x.way)} (away from the board edge), or pull the board outline in "
                                f"by as much there") + others(lack)
            f.viewer = {"highlight": [f"solid:{ob.path}"], "segments": [f.location["points"][-2:]]}
            res.findings.append(f)
            if worst is None or gap < worst[0]:
                worst = (gap, f.id)
    res.summary = {"min_gap_mm": r6(worst[0]) if worst else None, "at": worst[1] if worst else None,
                   "obstacles_in_band": [ob.path for ob, _ in sliced]}
    if not res.findings:
        f = Finding("perimeter/none", res.check, "PASS", "no enclosure material in the board's thickness band within "
                                                          f"{down(margin, 1)} mm of the outline")
        f.evidence = {"class": "exact"}
        f.reason("clear", "nothing beside the board edge" + (", and nothing that the board's play or a tolerance could bring there" if grow else ""))
        res.findings.append(f)
    return res


def _seats(ctx, obst, grow):
    """{path: [solid]} of what is behind the faces that the board stands on, or that lie on it, as drawn. Where the two touch the board goes no farther, so what is behind such a face does not come
    into the band at the board's edge, whatever the play says (supports under the board do not count)."""
    b, T, n = ctx.board, ctx.board.thickness, np.array(ctx.normal)
    plate = ctx.board_solid if ctx.board_solid is not None else occ.moved(occ.prism(occ.planar_face(occ.wire_from_loop(b.outline.outer.ccw())), (0, 0, T)), ctx.T)
    box, low = occ.bbox(plate), float(np.array(ctx.to_asm((0.0, 0.0, 0.0))) @ n)
    out = {}
    for ob in obst:
        if occ.box_distance(box, ob.bbox) > 1e-4:
            continue
        for f, c, way, _area in occ.planar_faces(ob.shape):
            side = float(np.array(way) @ n)
            if abs(side) < 1 - 1e-9 or abs(float(np.array(c) @ n) - low - (0.0 if side > 0 else T)) > 1e-4:
                continue
            into = np.sign(side) * n
            if occ.common_volume(occ.prism(f, tuple(0.01 * into)), plate)[0] > 1e-9:        # (over an area, and not at an edge alone)
                out.setdefault(ob.path, []).append(occ.prism(f, tuple(-(grow + 0.01) * into)))
    return out


# --------------------------------------------------------------------------------------------- component clearance
class Rows(list):
    """The pairs of one part that were measured, and `left`: {path: a rigorous lower bound} of the obstacles that were not."""

    def __init__(self):
        super().__init__()
        self.left = {}

    def leave(self, path, bound):
        self.left[path] = min(bound, self.left.get(path, math.inf))


class Pairs(dict):
    cutoff = 0.0


def component_pairs(ctx: Ctx, cutoff: float, roles=("enclosure", "fasteners", "modules"), state=None, refs=None,
                    allow=()):
    """Exact distance from every component body to every obstacle within the cutoff. Returns {ref: [pair]}. ``cutoff``: a
    requirement and what is looked at beyond it; everything that can come off a gap (base.asked) is added to it here.
    Pairs are skipped only on a rigorous lower bound (face boxes, with a containment test); ``allow`` lists declared
    (ref glob, solid selector) contacts that are not evaluated (mated modules)."""
    import fnmatch
    obst = ctx.obstacles(roles, state)
    allowed = []
    for ref_glob, sel in allow:
        for s in ctx.asm.select(sel):
            allowed.append((ref_glob, s.path))
    ctx.allowed = allowed
    exact, play, _ = ctx.stack(ON_PARTS)
    cutoff = look(ctx, cutoff, exact, play, 0.0)
    out = Pairs()
    out.cutoff = cutoff
    for ref, comp in sorted(ctx.components.items()):
        if refs is not None and ref not in refs:
            continue
        if not comp.bodies:
            continue
        rows = Rows()
        for body, shp in ctx.bodies(ref):
            probe = ((body.abox[0] + body.abox[3]) / 2, (body.abox[1] + body.abox[4]) / 2, (body.abox[2] + body.abox[5]) / 2)
            for ob in obst:
                if any(fnmatch.fnmatchcase(ref, rg) and ob.path == sp for rg, sp in allowed):
                    continue
                bd = occ.box_distance(body.abox, ob.bbox)
                if bd <= cutoff:
                    bd = max(bd, occ.lower_bound(body.abox, ob.shape, ob.shape, probe))
                if bd > cutoff:
                    rows.leave(ob.path, bd)
                    continue
                d = occ.distance(shp, ob.shape, prove=False)                 # a first look: component_clearance settles it
                vol = 0.0
                if d.value <= 1e-6:
                    vol, _ = occ.common_volume(shp, ob.shape)
                rows.append({"body": body, "shape": shp, "obstacle": ob, "d": d, "volume": vol})
        out[ref] = rows
    return out


def _classify(ctx, d):
    v = np.array(d.p2) - np.array(d.p1)
    n = np.array(ctx.normal)
    L = np.linalg.norm(v)
    if L < 1e-9:
        return "contact"
    c = float(v @ n) / L
    return "above" if c > 0.7 else "below" if c < -0.7 else "beside"


def _slice_rows(ctx: Ctx, ref, side_slice, obst, cutoff):
    """Rows for the part of each body above the board top ('above') or below the bottom face ('below')."""
    T = ctx.board.thickness
    rows = Rows()
    for body, shp in ctx.bodies(ref):
        bb = body.bbox                       # board frame
        if side_slice == "above" and bb[5] <= T + 1e-6:
            continue
        if side_slice == "below" and bb[2] >= -1e-6:
            continue
        if side_slice == "above":
            cutter = occ.box((bb[0] - 1, bb[1] - 1, T), (bb[3] + 1, bb[4] + 1, max(bb[5], T) + 1))
        else:
            cutter = occ.box((bb[0] - 1, bb[1] - 1, min(bb[2], 0) - 1), (bb[3] + 1, bb[4] + 1, 0.0))
        vol, part = occ.common_volume(body.shape, cutter)
        if vol <= 1e-9:
            continue
        part_a = occ.moved(part, ctx.T)
        pb = occ.bbox(part_a)
        probe = ((pb[0] + pb[3]) / 2, (pb[1] + pb[4]) / 2, (pb[2] + pb[5]) / 2)
        for ob in obst:
            far = max(occ.box_distance(pb, ob.bbox), occ.lower_bound(pb, ob.shape, ob.shape, probe))
            if far > cutoff:
                rows.leave(ob.path, far)
                continue
            d = occ.distance(part_a, ob.shape, prove=False)
            v = 0.0
            if d.value <= 1e-6:
                v, _ = occ.common_volume(part_a, ob.shape)
            rows.append({"body": body, "shape": part_a, "obstacle": ob, "d": d, "volume": v,
                         "slice": side_slice})
    return rows


def _clear(ctx, f, ref, lack):
    """What would give a part the gap that a PASS takes, for every obstacle that is too close. Where the two share volume no amount is known: the extent of
    the shared volume (two rods that cross) is not how far one has to move."""
    if not lack:
        return ""
    x = lack[0]
    if x.seen is not None:
        said = unsure(x)
    elif x.need is None:
        thin = (f.measured or {}).get("overlap_extent_mm") if x.overlap else None
        said = (f"{x.who} and {ref} " + ("overlap" if x.overlap else "touch")
                + (f" (their shared volume is {thin:.3f} mm at its thinnest, which is not how far one has to move)" if thin is not None else "")
                + (f" near {near(x.at)}" if sum(y.path == x.path for y in lack) > 1 else "") + f": separate them, so that a gap of {amount(x.gap, x.least)} remains")
    else:
        c, by = float(np.array(x.way) @ np.array(ctx.normal)), amount(x.need, x.least)
        if c > 1 - 1e-6:
            said = f"raise {x.who} over {ref} by {by}, or use a part that is as much lower"
        elif c < -(1 - 1e-6):
            said = f"lower {x.who} under {ref} by {by}, or shorten the leads or the part by as much"
        else:
            # (the place, not the solid: an enclosure of one solid carries the board, which would move along)
            said = f"{x.who} has to give way near {_pt(x.at)} by {by} toward {toward(x.way)}, or {ref} as much the other way"
    return first(x) + said + others(lack)


@scoped
def component_clearance(ctx: Ctx, cfg: dict, pairs: dict, name="component_clearance", title=None, select=None,
                        side_slice=None) -> CheckResult:
    req = float(cfg.get("min_mm", 0.0))
    res = CheckResult(name, title or "Components against the enclosure", requirement={
        "kind": "min_clearance", "value_mm": req, "basis": cfg.get("basis", "declared"),
        "bodies": {"above": "the part of each body above the board's top face", "below": "the part of each body below "
                   "the board's bottom face", None: "whole bodies"}[side_slice]})
    parts = cfg.get("parts")
    sel_solids = None
    if parts:
        sel, unmatched = ctx.asm.select_all(parts)
        sel_solids = {s.path for s in sel}
        if unmatched:
            f = Finding(f"{name}/parts", name, "INCONCLUSIVE", "parts that are not in the assembly")
            f.reason("selector_unmatched", f"parts = {unmatched} of [checks.{name}] match nothing in the assembly: what they were to name was not looked at")
            f.evidence, f.action = {"class": "missing"}, "correct the names in the project file"
            res.findings.append(f)
    exact_red, pnorm, desc = ctx.stack(ON_PARTS)
    obst_all = ctx.obstacles(("enclosure", "fasteners", "modules"), cfg.get("state"))
    if sel_solids is not None:
        ctx.leave_out([o.path for o in obst_all if o.path not in sel_solids], f"not among the parts of [checks.{name}]")
        obst_all = [o for o in obst_all if o.path in sel_solids]
    # what this check looks at, and what its record names, is one list. The pairs were measured for all solids once: a state was ignored here, unlike in `lid` and `underside` (_slice_rows), and the
    # finding said "not checked: wall_b, absent in state 'open'" beside "FAIL U1 to wall_b" (independent review of the rc5 packages, N1)
    here = {o.path for o in obst_all}
    reach = asked(ctx, req, exact_red, pnorm)
    cutoff = look(ctx, req, exact_red, pnorm) if side_slice else pairs.cutoff
    if cutoff < reach:
        raise ValueError(f"the pairs were measured up to {cutoff} mm, and this check asks for {reach} mm")
    for ref, comp in sorted(ctx.components.items()):
        if select and not select(comp):
            continue
        if comp.evidence == "none":
            continue
        if comp.evidence == "missing":
            f = Finding(f"{name}/{ref}", name, "INCONCLUSIVE", f"{ref}: no geometry", subjects={"components": [ref]})
            f.reason("missing_model", f"{ref} ({comp.footprint.lib_id}): {comp.basis}; it is not treated as empty space")
            f.evidence = {"class": "missing"}
            f.info("missing", f"{ref}: 3D geometry ({comp.basis})")
            f.action = (f"add a STEP model to {ref}'s footprint, or declare an envelope or a model for it in the project "
                        f"file; see available_height for the space it may use")
            f.viewer = {"highlight": [f"component:{ref}"], "style": "missing"}
            res.findings.append(f)
            continue
        if side_slice:
            rows = _slice_rows(ctx, ref, side_slice, obst_all, cutoff)
            if not rows and not any((b.bbox[5] > ctx.board.thickness + 1e-6) if side_slice == "above" else (b.bbox[2] < -1e-6)
                                    for b in comp.bodies):
                continue
        else:
            rows = pairs.get(ref, Rows())
        left = min((v for k, v in rows.left.items() if k in here), default=math.inf)
        rows = [r for r in rows if r["obstacle"].path in here]
        if not rows:
            f = Finding(f"{name}/{ref}", name, "PASS", f"{ref}: nothing within {down(cutoff, 1)} mm",
                        subjects={"components": [ref]})
            f.evidence = {"class": comp.evidence, "geometry": [comp.basis]}
            f.measured = {"kind": "exact_distance", "value_mm": None, "note": f"no obstacle within {down(cutoff, 1)} mm as drawn"}
            if comp.proves:
                f.reason("clear", f"no obstacle within {down(cutoff, 1)} mm as drawn (exact lower bound), and {down(reach, 4):.4f} mm are asked for with the declared tolerances")
            else:
                f.verdict = "INCONCLUSIVE"
                f.reason("approximate_geometry", f"{ref}: {comp.basis}")
            res.findings.append(f)
            continue
        whole = None if len(comp.bodies) == 1 and not side_slice else occ.compound([s for _b, s in ctx.bodies(ref)])
        for r, (d, _a, _b) in zip(rows, settle([(r["d"], r["shape"], r["obstacle"].shape) for r in rows], reach + 1e-9)):
            r["d"] = d
            if d.value <= 1e-6 and not r["volume"]:                          # a contact that the first look had missed
                r["volume"], _ = occ.common_volume(r["shape"], r["obstacle"].shape)
        dec = decide(ctx, [Pair(r["obstacle"].name, r["obstacle"].path, r["shape"], r["obstacle"].shape, r["d"], r["volume"], exact_red, pnorm,
                                r["body"].evidence in ("exact", "envelope") and comp.proves,          # (a courtyard or a guessed height proves no distance)
                                r["body"].evidence == "exact", (f"{ref} ({r['body'].evidence})",), r, whole=whole) for r in rows], req, left - exact_red - pnorm)
        best = dec.pair.row
        d, ob, body, proves = best["d"], best["obstacle"], best["body"], dec.pair.proves
        overlap = best["volume"] > occ.VOLUME_EPS
        rel = _classify(ctx, dec.at or d)
        f = Finding(f"{name}/{ref}", name, "PASS", f"{ref} to {ob.name} ({rel})",
                    subjects={"components": [ref], "assembly_solids": [ob.path]})
        f.measured = {"kind": "exact_distance", "value_mm": r6(d.value), "relation": rel,
                      "overlap_volume_mm3": r6(best["volume"]) if overlap else 0.0, "overlap": overlap}
        f.evidence = {"class": body.evidence, "geometry": [body.source, f"{ob.path} (STEP B-rep)"],
                      "component_evidence": comp.evidence}
        f.info("measured" if comp.info_class == "measured" else comp.info_class, f"{ref}: {body.source}")
        f.info("measured", f"{ob.path}: STEP solid")
        f.info("declared", f"requirement {req} mm ({cfg.get('basis', 'declared')})")
        for dd in desc:
            f.info("declared", f"tolerance {dd['tolerance']} {dd['value_mm']}")
        tell(f, dec, desc, ctx, (f"component:{ref}",))
        for n in comp.notes:
            if "scale" in n:
                if f.verdict == "PASS":
                    f.verdict = "INCONCLUSIVE"
                f.reason("model_scale_suspect", n)
        if overlap:
            try:
                _, common_ = occ.common_volume(best["shape"], ob.shape)
                cb_ = occ.bbox_tight(occ.moved(common_, np.linalg.inv(ctx.T)))
                ext = [cb_[3] - cb_[0], cb_[4] - cb_[1], cb_[5] - cb_[2]]
                f.measured["overlap_extent_mm"] = r6(min(ext))
                f.measured["overlap_box_board_frame_mm"] = r6(list(ext))
            except occ.KernelError:
                pass
        if f.verdict == "FAIL" and overlap:
            f.reason("interference", f"{ref} shares {best['volume']:.4f} mm3 with {ob.name}"
                     + (f" (reaching {f.measured['overlap_extent_mm']:.4f} mm in)" if f.measured.get("overlap_extent_mm") is not None else ""))
        if f.verdict != "PASS":
            f.action = _clear(ctx, f, ref, dec.lacks(ctx, req))
            if not proves:
                f.action += (". " if f.action else "") + f"The geometry of {ref} ({comp.evidence}) proves no PASS: give it a model or a declared envelope"
        f.viewer = {"highlight": [f"component:{ref}", f"solid:{ob.path}"], "segments": [f.location["points"][-2:]]}
        res.findings.append(f)
    return res


@scoped
def available_height(ctx: Ctx, cfg: dict, refs) -> CheckResult:
    """Exact headroom above (top side) or below (bottom side) each listed part's region: the nearest enclosure material
    inside the region's prism, from a Boolean common with every obstacle. Informational for parts without geometry."""
    res = CheckResult("available_height", "Space above or below parts (exact, from the enclosure)")
    obst = ctx.obstacles(("enclosure", "fasteners", "modules"), cfg.get("state"))
    T = ctx.board.thickness
    H = float(cfg.get("max_mm", 60.0))
    for ref in refs:
        comp = ctx.components[ref]
        poly = comp.region_polygon()
        if not poly or len(poly) < 3:
            continue
        top = comp.side == "top"
        prism_b = occ.polygon_prism(poly, T, T + H) if top else occ.polygon_prism(poly, -H, 0.0)
        prism = occ.moved(prism_b, ctx.T)
        pbb = occ.bbox(prism)
        best, who = None, None
        Tinv = np.linalg.inv(ctx.T)
        for ob in obst:
            if occ.box_distance(pbb, ob.bbox) > 0:
                continue
            vol, sh = occ.common_volume(prism, ob.shape)
            if vol <= 1e-7:
                continue
            lb = occ.bbox_tight(occ.moved(sh, Tinv))
            h = (lb[2] - T) if top else (-lb[5])
            if best is None or h < best:
                best, who = h, ob
        f = Finding(f"available_height/{ref}", res.check,
                    "PASS" if comp.evidence in ("exact", "envelope") else "INCONCLUSIVE",
                    f"{ref}: {'height' if top else 'depth'} available over its region",
                    subjects={"components": [ref], "assembly_solids": [who.path] if who else []})
        f.measured = {"kind": "exact_headroom", "value_mm": r6(best) if best is not None else None,
                      "limit": who.path if who else None, "region": "courtyard or body outline"}
        f.evidence = {"class": "exact", "geometry": ["enclosure solids (exact Boolean with the region prism)"]}
        f.info("measured", "enclosure geometry over the part's region")
        if best is not None and best <= 0.01:
            f.reason("enters_at_board_level", f"{who.name} enters the region at board level (the region reaches past it "
                                              f"laterally); the headroom over the rest of the region is larger")
        if comp.evidence == "courtyard":
            f.reason("approximate_geometry", f"{ref} is approximated by its courtyard: informational only")
        if comp.evidence == "missing":
            f.info("missing", f"{ref}: part geometry")
            f.reason("missing_model", f"{ref} has no geometry; "
                     + (f"{down(best, 3):.3f} mm are open {'above' if top else 'below'} the board there, and the clearance that is required comes off that"
                        if best is not None else f"nothing is within {H} mm there"))
        else:
            f.reason("report", f"{ref} ({comp.evidence}) height {comp.height_mm:.3f} mm; available "
                     + (f"{down(best, 3):.3f} mm" if best is not None else f">{H} mm"))
        f.viewer = {"highlight": [f"component:{ref}"]}
        res.findings.append(f)
    return res


def tht_protrusions(ctx: Ctx, length: float, basis: str):
    """Declared lead protrusion bodies under through-hole parts that have no exact model (KiCad models of THT parts
    normally include their leads): one cylinder per plated hole, the drill diameter, ``length`` below the board."""
    added = []
    for ref, comp in ctx.components.items():
        if comp.footprint.mounting_type != "through_hole" or comp.evidence in ("none", "missing"):
            continue
        # exact models that already reach below the board carry their own leads; anything else gets the declaration
        if any((b.bbox[2] < -1e-3 if comp.side == "top" else b.bbox[5] > ctx.board.thickness + 1e-3) for b in comp.bodies):
            continue
        for p in comp.footprint.pads:
            if p.type != "thru_hole" or not p.drill:
                continue
            d = max(p.drill)
            if comp.side == "top":
                sh = occ.cylinder((p.x, p.y, -length), (0, 0, 1), d / 2, length)
            else:
                sh = occ.cylinder((p.x, p.y, ctx.board.thickness), (0, 0, 1), d / 2, length)
            b = Body(sh, "envelope", f"declared lead protrusion {length} mm ({basis})")
            b.bbox = occ.bbox(sh)
            comp.bodies.append(b)
            added.append(ref)
        ctx._moved.pop(ref, None)
    return sorted(set(added))


# ---------------------------------------------------------------------------------------------------- keepouts
def keepouts(ctx: Ctx, cfg: dict) -> CheckResult:
    res = CheckResult("keepouts", "Mechanical keepouts (KiCad rule areas and declared regions)")
    b = ctx.board
    # 1. KiCad rule areas that forbid footprints, against courtyards on the same side
    for k in b.keepouts:
        if k.rules.get("footprints") != "not_allowed":
            continue
        sides = set()
        for ly in k.layers:
            if ly.startswith("F.") or ly in ("*.Cu", "F&B.Cu"):
                sides.add("top")
            if ly.startswith("B.") or ly in ("*.Cu", "F&B.Cu"):
                sides.add("bottom")
        for lp in k.loops:
            kp = lp.points(0.01)
            for ref, fp in b.footprints.items():
                if fp.side not in sides or ref == k.owner:
                    continue
                cy = fp.courtyard_polygon()
                if not cy:
                    continue
                if g.polygons_intersect(cy, kp):
                    f = Finding(f"keepouts/kicad/{k.name or k.owner}/{ref}", res.check, "FAIL",
                                f"{ref} courtyard inside the footprint keepout {k.name or '(' + k.owner + ')'}",
                                subjects={"components": [ref], "keepout": k.name or k.owner})
                    f.evidence = {"class": "design_data", "geometry": ["courtyard and rule area from the board file"]}
                    f.info("measured", "courtyard and keepout polygons from the board file")
                    f.reason("keepout_violation", "a footprint courtyard overlaps a rule area that forbids footprints")
                    f.action = f"move {ref} out of the keepout or change the rule area"
                    res.findings.append(f)
    # 2. declared mechanical keepouts: no body above max_height inside the region
    T = b.thickness
    for i, kd in enumerate(cfg.get("regions", []), 1):
        name = kd.get("name", f"region {i}")
        side = kd.get("side", "top")
        hmax = float(kd.get("max_height_mm", 0.0))
        if "polygon" in kd:
            poly = [(float(x), -float(y)) for x, y in kd["polygon"]]
        elif "circle" in kd:
            c = kd["circle"]
            cx, cy = (b.footprints[c["around"]].x, b.footprints[c["around"]].y) if "around" in c else (c["x"], -c["y"])
            r = float(c["radius_mm"])
            poly = [(cx + r * math.cos(t * math.pi / 32), cy + r * math.sin(t * math.pi / 32)) for t in range(64)]
            poly = [(cx + (px - cx) / math.cos(math.pi / 64), cy + (py - cy) / math.cos(math.pi / 64)) for px, py in poly]
        else:
            raise SetupError(f"[checks.keepouts] {name}: a region needs a polygon or a circle", "bad_project")
        zlo, zhi = (T + hmax, T + 200) if side == "top" else (-200, -hmax)
        region = occ.moved(occ.polygon_prism(poly, zlo, zhi), ctx.T)
        rbb = occ.bbox(region)
        # the tallest material inside the region (informational, also when it stays under the limit)
        full = occ.moved(occ.polygon_prism(poly, T, T + 200) if side == "top" else occ.polygon_prism(poly, -200, 0.0), ctx.T)
        fbb = occ.bbox(full)
        tallest = (None, None)
        Tinv_ = np.linalg.inv(ctx.T)
        for ref_, comp_ in ctx.components.items():
            if comp_.side != side or comp_.evidence in ("none", "missing"):
                continue
            for body_, shp_ in ctx.bodies(ref_):
                if occ.box_distance(body_.abox, fbb) > 0:
                    continue
                vol_, com_ = occ.common_volume(shp_, full)
                if vol_ <= 1e-9:
                    continue
                cb_ = occ.bbox_tight(occ.moved(com_, Tinv_))
                hgt = (cb_[5] - T) if side == "top" else (-cb_[2])
                if tallest[0] is None or hgt > tallest[0]:
                    tallest = (hgt, ref_)
        for ref, comp in sorted(ctx.components.items()):
            if comp.evidence == "none" or ref in kd.get("allow", []):
                continue
            if comp.evidence == "missing":
                if comp.side != side:
                    continue
                rp = comp.region_polygon()
                if rp and g.polygons_intersect(rp, poly):
                    f = Finding(f"keepouts/{name}/{ref}", res.check, "INCONCLUSIVE", f"{ref} (no geometry) in {name}",
                                subjects={"components": [ref], "keepout": name})
                    f.reason("missing_model", f"{ref} has no geometry and its region overlaps {name} "
                                              f"(max height {hmax} mm)")
                    f.evidence = {"class": "missing"}
                    res.findings.append(f)
                continue
            for body, shp in ctx.bodies(ref):
                if occ.box_distance(body.abox, rbb) > 0:
                    continue
                vol, _ = occ.common_volume(shp, region)
                if vol <= occ.VOLUME_EPS:
                    continue
                f = Finding(f"keepouts/{name}/{ref}", res.check, "PASS", f"{ref} above {hmax} mm in {name}",
                            subjects={"components": [ref], "keepout": name})
                f.measured = {"kind": "volume_in_keepout_mm3", "value": r6(vol)}
                f.evidence = {"class": body.evidence, "geometry": [body.source]}
                f.info("declared", f"keepout {name}: max height {hmax} mm ({kd.get('basis', 'declared')})")
                if body.evidence == "exact":
                    f.verdict = "FAIL"
                    f.reason("keepout_violation", f"{ref} has {vol:.4f} mm3 of material in {name} above {hmax} mm")
                    f.action = f"move {ref} out of {name} or use a part lower than {hmax} mm"
                else:
                    f.verdict = "INCONCLUSIVE"
                    f.reason("envelope_overlap" if body.evidence == "envelope" else "approximate_geometry",
                             f"{ref}'s {body.evidence} geometry enters {name}; not a demonstrated violation")
                res.findings.append(f)
                break
            else:
                if comp.side == side and any(body.evidence == "courtyard" for body in comp.bodies) and g.polygons_intersect(comp.region_polygon(), poly):
                    f = Finding(f"keepouts/{name}/{ref}", res.check, "INCONCLUSIVE", f"{ref} (courtyard only) in {name}", subjects={"components": [ref], "keepout": name})
                    f.reason("approximate_geometry", f"{ref}: {comp.basis}: how high it is in {name} is not known (max height {hmax} mm)")
                    f.evidence = {"class": "courtyard"}
                    res.findings.append(f)
        for x in res.findings:
            if x.id.startswith(f"keepouts/{name}/") and tallest[0] is not None:
                x.measured = {**(x.measured or {}), "tallest_in_region_mm": r6(tallest[0]), "tallest_ref": tallest[1]}
        if not any(x.id.startswith(f"keepouts/{name}/") for x in res.findings):
            f = Finding(f"keepouts/{name}", res.check, "PASS", f"{name}: clear")
            f.reason("clear", f"no modeled part enters {name} above {hmax} mm"
                     + (f"; tallest material inside it: {tallest[1]} at {tallest[0]:.3f} mm" if tallest[0] is not None else ""))
            f.evidence = {"class": "exact"}
            f.measured = {"limit_mm": hmax, "tallest_in_region_mm": r6(tallest[0]), "tallest_ref": tallest[1]}
            res.findings.append(f)
    return res
