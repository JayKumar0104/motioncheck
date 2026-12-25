"""Planar seats and continuous lift-off verification (phase6/SPEC.md section 2).

Interfaces (phase6/PLAN.md; signatures owned by the lead, bodies by the seat lane):
  parse_seats(d, prj, *, err, num, vec3, alias_list) -> {name: SeatDef}       (called by procedure.parse_procedures)
  parse_lift_off(ov, op, prj, seats, *, err, num, vec3, one_alias, alias_list, w) (called by procedure._parse_op)
  semantic_seat(prj, seat_id) -> dict      declared keys of a seat, for the operation's semantic_sha256
  resolve_seat(seat, scene, matches) -> dict   the measured binding record (SPEC6 2.2), per pair and side
  binding_seat(record) -> list             the compact binding entries (context.binding.seat)
  run_lift_off(prj, req, scene, matches, progress, budget) -> (result, items, LiftOffContext)
                                           (called by project._run_requirement for req.kind == "lift_off")

The certificate (SPEC6 2.4) as implemented here. M = the moving solid(s), B = the base solid(s), n the seat normal,
z0 the seat plane offset (the declared moving faces' common plane), pose t = translation t*n, t in [0, T].
  (a) Seated pose. Boolean common volume of M and B (<= 1e-3 mm^3, else a verified penetration whose interval is
      bracketed by bisection on the Boolean, with the faces that bound the overlap). Every face pair within 1e-4 mm
      is classified: seat (a declared pair), undeclared (an area contact in the seat plane that is not declared),
      penetration (both faces bound a verified overlap), patch_boundary (every BRepExtrema solution point within
      1e-6 mm of a declared moving face and of a declared base face), undeclared otherwise. With a declared face
      unresolved, a touching pair that is neither seat nor patch_boundary is `unbound` (SPEC6 P6-E3): INCONCLUSIVE
      with the unresolved face's code, never a FAIL; penetration still FAILs.
      Deviation (fail-closed, beyond the SPEC): BRepExtrema reports a line contact by its end points only, so the
      pair's Boolean section is sampled too (vertices, five points per edge); a contact point off the declared faces
      makes the pair `unclassified` (INCONCLUSIVE seat_unsupported: contact only through the declared faces is not
      certified), never a FAIL.
  (b) Seat-plane separation (SPEC6 P6-E2). M and B are split at the seat plane by Boolean commons with half-space
      prisms (replay.lift_off_halfspace / lift_off_clip_solid): M+ = M n {x.n >= z0}, M- = M n {x.n <= z0}, B+, B-.
      The split is verified (piece volumes sum to the solid's within 1e-6 relative + 1e-6 mm^3; each piece's exact
      support extent on its side of the plane within 1e-6 mm), else INCONCLUSIVE kernel_failure. M+ against B- is
      separated: apart by >= t - 2e-6 at pose t, distances never shrink (by at most 4e-12 mm^2 in the square).
      For the per-contact sliding rule the touching original face pairs are examined on their parts on either side
      of the plane (faces crossing the plane are cut by it, verified by support extent and area): a contact that
      lies only between an above part of M and a below part of B is separated.
  (c) Near-seat floor g over [0, z_n]: exact t = 0 distances of every original face pair within max(z_n, g + band)
      that is not seat / patch_boundary / penetration, then engine.PairSearch (the 1-Lipschitz interval search and
      its proof rules, unchanged) on the pieces M- against B and M+ against B+. A piece pair that holds a touching
      part pair whose contact is seat or patch_boundary (sliding contact, INCONCLUSIVE seat_unsupported) is searched
      on its face parts without those part pairs (engine.PairSearch on face compounds: exact B-rep distance between
      the sets, no Boolean, no containment test), so failures elsewhere are still found.
  (d) Clear segment [z_n, T]: engine.PairSearch on whole solids, M against B, floor min_clearance_mm.
  (e) Other obstacles over [0, T]: engine.PairSearch on whole solids, floor min_clearance_mm.
  (f) No face pair of M and B touches on (0, T] and the solids are disjoint at T (d), so their interiors stay
      disjoint on (0, T]; (g) the reverse traversal is the same set of poses.
PASS needs (a)-(e) proved and the allowance granted; FAIL needs a verified witness; everything else is
INCONCLUSIVE with a reason. A failed kernel query is never a PASS. Witnesses (family "lift_off") are measured with
replay.lift_off_shape / lift_off_measure, the functions `motioncheck replay` uses, at exactly the written pose.
"""
from __future__ import annotations

import math
import re
import time

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape, BRepExtrema_SupportType
from OCP.BRepGProp import BRepGProp
from OCP.Extrema import Extrema_ExtFlag_MIN
from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder,
                         GeomAbs_OffsetSurface, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_SurfaceOfExtrusion,
                         GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.gp import gp_Pnt

from . import engine as _engine
from .errors import EvaluationError, SetupError
from .project_types import LiftOffContext, SeatDef, SeatLevelDef, SeatPairDef, pair_key, solid_key
from .step_loader import bbox as _bnd, limits as _limits

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
SEAT_KEYS = {"moving", "base", "normal", "basis", "note", "pair", "support"}   # support: phase12/SPEC.md P12-E1
PAIR_KEYS = {"name", "moving_near_mm", "base_near_mm", "note"}
LEVEL_KEYS = {"name", "offset_mm", "gap_mm", "basis", "note"}      # phase8/SPEC.md 1.1: [[seats.NAME.level]]
LEVEL_SEP_MM = 1e-3       # phase8/SPEC.md 1.1: two levels closer than this are one plane
GAP_MIN_MM = 1e-4         # phase8/SPEC.md 1.1, P8-E3 6: gap_mm is 0 or > 1e-4
LIFT_OFF_KEYS = {"seat", "to_mm", "near_seat_mm", "near_seat_floor_mm", "obstacles", "exclude", "direction"}
_VAR_PAIR_KEYS = {"height_mm", "contact"}           # phase7/SPEC.md 2.1, only with a [seats.NAME.variation] table
CONTACT_TOL = 1e-4


def parse_seats(d, prj, *, err, num, vec3, alias_list):
    """[seats.NAME] tables -> {name: SeatDef}. Problems raise err(message, code) before any geometry."""
    raw = d.get("seats") or {}
    if not isinstance(raw, dict):
        raise err("[seats] must be a table of seat tables")
    out = {}
    for name, sv in raw.items():
        w = f"[seats.{name}]"
        if not NAME_RE.match(name):
            raise err(f"seat name {name!r} must be lower case letters, digits and _")
        if not isinstance(sv, dict):
            raise err(f"{w} must be a table")
        extra = set(sv) - SEAT_KEYS - {"variation", "level"}  # phase7/SPEC.md 2.1 variation; phase8/SPEC.md 1.1 level
        if extra:
            raise err(f"{w}: unknown key(s) {sorted(extra)} (known: {sorted(SEAT_KEYS)})", "unknown_key")
        al = {}
        groups = getattr(prj, "groups", None) or {}         # phase8/SPEC.md 2.1: a seat side may be a group
        for k in ("moving", "base"):
            if k not in sv:
                raise err(f"{w}: missing {k} (one part alias)")
            lst = alias_list(sv[k], f"{w}: {k}", groups_ok=True) if groups else alias_list(sv[k], f"{w}: {k}")
            if len(lst) != 1:
                raise err(f"{w}: {k} must be one part alias")
            if lst[0] not in groups and prj.parts[lst[0]].many:
                raise err(f"{w}: {k} must name one part (alias {lst[0]!r} has many = true)")
            al[k] = lst[0]
        if al["moving"] == al["base"]:
            raise err(f"{w}: moving and base must be different parts")
        if groups and (al["moving"] in groups or al["base"] in groups):
            from .groups import expand
            both = [a for a in expand(groups, al["moving"]) if a in expand(groups, al["base"])]
            if both:
                raise err(f"{w}: moving and base share {', '.join(both)}; they must share no solid (phase8/SPEC.md 2.1)",
                          "bad_range")
        if "normal" not in sv:
            raise err(f"{w}: missing normal (the base seat faces' outward normal = the lift direction)")
        n = tuple(vec3(sv["normal"], f"{w}: normal"))
        basis = sv.get("basis")
        if basis is not None and (not isinstance(basis, str) or not basis.strip()):
            raise err(f"{w}: basis must be a short text")
        pairs_raw = sv.get("pair") or []
        if not isinstance(pairs_raw, list) or not pairs_raw:
            raise err(f"{w}: needs at least one [[seats.{name}.pair]] with moving_near_mm and base_near_mm")
        levels = _parse_levels(name, sv, err=err, num=num) if "level" in sv else None
        pairs, names = [], set()
        for i, pv in enumerate(pairs_raw, 1):
            pw = f"{w} pair {i}"
            if not isinstance(pv, dict):
                raise err(f"{pw} must be a table")
            extra = set(pv) - PAIR_KEYS - _VAR_PAIR_KEYS        # phase 7: height_mm, contact (seat_variation)
            if levels is not None:
                extra -= {"level"}
            if extra:
                if "level" in extra:
                    raise err(f"{pw}: level is used only when the seat declares [[seats.{name}.level]] tables",
                              "unknown_key")
                raise err(f"{pw}: unknown key(s) {sorted(extra)} (known: {sorted(PAIR_KEYS)})", "unknown_key")
            pname = pv.get("name", f"pair_{i}")
            if not isinstance(pname, str) or not NAME_RE.match(pname):
                raise err(f"{pw}: name {pname!r} must be lower case letters, digits and _")
            if pname in names:
                raise err(f"{w}: duplicate pair name {pname!r}", "duplicate_id")
            names.add(pname)
            pts = {}
            for k in ("moving_near_mm", "base_near_mm"):
                v = pv.get(k)
                if not isinstance(v, list) or len(v) != 3:
                    raise err(f"{pw}: {k} must be three numbers (mm), a point on the face", "bad_range")
                pts[k] = tuple(num(x, f"{pw}: {k} component") for x in v)
            lvl = None
            if levels is not None:
                lvl = pv.get("level")
                known = [lv.name for lv in levels]
                if not isinstance(lvl, str) or lvl not in known:
                    raise err(f"{pw}: level must name a declared level of [seats.{name}] ({', '.join(known)}); got "
                              f"{lvl!r}", "unknown_level")
            pairs.append(SeatPairDef(name=pname, moving_near_mm=pts["moving_near_mm"],
                                     base_near_mm=pts["base_near_mm"], raw=dict(pv), level=lvl))
        if levels is not None:
            for lv in levels:
                if not any(p.level == lv.name for p in pairs):
                    raise err(f"{w}: level {lv.name!r} has no pair (every level needs at least one "
                              f"[[seats.{name}.pair]] with level = {lv.name!r})", "bad_range")
        support = sv.get("support", "faces")                 # phase12/SPEC.md P12-E1: declared planar support region
        if support not in ("faces", "region"):
            raise err(f"{w}: support must be \"faces\" (each contact a declared pair) or \"region\" (the declared base "
                      f"faces form a planar support region); got {support!r}", "bad_range")
        if support == "region" and (levels is not None or "variation" in sv):
            raise err(f"{w}: support = \"region\" is not supported with seat levels or a variation table",
                      "seat_unsupported")
        from . import seat_variation as _variation
        var = _variation.parse_variation(name, sv, pairs, pairs_raw, err=err, num=num)
        out[name] = SeatDef(id=name, moving=al["moving"], base=al["base"], normal=n, pairs=pairs,
                            basis=basis.strip() if isinstance(basis, str) else None,
                            raw={k: v for k, v in sv.items() if k not in ("pair", "level")}, variation=var,
                            levels=levels)
    return out


def _parse_levels(name, sv, *, err, num):
    """[[seats.NAME.level]] tables -> [SeatLevelDef] (phase8/SPEC.md 1.1, P8-E3 6). Raises err before any geometry."""
    w = f"[seats.{name}]"
    raw = sv.get("level")
    if not isinstance(raw, list) or not raw:
        raise err(f"{w}: level must be one or more [[seats.{name}.level]] tables")
    out, seen = [], set()
    for i, lv in enumerate(raw, 1):
        lw = f"{w} level {i}"
        if not isinstance(lv, dict):
            raise err(f"{lw} must be a table")
        extra = set(lv) - LEVEL_KEYS
        if extra:
            raise err(f"{lw}: unknown key(s) {sorted(extra)} (known: {sorted(LEVEL_KEYS)})", "unknown_key")
        lname = lv.get("name")
        if not isinstance(lname, str) or not NAME_RE.match(lname):
            raise err(f"{lw}: name {lname!r} must be lower case letters, digits and _")
        if lname in seen:
            raise err(f"{w}: duplicate level name {lname!r}", "duplicate_id")
        seen.add(lname)
        if "offset_mm" not in lv:
            raise err(f"{lw}: missing offset_mm (the level's elevation n.x at the CAD pose)", "bad_range")
        off = num(lv["offset_mm"], f"{lw}: offset_mm")
        gap = 0.0
        if "gap_mm" in lv:
            gap = num(lv["gap_mm"], f"{lw}: gap_mm", lo=0.0)
            if 0.0 < gap <= GAP_MIN_MM:
                raise err(f"{lw}: gap_mm ({gap:g}) must be 0 (the level touches) or more than {GAP_MIN_MM:g} mm "
                          "(a standoff)", "bad_range")
        basis = lv.get("basis")
        if basis is not None and (not isinstance(basis, str) or not basis.strip()):
            raise err(f"{lw}: basis must be a short text")
        out.append(SeatLevelDef(name=lname, offset_mm=off, gap_mm=gap,
                                basis=basis.strip() if isinstance(basis, str) else None, raw=dict(lv)))
    for a in range(len(out)):
        for b in range(a + 1, len(out)):
            if abs(out[a].offset_mm - out[b].offset_mm) <= LEVEL_SEP_MM:
                raise err(f"{w}: levels {out[a].name!r} and {out[b].name!r} differ in offset_mm by "
                          f"{abs(out[a].offset_mm - out[b].offset_mm):g} mm (needs more than {LEVEL_SEP_MM:g} mm: "
                          "closer levels are one plane)", "bad_range")
    return out


def multi_level(sd):
    """phase8/SPEC.md 1.3, P8-E2 1: the multi-level certificate (and the 1.5 optimizations) apply to a seat with at
    least two levels or a standoff level. A seat without levels, or with one level at gap 0, is the phase-6 case."""
    lv = getattr(sd, "levels", None) or []
    return len(lv) >= 2 or any(x.gap_mm > 0.0 for x in lv)


def parse_lift_off(ov, op, prj, seats, *, err, num, vec3, one_alias, alias_list, w):
    """Fill a lift_off OperationDef (SPEC6 2.3): op.seat, op.aliases (moving, base, obstacles, exclude), op.values
    (from_mm = 0, to_mm, near_seat_mm, near_seat_floor_mm, direction = the seat normal). min_clearance_mm and band_mm
    are already in op.values (procedure._parse_op)."""
    sid = ov.get("seat")
    if not isinstance(sid, str) or sid not in seats:
        raise err(f"{w}: seat must name a seat in [seats] ({', '.join(seats) or 'none declared'})", "unknown_seat")
    sd = seats[sid]
    op.seat = sid
    v = op.values
    for k in ("to_mm", "near_seat_mm", "near_seat_floor_mm"):
        if k not in ov:
            raise err(f"{w}: missing {k}")
    v["to_mm"] = num(ov["to_mm"], f"{w}: to_mm", lo=0.0, lo_incl=False)
    v["near_seat_mm"] = num(ov["near_seat_mm"], f"{w}: near_seat_mm", lo=0.0, lo_incl=False)
    v["near_seat_floor_mm"] = num(ov["near_seat_floor_mm"], f"{w}: near_seat_floor_mm", lo=0.0, lo_incl=False)
    v["from_mm"] = 0.0
    T, band = v["min_clearance_mm"], v["band_mm"]
    if not v["to_mm"] > v["near_seat_mm"]:
        raise err(f"{w}: to_mm ({v['to_mm']:g}) must exceed near_seat_mm ({v['near_seat_mm']:g})", "bad_range")
    if v["near_seat_mm"] < T + band - 1e-12:
        raise err(f"{w}: near_seat_mm ({v['near_seat_mm']:g}) must be at least min_clearance_mm + band_mm "
                  f"({T + band:g}): beyond the near-seat interval the base is held to the floor", "bad_range")
    g = v["near_seat_floor_mm"]
    if not (CONTACT_TOL + band < g <= T + 1e-12):
        raise err(f"{w}: near_seat_floor_mm ({g:g}) must exceed contact tolerance + band ({CONTACT_TOL + band:g}) "
                  f"and be at most min_clearance_mm ({T:g})", "bad_range")
    n = list(sd.normal)
    v["direction"] = n
    for lv in getattr(sd, "levels", None) or []:         # phase8/SPEC.md 1.1: a standoff below the near-seat floor
        if lv.gap_mm > 0.0 and not (lv.gap_mm + band < g):
            raise err(f"{w}: level {lv.name!r} of seat {sid!r} has gap_mm {lv.gap_mm:g}; gap_mm + band_mm "
                      f"({lv.gap_mm + band:g}) must be below near_seat_floor_mm ({g:g}): a standoff at or above the "
                      "near-seat floor needs no seat exemption", "bad_range")
    if "direction" in ov:
        d = vec3(ov["direction"], f"{w}: direction")
        v["requested_direction"] = list(d)      # checked at evaluation: not parallel -> seat_unsupported
    op.aliases = {"moving": [sd.moving], "base": [sd.base],
                  "obstacles": alias_list(ov.get("obstacles", "*"), f"{w}: obstacles", allow_star=True)}
    if "exclude" in ov:
        op.aliases["exclude"] = alias_list(ov["exclude"], f"{w}: exclude") if ov["exclude"] else []


def semantic_seat(prj, seat_id):
    """Declared keys of a seat (part of the operation's semantic_sha256)."""
    sd = prj.seats[seat_id]

    def sel(a):
        if a in (getattr(prj, "groups", None) or {}):        # phase8/SPEC.md P8-E1 item 6
            from .groups import selector
            return selector(prj, a)
        pd = prj.parts[a]
        return {"input": pd.input, "select": list(pd.select), "many": pd.many}
    out = {"moving": sel(sd.moving), "base": sel(sd.base), "normal": [round(float(x), 12) + 0.0 for x in sd.normal],
           "pairs": [{"name": p.name, "moving_near_mm": list(p.moving_near_mm), "base_near_mm": list(p.base_near_mm)}
                     for p in sd.pairs]}
    if getattr(sd, "levels", None) is not None:             # phase8/SPEC.md 1.2, P8-E1 6: only when declared
        out["levels"] = [{"name": lv.name, "offset_mm": float(lv.offset_mm), "gap_mm": float(lv.gap_mm)}
                         for lv in sd.levels]
        for e, p in zip(out["pairs"], sd.pairs):
            e["level"] = p.level
    if getattr(sd, "variation", None) is not None:          # phase7/SPEC.md 2.1: only when declared (phase-6 hashes kept)
        from .seat_variation import semantic_variation
        out["variation"] = semantic_variation(sd.variation)
    if (sd.raw or {}).get("support") is not None:           # phase12/SPEC.md P12-E1: only when declared
        out["support"] = sd.raw["support"]
    return out




# =============================================================================================
# constants (SPEC6 2.2 - 2.4)
# =============================================================================================

NEAR_TOL = 0.5            # mm: a seat face passes within this of its near point
NORMAL_TOL = 1e-6         # |outward normal - wanted normal|
AMBIG_TOL = 1e-4          # mm: two qualifying faces this close to the minimum distance are ambiguous
TIE_TOL = 1e-9            # mm: faces at the same distance from a near point (choosing f*)
OFFSET_TOL = 1e-4         # mm: plane offsets that agree (a seated pair; one seat plane)
AREA_TOL = 1e-4           # mm^2: 2D overlap area of a seated pair / of an undeclared area contact
VOL_TOL = 1e-3            # mm^3: common volume above this is a verified penetration
SEP_EPS = 1e-6            # mm: above / below against the seat plane
PATCH_TOL = 1e-6          # mm: an extremal solution point lies on a declared face's closure
PARALLEL_TOL = 1e-6       # |unit(requested direction) - n|
BISECT_RES = 0.002        # mm: the end of a penetration interval is bracketed to this (engine boundary_res)
FRAME = ("assembly frame of input slot 1, mm; t = translation along the seat normal from the CAD-seated pose")
NOT_CLAIMED = ["fit range of printed parts", "screw withdrawal"]
REVERSE_CLAIM = ("the same poses traversed downward from t = {T:g} mm onto the seat: the part can be lowered onto the "
                 "declared seat along -n with contact only at t = 0, through the declared face pairs")

_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
_as_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
_as_vertex = getattr(TopoDS, "Vertex_s", None) or TopoDS.Vertex
_SURF = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone", GeomAbs_Sphere: "sphere",
         GeomAbs_Torus: "torus", GeomAbs_BezierSurface: "Bezier surface", GeomAbs_BSplineSurface: "B-spline surface",
         GeomAbs_SurfaceOfRevolution: "surface of revolution", GeomAbs_SurfaceOfExtrusion: "surface of extrusion",
         GeomAbs_OffsetSurface: "offset surface"}


# =============================================================================================
# small helpers
# =============================================================================================

def _unit(v):
    n = math.sqrt(sum(float(x) * float(x) for x in v))
    if not n > 0:
        raise SetupError("a direction has zero length", code="bad_range")
    return [float(x) / n for x in v]


def _dot(a, b):
    return sum(float(a[i]) * float(b[i]) for i in range(3))


def _r(x, k=6):
    return None if x is None else round(float(x), k) + 0.0


def _rv(v, k=6):
    return None if v is None else [_r(x, k) for x in v]


def _pt(p):
    return [p.X(), p.Y(), p.Z()]


def _vertex(p):
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*[float(c) for c in p])).Vertex()


def _ext(a, b, multi=False):
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.SetMultiThread(multi)
    d.LoadS1(a)
    d.LoadS2(b)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        return None
    return d


def _support_point(d, k, which):
    """A solution point rebuilt from its support (vertex, edge parameter or face parameters): OCCT 7.8 leaves
    PointOnShape unset, (0, 0, 0), for some IsOnEdge solutions of face pairs."""
    st = d.SupportTypeShape1(k) if which == 1 else d.SupportTypeShape2(k)
    sh = d.SupportOnShape1(k) if which == 1 else d.SupportOnShape2(k)
    if st == BRepExtrema_SupportType.BRepExtrema_IsVertex:
        return _pt(BRep_Tool.Pnt_s(_as_vertex(sh)))
    if st == BRepExtrema_SupportType.BRepExtrema_IsOnEdge:
        t = d.ParOnEdgeS1(k) if which == 1 else d.ParOnEdgeS2(k)
        t = t[0] if isinstance(t, tuple) else t
        return _pt(BRepAdaptor_Curve(_as_edge(sh)).Value(t))
    uv = d.ParOnFaceS1(k) if which == 1 else d.ParOnFaceS2(k)
    return _pt(BRepAdaptor_Surface(_face(sh)).Value(uv[0], uv[1]))


def _consistent(d):
    """[(point on a, point on b)] for every solution, each pair Value() apart within 1e-6 mm (a point the kernel
    left unset is rebuilt from its support); None if a solution cannot be made consistent (a failed query)."""
    val = d.Value()
    out = []
    for k in range(1, d.NbSolution() + 1):
        p1, p2 = _pt(d.PointOnShape1(k)), _pt(d.PointOnShape2(k))
        if abs(math.dist(p1, p2) - val) > 1e-6:
            try:
                p1, p2 = _support_point(d, k, 1), _support_point(d, k, 2)
            except Exception:  # noqa: BLE001
                return None
            if abs(math.dist(p1, p2) - val) > 1e-6:
                return None
        out.append((p1, p2))
    return out


def _dist(a, b, multi=False):
    """(distance, point on a, point on b), or None when the query fails."""
    try:
        d = _ext(a, b, multi)
        if d is None:
            return None
        sols = _consistent(d)
    except Exception:  # noqa: BLE001 - a kernel failure is reported, never read as clear
        return None
    if not sols:
        return None
    return d.Value(), sols[0][0], sols[0][1]


def _solutions(a, b):
    """Every extremal solution [(point on a, point on b)], or None when the query fails."""
    try:
        d = _ext(a, b)
        if d is None:
            return None
        return _consistent(d)
    except Exception:  # noqa: BLE001
        return None


def _section_points(a, b):
    """Points of the Boolean section of two shapes: its vertices and five points along each of its edges ([] when
    the section fails or is empty)."""
    try:
        op = BRepAlgoAPI_Section(a, b)
        if not op.IsDone():
            return []
        sh = op.Shape()
        pts = []
        e = TopExp_Explorer(sh, TopAbs_EDGE)
        while e.More():
            c = BRepAdaptor_Curve(_as_edge(e.Current()))
            u0, u1 = c.FirstParameter(), c.LastParameter()
            pts += [_pt(c.Value(u0 + (u1 - u0) * k / 4.0)) for k in range(5)]
            e.Next()
        e = TopExp_Explorer(sh, TopAbs_VERTEX)
        while e.More():
            pts.append(_pt(BRep_Tool.Pnt_s(_as_vertex(e.Current()))))
            e.Next()
        return pts
    except Exception:  # noqa: BLE001 - the extra check is skipped; the SPEC rule (extremal points) stands
        return []


def _point_dist(p, shape):
    r = _dist(_vertex(p), shape)
    return None if r is None else r[0]


def _area(shape):
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, g)
    return abs(g.Mass())


def _volume(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return abs(g.Mass())


def _compound(shapes):
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def _translate(shape, u, t):
    return _engine._translate(shape, u, t)


def _surface_name(face):
    try:
        return _SURF.get(BRepAdaptor_Surface(face).GetType(), "non-planar surface")
    except Exception:  # noqa: BLE001
        return "unreadable surface"


def _plane_of(face):
    """(outward unit normal, point on the plane) of a planar face, or None."""
    try:
        s = BRepAdaptor_Surface(face)
        if s.GetType() != GeomAbs_Plane:
            return None
        pl = s.Plane()
        d = pl.Axis().Direction()
        n = [d.X(), d.Y(), d.Z()]
        if face.Orientation() == TopAbs_REVERSED:
            n = [-x for x in n]
        return n, _pt(pl.Location())
    except Exception:  # noqa: BLE001 - an unreadable face never qualifies
        return None


def _gap(a, b):
    """Gap between two boxes given as limits (xmin, ymin, zmin, xmax, ymax, zmax)."""
    d2 = 0.0
    for i in range(3):
        lo = max(a[i], b[i]) - min(a[i + 3], b[i + 3])
        if lo > 0:
            d2 += lo * lo
    return math.sqrt(d2)


def _point_box_gap(p, lim):
    d2 = 0.0
    for i in range(3):
        if p[i] < lim[i]:
            d2 += (lim[i] - p[i]) ** 2
        elif p[i] > lim[i + 3]:
            d2 += (p[i] - lim[i + 3]) ** 2
    return math.sqrt(d2)


def _proj(lim, n):
    """(min, max) of x.n over the corners of a box: bounds of x.n over anything inside the box."""
    vals = [x * n[0] + y * n[1] + z * n[2] for x in (lim[0], lim[3]) for y in (lim[1], lim[4])
            for z in (lim[2], lim[5])]
    return min(vals), max(vals)


def _shift(lim, n, t):
    return tuple(lim[i] + n[i % 3] * t for i in range(6))


class _Face:
    """One face of a solid: TopExp_Explorer order over the solid, from 1 (SPEC6 2.2)."""
    __slots__ = ("leaf", "key", "idx", "face", "lim", "_plane", "lo", "hi", "above", "below")

    def __init__(self, leaf, idx, face):
        self.leaf, self.key, self.idx, self.face = leaf, solid_key(leaf), idx, face
        self.lim = _limits(_bnd(face))
        self._plane = False
        self.lo = self.hi = None
        self.above = self.below = None

    @property
    def plane(self):
        if self._plane is False:
            self._plane = _plane_of(self.face)
        return self._plane

    def ref(self):
        return {"solid": self.key, "face_index": self.idx}

    def name(self):
        return f"{self.key} face {self.idx}"


def _faces_of(leaf, cache=None):
    if cache is not None and id(leaf) in cache:
        return cache[id(leaf)]
    out = []
    e = TopExp_Explorer(leaf.shape, TopAbs_FACE)
    i = 0
    while e.More():
        i += 1
        out.append(_Face(leaf, i, _face(e.Current())))
        e.Next()
    if cache is not None:
        cache[id(leaf)] = out
    return out


class _Piece:
    """A face, or the part of a face on one side of the seat plane (clip "above" / "below"), for the separation
    argument and the near-seat search. `sep` marks the separated side: above for a moving piece, below for a base
    piece."""
    __slots__ = ("src", "face", "lim", "clip", "sep", "leaf", "key", "idx")

    def __init__(self, src, shape, clip, sep):
        self.src, self.face, self.clip, self.sep = src, shape, clip, sep
        self.leaf, self.key, self.idx = src.leaf, src.key, src.idx
        self.lim = src.lim if clip is None else _limits(_bnd(shape))

    def ref(self):
        r = {"solid": self.key, "face_index": self.idx}
        if self.clip:
            r["part"] = self.clip
        return r

    def name(self):
        return f"{self.key} face {self.idx}" + (f" ({self.clip} the seat plane)" if self.clip else "")


def _alias_usable(m):
    return (m is not None and m.status == "matched" and getattr(m, "usable", True)
            and getattr(m, "identity", None) not in ("match_changed", "count_changed", "partial", "unresolved")
            and bool(m.leaves))


# =============================================================================================
# SPEC6 2.2: face binding
# =============================================================================================

def _face_record(alias):
    return {"alias": alias, "solid": None, "face_index": None, "surface": None, "normal": None,
            "plane_offset_mm": None, "area_mm2": None, "bbox_mm": None, "distance_from_near_mm": None,
            "status": "missing", "message": None}


def _fill(rec, fr, d, n):
    rec.update(solid=fr.key, face_index=fr.idx, surface=_surface_name(fr.face), distance_from_near_mm=_r(d, 9),
               bbox_mm=[_r(x, 4) for x in fr.lim])
    pl = fr.plane
    if pl is not None:
        rec["normal"] = _rv(pl[0], 12)
        rec["plane_offset_mm"] = _r(_dot(n, pl[1]), 9)
    try:
        rec["area_mm2"] = _r(_area(fr.face), 6)
    except Exception:  # noqa: BLE001
        rec["area_mm2"] = None


def _measure_side(alias, side, near, want, n, matches, cache):
    """One side of one declared pair (SPEC6 2.2). Returns (record, _Face or None). Never raises."""
    rec = _face_record(alias)
    label = f"{side}_near_mm {list(near)}"
    m = (matches or {}).get(alias)
    if not _alias_usable(m):
        st = "not in the project" if m is None else f"{m.status}, identity {getattr(m, 'identity', None)}"
        rec["message"] = (f"part alias {alias!r} is unresolved on this revision ({st}); the {side} seat face at "
                          f"{label} cannot be measured")
        return rec, None
    cands, failed = [], 0
    for lf in m.leaves:
        for fr in _faces_of(lf, cache):
            if _point_box_gap(near, fr.lim) > NEAR_TOL + 1e-6:
                continue
            d = _point_dist(near, fr.face)
            if d is None:
                failed += 1
                continue
            cands.append((d, fr))
    within = [c for c in cands if c[0] <= NEAR_TOL]
    if not within:
        rec["message"] = (f"no face of {alias!r} comes within {NEAR_TOL} mm of {label}"
                          + (f" ({failed} distance queries failed)" if failed else ""))
        return rec, None
    dmin = min(d for d, _ in within)
    tied = [c for c in within if c[0] <= dmin + TIE_TOL]

    def qualifies(c):
        pl = c[1].plane
        return pl is not None and c[0] <= NEAR_TOL and max(abs(pl[0][i] - want[i]) for i in range(3)) <= NORMAL_TOL

    fstar = (next((c for c in tied if qualifies(c)), None) or next((c for c in tied if c[1].plane is not None), None)
             or tied[0])
    _fill(rec, fstar[1], fstar[0], n)
    if fstar[1].plane is None:
        rec["status"] = "unsupported"
        rec["message"] = (f"the face at {label} is a {rec['surface']} ({fstar[1].name()}); the planar contract needs "
                          "a plane")
        return rec, None
    quals = [c for c in within if qualifies(c)]
    if not quals or min(d for d, _ in quals) > dmin + TIE_TOL:
        rec["status"] = "missing"
        what = (f"the nearest face is {fstar[1].name()}, a plane with outward normal {_rv(fstar[1].plane[0], 6)}, "
                f"{fstar[0]:.6f} mm from the point")
        rec["message"] = (f"no planar face of {alias!r} with outward normal {_rv(want, 6)} is the nearest face to "
                          f"{label}: {what}"
                          + (f"; the nearest face with that normal is {min(d for d, _ in quals):.6f} mm away"
                             if quals else f"; none with that normal comes within {NEAR_TOL} mm"))
        return rec, None
    qmin = min(d for d, _ in quals)
    close = [c for c in quals if c[0] <= qmin + AMBIG_TOL]
    if len(close) > 1:
        rec["status"] = "ambiguous"
        rec["candidates"] = [{"solid": fr.key, "face_index": fr.idx, "distance_from_near_mm": _r(d, 9),
                              "plane_offset_mm": _r(_dot(n, fr.plane[1]), 9)} for d, fr in close]
        rec["message"] = (f"{len(close)} planar faces of {alias!r} with outward normal {_rv(want, 6)} lie within "
                          f"{AMBIG_TOL} mm of the minimum distance from {label} "
                          f"({', '.join(fr.name() for _, fr in close)}); give a point inside one face")
        return rec, None
    d, fr = close[0]
    _fill(rec, fr, d, n)
    rec["status"] = "resolved"
    rec["message"] = f"measured: plane of {fr.name()}, {d:.6f} mm from {label}"
    return rec, fr


def _overlap_area(mfr, bfr, n, offset):
    """2D overlap area of a moving and a base seat face: the moving face is moved onto the base face's plane
    (by `offset` along n) and the two faces are intersected (Boolean common). None if the Boolean fails."""
    try:
        op = BRepAlgoAPI_Common(_translate(mfr.face, n, offset), bfr.face)
        if not op.IsDone():
            return None
        return _area(op.Shape())
    except Exception:  # noqa: BLE001
        return None


def _level_problems(lv, n, mfr, bfr, off, r, area):
    """phase8/SPEC.md 1.2 conditions 2-4 for a pair of level `lv` whose faces both resolved: [] when seated, else the
    problems (each giving the measured offset, distance or area against the declared level)."""
    z, gam = float(lv.offset_mm), float(lv.gap_mm)
    mo, bo = _dot(n, mfr.plane[1]), _dot(n, bfr.plane[1])
    out = []
    if abs(mo - z) > OFFSET_TOL:
        out.append(f"the moving face's plane is at n.x = {mo:.6f} mm, {mo - z:+.6f} mm from level {lv.name}'s declared "
                   f"offset {z:g} (limit {OFFSET_TOL} mm)")
    if abs(bo - (z - gam)) > OFFSET_TOL:
        out.append(f"the base face's plane is at n.x = {bo:.6f} mm, {bo - (z - gam):+.6f} mm from {z - gam:g} (level "
                   f"{lv.name}: offset {z:g} - gap {gam:g}; limit {OFFSET_TOL} mm)")
    if gam == 0.0 and abs(off) > OFFSET_TOL:
        out.append(f"the base face's plane is {off:+.6f} mm from the moving face's along n (limit {OFFSET_TOL} mm)")
    if r is None:
        out.append("the face distance query failed")
    elif gam == 0.0 and r[0] > CONTACT_TOL:
        out.append(f"the faces are {r[0]:.6f} mm apart at the CAD pose (contact needs <= {CONTACT_TOL} mm)")
    elif gam > 0.0 and abs(r[0] - gam) > CONTACT_TOL:
        out.append(f"the faces are {r[0]:.6f} mm apart at the CAD pose; level {lv.name} declares a {gam:g} mm standoff "
                   f"(within {CONTACT_TOL} mm)")
    if area is None:
        out.append("the overlap Boolean failed")
    elif area < AREA_TOL:
        out.append(f"their overlap is {area:.6f} mm^2" + (f" (the moving face projected onto the base face's plane)"
                                                          if gam > 0.0 else "") + f" (needs >= {AREA_TOL} mm^2)")
    return out


def _resolve_levels(seat, rec, why):
    """phase8/SPEC.md 1.2: the level records, the per-level one-plane check and seat.plane_offset_mm (the lowest
    level's measured moving offset). Measured offsets: the minimum over the level's resolved pairs (P8-E3 8)."""
    rows, spread_bad = [], set()
    for lv in seat.levels:
        prs = [pr for pr in rec["pairs"] if pr.get("level") == lv.name]
        mos = [pr["moving_face"]["plane_offset_mm"] for pr in prs
               if pr["moving_face"]["status"] == "resolved" and pr["moving_face"]["plane_offset_mm"] is not None]
        bos = [pr["base_face"]["plane_offset_mm"] for pr in prs
               if pr["base_face"]["status"] == "resolved" and pr["base_face"]["plane_offset_mm"] is not None]
        gaps = [pr["distance_mm"] for pr in prs if pr["status"] in ("seated", "not_seated")
                and pr.get("distance_mm") is not None]
        if mos and max(mos) - min(mos) > OFFSET_TOL:
            spread_bad.add(lv.name)
            why("seat_unsupported", f"seat {seat.id} level {lv.name}: the declared moving faces lie on several planes "
                f"(offsets {sorted(set(_r(x, 6) for x in mos))} along n, spread {max(mos) - min(mos):.6f} mm > "
                f"{OFFSET_TOL} mm); a level is one plane", next_step="give each plane its own level")
        if all(pr["status"] == "seated" for pr in prs):
            st = "seated"
        elif any(pr["moving_face"]["status"] != "resolved" or pr["base_face"]["status"] != "resolved" for pr in prs):
            st = "unresolved"
        else:
            st = "not_seated"
        row = {"name": lv.name, "offset_mm": float(lv.offset_mm), "gap_mm": float(lv.gap_mm),
               "measured_moving_offset_mm": _r(min(mos), 9) if mos else None,
               "measured_base_offset_mm": _r(min(bos), 9) if bos else None,
               "measured_gap_mm": _r(min(gaps), 9) if gaps else None,
               "pairs": [pr["name"] for pr in prs], "status": st}
        if lv.basis:
            row["basis"] = lv.basis
        rows.append(row)
    rec["levels"] = rows
    low = min(seat.levels, key=lambda lv: lv.offset_mm)
    lrow = next(r for r in rows if r["name"] == low.name)
    if lrow["measured_moving_offset_mm"] is not None and low.name not in spread_bad:
        rec["plane_offset_mm"] = lrow["measured_moving_offset_mm"]


def resolve_seat(seat, scene, matches):
    """SPEC6 2.2 face binding on this revision: every pair and side measured from its near point. Never raises for
    geometry (statuses and reasons say what is wrong). JSON only: faces are named by solid key and face index."""
    n = _unit(seat.normal)
    rec = {"id": seat.id, "moving": seat.moving, "base": seat.base, "normal": _rv(n, 12), "status": "seated",
           "plane_offset_mm": None, "pairs": [], "allowance": "withheld", "withheld_because": [], "reasons": [],
           "binding": []}
    cache = {}
    reasons = rec["reasons"]

    def why(code, message, **extra):
        reasons.append({"code": code, "status": "INCONCLUSIVE", "message": message, **extra})

    hint = {"missing": "check the part alias and the near point against `motioncheck project parts` and the CAD; "
                       "the point must lie within 0.5 mm of the seat face",
            "ambiguous": "give a point inside one face (moving_near_mm / base_near_mm), away from the face's edges",
            "unsupported": "the planar contract needs a planar seat face; lift-off from a curved seat is not certified"}
    code_of = {"missing": "seat_face_missing", "ambiguous": "seat_face_ambiguous", "unsupported": "seat_unsupported",
               "kernel_failure": "kernel_failure"}
    moving_offsets = []
    levels = {lv.name: lv for lv in seat.levels} if getattr(seat, "levels", None) else None
    for p in seat.pairs:
        pr = {"name": p.name, "status": None, "moving_face": None, "base_face": None, "offset_mm": None,
              "contact_area_mm2": None, "distance_mm": None, "message": None}
        if levels is not None:                          # phase8/SPEC.md 1.2: each pair record gains its level
            pr = {"name": p.name, "level": p.level, **{k: v for k, v in pr.items() if k != "name"}}
        sides = {}
        for side, near, want, alias in (("moving", p.moving_near_mm, [-x for x in n], seat.moving),
                                        ("base", p.base_near_mm, list(n), seat.base)):
            try:
                frec, fr = _measure_side(alias, side, [float(c) for c in near], want, n, matches, cache)
            except Exception as e:  # noqa: BLE001 - a kernel failure: the face is not measured
                frec, fr = _face_record(alias), None
                frec.update(status="kernel_failure", message=f"measuring the {side} face failed: {type(e).__name__}: {e}")
            pr[f"{side}_face"] = frec
            sides[side] = fr
            if frec["status"] != "resolved":
                why(code_of.get(frec["status"], "seat_face_missing"),
                    f"seat {seat.id} pair {p.name}: {side} face {frec['status']}: {frec['message']}",
                    pair=p.name, side=side, next_step=hint.get(frec["status"]))
        mf, bf = pr["moving_face"], pr["base_face"]
        if sides["moving"] is not None:
            moving_offsets.append(mf["plane_offset_mm"])
        if sides["moving"] is None or sides["base"] is None:
            pr["status"] = mf["status"] if mf["status"] != "resolved" else bf["status"]
            pr["message"] = "; ".join(x["message"] for x in (mf, bf) if x["status"] != "resolved")
        else:
            mfr, bfr = sides["moving"], sides["base"]
            off = _dot(n, bfr.plane[1]) - _dot(n, mfr.plane[1])
            r = _dist(mfr.face, bfr.face)
            area = _overlap_area(mfr, bfr, n, off)
            pr["offset_mm"] = _r(off, 9)
            pr["distance_mm"] = None if r is None else _r(r[0], 9)
            pr["contact_area_mm2"] = None if area is None else _r(area, 6)
            problems = []
            if levels is not None:
                problems = _level_problems(levels[p.level], n, mfr, bfr, off, r, area)
            elif abs(off) > OFFSET_TOL:
                problems.append(f"the base face's plane is {off:+.6f} mm from the moving face's along n "
                                f"(limit {OFFSET_TOL} mm)")
            if levels is not None:
                pass
            elif r is None:
                problems.append("the face distance query failed")
            elif r[0] > CONTACT_TOL:
                problems.append(f"the faces are {r[0]:.6f} mm apart at the CAD pose (contact needs <= {CONTACT_TOL} mm)")
            if levels is not None:
                pass
            elif area is None:
                problems.append("the overlap Boolean failed")
            elif area < AREA_TOL:
                problems.append(f"their overlap is {area:.6f} mm^2 (needs >= {AREA_TOL} mm^2)")
            if problems:
                pr["status"] = "not_seated"
                pr["message"] = "; ".join(problems)
                why("kernel_failure" if (r is None or area is None) and abs(off) <= OFFSET_TOL else "seat_not_seated",
                    f"seat {seat.id} pair {p.name} is not seated: {pr['message']}", pair=p.name,
                    offset_mm=pr["offset_mm"], distance_mm=pr["distance_mm"], contact_area_mm2=pr["contact_area_mm2"],
                    next_step="the declared faces must touch at the CAD pose over a common area, on one plane")
            else:
                pr["status"] = "seated"
                pr["message"] = (f"seated: {mfr.name()} on {bfr.name()}, overlap {area:.4f} mm^2, "
                                 f"offset {off:+.2e} mm")
        rec["pairs"].append(pr)
        for side in ("moving", "base"):
            f = pr[f"{side}_face"]
            rec["binding"].append({"pair": p.name, "side": side, "status": f["status"], "solid": f["solid"],
                                   "plane_offset_mm": None if f["plane_offset_mm"] is None else _r(f["plane_offset_mm"], 6),
                                   "normal": None if f["normal"] is None else _rv(f["normal"], 9),
                                   "area_mm2": None if f["area_mm2"] is None else _r(f["area_mm2"], 4)})
            if levels is not None:
                rec["binding"][-1]["level"] = p.level
    if levels is not None:
        _resolve_levels(seat, rec, why)
    elif moving_offsets:
        spread = max(moving_offsets) - min(moving_offsets)
        if spread > OFFSET_TOL:
            why("seat_unsupported", f"seat {seat.id}: the declared moving faces lie on several planes (offsets "
                f"{sorted(set(_r(x, 6) for x in moving_offsets))} along n, spread {spread:.6f} mm > {OFFSET_TOL} mm); "
                "the planar contract needs one seat plane",
                next_step="declare the pairs of one seat plane only")
        else:
            rec["plane_offset_mm"] = _r(min(moving_offsets), 9)
    codes = list(dict.fromkeys(r["code"] for r in reasons))
    rec["withheld_because"] = codes
    if not codes and all(p["status"] == "seated" for p in rec["pairs"]) and rec["plane_offset_mm"] is not None:
        rec["allowance"] = "granted"
        rec["status"] = "seated"
    else:
        rec["allowance"] = "withheld"
        rec["status"] = next((p["status"] for p in rec["pairs"] if p["status"] != "seated"), "unsupported")
    rec["binding_complete"] = (rec["plane_offset_mm"] is not None
                               and all(p["moving_face"]["status"] == "resolved" and p["base_face"]["status"] == "resolved"
                                       for p in rec["pairs"]))
    return rec


def binding_seat(record):
    """Compact binding entries (SPEC6 2.2) from a resolve_seat record: one per pair and side (status, solid, plane
    offset rounded to 1e-6 mm, normal, area rounded to 1e-4 mm^2)."""
    return None if record is None else record.get("binding")


# =============================================================================================
# SPEC6 2.4: the lift-off certificate
# =============================================================================================

class _FaceSetSearch(_engine.PairSearch):
    """engine.PairSearch on two face sets (compounds of faces): the same 1-Lipschitz interval search, refinement
    and classification. A pose is the exact B-rep distance between the two sets; there is no containment test and
    no Boolean, because the claim is about the boundaries (the interiors follow from the continuity argument,
    SPEC6 2.4 f)."""

    def evaluate(self, s, probe=False):
        self.res.evals += 1
        r = _dist(_translate(self.m_near, self.u, s), self.o_near, multi=True)
        if r is None:
            raise EvaluationError(f"distance query failed for {self.m_name} / {self.o_name} at t = {s:.6g}",
                                  pair=(self.m_name, self.o_name), s=s)
        dist, p1, p2 = r
        smp = _engine.Sample(s=s, d=dist, p_moving=p1, p_obstacle=p2, probe=probe)
        if dist <= self.st.contact_tol:
            smp.d = 0.0
        return smp


_PRIORITY = {"seat_penetration": 0, "undeclared_contact": 1, "interference": 2, "below_near_seat_floor": 3,
             "below_minimum": 4}


class _LiftOff:
    def __init__(self, prj, req, scene, matches, progress, budget):
        self.prj, self.req, self.scene, self.matches = prj, req, scene, matches
        self.progress = progress or (lambda *_: None)
        self.t0 = time.time()
        mx = getattr(budget, "max_seconds_per_requirement", None) if budget is not None else None
        self.deadline = self.t0 + float(mx) if mx else None
        v = req.values
        self.n = _unit(v["direction"])
        self.T = float(v["to_mm"])
        self.zn = float(v["near_seat_mm"])
        self.g = float(v["near_seat_floor_mm"])
        self.floor = float(v["min_clearance_mm"])
        self.band = float(v.get("band_mm", 0.005))
        self.rid = req.id
        self.reasons = []
        self.fail_cands = []        # [{t, kind, ...}] verified failures
        self.unproved = []          # [{interval_mm, pair, code, stage}]
        self.witness_plans = []
        self.cache = {}
        self.evals = 0
        self.searches = []
        self.M, self.B, self.obstacles, self.mfaces, self.bfaces = [], [], [], [], []
        self.pen, self.pen_faces = None, (set(), set())
        self.local_min, self.local_status, self.local_all = None, "PASS", []
        self.excluded, self.contact_pairs = [], []
        self.near_closest, self.clear_closest, self.other_results = None, (None, None), []
        self.decl_pairs, self.F_decl, self.G_decl, self.binding_complete = {}, None, None, False
        self._lim = None
        self.solid_parts, self.split_ok = {}, False
        self.a = 0.0                # start of the lift interval: 0 (phase 6); a support column of seat_variation may start later

    # ---- bookkeeping ----------------------------------------------------------------------------
    def log(self, msg):
        try:
            self.progress("    lift_off: " + msg)
        except Exception:  # noqa: BLE001 - progress output never changes a result
            pass

    def reason(self, code, status, message, **extra):
        r = {"code": code, "status": status, "message": message}
        r.update({k: v for k, v in extra.items() if v is not None})
        self.reasons.append(r)
        return r

    def kernel(self, stage, message, **extra):
        t = extra.get("t_mm")
        self.unproved.append({"interval_mm": [t, t] if t is not None else [0.0, self.T], "pair": extra.get("pair"),
                              "code": "kernel_failure", "stage": stage})
        return self.reason("kernel_failure", "INCONCLUSIVE", f"{stage}: {message}", stage=stage,
                           next_step="re-export the parts; check for broken or self-intersecting solids", **extra)

    def out_of_time(self):
        return self.deadline is not None and time.time() > self.deadline

    def leaves(self, role):
        v = self.req.aliases.get(role)
        if v is None:
            return []
        present = {id(lf) for lf in self.scene.leaves}
        if v == "*":
            return list(self.scene.leaves)
        out, seen = [], set()
        for a in v:
            m = self.matches.get(a)
            if m is None or m.status != "matched" or getattr(m, "identity", None) == "match_changed":
                continue
            for lf in m.leaves:
                if id(lf) in present and id(lf) not in seen:
                    seen.add(id(lf))
                    out.append(lf)
        return out

    # ---- the run ----------------------------------------------------------------------------------
    def run_seat_only(self, code, message):
        """phase8/SPEC.md 1.6, P8-E3 7: the seat measurement (faces, pairs, levels, allowance) and an INCONCLUSIVE
        result with `code`; no certificate stage runs (no near-seat, clear segment, others, first_failure or
        witnesses)."""
        req = self.req
        ctx = req.context or {}
        op = ctx.get("operation")
        seat_id = getattr(op, "seat", None) or (req.raw or {}).get("seat")
        sd = (getattr(self.prj, "seats", None) or {}).get(seat_id)
        if sd is None:
            raise SetupError(f"{req.id}: seat {seat_id!r} is not declared in [seats]", code="unknown_seat")
        rec = ctx.get("seat")
        if not isinstance(rec, dict):
            rec = resolve_seat(sd, self.scene, self.matches)
        self.sd, self.rec = sd, rec
        self.M, self.B = self.leaves("moving"), self.leaves("base")
        mb = {id(lf) for lf in self.M + self.B}
        excl = {id(lf) for lf in self.leaves("exclude")}
        self.obstacles = [lf for lf in self.leaves("obstacles") if id(lf) not in mb and id(lf) not in excl]
        self.z0 = rec.get("plane_offset_mm")
        self.out = self._skeleton()
        self.reason(code, "INCONCLUSIVE", message, stage="seat",
                    next_step="remove the [seats.NAME.variation] table, or declare the seat without levels or groups")
        for r in rec.get("reasons") or []:
            self.reasons.append(dict(r, stage="seat"))
        out = self.out
        out["reasons"] = self.reasons
        out["verdict"] = "INCONCLUSIVE"
        for k in ("seated", "near_seat", "clear_segment"):
            out[k]["status"] = "not_run"
        out["separation"]["claim"] = "not evaluated (phase8/SPEC.md 1.6: no certificate stage runs)"
        out["first_failure"] = None
        out["first_unproved"] = {"interval_mm": [0.0, 0.0], "pair": None, "code": code, "stage": "seat"}
        out["limiting"] = None
        out["reverse"] = {"status": "INCONCLUSIVE", "claim": "not certified: no certificate stage ran"}
        out["claims"] = []
        out["not_claimed"] = list(NOT_CLAIMED)
        out["coverage"] = {"poses_evaluated": 0, "searches": 0, "others_evaluated": 0, "others_pruned": 0,
                           "method": "not evaluated (phase8/SPEC.md 1.6)"}
        out["witnesses"] = []
        out["summary"] = {"headline": f"INCONCLUSIVE: {code} ({message})", "lines": [f"INCONCLUSIVE: {code}: {message}"]}
        out["seconds"] = round(time.time() - self.t0, 2)
        self.log(f"INCONCLUSIVE ({code}): seat measured, no certificate stage")
        items = [self._seat_item()] if self.M and self.B else []
        return out, items, LiftOffContext(requirement_id=self.rid, result=out, witnesses=[])

    def run(self):
        req, n = self.req, self.n
        ctx = req.context or {}
        op = ctx.get("operation")
        seat_id = getattr(op, "seat", None) or (req.raw or {}).get("seat")
        sd = (getattr(self.prj, "seats", None) or {}).get(seat_id)
        if sd is None:
            raise SetupError(f"{req.id}: seat {seat_id!r} is not declared in [seats]", code="unknown_seat")
        rec = ctx.get("seat")
        if not isinstance(rec, dict):
            rec = resolve_seat(sd, self.scene, self.matches)
        self.sd, self.rec = sd, rec
        self.M, self.B = self.leaves("moving"), self.leaves("base")
        mb = {id(lf) for lf in self.M + self.B}
        excl = {id(lf) for lf in self.leaves("exclude")}
        self.obstacles = [lf for lf in self.leaves("obstacles") if id(lf) not in mb and id(lf) not in excl]
        self.z0 = rec.get("plane_offset_mm")
        self.st_floor = _engine.Settings(min_clearance=self.floor, band=self.band, **self._settings_extra())
        self.st_local = _engine.Settings(min_clearance=self.g, band=self.band, **self._settings_extra())
        self.out = self._skeleton()
        self.log(f"seat {sd.id}: {len(rec.get('pairs') or [])} pair(s), allowance {rec.get('allowance')}; "
                 f"{len(self.M)} moving / {len(self.B)} base solid(s), {len(self.obstacles)} other obstacle(s)")
        for r in rec.get("reasons") or []:
            self.reasons.append(dict(r, stage="seat"))
        if rec.get("reasons"):
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": None, "code": rec["reasons"][0]["code"],
                                  "stage": "seat"})

        # requested direction: the planar contract covers motion along +n only, checked before any search
        rd = req.values.get("requested_direction")
        if rd is not None:
            try:
                u = _unit(rd)
                dev = max(abs(u[i] - n[i]) for i in range(3))
            except SetupError:
                u, dev = None, float("inf")
            self.out["path"]["requested_direction"] = _rv(rd, 12)
            if dev > PARALLEL_TOL:
                ang = (math.degrees(math.acos(max(-1.0, min(1.0, _dot(u, n))))) if u is not None else None)
                self.reason("seat_unsupported", "INCONCLUSIVE",
                            f"the requested direction {_rv(rd, 6)} is not parallel to the seat normal {_rv(n, 6)}"
                            + (f" ({ang:.4f} deg apart)" if ang is not None else "")
                            + ": the planar lift-off contract covers a straight lift along the seat normal only",
                            stage="path", next_step="lift along the seat normal (omit direction, or give the normal)")
                self.unproved.append({"interval_mm": [0.0, self.T], "pair": None, "code": "seat_unsupported",
                                      "stage": "path"})
                for k in ("near_seat", "clear_segment"):
                    self.out[k]["status"] = "not_run"
                self.out["seated"]["status"] = "not_run"
                return self._finish()

        if not self.M or not self.B:
            self.reason("seat_face_missing", "INCONCLUSIVE", "the moving or base part has no usable solid in this "
                        "state", stage="seat")
            return self._finish()
        self.mfaces = [fr for lf in self.M for fr in _faces_of(lf, self.cache)]
        self.bfaces = [fr for lf in self.B for fr in _faces_of(lf, self.cache)]
        self._declared()
        self._seated_volume()
        self._separation()
        self._seated_pairs()
        self._near_seat()
        self._clear_segment()
        self._others()
        return self._finish()

    def _settings_extra(self):
        """Engine settings beyond the phase-6 defaults: none here (phase8/SPEC.md P8-E2 1; _LevelsLiftOff)."""
        return {}

    def _parts_separated(self, pm, pb):
        """SPEC6 2.4 (b): a moving and a base face part that the seat plane separates."""
        return bool(pm.sep and pb.sep)

    def _faces_separated(self, fm, fb):
        return bool(fm.above and fb.below)

    def _classify_local(self, local):
        """The t = 0 non-touching face pairs that keep the near-seat floor (phase 6: all of them)."""
        return local

    def _claim_seat(self, npairs):
        return f"the declared seat ({npairs} face pairs)"

    def _claim_near(self):
        return f"near-seat gap >= {self.g:g} mm over [0, {self.zn:g}]"

    def _not_claimed_extra(self):
        return []

    def _skeleton(self):
        rec, n = self.rec, self.n
        out = self._skeleton6()
        if rec.get("levels") is not None:               # phase8/SPEC.md 1.2: the levels block (when declared)
            out["seat"]["levels"] = rec["levels"]
        return out

    def _skeleton6(self):
        rec, n = self.rec, self.n
        return {
            "kind": "lift_off", "verdict": "INCONCLUSIVE", "reasons": [],
            "seat": {"id": self.sd.id, "moving": self.sd.moving, "base": self.sd.base, "normal": _rv(n, 12),
                     "plane_offset_mm": rec.get("plane_offset_mm"), "pairs": rec.get("pairs") or [],
                     "allowance": rec.get("allowance"), "withheld_because": list(rec.get("withheld_because") or []),
                     "binding_complete": rec.get("binding_complete")},
            "path": {"direction": _rv(n, 12), "from_mm": 0.0, "to_mm": self.T, "near_seat_mm": self.zn,
                     "frame": FRAME},
            "requirement": {"min_clearance_mm": self.floor, "near_seat_floor_mm": self.g, "band_mm": self.band,
                            "basis": self.req.values.get("basis")},
            "solids": {"moving": [solid_key(lf) for lf in self.M], "base": [solid_key(lf) for lf in self.B],
                       "obstacles": [solid_key(lf) for lf in self.obstacles]},
            "seated": {"status": None, "common_volume_mm3": None, "boolean_ok": None, "contacts": [],
                       "min_local_gap_mm": None, "limiting_local_pair": None, "local_gaps": [], "penetration": None},
            "separation": {"plane_offset_mm": self.z0, "eps_mm": SEP_EPS, "moving_faces": {"above": {}, "other": {}},
                           "base_faces": {"below": {}, "other": {}}, "claim": None},
            "near_seat": {"interval_mm": [0.0, self.zn], "floor_mm": self.g, "status": None,
                          "certified_lower_bound_mm": None, "closest": None, "violations": [], "unproved": [],
                          "searches": [], "excluded_pairs": []},
            "clear_segment": {"interval_mm": [self.zn, self.T], "floor_mm": self.floor, "status": None,
                              "certified_lower_bound_mm": None, "closest": None, "pairs": []},
            "others": [],
            "first_failure": None, "first_unproved": None, "limiting": None,
            "reverse": None,
            "end_pose": {"t_mm": self.T, "translation_mm": [_r(self.T * c, 9) for c in n]},
            "witnesses": [],
        }

    # ---- declared faces ---------------------------------------------------------------------------
    def _declared(self):
        """Declared seat faces of the binding, as _Face objects of this run."""
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        self.decl_pairs = {}
        dm, db = {}, {}
        for p in self.rec.get("pairs") or []:
            mf, bf = p.get("moving_face") or {}, p.get("base_face") or {}
            fm = byref.get((mf.get("solid"), mf.get("face_index"))) if mf.get("status") == "resolved" else None
            fb = byref.get((bf.get("solid"), bf.get("face_index"))) if bf.get("status") == "resolved" else None
            if fm is not None:
                dm[(fm.key, fm.idx)] = fm
            if fb is not None:
                db[(fb.key, fb.idx)] = fb
            if fm is not None and fb is not None:
                self.decl_pairs[((fm.key, fm.idx), (fb.key, fb.idx))] = p.get("name")
        self.F_decl = _compound([f.face for f in dm.values()]) if dm else None
        self.G_decl = _compound([f.face for f in db.values()]) if db else None
        self.binding_complete = bool(self.rec.get("binding_complete")) and self.z0 is not None
        # phase12/SPEC.md P12-E1: with support = "region", the declared base faces form the support region
        seat_def = getattr(self, "sd", None)
        self.region = bool(seat_def is not None and (getattr(seat_def, "raw", None) or {}).get("support") == "region")
        self.region_bases = set(db) if self.region else set()

    # ---- (a) common volume and penetration ---------------------------------------------------------
    def _volume_at(self, t):
        """Common volume of M (at t) and B, summed over solid pairs; None if a Boolean fails."""
        tot = 0.0
        for m in self.M:
            mm = _translate(m.shape, self.n, t) if t else m.shape
            mlim = _shift(_limits(_bnd(m.shape)), self.n, t)
            for b in self.B:
                if _gap(mlim, _limits(_bnd(b.shape))) > 0.0:
                    continue
                v = _engine._common_volume(mm, b.shape)
                if v is None:
                    return None
                tot += v
        return tot

    def _seated_volume(self):
        st = self.out["seated"]
        self.pen = None
        self.pen_faces = (set(), set())
        v = self._volume_at(0.0)
        st["boolean_ok"] = v is not None
        st["common_volume_mm3"] = None if v is None else _r(v, 9)
        if v is None:
            self.kernel("seated pose", "the Boolean common of the moving and base solids failed at t = 0; "
                        "penetration cannot be excluded", t_mm=0.0)
            return
        self.log(f"seated pose: common volume {v:.6g} mm^3")
        self.witness_plans.append({"kind": "seated_volume", "t": 0.0, "m": [(lf, None) for lf in self.M],
                                   "o": [(lf, None) for lf in self.B], "measure": ["distance", "common_volume"],
                                   "claim": "penetration" if v > VOL_TOL else "no_penetration",
                                   "reported": {"common_volume_mm3": v}, "source": "result.seated.common_volume_mm3",
                                   "item": "seat"})
        if v <= VOL_TOL:
            return
        # verified penetration: bracket the end of the overlapping stretch by bisection on the Boolean
        lo, hi, vhi = 0.0, None, None
        for cand in (self.zn, self.T):
            if self.out_of_time():
                break
            vc = self._volume_at(cand)
            if vc is None:
                break
            if vc <= VOL_TOL:
                hi, vhi = cand, vc
                break
            lo = cand
        while hi is not None and hi - lo > BISECT_RES and not self.out_of_time():
            mid = (lo + hi) / 2.0
            vm = self._volume_at(mid)
            if vm is None:
                break
            if vm > VOL_TOL:
                lo = mid
            else:
                hi, vhi = mid, vm
        faces = self._penetration_faces()
        self.pen = {"t_mm": 0.0, "common_volume_mm3": _r(v, 9), "interval_mm": [0.0, _r(lo, 6)],
                    "bracket_mm": [0.0, _r(hi if hi is not None else self.T, 6)],
                    "end_bracket_mm": [_r(lo, 6), None if hi is None else _r(hi, 6)],
                    "volume_at_end_bracket_mm3": [None, None if vhi is None else _r(vhi, 9)],
                    "faces": faces,
                    "note": ("the overlap is measured by the Boolean at t = 0 (the seated pose); its end is bracketed "
                             "by bisection on the Boolean: still overlapping at end_bracket_mm[0], not at [1]")}
        if hi is None:
            self.pen["note"] += "; no non-overlapping pose was found up to t = to_mm"
        st["penetration"] = self.pen
        pair = [solid_key(self.M[0]), solid_key(self.B[0])]
        self.reason("seat_penetration", "FAIL",
                    f"the moving and base solids overlap at the seated pose: common volume {v:.6f} mm^3 "
                    f"(> {VOL_TOL} mm^3); still overlapping at t = {lo:.4f} mm"
                    + (f", clear by t = {hi:.4f} mm" if hi is not None else ""),
                    t_mm=0.0, interval=[0.0, _r(lo, 6)], bracket_mm=self.pen["bracket_mm"], pair=pair,
                    faces=faces.get("pairs"), stage="seated",
                    next_step="a declared pad or another face of the base reaches through the seat plane: lower it in "
                              "CAD or move the part")
        self.fail_cands.append({"t": 0.0, "kind": "seat_penetration", "interval_mm": self.pen["interval_mm"],
                                "bracket_mm": self.pen["bracket_mm"], "pair": pair, "faces": faces.get("pairs"),
                                "common_volume_mm3": _r(v, 9), "distance_mm": 0.0,
                                "witness_id": f"{self.rid}/seated_volume"})
        if lo > 0:
            self.witness_plans.append({"kind": "penetration_end", "t": lo, "m": [(lf, None) for lf in self.M],
                                       "o": [(lf, None) for lf in self.B], "measure": ["distance", "common_volume"],
                                       "claim": "penetration", "source": "result.seated.penetration.end_bracket_mm[0]",
                                       "reported": {}, "item": "seat"})

    def _penetration_faces(self):
        """The faces of M and B that bound the seated overlap (Boolean history), and the pairs of them that meet."""
        mset, bset = set(), set()
        for m in self.M:
            for b in self.B:
                try:
                    op = BRepAlgoAPI_Common(m.shape, b.shape)
                    if not op.IsDone():
                        continue
                    for fr in _faces_of(m, self.cache):
                        if not op.IsDeleted(fr.face):
                            mset.add((fr.key, fr.idx))
                    for fr in _faces_of(b, self.cache):
                        if not op.IsDeleted(fr.face):
                            bset.add((fr.key, fr.idx))
                except Exception:  # noqa: BLE001 - reporting only
                    continue
        self.pen_faces = (mset, bset)
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        pairs = []
        for mk in sorted(mset):
            for bk in sorted(bset):
                fm, fb = byref.get(mk), byref.get(bk)
                if fm is None or fb is None or _gap(fm.lim, fb.lim) > CONTACT_TOL:
                    continue
                r = _dist(fm.face, fb.face)
                if r is not None and r[0] <= CONTACT_TOL:
                    pairs.append({"moving_face": fm.ref(), "base_face": fb.ref(), "witness_mm": _rv(r[1], 6)})
        return {"moving": [{"solid": k, "face_index": i} for k, i in sorted(mset)],
                "base": [{"solid": k, "face_index": i} for k, i in sorted(bset)], "pairs": pairs}

    # ---- (b) seat-plane separation -----------------------------------------------------------------
    def _separation(self):
        """SPEC6 2.4 (b), with straddling faces split: a face that crosses the seat plane is cut by it (Boolean common
        with a half-space prism) into a part above and a part below, each classified like a face. The argument is
        point-wise (a point of M on or above the plane and a point of B on or below it are >= t - 2e-6 apart at pose
        t, and their distance never decreases), so it holds for the parts. A split is used only when the above part
        of a moving face (below part of a base face) is verified by its exact support extent and the two parts'
        areas add up to the face's area (1e-6 relative); otherwise the face stays whole and is searched."""
        sep = self.out["separation"]
        self.m_pieces, self.b_pieces = {}, {}
        if self.z0 is None:
            sep["claim"] = "not evaluated: the seat plane is not measured (see the seat reasons)"
            for fr in self.mfaces:
                fr.above = False
                self.m_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
            for fr in self.bfaces:
                fr.below = False
                self.b_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
            return
        n, z0 = self.n, float(self.z0)
        neg = [-x for x in n]
        fails = 0
        for fr in self.mfaces:
            lo, hi = _proj(fr.lim, n)
            if lo >= z0 - SEP_EPS:
                fr.lo, fr.above = lo, True
                continue
            if hi < z0 - SEP_EPS:
                fr.lo, fr.above = None, False
                continue
            try:
                ext = _engine.support(fr.face, neg)[0]
                fr.lo = -ext
                fr.above = fr.lo >= z0 - SEP_EPS
            except Exception:  # noqa: BLE001 - unknown extent: treated as not above (searched)
                fr.above = False
                fails += 1
        for fr in self.bfaces:
            lo, hi = _proj(fr.lim, n)
            if hi <= z0 + SEP_EPS:
                fr.hi, fr.below = hi, True
                continue
            if lo > z0 + SEP_EPS:
                fr.hi, fr.below = None, False
                continue
            try:
                fr.hi = _engine.support(fr.face, n)[0]
                fr.below = fr.hi <= z0 + SEP_EPS
            except Exception:  # noqa: BLE001 - unknown extent: treated as not below (searched)
                fr.below = False
                fails += 1
        # the seat plane's half-spaces, as finite prisms covering every face of M and B
        allb = [fr.lim for fr in self.mfaces + self.bfaces]
        box = [min(b[i] for b in allb) for i in range(3)] + [max(b[i + 3] for b in allb) for i in range(3)]
        centre = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
        half = math.dist(box[:3], box[3:]) + 10.0
        self.plane_spec = {"normal": list(n), "plane_offset_mm": z0, "centre_mm": [_r(c, 6) for c in centre],
                           "half_size_mm": _r(half, 3)}
        from .replay import lift_off_clip, lift_off_halfspace
        halves = {}

        def split(fr, keep, verify):
            """[(clip, shape)] of a straddling face, or None (keep the face whole)."""
            try:
                for side in ("above", "below"):
                    if side not in halves:
                        halves[side] = lift_off_halfspace(self.plane_spec, side)
                parts = {side: lift_off_clip(fr.face, halves[side]) for side in ("above", "below")}
                if parts[keep] is None:
                    return None
                tot = _area(fr.face)
                got = sum(_area(x) for x in parts.values() if x is not None)
                if abs(got - tot) > 1e-6 * max(1.0, tot):
                    return None
                if not verify(parts[keep]):
                    return None
                return [(side, parts[side]) for side in ("above", "below") if parts[side] is not None]
            except Exception:  # noqa: BLE001 - a failed split keeps the face whole (searched)
                return None

        nsplit = [0, 0]
        for fr in self.mfaces:
            if fr.above:
                self.m_pieces[id(fr)] = [_Piece(fr, fr.face, None, True)]
                continue
            if _proj(fr.lim, n)[1] <= z0 + SEP_EPS:
                self.m_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
                continue
            parts = split(fr, "above", lambda sh: -_engine.support(sh, neg)[0] >= z0 - SEP_EPS)
            if parts is None:
                self.m_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
            else:
                nsplit[0] += 1
                self.m_pieces[id(fr)] = [_Piece(fr, sh, side, side == "above") for side, sh in parts]
        for fr in self.bfaces:
            if fr.below:
                self.b_pieces[id(fr)] = [_Piece(fr, fr.face, None, True)]
                continue
            if _proj(fr.lim, n)[0] >= z0 - SEP_EPS:
                self.b_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
                continue
            parts = split(fr, "below", lambda sh: _engine.support(sh, n)[0] <= z0 + SEP_EPS)
            if parts is None:
                self.b_pieces[id(fr)] = [_Piece(fr, fr.face, None, False)]
            else:
                nsplit[1] += 1
                self.b_pieces[id(fr)] = [_Piece(fr, sh, side, side == "below") for side, sh in parts]

        def group(frs):
            out = {}
            for fr in frs:
                out.setdefault(fr.key, []).append(fr.idx)
            return out
        msplit = [fr for fr in self.mfaces if len(self.m_pieces[id(fr)]) > 1]
        bsplit = [fr for fr in self.bfaces if len(self.b_pieces[id(fr)]) > 1]
        sep["moving_faces"] = {"above": group(f for f in self.mfaces if f.above),
                               "split": group(msplit),
                               "other": group(f for f in self.mfaces if not f.above and f not in msplit),
                               "counts": [sum(1 for f in self.mfaces if f.above), len(msplit),
                                          sum(1 for f in self.mfaces if not f.above) - len(msplit)]}
        sep["base_faces"] = {"below": group(f for f in self.bfaces if f.below),
                             "split": group(bsplit),
                             "other": group(f for f in self.bfaces if not f.below and f not in bsplit),
                             "counts": [sum(1 for f in self.bfaces if f.below), len(bsplit),
                                        sum(1 for f in self.bfaces if not f.below) - len(bsplit)]}
        sep["counts_note"] = "counts: [whole faces on the separated side, faces split by the seat plane, other faces]"
        sep["seat_plane"] = self.plane_spec
        sep["support_failures"] = fails
        na = sum(1 for ps in self.m_pieces.values() for p in ps if p.sep)
        nb = sum(1 for ps in self.b_pieces.values() for p in ps if p.sep)
        sep["claim"] = (f"{na} moving face(s) or face part(s) lie on or above the seat plane x.n = {z0:.6f} mm and {nb} "
                        f"base face(s) or part(s) on or below it (exact support extents, eps {SEP_EPS} mm; "
                        f"{len(msplit)} moving and {len(bsplit)} base face(s) that cross the plane are split by it): "
                        f"every such pair is at least t - {2 * SEP_EPS:g} mm apart at pose t and its point distances "
                        f"never decrease, so these {na * nb} pairs are credited for t in [0, {self.T:g}] without a "
                        "motion search")
        self.log(f"separation: {sep['moving_faces']['counts']} moving, {sep['base_faces']['counts']} base faces "
                 f"(separated side, split, other) about the seat plane {z0:.6f}")
        self._split_solids()

    def _split_solids(self):
        """SPEC6 P6-E2: M+ = M n {x.n >= z0}, M- = M n {x.n <= z0}, B+, B- likewise (Boolean commons with the
        half-space prisms), verified: piece volumes sum to the solid's within 1e-6 relative + 1e-6 mm^3, and each
        piece's support extent along +-n lies on its side of the plane within 1e-6 mm. Separated: M+ against B-.
        The near-seat search runs on M- against B and M+ against B+. A failed Boolean or verification is
        INCONCLUSIVE kernel_failure."""
        from .replay import lift_off_clip_solid, lift_off_halfspace
        sep = self.out["separation"]
        n, z0 = self.n, float(self.z0)
        neg = [-x for x in n]
        self.solid_parts, self.split_ok, rows = {}, True, []
        try:
            halves = {side: lift_off_halfspace(self.plane_spec, side) for side in ("above", "below")}
        except Exception as e:  # noqa: BLE001
            self.split_ok = False
            self.kernel("separation", f"the seat-plane half-spaces could not be built: {type(e).__name__}: {e}")
            sep["solids_split"] = []
            return
        for role, leaves in (("moving", self.M), ("base", self.B)):
            for lf in leaves:
                row = {"solid": solid_key(lf), "role": role, "volume_mm3": None, "above_mm3": None, "below_mm3": None,
                       "ok": False, "problems": []}
                parts = {"above": None, "below": None}
                try:
                    vol = _volume(lf.shape)
                    vols = {}
                    for side in ("above", "below"):
                        sh = lift_off_clip_solid(lf.shape, halves[side])
                        v = _volume(sh) if sh is not None else 0.0
                        parts[side], vols[side] = (sh if v > 0.0 else None), v
                    row.update(volume_mm3=_r(vol, 6), above_mm3=_r(vols["above"], 6), below_mm3=_r(vols["below"], 6))
                    err = abs(vols["above"] + vols["below"] - vol)
                    if err > 1e-6 * vol + 1e-6:
                        row["problems"].append(f"piece volumes {vols['above']:.6f} + {vols['below']:.6f} differ from the "
                                               f"solid's {vol:.6f} mm^3 by {err:.3g}")
                    if parts["above"] is not None:
                        lo = -_engine.support(parts["above"], neg)[0]
                        row["above_min_mm"] = _r(lo, 9)
                        if lo < z0 - SEP_EPS:
                            row["problems"].append(f"the part above reaches x.n = {lo:.9f} < {z0} - {SEP_EPS}")
                    if parts["below"] is not None:
                        hi = _engine.support(parts["below"], n)[0]
                        row["below_max_mm"] = _r(hi, 9)
                        if hi > z0 + SEP_EPS:
                            row["problems"].append(f"the part below reaches x.n = {hi:.9f} > {z0} + {SEP_EPS}")
                except Exception as e:  # noqa: BLE001
                    row["problems"].append(f"{type(e).__name__}: {e}")
                row["ok"] = not row["problems"]
                if not row["ok"]:
                    self.split_ok = False
                    self.kernel("separation", f"splitting {solid_key(lf)} at the seat plane failed verification: "
                                f"{'; '.join(row['problems'])}", pair=None)
                self.solid_parts[id(lf)] = parts
                rows.append(row)
        sep["solids_split"] = rows
        sep["split_ok"] = self.split_ok
        if self.split_ok:
            def vol(role, side):
                return sum(r[f"{side}_mm3"] or 0.0 for r in rows if r["role"] == role)
            sep["claim"] = (f"M and B split at the seat plane x.n = {z0:.6f} mm (verified: piece volumes and support "
                            f"extents): M+ {vol('moving', 'above'):.3f} / M- {vol('moving', 'below'):.3f} mm^3, B+ "
                            f"{vol('base', 'above'):.3f} / B- {vol('base', 'below'):.3f} mm^3. Every point of M+ and every "
                            f"point of B- are at least t - {2 * SEP_EPS:g} mm apart at pose t and their distance never "
                            f"decreases, so M+ against B- is credited for t in [0, {self.T:g}]; M- against B and M+ "
                            "against B+ are searched over the near-seat interval")
        self.log("solids split at the seat plane: " + ", ".join(
            f"{r['solid']} {r['above_mm3']}/{r['below_mm3']} mm^3 {'ok' if r['ok'] else 'FAILED'}" for r in rows))

    # ---- (a) contacts and (c) t = 0 local gaps ------------------------------------------------------
    def _inplane_area(self, fm, fb):
        """2D overlap area of two planar faces lying in the seat plane (moving normal -n, base normal +n), or
        None when they do not both lie in it; raises EvaluationError if the Boolean fails."""
        if self.z0 is None:
            return None
        n, z0 = self.n, float(self.z0)
        pm, pb = fm.plane, fb.plane
        if pm is None or pb is None:
            return None
        if max(abs(pm[0][i] + n[i]) for i in range(3)) > NORMAL_TOL or \
                max(abs(pb[0][i] - n[i]) for i in range(3)) > NORMAL_TOL:
            return None
        om, ob = _dot(n, pm[1]), _dot(n, pb[1])
        if abs(om - z0) > OFFSET_TOL or abs(ob - z0) > OFFSET_TOL:
            return None
        try:
            op = BRepAlgoAPI_Common(_translate(fm.face, n, ob - om), fb.face)
            if not op.IsDone():
                raise EvaluationError("overlap Boolean failed")
            return _area(op.Shape())
        except EvaluationError:
            raise
        except Exception as e:  # noqa: BLE001
            raise EvaluationError(f"overlap Boolean failed: {e}")

    def _on_patches(self, fm, fb, region=False):
        """SPEC6 2.4 (a): every extremal solution point of the pair within PATCH_TOL of a declared moving face and
        of a declared base face (their closures): True; an extremal point off them: False (undeclared); None if a
        query failed. Extra check (fail-closed, see the module docstring): BRepExtrema reports a line contact by its
        end points only, so points of the pair's Boolean section (vertices, and five points along each section edge)
        that lie on both faces are checked too; one off the declared faces returns ("off", point) and the contact is
        not certified (INCONCLUSIVE), never a FAIL."""
        if self.F_decl is None or self.G_decl is None:
            return False
        sols = _solutions(fm.face, fb.face)
        if not sols:
            return None

        def off(p):
            if region:      # phase12/SPEC.md P12-E1: on a declared base face and on the seat plane
                b = _point_dist(p, self.G_decl)
                if b is None or self.z0 is None:
                    return None
                return b > PATCH_TOL or abs(_dot(self.n, p) - float(self.z0)) > PATCH_TOL
            a, b = _point_dist(p, self.F_decl), _point_dist(p, self.G_decl)
            if a is None or b is None:
                return None
            return a > PATCH_TOL or b > PATCH_TOL
        for p1, p2 in sols:
            for p in (p1, p2):
                o = off(p)
                if o is None:
                    return None
                if o:
                    return False
        for p in _section_points(fm.face, fb.face):
            da, db = _point_dist(p, fm.face), _point_dist(p, fb.face)
            if da is None or db is None or da > PATCH_TOL or db > PATCH_TOL:
                continue                    # not a point of both faces: not a contact point
            o = off(p)
            if o is None or o:
                return ("off", p)
        return True

    def _seated_pairs(self):
        st = self.out["seated"]
        R = max(self.zn, self.g + self.band)
        near, failed = [], []
        for fm in self.mfaces:
            for fb in self.bfaces:
                if _gap(fm.lim, fb.lim) > R:
                    continue
                r = _dist(fm.face, fb.face)
                if r is None:
                    failed.append((fm, fb))
                    continue
                near.append((fm, fb, r[0], r[1], r[2]))
        for fm, fb in failed[:5]:
            self.kernel("seated pose", f"the distance query failed for {fm.name()} / {fb.name()} at t = 0",
                        faces={"moving": fm.ref(), "base": fb.ref()}, t_mm=0.0)
        self.contact_pairs = []
        pen_m, pen_b = self.pen_faces
        complete = self.binding_complete
        for fm, fb, d, p1, p2 in near:
            if d > CONTACT_TOL:
                continue
            mref, bref = (fm.key, fm.idx), (fb.key, fb.idx)
            c = {"moving_face": fm.ref(), "base_face": fb.ref(), "class": None, "area_mm2": None,
                 "witness_mm": _rv(p2, 6), "distance_mm": _r(d, 9), "separated": None}
            name = self.decl_pairs.get((mref, bref))
            if name is not None:
                c["class"], c["pair"] = "seat", name
            else:
                try:
                    a = self._inplane_area(fm, fb)
                except EvaluationError as e:
                    a = None
                    c["class"] = "unclassified"
                    self.kernel("seated pose", f"{fm.name()} / {fb.name()}: {e.message}; the contact cannot be "
                                "classified", t_mm=0.0, faces={"moving": fm.ref(), "base": fb.ref()})
                in_region = self.region and bref in self.region_bases     # phase12/SPEC.md P12-E1
                if c["class"] is None:
                    c["area_mm2"] = None if a is None else _r(a, 6)
                    if a is not None and a > AREA_TOL and in_region:
                        c["class"], c["support_region"] = "patch_boundary", True
                        c["why"] = (f"area contact in the seat plane ({a:.6f} mm^2) on a declared support-region face "
                                    "(support = \"region\")")
                    elif a is not None and a > AREA_TOL:
                        c["class"], c["why"] = "undeclared", f"area contact in the seat plane ({a:.6f} mm^2)"
                    elif self.pen is not None and mref in pen_m and bref in pen_b:
                        c["class"] = "penetration"
                    else:
                        # P12-E1: with a support region, every point or line contact is tested against the region
                        # (on the declared base faces' closure and on the seat plane), as the face rule tests every
                        # pair against the declared faces' closures
                        on = self._on_patches(fm, fb, region=self.region)
                        if on is None:
                            c["class"] = "unclassified"
                            self.kernel("seated pose", f"{fm.name()} / {fb.name()}: the extremal points of the contact "
                                        "could not be measured", t_mm=0.0, faces={"moving": fm.ref(), "base": fb.ref()})
                        elif isinstance(on, tuple):
                            c["class"] = "unclassified"
                            c["why"] = (f"the contact reaches {_rv(on[1], 4)}, off the declared seat faces, between "
                                        "extremal points that lie on them (a line contact); not certified")
                            c["off_patch_xyz_mm"] = _rv(on[1], 6)
                        elif on:
                            c["class"] = "patch_boundary"
                            if self.region:
                                c["support_region"] = True
                                c["why"] = ("every contact point lies on the seat plane and on a declared support-region "
                                            "face (support = \"region\")")
                        else:
                            c["class"] = "undeclared"
                            c["why"] = "an extremal contact point lies off the declared seat faces"
                if c["class"] == "undeclared" and not complete:
                    c["class"] = "unbound"          # SPEC6 P6-E3
                    c["why"] = ("a declared seat face is unresolved (see the seat reasons): this contact may be the one "
                                "the unresolved declaration covers")
            st["contacts"].append(c)
            self.contact_pairs.append((fm, fb, d, p1, p2, c))
        unb = [x for x in self.contact_pairs if x[5]["class"] == "unbound"]
        if unb:
            fm, fb, d, p1, p2, c = unb[0]
            code = next((r["code"] for r in self.rec.get("reasons") or []
                         if r.get("code") in ("seat_face_missing", "seat_face_ambiguous", "seat_unsupported")),
                        "seat_unsupported")
            self.reason(code, "INCONCLUSIVE",
                        f"{len(unb)} face pair(s) touch at the seated pose outside the resolved seat faces, first "
                        f"{fm.name()} / {fb.name()} at {c['witness_mm']}; a declared face is unresolved, so they may be "
                        "the declared contact (unbound, SPEC6 P6-E3)", t_mm=0.0, pair=[fm.key, fb.key], stage="seated",
                        faces=[{"moving_face": x[0].ref(), "base_face": x[1].ref()} for x in unb[:10]])
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": [fm.key, fb.key], "code": code,
                                  "stage": "seated"})
        offp = [x for x in self.contact_pairs if x[5].get("off_patch_xyz_mm") is not None]
        if offp:
            fm, fb, d, p1, p2, c = offp[0]
            self.reason("seat_unsupported", "INCONCLUSIVE",
                        f"{len(offp)} touching face pair(s) are line contacts whose extremal points lie on the declared "
                        f"seat faces but which also touch off them, first {fm.name()} / {fb.name()} at "
                        f"{c['off_patch_xyz_mm']}: contact only through the declared faces is not certified",
                        t_mm=0.0, pair=[fm.key, fb.key], stage="seated",
                        faces=[{"moving_face": x[0].ref(), "base_face": x[1].ref(), "xyz_mm": x[5]["off_patch_xyz_mm"]}
                               for x in offp[:10]],
                        next_step="declare the supporting face in the seat if it is intended, or relieve it in CAD")
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": [fm.key, fb.key], "code": "seat_unsupported",
                                  "stage": "seated"})
        # verified undeclared contacts
        und = [x for x in self.contact_pairs if x[5]["class"] == "undeclared"]
        for k, (fm, fb, d, p1, p2, c) in enumerate(und):
            pair = [fm.key, fb.key]
            if k < 5:
                self.witness_plans.append({"kind": "undeclared_contact", "t": 0.0, "m": [(fm.leaf, [fm.idx])],
                                           "o": [(fb.leaf, [fb.idx])], "measure": ["distance"], "claim": "contact",
                                           "reported": {"distance_mm": d}, "ref": p2, "item": "seat",
                                           "source": "result.seated.contacts[class = undeclared]"})
        if und:
            fm, fb, d, p1, p2, c = und[0]
            self.reason("undeclared_contact", "FAIL",
                        f"{len(und)} face pair(s) touch at the seated pose outside the declared seat, first "
                        f"{fm.name()} / {fb.name()} at {_rv(p2, 4)} ({c.get('why')}); distance {d:.6f} mm is below "
                        f"the near-seat floor {self.g:g} mm", t_mm=0.0, pair=[fm.key, fb.key],
                        faces=[{"moving_face": x[0].ref(), "base_face": x[1].ref(), "witness_mm": _rv(x[4], 6)}
                               for x in und[:10]], stage="seated",
                        next_step="declare this face pair in the seat if the contact is intended; otherwise open the gap "
                                  "in CAD")
            self.fail_cands.append({"t": 0.0, "kind": "undeclared_contact", "interval_mm": [0.0, 0.0],
                                    "bracket_mm": [0.0, 0.0], "pair": [fm.key, fb.key],
                                    "faces": {"moving": fm.ref(), "base": fb.ref()}, "distance_mm": _r(d, 9),
                                    "witness": {"moving_xyz_mm": _rv(p1, 6), "base_xyz_mm": _rv(p2, 6)},
                                    "witness_id": f"{self.rid}/undeclared_contact"})
        # sliding contact and non-separated declared pairs: unsupported by the planar contract. A touching face pair
        # is separated when every part pair that is not (above, below) stays apart at t = 0 (the contact lies only
        # between separated parts); a part pair that touches is left out of the search.
        self.excluded = []
        for fm, fb, d, p1, p2, c in self.contact_pairs:
            if self.z0 is None:
                c["separated"] = None
                continue
            touching = []
            for pm in self.m_pieces[id(fm)]:
                for pb in self.b_pieces[id(fb)]:
                    if self._parts_separated(pm, pb):
                        continue
                    r = _dist(pm.face, pb.face) if _gap(pm.lim, pb.lim) <= CONTACT_TOL else (1.0,)
                    if r is None or r[0] <= CONTACT_TOL:
                        touching.append((pm, pb))
            c["separated"] = not touching
            if len(self.m_pieces[id(fm)]) > 1 or len(self.b_pieces[id(fb)]) > 1:
                c["split"] = True
            if touching and c["class"] in ("seat", "patch_boundary", "unclassified", "unbound"):
                for pm, pb in touching:
                    self.excluded.append((pm, pb, c))
        for fm, fb, c in self.excluded:
            if c["class"] == "patch_boundary":
                c["sliding"] = True
        for fm, fb, c in self.excluded:
            self.unproved.append({"interval_mm": [0.0, self.zn], "pair": [fm.key, fb.key],
                                  "code": "seat_unsupported" if c["class"] in ("seat", "patch_boundary")
                                  else "coverage_gap",
                                  "stage": "near_seat"})
        seen = set()
        sl = []
        for x in self.excluded:
            if x[2]["class"] == "patch_boundary" and id(x[2]) not in seen:
                seen.add(id(x[2]))
                sl.append(x)
        if sl:
            fm, fb, c = sl[0]
            self.reason("seat_unsupported", "INCONCLUSIVE",
                        f"sliding contact along the seat boundary: {len(sl)} touching face pair(s) are not separated by "
                        f"the seat plane, first {fm.name()} / {fb.name()} at {c['witness_mm']}; the planar contract "
                        "does not certify contact for t > 0", t_mm=0.0, pair=[fm.key, fb.key], stage="seated",
                        faces=[{"moving_face": x[0].ref(), "base_face": x[1].ref()} for x in sl[:10]],
                        next_step="open a gap between the part and the wall it slides along, or treat the lift as guided "
                                  "(not certified here)")
        ns = [x for x in self.excluded if x[2]["class"] == "seat"]
        ns = [x for k, x in enumerate(ns) if all(x[2] is not y[2] for y in ns[:k])]
        if ns:
            fm, fb, c = ns[0]
            self.reason("seat_unsupported", "INCONCLUSIVE",
                        f"declared pair {c.get('pair')} ({fm.name()} / {fb.name()}) is not separated by the seat plane "
                        f"(the base face reaches above x.n = {self.z0} + {SEP_EPS} mm)", stage="seated",
                        pair=[fm.key, fb.key], t_mm=0.0)
        # t = 0 local gaps of every other pair
        local = []
        for fm, fb, d, p1, p2 in near:
            if d <= CONTACT_TOL or ((fm.key, fm.idx), (fb.key, fb.idx)) in self.decl_pairs:
                continue
            local.append((d, fm, fb, p1, p2))
        local = self._classify_local(local)
        # The scan above measured every pair whose boxes come within R; an unmeasured pair is farther than R. If no
        # local gap was found within R (or the nearest one lies beyond R), widen the scan until the reported minimum is
        # exact: every pair left unmeasured is then farther than it (lead, after graded run 1: the analytic fixture's
        # nearest non-seat pair is 1.0 mm away, beyond R = 0.5, and was reported as null).
        lo, hi = R, R
        while (not local or min(x[0] for x in local) > hi) and hi < 4096.0:
            lo, hi = hi, hi * 2.0
            for fm in self.mfaces:
                for fb in self.bfaces:
                    gb = _gap(fm.lim, fb.lim)
                    if not (lo < gb <= hi):
                        continue
                    r = _dist(fm.face, fb.face)
                    if r is None:
                        continue            # reporting only: a failed query here cannot change the verdict
                    if r[0] <= CONTACT_TOL or ((fm.key, fm.idx), (fb.key, fb.idx)) in self.decl_pairs:
                        continue
                    local.append((r[0], fm, fb, r[1], r[2]))
        R = hi
        local.sort(key=lambda x: x[0])
        st["local_gaps"] = [{"moving_face": fm.ref(), "base_face": fb.ref(), "distance_mm": _r(d, 6),
                             "moving_xyz_mm": _rv(p1, 4), "base_xyz_mm": _rv(p2, 4),
                             "separated": None if self.z0 is None else self._faces_separated(fm, fb)}
                            for d, fm, fb, p1, p2 in local[:12]]
        st["local_radius_mm"] = R
        st["local_pairs_measured"] = len(near)
        self.local_min = local[0] if local else None
        self.local_all = local
        if local:
            d, fm, fb, p1, p2 = local[0]
            st["min_local_gap_mm"] = _r(d, 6)
            st["limiting_local_pair"] = {"moving_face": fm.ref(), "base_face": fb.ref(), "distance_mm": _r(d, 9),
                                         "moving_xyz_mm": _rv(p1, 6), "base_xyz_mm": _rv(p2, 6), "t_mm": 0.0,
                                         "separated": None if self.z0 is None else self._faces_separated(fm, fb)}
            self.witness_plans.append({"kind": "local_gap", "t": 0.0, "m": [(fm.leaf, [fm.idx])],
                                       "o": [(fb.leaf, [fb.idx])], "measure": ["distance"], "claim": "value",
                                       "requirement": self.g, "reported": {"distance_mm": d}, "ref": p2,
                                       "item": "seat", "source": "result.seated.limiting_local_pair"})
        else:
            st["min_local_gap_mm"] = None
            st["note"] = f"no other face pair comes within {R:g} mm at the seated pose"
        below = [x for x in local if x[0] < self.g - self.band]
        if below:
            d, fm, fb, p1, p2 = below[0]
            self.reason("below_near_seat_floor", "FAIL",
                        f"at the seated pose {fm.name()} / {fb.name()} are {d:.6f} mm apart, below the near-seat floor "
                        f"{self.g:g} mm (band {self.band:g}); {len(below)} pair(s) below", t_mm=0.0, interval=[0.0, 0.0],
                        pair=[fm.key, fb.key], faces={"moving": fm.ref(), "base": fb.ref()}, stage="seated")
            self.fail_cands.append({"t": 0.0, "kind": "below_near_seat_floor", "interval_mm": [0.0, 0.0],
                                    "bracket_mm": [0.0, 0.0], "pair": [fm.key, fb.key],
                                    "faces": {"moving": fm.ref(), "base": fb.ref()}, "distance_mm": _r(d, 9),
                                    "witness": {"moving_xyz_mm": _rv(p1, 6), "base_xyz_mm": _rv(p2, 6)},
                                    "witness_id": f"{self.rid}/local_gap"})
        near_t = [x for x in local if abs(x[0] - self.g) <= self.band]
        if near_t and not below:
            d, fm, fb, p1, p2 = near_t[0]
            self.reason("near_threshold", "INCONCLUSIVE",
                        f"at the seated pose {fm.name()} / {fb.name()} are {d:.6f} mm apart, inside the +/-{self.band:g} "
                        f"mm band around the near-seat floor {self.g:g} mm", t_mm=0.0, pair=[fm.key, fb.key],
                        stage="seated")
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": [fm.key, fb.key], "code": "near_threshold",
                                  "stage": "seated"})
        st["status"] = ("FAIL" if (und or self.pen is not None) else
                        "INCONCLUSIVE" if (failed or sl or ns or not st["boolean_ok"] or
                                           any(c["class"] in ("unclassified", "unbound") for c in st["contacts"]))
                        else "PASS")
        self.local_status = "FAIL" if below else "INCONCLUSIVE" if (near_t or failed) else "PASS"
        n_cls = {}
        for c in st["contacts"]:
            n_cls[c["class"]] = n_cls.get(c["class"], 0) + 1
        st["contact_classes"] = n_cls
        self.log(f"seated pose: {len(st['contacts'])} touching face pair(s) {n_cls}; nearest other pair "
                 + (f"{local[0][0]:.4f} mm" if local else f"beyond {R:g} mm"))

    # ---- engine runs ----------------------------------------------------------------------------
    def _search(self, ps, stage):
        """Run one engine search; never raises (a kernel exception becomes an evaluation failure)."""
        try:
            res = ps.run()
        except Exception as e:  # noqa: BLE001
            res = ps.res
            res.status = "INCONCLUSIVE"
            res.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE",
                                "message": f"{type(e).__name__}: {e}"})
        self.evals += res.evals
        return res

    def _locate(self, p, frs, t=0.0):
        """The face of `frs` (moving faces are at pose t) that holds point p, or None."""
        best = None
        for fr in frs:
            lim = _shift(fr.lim, self.n, t) if t else fr.lim
            if _point_box_gap(p, lim) > 1e-5:
                continue
            q = [p[i] - self.n[i] * t for i in range(3)] if t else p
            d = _point_dist(q, fr.face)
            if d is not None and (best is None or d < best[0]):
                best = (d, fr)
        return best[1] if best is not None and best[0] <= 1e-5 else None

    def _closest(self, smp, mfrs, ofrs, obstacle_word="base"):
        if smp is None:
            return None
        out = {"t_mm": _r(smp.s, 6), "distance_mm": _r(smp.d, 6), "moving_xyz_mm": _rv(smp.p_moving, 4),
               f"{obstacle_word}_xyz_mm": _rv(smp.p_obstacle, 4), "faces": None, "_s": smp.s, "_d": smp.d,
               "_ref": smp.p_obstacle}
        try:
            fm = self._locate(smp.p_moving, mfrs, smp.s) if smp.p_moving else None
            fo = self._locate(smp.p_obstacle, ofrs) if smp.p_obstacle else None
            out["faces"] = {"moving": fm.ref() if fm else None, obstacle_word: fo.ref() if fo else None}
            out["_frs"] = (fm, fo)
        except Exception:  # noqa: BLE001 - reporting only
            pass
        return out

    def _absorb(self, res, stage, s_lo, s_hi, near, pair, mfrs, ofrs, word, piece=None):
        """Turn one engine PairResult into lift-off reasons, failure candidates and unproved intervals."""
        floor = self.g if near else self.floor
        what = "near-seat floor" if near else "floor"
        for r in res.reasons:
            code = r["code"]
            iv = r.get("interval")
            if code == "below_minimum":
                code = "below_near_seat_floor" if near else "below_minimum"
            elif code in ("evaluation_failure", "overlap_unknown"):
                code = "kernel_failure"
            msg = r["message"]
            if code in ("below_near_seat_floor", "below_minimum") and res.violations:
                v0 = min(res.violations, key=lambda v: v["s_from"])
                msg = (f"distance below the {what} {floor:g} mm (band {self.band:g}) from t = {v0['s_from']:.4f} to "
                       f"{v0['s_to']:.4f} mm (start between {v0['bracket_from'][0]:.4f} and {v0['s_from']:.4f}); "
                       f"lowest evaluated {v0['min']:.4f} mm")
            elif code == "coverage_gap" and iv:
                msg = (f"not proven >= {floor + self.band:.4f} mm between evaluated poses over t = {iv[0]:.4f}.."
                       f"{iv[1]:.4f} mm (proven >= {res.certified_lower_bound} mm)")
            elif code == "interference" and iv:
                msg = f"interference (common volume) over t = {iv[0]:.4f}..{iv[1]:.4f} mm"
            self.reason(code, r["status"], f"{stage}: {msg}", stage=stage, pair=pair,
                        interval=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, engine_code=r["code"],
                        next_step=r.get("next_step"))
            if r["status"] == "INCONCLUSIVE":
                ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [s_lo, s_hi])
                self.unproved.append({"interval_mm": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pair, "code": code,
                                      "stage": stage})
        runs = sorted(res.violations, key=lambda v: v["s_from"])
        if runs:
            v0 = runs[0]
            first = v0.get("first")
            kind = ("interference" if v0.get("kind") == "interference" else
                    "below_near_seat_floor" if near else "below_minimum")
            cand = {"t": v0["s_from"], "kind": kind, "interval_mm": [_r(v0["s_from"], 6), _r(v0["s_to"], 6)],
                    "bracket_mm": [_r(v0["bracket_from"][0], 6), _r(v0.get("bracket_to", [0, v0["s_to"]])[1], 6)],
                    "start_bracket_mm": [_r(v0["bracket_from"][0], 6), _r(v0["bracket_from"][1], 6)],
                    "pair": pair, "distance_mm": _r(first.d, 6) if first else None, "stage": stage,
                    "common_volume_mm3": _r(v0.get("overlap_max"), 6) if kind == "interference" else None}
            if first is not None:
                cl = self._closest(first, mfrs, ofrs, word)
                cand["faces"] = cl.get("faces") if cl else None
                cand["witness"] = {"moving_xyz_mm": _rv(first.p_moving, 6), f"{word}_xyz_mm": _rv(first.p_obstacle, 6)}
                cand["_sample"] = first
                cand["_frs"] = (cl or {}).get("_frs")
                cand["_piece"] = piece
            self.fail_cands.append(cand)

    def _near_seat(self):
        ns = self.out["near_seat"]
        if self.z0 is None:
            ns["status"] = "not_run"
            self.reason("seat_unsupported" if "seat_unsupported" in (self.rec.get("withheld_because") or []) else
                        "coverage_gap", "INCONCLUSIVE",
                        "near-seat: not evaluated, the seat plane is not measured on this revision (see the seat "
                        "reasons)", stage="near_seat", interval=[self.a, self.a + self.zn])
            self.unproved.append({"interval_mm": [self.a, self.a + self.zn], "pair": None, "code": "coverage_gap",
                                  "stage": "near_seat"})
            return
        excl = {(id(pm), id(pb)) for pm, pb, _ in self.excluded}
        ns["excluded_pairs"] = [{"moving_face": pm.ref(), "base_face": pb.ref(), "class": c["class"]}
                                for pm, pb, c in self.excluded]
        if not self.split_ok:
            ns["status"] = "INCONCLUSIVE"
            self.unproved.append({"interval_mm": [self.a, self.a + self.zn], "pair": None, "code": "kernel_failure",
                                  "stage": "near_seat"})
            self.near_closest = None
            return
        # SPEC6 P6-E2: the non-separated pieces are M- against B and M+ against B+ (per solid pair). A piece pair
        # that holds a touching part pair left out of the search (sliding contact) is searched on its face parts
        # without those part pairs; every other piece pair on the solid pieces themselves.
        jobs = []
        for m in self.M:
            mparts = self.solid_parts.get(id(m)) or {}
            for b in self.B:
                bparts = self.solid_parts.get(id(b)) or {}
                for label, mclip, bclip, msep, bsel in (
                        ("moving part below the seat plane vs base", "below", None, False, lambda q: True),
                        ("moving part above the seat plane vs base part above it", "above", "above", True,
                         lambda q: not q.sep)):
                    mshape = mparts.get(mclip)
                    bshape = b.shape if bclip is None else bparts.get(bclip)
                    if mshape is None or bshape is None:
                        ns["searches"].append({"set": f"{label}: {m.path} / {b.path}", "status": "PASS",
                                               "note": "a piece is empty: no point pair to search"})
                        continue
                    mfp = [p for fr in self.mfaces if fr.leaf is m for p in self.m_pieces[id(fr)] if p.sep == msep]
                    bfp = [q for fr in self.bfaces if fr.leaf is b for q in self.b_pieces[id(fr)] if bsel(q)]
                    bad = {}
                    for pm in mfp:
                        for pb in bfp:
                            if (id(pm), id(pb)) in excl:
                                bad.setdefault(id(pm), (pm, set()))[1].add(id(pb))
                    if not bad:
                        jobs.append({"label": f"{label}: {m.path} / {b.path}", "solid": True, "m": m, "b": b,
                                     "mclip": mclip, "bclip": bclip, "ms": mshape, "bs": bshape,
                                     "mfrs": _faces_of(m, self.cache), "bfrs": _faces_of(b, self.cache)})
                        continue
                    main = [f for f in mfp if id(f) not in bad]
                    if main:
                        jobs.append({"label": f"{label}: {m.path} / {b.path} (face parts, sliding pairs left out)",
                                     "solid": False, "ms": main, "bs": bfp})
                    for pm, drop in bad.values():
                        rest = [q for q in bfp if id(q) not in drop]
                        if rest:
                            jobs.append({"label": f"{label} ({pm.name()} without its excluded contact partner(s))",
                                         "solid": False, "ms": [pm], "bs": rest})
        pair = [solid_key(self.M[0]), solid_key(self.B[0])]
        bounds, closest, status = [], None, "PASS"
        for job in jobs:
            label = job["label"]
            if self.out_of_time():
                self.reason("search_limit", "INCONCLUSIVE", f"near-seat: time budget spent before '{label}' was "
                            "searched", stage="near_seat", interval=[self.a, self.a + self.zn])
                self.unproved.append({"interval_mm": [self.a, self.a + self.zn], "pair": pair, "code": "search_limit",
                                      "stage": "near_seat"})
                status = "INCONCLUSIVE"
                continue
            piece = None
            if job["solid"]:
                m, b = job["m"], job["b"]
                jpair = [solid_key(m), solid_key(b)]
                ps = _engine.PairSearch((f"{m.path} ({job['mclip']} the seat plane)", job["ms"]),
                                        (b.path + (f" ({job['bclip']} the seat plane)" if job["bclip"] else ""),
                                         job["bs"]), tuple(self.n), self.a, self.a + self.zn, self.g, self.st_local)
                mfrs, bfrs = job["mfrs"], job["bfrs"]
                piece = (m, job["mclip"], b, job["bclip"])
                info = {"pieces": {"moving": [solid_key(m), job["mclip"]], "base": [solid_key(b), job["bclip"]]}}
            else:
                ms, bs = job["ms"], job["bs"]
                jpair = pair
                ps = _FaceSetSearch((f"{self.sd.moving} ({len(ms)} faces)", _compound([f.face for f in ms])),
                                    (f"{self.sd.base} ({len(bs)} faces)", _compound([f.face for f in bs])),
                                    tuple(self.n), self.a, self.a + self.zn, self.g, self.st_local)
                mfrs, bfrs = ms, bs
                info = {"moving_faces": len(ms), "base_faces": len(bs)}
            res = self._search(ps, "near_seat")
            cl = self._closest(res.closest, mfrs, bfrs, "base")
            if cl is not None and piece is not None:
                cl["_piece"] = piece
            ns["searches"].append({"set": label, **info,
                                   "status": res.status, "certified_lower_bound_mm": res.certified_lower_bound,
                                   "pruned_bound_mm": res.pruned_bound, "poses": res.evals,
                                   "closest": {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None,
                                   "seconds": res.seconds})
            self.searches.append(("near_seat", res))
            self._absorb(res, "near_seat", self.a, self.a + self.zn, True, jpair, mfrs, bfrs, "base", piece=piece)
            for v in res.violations:
                ns["violations"].append({"interval_mm": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                         "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                         "min_distance_mm": _r(v["min"], 6), "set": label})
            for a, b in res.unproven_near:
                ns["unproved"].append({"interval_mm": [_r(a, 6), _r(b, 6)], "set": label})
            status = _worst(status, res.status)
            if res.certified_lower_bound is not None:
                bounds.append(res.certified_lower_bound)
            elif res.pruned_bound is not None:
                bounds.append(res.pruned_bound)
            if cl and (closest is None or cl["distance_mm"] < closest["distance_mm"]):
                closest = cl
            self.log(f"near-seat [{label}]: {res.status}, proven >= {res.certified_lower_bound} mm "
                     f"({res.evals} poses, {res.seconds}s)")
        # separated (above, below) parts keep their t = 0 distance (non-decreasing): bounded below by the t = 0
        # distance of their face pair (every non-exempt face pair within the local radius; the others are farther)
        bounds.append(min(x[0] for x in self.local_all) if self.local_all else
                      self.out["seated"].get("local_radius_mm") or self.zn)
        lm = self.local_min
        if self.excluded:
            status = _worst(status, "INCONCLUSIVE")
        status = _worst(status, self.local_status)
        ns["status"] = status
        ns["certified_lower_bound_mm"] = _r(min(bounds), 6) if bounds else None
        if lm is not None and (closest is None or lm[0] <= closest["distance_mm"]):
            d, fm, fb, p1, p2 = lm
            closest = {"t_mm": 0.0, "distance_mm": _r(d, 6), "moving_xyz_mm": _rv(p1, 4), "base_xyz_mm": _rv(p2, 4),
                       "faces": {"moving": fm.ref(), "base": fb.ref()}, "_frs": (fm, fb), "_s": 0.0, "_d": d,
                       "_ref": p2}
        self.near_closest = closest
        ns["closest"] = {k: v for k, v in closest.items() if not k.startswith("_")} if closest else None

    def _clear_segment(self):
        cs = self.out["clear_segment"]
        status, bounds, closest, best = "PASS", [], None, None
        for m in self.M:
            for b in self.B:
                pk = [solid_key(m), solid_key(b)]
                if self.out_of_time():
                    self.reason("search_limit", "INCONCLUSIVE", "clear segment: time budget spent before the search",
                                stage="clear_segment", pair=pk, interval=[self.a + self.zn, self.T])
                    self.unproved.append({"interval_mm": [self.a + self.zn, self.T], "pair": pk, "code": "search_limit",
                                          "stage": "clear_segment"})
                    status = "INCONCLUSIVE"
                    continue
                ps = _engine.PairSearch((m.path, m.shape), (b.path, b.shape), tuple(self.n), self.a + self.zn, self.T,
                                        self.floor, self.st_floor)
                res = self._search(ps, "clear_segment")
                self.searches.append(("clear_segment", res))
                mfrs, bfrs = _faces_of(m, self.cache), _faces_of(b, self.cache)
                cl = self._closest(res.closest, mfrs, bfrs, "base")
                cs["pairs"].append({"pair": pk, "status": res.status,
                                    "certified_lower_bound_mm": res.certified_lower_bound,
                                    "pruned_bound_mm": res.pruned_bound, "poses": res.evals, "seconds": res.seconds,
                                    "closest": {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None})
                self._absorb(res, "clear_segment", self.a + self.zn, self.T, False, pk, mfrs, bfrs, "base")
                status = _worst(status, res.status)
                bounds.append(res.certified_lower_bound if res.certified_lower_bound is not None else res.pruned_bound)
                if cl and (closest is None or cl["distance_mm"] < closest["distance_mm"]):
                    closest, best = cl, (m, b, res)
                self.log(f"clear segment {m.path} vs {b.path}: {res.status}, "
                         + (f"lowest {res.closest.d:.4f} mm at t = {res.closest.s:.4f}" if res.closest else
                            f"pruned (>= {res.pruned_bound} mm)") + f" ({res.evals} poses, {res.seconds}s)")
        cs["status"] = status
        bounds = [x for x in bounds if x is not None]
        cs["certified_lower_bound_mm"] = _r(min(bounds), 6) if bounds else None
        cs["closest"] = {k: v for k, v in closest.items() if not k.startswith("_")} if closest else None
        self.clear_closest = (closest, best)

    def _others(self):
        self.other_results = []
        for o in self.obstacles:
            for m in self.M:
                pk = [solid_key(m), solid_key(o)]
                if self.out_of_time():
                    self.reason("search_limit", "INCONCLUSIVE", f"others: time budget spent before {o.path}",
                                stage="others", pair=pk, interval=[0.0, self.T])
                    self.unproved.append({"interval_mm": [0.0, self.T], "pair": pk, "code": "search_limit",
                                          "stage": "others"})
                    self.out["others"].append({"obstacle": solid_key(o), "moving": solid_key(m),
                                               "status": "INCONCLUSIVE", "certified_lower_bound_mm": None,
                                               "closest": None, "note": "not searched: time budget"})
                    continue
                ps = _engine.PairSearch((m.path, m.shape), (o.path, o.shape), tuple(self.n), 0.0, self.T, self.floor,
                                        self.st_floor)
                res = self._search(ps, "others")
                self.searches.append(("others", res))
                entry = {"obstacle": solid_key(o), "moving": solid_key(m), "status": res.status,
                         "certified_lower_bound_mm": res.certified_lower_bound, "closest": None}
                if res.pruned_bound is not None:
                    entry["pruned_bound_mm"] = res.pruned_bound
                    entry["certified_lower_bound_mm"] = res.pruned_bound
                    entry["note"] = "proven clear by the bounding box of the swept path"
                    self.out["others"].append(entry)
                    self.other_results.append((m, o, res, None))
                    continue
                mfrs, ofrs = _faces_of(m, self.cache), _faces_of(o, self.cache)
                cl = self._closest(res.closest, mfrs, ofrs, "obstacle")
                entry["closest"] = {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None
                entry["poses"], entry["seconds"] = res.evals, res.seconds
                entry["violations"] = [{"interval_mm": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                        "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                        "kind": v.get("kind"), "min_distance_mm": _r(v.get("min"), 6)}
                                       for v in res.violations]
                self.out["others"].append(entry)
                self.other_results.append((m, o, res, cl))
                self._absorb(res, "others", 0.0, self.T, False, pk, mfrs, ofrs, "obstacle")
                self.log(f"others {m.path} vs {o.path}: {res.status}, "
                         + (f"lowest {res.closest.d:.4f} mm at t = {res.closest.s:.4f}" if res.closest else "-")
                         + f" ({res.evals} poses, {res.seconds}s)")
        pruned = [e for e in self.out["others"] if e.get("pruned_bound_mm") is not None]
        if pruned:
            self.log(f"others: {len(pruned)} solid pair(s) proven clear by their bounding boxes")

    # ---- verdict, records, items, witnesses -------------------------------------------------------
    def _finish(self):
        out = self.out
        out["reasons"] = self.reasons
        fails = [r for r in self.reasons if r["status"] == "FAIL"]
        incs = [r for r in self.reasons if r["status"] == "INCONCLUSIVE"]
        verdict = "FAIL" if fails else "INCONCLUSIVE" if incs else "PASS"
        out["verdict"] = verdict
        if out["seated"]["status"] is None:
            out["seated"]["status"] = "not_run"
        for k in ("near_seat", "clear_segment"):
            if out[k]["status"] is None:
                out[k]["status"] = "not_run"
        # first failure in the lift direction (increasing t); ties: the seat checks first
        ff = None
        if self.fail_cands:
            c = min(self.fail_cands, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            ff = {"t_mm": _r(c["t"], 6), "interval_mm": c.get("interval_mm"), "bracket_mm": c.get("bracket_mm"),
                  "pair": c.get("pair"), "faces": c.get("faces"), "kind": c["kind"],
                  "common_volume_mm3": c.get("common_volume_mm3"), "distance_mm": c.get("distance_mm"),
                  "witness": c.get("witness"), "stage": c.get("stage", "seated")}
            if c.get("start_bracket_mm"):
                ff["start_bracket_mm"] = c["start_bracket_mm"]
            ff["translation_mm"] = [_r(c["t"] * x, 9) for x in self.n]
            self._ff = c
            if c.get("_sample") is not None:
                self.witness_plans.append(self._plan_from_sample("first_failure", c, c["_sample"]))
            ff["witness_id"] = c.get("witness_id") or f"{self.rid}/first_failure"
        out["first_failure"] = ff
        fu = None
        if self.unproved and verdict != "PASS":
            order = {"seat": 0, "path": 1, "seated": 2, "near_seat": 3, "clear_segment": 4, "others": 5}
            u = min(self.unproved, key=lambda u: (u["interval_mm"][0] if u["interval_mm"][0] is not None else 0.0,
                                                  order.get(u["stage"], 9)))
            fu = {"interval_mm": u["interval_mm"], "pair": u["pair"], "code": u["code"], "stage": u["stage"]}
            for k in ("faces", "evaluations"):           # phase8/SPEC.md 1.5 step 1 (levels path only)
                if k in u:
                    fu[k] = u[k]
        elif verdict == "INCONCLUSIVE" and not fails:
            first = next((r for r in incs if r.get("interval") is not None), None)
            if first is not None:
                fu = {"interval_mm": first["interval"], "pair": first.get("pair"), "code": first["code"],
                      "stage": first.get("stage")}
        out["first_unproved"] = fu
        out["limiting"] = self._limiting()
        rstat = verdict
        out["reverse"] = {"status": rstat,
                          "claim": (REVERSE_CLAIM.format(T=self.T) if rstat == "PASS" else
                                    "not certified: the reverse traversal (lowering onto the seat) is the same set of "
                                    f"poses, so it has the same status ({rstat})")}
        npairs = len(self.rec.get("pairs") or [])
        out["claims"] = ([f"lift-off from {self._claim_seat(npairs)} along +n to {self.T:g} mm: contact only "
                          f"through the declared faces at t = 0, no penetration for t in [0, {self.T:g}], "
                          f"{self._claim_near()}, >= {self.floor:g} mm to the base over "
                          f"[{self.zn:g}, {self.T:g}] and to every other present solid over [0, {self.T:g}]"]
                         if verdict == "PASS" else [])
        out["not_claimed"] = list(NOT_CLAIMED) + self._not_claimed_extra()
        out["coverage"] = {"poses_evaluated": self.evals, "searches": len(self.searches),
                           "others_evaluated": sum(1 for e in out["others"] if e.get("pruned_bound_mm") is None),
                           "others_pruned": sum(1 for e in out["others"] if e.get("pruned_bound_mm") is not None),
                           "method": ("seated pose by Boolean and exact face distances; seat-plane separation by exact "
                                      "support extents; near-seat, clear-segment and other-obstacle stretches by the "
                                      "1-Lipschitz interval search (engine.PairSearch): every interval between "
                                      "evaluated poses is proven, bracketed as a violation, or reported unproved")}
        items = self._items()
        witnesses = self._witnesses(items)
        out["witnesses"] = [w.get("id") for w in witnesses]
        out["summary"] = self._summary()
        out["seconds"] = round(time.time() - self.t0, 2)
        self.log(f"{verdict} in {out['seconds']}s")
        return out, items, LiftOffContext(requirement_id=self.rid, result=out, witnesses=witnesses)

    def _limiting(self):
        """The pair with the smallest evaluated margin against its own criterion (near-seat floor, floor)."""
        cands = []
        mb = [solid_key(self.M[0]), solid_key(self.B[0])] if self.M and self.B else None
        nc = self.near_closest
        if nc:
            cands.append((nc["_d"] - self.g, "near_seat_floor", nc, self.out["near_seat"].get("certified_lower_bound_mm"),
                          mb))
        cc = self.clear_closest[0]
        if cc:
            cands.append((cc["_d"] - self.floor, "floor", cc, self.out["clear_segment"].get("certified_lower_bound_mm"),
                          mb))
        for m, o, res, cl in self.other_results:
            if cl:
                cands.append((cl["_d"] - self.floor, "floor", cl, res.certified_lower_bound,
                              [solid_key(m), solid_key(o)]))
        if not cands:
            if self.out["seated"]["contacts"]:
                return {"pair": mb, "faces": None, "criterion": "seat_separation", "proved_bound_mm": None,
                        "worst_observed_mm": 0.0, "at_t_mm": 0.0,
                        "note": "only the declared seat comes near: separated at 1 mm per mm of lift from t = 0"}
            return None
        m, crit, c, bound, pair = min(cands, key=lambda x: x[0])
        fc = c.get("faces") or {}
        if (len(self.M) > 1 or len(self.B) > 1) and crit in ("near_seat_floor", "floor") and pair is mb:
            # several moving or base solids (a group, phase8/SPEC.md 2.3): name the solids of the limiting faces,
            # not the first moving and base solid (single-solid seats are unchanged: they are the same solids)
            fm, fo = (fc.get("moving") or {}).get("solid"), (fc.get("obstacle") or {}).get("solid")
            if fm and fo:
                pair = [fm, fo]
        self._lim = (crit, c, pair)
        return {"pair": pair, "faces": c.get("faces"), "criterion": crit, "proved_bound_mm": bound,
                "worst_observed_mm": c["distance_mm"], "at_t_mm": c["t_mm"], "margin_mm": _r(m, 6)}

    def _items(self):
        items = []
        T, n = self.floor, self.n
        # one item per evaluated obstacle pair (phase-5 motion item shape)
        pruned = []
        for m, o, res, cl in getattr(self, "other_results", []):
            if res.pruned_bound is not None:
                pruned.append((m, o, res))
                continue
            c = res.closest
            it = {"key": pair_key(m, o), "kind": "pair", "label": f"{m.path.split('/')[-1]} / {o.path.split('/')[-1]}",
                  "parts": [solid_key(m), solid_key(o)], "status": res.status, "value_mm": None, "requirement_mm": T,
                  "margin_mm": None, "margin_proved_mm": None, "margin_kind": "evaluated", "where": None,
                  "correction": None, "stage": "others"}
            if c is not None:
                it["value_mm"] = _r(c.d, 6)
                it["where"] = {"xyz_mm": _rv(c.p_obstacle, 4), "mover_xyz_mm": _rv(c.p_moving, 4),
                               "plane": _plane_label(n, c.p_obstacle), "at_stroke_mm": _r(c.s, 6), "at_t_mm": _r(c.s, 6)}
                it["margin_mm"] = _r(c.d - T, 6)
                if res.status == "FAIL":
                    it["margin_kind"] = "at_most"
                    v0 = min(res.violations, key=lambda v: v["s_from"]) if res.violations else None
                    if v0 is not None and v0.get("first") is not None:
                        f = v0["first"]
                        it["where"] = {"xyz_mm": _rv(f.p_obstacle, 4), "mover_xyz_mm": _rv(f.p_moving, 4),
                                       "plane": _plane_label(n, f.p_obstacle), "at_stroke_mm": _r(f.s, 6),
                                       "at_t_mm": _r(f.s, 6), "note": "first violating pose"}
                elif res.status == "PASS" and res.certified_lower_bound is not None:
                    it["margin_proved_mm"] = _r(res.certified_lower_bound - T, 6)
            items.append(it)
        if pruned:
            b = min(res.pruned_bound for _, _, res in pruned)
            items.append({"key": "lift_off:others_by_bounding_box", "kind": "pruned_obstacles",
                          "label": f"{len(pruned)} other solid pair(s), clear by bounding box", "parts": [],
                          "status": "PASS", "value_mm": None, "requirement_mm": T, "margin_mm": None,
                          "margin_proved_mm": _r(b - T, 6), "margin_kind": "at_least", "where": None,
                          "correction": None, "stage": "others",
                          "solids": [solid_key(o) for _, o, _ in pruned]})
        if self.M and self.B:
            items.append(self._seat_item())
        return items

    def _seat_item(self):
        g, T, n = self.g, self.floor, self.n
        m0, b0 = self.M[0], self.B[0]
        stages = [r for r in self.reasons if r.get("stage") in ("seat", "seated", "near_seat", "clear_segment", "path")]
        status = ("FAIL" if any(r["status"] == "FAIL" for r in stages) else
                  "INCONCLUSIVE" if any(r["status"] == "INCONCLUSIVE" for r in stages) else "PASS")
        parts = [solid_key(m0), solid_key(b0)]
        base_fail = [c for c in self.fail_cands if c.get("stage", "seated") in ("seated", "near_seat", "clear_segment")]
        if base_fail:
            c = min(base_fail, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            if c.get("pair") and len(c["pair"]) == 2:
                parts = list(c["pair"])
        ns, cs, st = self.out["near_seat"], self.out["clear_segment"], self.out["seated"]
        nc = ns.get("closest")
        local_val = nc["distance_mm"] if nc else None
        if self.pen is not None or any(c["kind"] == "undeclared_contact" for c in base_fail):
            local_val = 0.0
        cc = cs.get("closest")
        margins = []
        if local_val is not None:
            margins.append(local_val - g)
        if cc:
            margins.append(cc["distance_mm"] - T)
        proved = None
        if status == "PASS":
            lb = [x for x in (ns.get("certified_lower_bound_mm"),) if x is not None]
            pl = [x - g for x in lb]
            cb = cs.get("certified_lower_bound_mm")
            if cb is not None:
                pl.append(cb - T)
            proved = _r(min(pl), 6) if pl else None
        where = None
        src = nc if (local_val is not None and (not cc or local_val - g <= cc["distance_mm"] - T)) else cc
        if base_fail:
            c = min(base_fail, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            w = c.get("witness") or {}
            where = {"xyz_mm": w.get("base_xyz_mm"), "mover_xyz_mm": w.get("moving_xyz_mm"),
                     "plane": _plane_label(n, w.get("base_xyz_mm")), "at_stroke_mm": _r(c["t"], 6),
                     "at_t_mm": _r(c["t"], 6), "kind": c["kind"]}
            if c["kind"] == "seat_penetration" and self.pen and self.pen["faces"].get("pairs"):
                p0 = self.pen["faces"]["pairs"][0]
                where["xyz_mm"] = p0.get("witness_mm")
        elif src:
            where = {"xyz_mm": src.get("base_xyz_mm"), "mover_xyz_mm": src.get("moving_xyz_mm"),
                     "plane": _plane_label(n, src.get("base_xyz_mm")), "at_stroke_mm": src.get("t_mm"),
                     "at_t_mm": src.get("t_mm")}
        return {"key": pair_key(m0, b0), "kind": "seat_pair",
                "label": f"{m0.path.split('/')[-1]} / {b0.path.split('/')[-1]} (seat {self.sd.id})",
                "parts": parts, "status": status, "value_mm": None if local_val is None else _r(local_val, 6),
                "requirement_mm": g, "margin_mm": _r(min(margins), 6) if margins else None,
                "margin_proved_mm": proved, "margin_kind": "at_most" if status == "FAIL" else "evaluated",
                "where": where, "correction": None, "stage": "seat",
                "local_margin_mm": None if local_val is None else _r(local_val - g, 6),
                "clear_segment_margin_mm": None if not cc else _r(cc["distance_mm"] - T, 6),
                "floor_mm": T, "allowance": self.rec.get("allowance")}

    # ---- witnesses ------------------------------------------------------------------------------
    def _plan_from_sample(self, kind, cand, smp):
        frs = cand.get("_frs") or (None, None)
        fm, fo = frs if frs else (None, None)
        stage = cand.get("stage")
        word = "obstacle" if stage == "others" else "base"
        pair = cand.get("pair") or []
        leaf_m = next((lf for lf in self.M if solid_key(lf) == (pair[0] if pair else None)), None)
        pool = self.obstacles if stage == "others" else self.B
        leaf_o = next((lf for lf in pool if solid_key(lf) == (pair[1] if len(pair) > 1 else None)), None)
        if cand.get("_piece"):                          # a solid piece (near-seat; phase 8: any stage)
            pm_leaf, mclip, pb_leaf, bclip = cand["_piece"]
            m_sel, o_sel = [(pm_leaf, None, mclip)], [(pb_leaf, None, bclip)]
            measure = ["distance", "common_volume"]
        elif stage == "near_seat" and fm is not None and fo is not None:
            m_sel = [(fm.leaf, [fm.idx], getattr(fm, "clip", None))]
            o_sel = [(fo.leaf, [fo.idx], getattr(fo, "clip", None))]
            measure = ["distance"]
        else:
            m_sel = [(leaf_m or (fm.leaf if fm else self.M[0]), None)]
            o_sel = [(leaf_o or (fo.leaf if fo else (self.B[0] if word == "base" else None)), None)]
            measure = ["distance", "common_volume"]
        req = self.g if stage == "near_seat" else self.floor
        return {"kind": kind, "t": smp.s, "m": m_sel, "o": o_sel, "measure": measure,
                "claim": "interference" if cand["kind"] == "interference" else "below_floor",
                "requirement": req, "reported": {"distance_mm": smp.d, "t_mm": smp.s}, "ref": smp.p_obstacle,
                "item": "seat" if stage != "others" else pair_key(pair[0], pair[1]) if len(pair) == 2 else None,
                "source": f"result.first_failure ({stage})"}

    def _witnesses(self, items):
        plans = list(self.witness_plans)
        # seat contact per seated declared pair
        byref = {(fr.key, fr.idx): fr for fr in getattr(self, "mfaces", []) + getattr(self, "bfaces", [])}
        for p in self.rec.get("pairs") or []:
            mf, bf = p.get("moving_face") or {}, p.get("base_face") or {}
            fm = byref.get((mf.get("solid"), mf.get("face_index")))
            fb = byref.get((bf.get("solid"), bf.get("face_index")))
            if fm is None or fb is None or mf.get("status") != "resolved" or bf.get("status") != "resolved":
                continue
            plans.append({"kind": "seat_contact", "suffix": p["name"], "t": 0.0, "m": [(fm.leaf, [fm.idx])],
                          "o": [(fb.leaf, [fb.idx])], "measure": ["distance"],
                          "claim": "contact" if p.get("status") == "seated" else "value",
                          "reported": {"distance_mm": p.get("distance_mm"), "contact_area_mm2": p.get("contact_area_mm2")},
                          "item": "seat", "source": f"result.seat.pairs[{p['name']}]",
                          "area": p.get("contact_area_mm2")})
        # limiting pose (PASS / INCONCLUSIVE): the evaluated pose behind result.limiting
        lim = self._lim
        if lim is not None and self.out["verdict"] != "FAIL":
            crit, c, pair = lim
            frs = c.get("_frs")
            if c.get("_piece"):                         # a solid piece (near-seat; phase 8: any stage)
                pm_leaf, mclip, pb_leaf, bclip = c["_piece"]
                plans.append({"kind": "limiting", "t": c["_s"], "m": [(pm_leaf, None, mclip)],
                              "o": [(pb_leaf, None, bclip)], "measure": ["distance", "common_volume"],
                              "claim": "value", "requirement": self.g if crit == "near_seat_floor" else self.floor,
                              "reported": {"distance_mm": c["_d"]},
                              "ref": c.get("_ref"), "item": "seat", "source": "result.limiting"})
            elif crit == "near_seat_floor" and frs and frs[0] is not None and frs[1] is not None:
                plans.append({"kind": "limiting", "t": c["_s"],
                              "m": [(frs[0].leaf, [frs[0].idx], getattr(frs[0], "clip", None))],
                              "o": [(frs[1].leaf, [frs[1].idx], getattr(frs[1], "clip", None))],
                              "measure": ["distance"], "claim": "value",
                              "requirement": self.g, "reported": {"distance_mm": c["_d"]}, "ref": c.get("_ref"),
                              "item": "seat", "source": "result.limiting"})
            elif crit == "floor":
                leaf_m = next((lf for lf in self.M if solid_key(lf) == pair[0]), None)
                leaf_o = next((lf for lf in self.B + self.obstacles if solid_key(lf) == pair[1]), None)
                is_base = any(lf is leaf_o for lf in self.B)
                if leaf_m is not None and leaf_o is not None:
                    plans.append({"kind": "limiting", "t": c["_s"], "m": [(leaf_m, None)], "o": [(leaf_o, None)],
                                  "measure": ["distance", "common_volume"], "claim": "value",
                                  "requirement": self.floor, "reported": {"distance_mm": c["_d"]},
                                  "ref": c.get("_ref"), "item": "seat" if is_base else pair_key(leaf_m, leaf_o),
                                  "source": "result.limiting"})
        out, counts = [], {}
        for p in plans:
            k = p["kind"]
            counts[k] = counts.get(k, 0) + 1
            wid = f"{self.rid}/{k}" + (f"_{p['suffix']}" if p.get("suffix") else
                                      (f"_{counts[k]}" if counts[k] > 1 else ""))
            try:
                out.append(self._witness(wid, p, items))
            except Exception as e:  # noqa: BLE001 - a witness problem never changes a verdict
                out.append({"id": wid, "kind": k, "family": "lift_off", "rule": self.rid,
                            "error": f"{type(e).__name__}: {e}"})
        return out

    def _inputs(self):
        roles = {i: role for i, (role, _) in enumerate(getattr(self.prj, "inputs", None) or [], 1)}
        from .witnesses import file_sha256
        out = []
        for slot, path, sha in getattr(self.scene, "files", None) or []:
            e = {"slot": slot, "file": _abspath(path), "sha256": sha or file_sha256(path)}
            if roles.get(slot):
                e["role"] = roles[slot]
            out.append(e)
        return out

    def _witness(self, wid, p, items):
        from .replay import lift_off_claim, lift_off_measure, lift_off_shape
        n, t = self.n, float(p["t"])
        tr = [n[0] * t, n[1] * t, n[2] * t]

        def sel(lst):
            keys, faces, clips = [], {}, {}
            for entry in lst:
                lf, idx = entry[0], entry[1]
                clip = entry[2] if len(entry) > 2 else None
                k = solid_key(lf)
                keys.append(k)
                if idx is not None:
                    faces[k] = list(idx)
                    if clip:
                        clips.setdefault(k, {})[str(idx[0])] = clip
                elif clip:
                    clips.setdefault(k, {})["solid"] = clip
            return keys, (faces or None), (clips or None)
        mk, mfaces, mclips = sel(p["m"])
        ok, ofaces, oclips = sel(p["o"])
        plane = getattr(self, "plane_spec", None) if (mclips or oclips) else None
        lookup = {solid_key(e[0]): e[0].shape for e in p["m"] + p["o"]}
        m_shape = lift_off_shape(mk, mfaces, lambda k: lookup[k], tr, mclips, plane)
        o_shape = lift_off_shape(ok, ofaces, lambda k: lookup[k], None, oclips, plane)
        meas = lift_off_measure(m_shape, o_shape, p["measure"], p.get("ref"))
        exp = {"distance_mm": meas["distance_mm"]}
        if "common_volume" in p["measure"]:
            exp["common_volume_mm3"] = meas["common_volume_mm3"]
        if p.get("requirement") is not None:
            exp["requirement_mm"] = p["requirement"]
            exp["band_mm"] = self.band
        exp["claim"] = p["claim"]
        exp["holds"] = lift_off_claim(p["claim"], meas, exp)
        rep = {k: (_r(v, 9) if isinstance(v, float) else v) for k, v in (p.get("reported") or {}).items()}
        if isinstance(rep.get("distance_mm"), (int, float)):
            rep["difference_mm"] = _r(meas["distance_mm"] - float(rep["distance_mm"]), 9)
        w = {"id": wid, "kind": p["kind"], "family": "lift_off", "rule": self.rid,
             "item": (pair_key(solid_key(self.M[0]), solid_key(self.B[0])) if p.get("item") == "seat" else p.get("item")),
             "source": p.get("source"), "inputs": self._inputs(),
             "mover": {"solids": mk, "faces": mfaces, **({"clips": mclips} if mclips else {})},
             "obstacle": {"solids": ok, "faces": ofaces, **({"clips": oclips} if oclips else {})},
             **({"seat_plane": plane} if plane else {}),
             "pose": {"frame": FRAME, "t_mm": t, "direction": list(n), "mover_translation_mm": tr},
             "measure": list(p["measure"]), "expected": exp, "reported": rep,
             "points": {"mover_xyz_mm": _rv(meas["mover_xyz_mm"], 6), "obstacle_xyz_mm": _rv(meas["obstacle_xyz_mm"], 6)},
             "replay": f"motioncheck replay RESULT.json --witness {wid}"}
        if p.get("area") is not None:
            w["expected"]["contact_area_mm2"] = p["area"]
        return w

    def _summary(self):
        out = self.out
        v = out["verdict"]
        lines = []
        if v == "PASS":
            lines.append(out["claims"][0])
        elif v == "FAIL":
            ff = out["first_failure"] or {}
            lines.append(f"FAIL: {ff.get('kind')} at t = {ff.get('t_mm')} mm"
                         + (f", pair {' | '.join(ff['pair'])}" if ff.get("pair") else ""))
        else:
            fu = out["first_unproved"]
            codes = sorted({r["code"] for r in self.reasons if r["status"] == "INCONCLUSIVE"})
            lines.append(f"INCONCLUSIVE: {', '.join(codes)}"
                         + (f"; first unproved t = {fu['interval_mm']} ({fu['code']})" if fu else ""))
        lim = out.get("limiting")
        if lim and lim.get("worst_observed_mm") is not None:
            lines.append(f"limiting ({lim['criterion']}): {lim['worst_observed_mm']} mm at t = {lim['at_t_mm']} mm"
                         + (f", proven >= {lim['proved_bound_mm']} mm" if lim.get("proved_bound_mm") is not None else ""))
        return {"headline": lines[0], "lines": lines}


# =============================================================================================
# phase8/SPEC.md 1.3: the multi-level certificate (seats with >= 2 levels or a standoff level, P8-E2 1)
# =============================================================================================

LEVELS_MAX_EVALS = 1200   # phase8/SPEC.md 1.5 (i), P8-E2 1: the engine's decision budget per search, multi-level seats
STANDOFF_STEP_MM = 0.05   # P8-E1 3: boundary samples at most this far apart, at least 8 per edge
STANDOFF_EDGE_MIN = 8
STANDOFF_GRID = 8         # P8-E1 3: a UV grid of at least 8 x 8 per face


class _SlabPart(_Piece):
    """A face, or its part in one slab between consecutive split planes (phase8/SPEC.md 1.3): `lo`, `hi` = its
    extent along n (exact support where it matters), `slabs` = the closed slabs that contain it."""
    __slots__ = ("lo", "hi", "slabs", "within")

    def name(self):
        return f"{self.key} face {self.idx}" + (f" (part in {self.clip})" if self.clip else "")


def _face_samples(face):
    """P8-E1 3: deterministic sample points of a face: every non-degenerate boundary edge at a step of at most
    STANDOFF_STEP_MM (at least STANDOFF_EDGE_MIN points, uniform in arc length), and a STANDOFF_GRID x STANDOFF_GRID
    grid over the face's UV bounds, keeping the grid points that lie on the face. Raises on a kernel failure."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.GCPnts import GCPnts_AbscissaPoint, GCPnts_UniformAbscissa
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.gp import gp_Pnt2d
    pts, nedge = [], 0
    e = TopExp_Explorer(face, TopAbs_EDGE)
    while e.More():
        ed = _as_edge(e.Current())
        e.Next()
        if BRep_Tool.Degenerated_s(ed):
            continue
        c = BRepAdaptor_Curve(ed)
        L = GCPnts_AbscissaPoint.Length_s(c)
        k = max(STANDOFF_EDGE_MIN, int(math.ceil(L / STANDOFF_STEP_MM)) + 1)
        ua = GCPnts_UniformAbscissa(c, k)
        if not ua.IsDone() or ua.NbPoints() < 2:
            raise RuntimeError("edge sampling failed")
        pts += [_pt(c.Value(ua.Parameter(i))) for i in range(1, ua.NbPoints() + 1)]
        nedge += 1
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    s = BRepAdaptor_Surface(face)
    ngrid = 0
    for i in range(STANDOFF_GRID):
        for j in range(STANDOFF_GRID):
            u = u0 + (u1 - u0) * i / (STANDOFF_GRID - 1)
            v = v0 + (v1 - v0) * j / (STANDOFF_GRID - 1)
            st = BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State()
            if st in (TopAbs_IN, TopAbs_ON):
                pts.append(_pt(s.Value(u, v)))
                ngrid += 1
    return pts, nedge, ngrid


class _LevelsLiftOff(_LiftOff):
    """phase8/SPEC.md 1.3 on a seat with at least two levels or a standoff level. M and B are split at every split
    plane {z_L} u {z_L - gap_L : gap_L > 0} into slab pieces (Boolean commons with slab prisms, verified as P6-E2);
    piece pairs with min_p(n) >= max_q(n) - 1e-6 (exact support extents) are separated and credited; the near-seat and
    clear-segment stretches are searched on the non-separated piece pairs only (1.5 (ii)), with the engine budget
    LEVELS_MAX_EVALS (1.5 (i)). Standoff pairs (1.3 (c), P8-E1 3, P8-E3 1) are exempt from the near-seat floor at
    t = 0; an unclassifiable one is INCONCLUSIVE seat_unsupported."""

    def _settings_extra(self):
        return {"max_evals": LEVELS_MAX_EVALS}

    # ---- records ------------------------------------------------------------------------------------
    def _skeleton(self):
        out = super()._skeleton()
        out["separation"] = {"plane_offset_mm": self.z0, "planes_mm": None, "eps_mm": SEP_EPS, "pieces": [],
                             "piece_pairs": [], "moving_faces": {}, "base_faces": {}, "claim": None}
        out["search_budget"] = {"max_evals": LEVELS_MAX_EVALS, "basis": "phase8/SPEC.md 1.5 (i), P8-E2 1: the "
                                "1-Lipschitz search's decision budget per search for a multi-level or standoff seat "
                                "(phase-6 default 300); the proof rules are unchanged"}
        return out

    def _levels(self):
        return list(self.sd.levels or [])

    def _level_rows(self):
        return {r["name"]: r for r in self.rec.get("levels") or []}

    def _claim_seat(self, npairs):
        rows = self._level_rows()
        parts = []
        for lv in self._levels():
            k = len(rows.get(lv.name, {}).get("pairs") or [])
            parts.append(f"{lv.name} at {lv.offset_mm:g} mm" + (f" (standoff {lv.gap_mm:g} mm)" if lv.gap_mm > 0 else "")
                         + f": {k} pair{'s' if k != 1 else ''}")
        return "the declared seat (levels " + "; ".join(parts) + ")"

    def _claim_near(self):
        return (f"near-seat gap >= {self.g:g} mm over [0, {self.zn:g}] for every face pair except the declared seat, "
                "patch-boundary and standoff pairs, whose gaps only grow")

    def _not_claimed_extra(self):
        return [f"support through unmodeled features at level {lv.name} (the CAD shows a {lv.gap_mm:g} mm standoff, no "
                "contact)" for lv in self._levels() if lv.gap_mm > 0]

    def _finish(self):
        out, items, ctx = super()._finish()
        sl = [lv for lv in self._levels() if lv.gap_mm > 0]
        if out.get("claims") and sl:
            out["claims"] = [out["claims"][0] + "; " + "; ".join(
                f"level {lv.name} is a standoff: the CAD shows a {lv.gap_mm:g} mm standoff and no contact there, so "
                "support through unmodeled features at that level is not claimed" for lv in sl)]
            out["summary"] = self._summary()
        return out, items, ctx

    # ---- (b) slab pieces ------------------------------------------------------------------------------
    def _separation(self):
        from .replay import lift_off_clip, lift_off_slab
        sep = self.out["separation"]
        n = self.n
        levels = self._levels()
        planes = sorted({float(lv.offset_mm) for lv in levels} |
                        {float(lv.offset_mm) - float(lv.gap_mm) for lv in levels if lv.gap_mm > 0})
        self.planes = planes
        if self.z0 is None:             # P8-E3 9: the split planes are the declared offsets in every case
            self.z0 = float(min(lv.offset_mm for lv in levels))
        allb = [fr.lim for fr in self.mfaces + self.bfaces]
        box = [min(b[i] for b in allb) for i in range(3)] + [max(b[i + 3] for b in allb) for i in range(3)]
        centre = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
        half = math.dist(box[:3], box[3:]) + 10.0
        self.plane_spec = {"normal": list(n), "plane_offset_mm": planes[0], "offsets_mm": planes,
                           "centre_mm": [_r(c, 6) for c in centre], "half_size_mm": _r(half, 3)}
        K = len(planes)
        self.nslab = K + 1
        self.slab_bounds = [(planes[k - 1] if k > 0 else -math.inf, planes[k] if k < K else math.inf)
                            for k in range(K + 1)]
        sep["planes_mm"] = planes
        sep["plane_offset_mm"] = planes[0]
        sep["seat_plane"] = self.plane_spec
        sep["slabs"] = [{"slab": k, "from_mm": None if math.isinf(a) else a, "to_mm": None if math.isinf(b) else b}
                        for k, (a, b) in enumerate(self.slab_bounds)]
        regions = {}

        def region(k):
            if k not in regions:
                regions[k] = lift_off_slab(self.plane_spec, k)
            return regions[k]

        def slabs_of(lo, hi):
            return [k for k, (a, b) in enumerate(self.slab_bounds) if lo >= a - SEP_EPS and hi <= b + SEP_EPS]

        fails = 0

        def extent(fr):
            lo, hi = _proj(fr.lim, n)
            near = any(lo - 1e-3 <= P <= hi + 1e-3 for P in planes)
            if near:
                try:
                    lo = -_engine.support(fr.face, [-x for x in n])[0]
                    hi = _engine.support(fr.face, n)[0]
                except Exception:  # noqa: BLE001 - the box bounds stay (conservative)
                    return lo, hi, False
            return lo, hi, True

        counts = {"moving": [0, 0, 0], "base": [0, 0, 0]}
        for role, frs, store in (("moving", self.mfaces, "m"), ("base", self.bfaces, "b")):
            pieces = {}
            for fr in frs:
                lo, hi, ok = extent(fr)
                if not ok:
                    fails += 1
                inside = slabs_of(lo, hi)
                if inside:
                    p = _SlabPart(fr, fr.face, None, None)
                    p.lo, p.hi, p.slabs, p.within = lo, hi, inside, True
                    pieces[id(fr)] = [p]
                    counts[role][0] += 1
                    continue
                parts = self._split_face(fr, lo, hi, region, lift_off_clip)
                if parts is None:           # kept whole: spans several slabs, searched as such
                    p = _SlabPart(fr, fr.face, None, None)
                    p.lo, p.hi, p.within = lo, hi, False
                    p.slabs = [k for k, (a, b) in enumerate(self.slab_bounds) if hi >= a - SEP_EPS and lo <= b + SEP_EPS]
                    pieces[id(fr)] = [p]
                    counts[role][2] += 1
                else:
                    pieces[id(fr)] = parts
                    counts[role][1] += 1
            if store == "m":
                self.m_pieces = pieces
            else:
                self.b_pieces = pieces
        sep["moving_faces"] = {"counts": counts["moving"]}
        sep["base_faces"] = {"counts": counts["base"]}
        sep["counts_note"] = ("counts: [faces within one slab, faces split at the planes they cross, faces kept whole "
                              "across planes (split not verified)]")
        sep["support_failures"] = fails
        self._split_solids()

    def _split_face(self, fr, lo, hi, region, clip):
        """[_SlabPart] of a face that crosses split planes, one per slab its interior meets, verified (areas add up
        to the face's within 1e-6 relative; each part's exact support extent lies in its slab); None to keep the
        face whole."""
        n = self.n
        try:
            tot = _area(fr.face)
            got, out = 0.0, []
            for k, (a, b) in enumerate(self.slab_bounds):
                if hi <= a + SEP_EPS or lo >= b - SEP_EPS:
                    continue
                sh = clip(fr.face, region(k))
                if sh is None:
                    continue
                got += _area(sh)
                plo = -_engine.support(sh, [-x for x in n])[0]
                phi = _engine.support(sh, n)[0]
                if plo < a - SEP_EPS or phi > b + SEP_EPS:
                    return None
                p = _SlabPart(fr, sh, f"slab:{k}", None)
                p.lo, p.hi, p.slabs, p.within = plo, phi, [k], True
                out.append(p)
            if not out or abs(got - tot) > 1e-6 * max(1.0, tot):
                return None
            return out
        except Exception:  # noqa: BLE001 - a failed split keeps the face whole (searched)
            return None

    def _split_solids(self):
        """M and B cut into slab pieces (Boolean commons with the slab prisms), verified as P6-E2: piece volumes sum
        to the solid's within 1e-6 relative + 1e-6 mm^3, each piece's exact support extent lies in its slab within
        1e-6 mm. A failure is INCONCLUSIVE kernel_failure, never a PASS."""
        from .replay import lift_off_clip_solid, lift_off_slab
        sep = self.out["separation"]
        n = self.n
        neg = [-x for x in n]
        self.split_ok, rows = True, []
        self.pieces = {}            # (id(leaf), k) -> {"shape", "lo", "hi", "volume"}
        for role, leaves in (("moving", self.M), ("base", self.B)):
            for lf in leaves:
                row = {"solid": solid_key(lf), "role": role, "volume_mm3": None, "pieces": [], "ok": False,
                       "problems": []}
                try:
                    vol = _volume(lf.shape)
                    tot = 0.0
                    for k, (a, b) in enumerate(self.slab_bounds):
                        sh = lift_off_clip_solid(lf.shape, lift_off_slab(self.plane_spec, k))
                        v = _volume(sh) if sh is not None else 0.0
                        tot += v
                        if not v > 0.0:
                            continue
                        lo = -_engine.support(sh, neg)[0]
                        hi = _engine.support(sh, n)[0]
                        if lo < a - SEP_EPS or hi > b + SEP_EPS:
                            row["problems"].append(f"slab {k} piece reaches n.x {lo:.9f}..{hi:.9f}, outside "
                                                   f"[{a}, {b}] +- {SEP_EPS}")
                        self.pieces[(id(lf), k)] = {"shape": sh, "lo": lo, "hi": hi, "volume": v, "leaf": lf}
                        row["pieces"].append({"slab": k, "volume_mm3": _r(v, 6), "min_mm": _r(lo, 9), "max_mm": _r(hi, 9)})
                    row["volume_mm3"] = _r(vol, 6)
                    if abs(tot - vol) > 1e-6 * vol + 1e-6:
                        row["problems"].append(f"piece volumes sum to {tot:.6f}, the solid's is {vol:.6f} mm^3 "
                                               f"(difference {tot - vol:.3g})")
                except Exception as e:  # noqa: BLE001
                    row["problems"].append(f"{type(e).__name__}: {e}")
                row["ok"] = not row["problems"]
                if not row["ok"]:
                    self.split_ok = False
                    self.kernel("separation", f"splitting {solid_key(lf)} at the split planes failed verification: "
                                f"{'; '.join(row['problems'])}")
                rows.append(row)
        sep["solids_split"] = rows
        sep["split_ok"] = self.split_ok
        pairs = []
        for m in self.M:
            for b in self.B:
                for km in range(self.nslab):
                    pm = self.pieces.get((id(m), km))
                    if pm is None:
                        continue
                    for kb in range(self.nslab):
                        pb = self.pieces.get((id(b), kb))
                        if pb is None:
                            continue
                        s = pm["lo"] - pb["hi"]
                        pairs.append({"moving": [solid_key(m), km], "base": [solid_key(b), kb], "s_mm": _r(s, 9),
                                      "separated": bool(s >= -SEP_EPS), "_m": m, "_b": b, "_s": s})
        self.piece_pairs = pairs
        sep["pieces"] = [{"solid": r["solid"], "role": r["role"], **x} for r in rows for x in r["pieces"]]
        sep["piece_pairs"] = [{k: v for k, v in p.items() if not k.startswith("_")} for p in pairs]
        nsep = sum(1 for p in pairs if p["separated"])
        if self.split_ok:
            sep["claim"] = (f"M and B split at the planes x.n = {', '.join(f'{x:g}' for x in self.planes)} mm into slab "
                            f"pieces (verified: piece volumes and support extents). {nsep} of {len(pairs)} piece pairs "
                            f"have min_p(n) >= max_q(n) - {SEP_EPS:g} mm (exact support extents): at pose t every "
                            f"point pair is at least t + s_pq - {2 * SEP_EPS:g} mm apart and never closer, so they are "
                            f"credited; the other {len(pairs) - nsep} are searched")
        self.log(f"split at planes {self.planes}: {len(self.pieces)} pieces, {nsep}/{len(pairs)} piece pairs separated")

    def _parts_separated(self, pm, pb):
        return pm.lo >= pb.hi - SEP_EPS

    def _faces_separated(self, fm, fb):
        return all(self._parts_separated(pm, pb) for pm in self.m_pieces[id(fm)] for pb in self.b_pieces[id(fb)])

    # ---- (a) the undeclared area class: the plane of a gap-0 level --------------------------------------
    def _inplane_area(self, fm, fb):
        n = self.n
        pm, pb = fm.plane, fb.plane
        if pm is None or pb is None:
            return None
        if max(abs(pm[0][i] + n[i]) for i in range(3)) > NORMAL_TOL or \
                max(abs(pb[0][i] - n[i]) for i in range(3)) > NORMAL_TOL:
            return None
        om, ob = _dot(n, pm[1]), _dot(n, pb[1])
        if not any(lv.gap_mm == 0.0 and abs(om - lv.offset_mm) <= OFFSET_TOL and abs(ob - lv.offset_mm) <= OFFSET_TOL
                   for lv in self._levels()):
            return None
        try:
            op = BRepAlgoAPI_Common(_translate(fm.face, n, ob - om), fb.face)
            if not op.IsDone():
                raise EvaluationError("overlap Boolean failed")
            return _area(op.Shape())
        except EvaluationError:
            raise
        except Exception as e:  # noqa: BLE001
            raise EvaluationError(f"overlap Boolean failed: {e}")

    # ---- (c) at t = 0: the standoff class -------------------------------------------------------------
    def _decl_level_faces(self):
        """{level: (moving faces, base faces)} of the resolved declared pairs."""
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        out = {}
        for p in self.rec.get("pairs") or []:
            mf, bf = p.get("moving_face") or {}, p.get("base_face") or {}
            fm = byref.get((mf.get("solid"), mf.get("face_index"))) if mf.get("status") == "resolved" else None
            fb = byref.get((bf.get("solid"), bf.get("face_index"))) if bf.get("status") == "resolved" else None
            e = out.setdefault(p.get("level"), ([], []))
            if fm is not None:
                e[0].append(fm)
            if fb is not None:
                e[1].append(fb)
        return out

    def _classify_local(self, local):
        st = self.out["seated"]
        st["standoff_pairs"] = []
        st["standoff_unclassified"] = []
        sl = [lv for lv in self._levels() if lv.gap_mm > 0]
        if not sl:
            return local
        rows = self._level_rows()
        decl = self._decl_level_faces()
        gb = self.g + self.band
        self._samples = {}
        keep, unc = [], []
        for x in local:
            d, fm, fb, p1, p2 = x
            if d >= gb:
                keep.append(x)
                continue
            got = None
            for lv in sl:
                row = rows.get(lv.name) or {}
                ref = lv.gap_mm if row.get("status") == "seated" else row.get("measured_gap_mm")
                if ref is None or d < ref - PATCH_TOL:
                    continue
                Fm, Gb = decl.get(lv.name, ([], []))
                if not Fm or not Gb:
                    continue
                got = self._standoff(fm, fb, d, lv, Fm, Gb)
                if got[0] != "not":
                    break
                got = None
            if got is None:
                keep.append(x)
                continue
            cls, lv, info = got
            entry = {"moving_face": fm.ref(), "base_face": fb.ref(), "distance_mm": _r(d, 9), "level": lv.name,
                     "moving_xyz_mm": _rv(p1, 6), "base_xyz_mm": _rv(p2, 6), **info}
            if cls == "standoff":
                st["standoff_pairs"].append(entry)
                self._standoff_sliding(fm, fb, d, entry)
            else:
                st["standoff_unclassified"].append(entry)
                unc.append((fm, fb, entry))
        st["standoff_counts"] = {"standoff": len(st["standoff_pairs"]), "unclassified": len(unc),
                                 "non_separated": sum(1 for e in st["standoff_pairs"] if e.get("separated") is False)}
        if unc:
            fm, fb, e = unc[0]
            self.reason("seat_unsupported", "INCONCLUSIVE",
                        f"{len(unc)} face pair(s) within the near-seat floor at the seated pose cannot be classified as "
                        f"standoff pairs (P8-E1 3), first {fm.name()} / {fb.name()} ({e.get('why')}): not certified",
                        t_mm=0.0, pair=[fm.key, fb.key], stage="seated",
                        faces=[{"moving_face": a.ref(), "base_face": b.ref()} for a, b, _ in unc[:10]])
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": [fm.key, fb.key], "code": "seat_unsupported",
                                  "stage": "seated"})
        ns = [e for e in st["standoff_pairs"] if e.get("separated") is False]
        if ns:
            self.reason("seat_unsupported", "INCONCLUSIVE",
                        f"{len(ns)} standoff pair(s) are not separated by the split planes (sliding along a standoff), "
                        f"first {ns[0]['moving_face']} / {ns[0]['base_face']}: not certified for t > 0", t_mm=0.0,
                        stage="seated")
        return keep

    def _standoff(self, fm, fb, d, lv, Fm, Gb):
        """1.3 (c) with P8-E1 3: ("standoff" | "unclassified", level, info) or ("not", ...). Extremal points must lie
        on the level's declared moving / base face closures; then every boundary and grid sample of either face within
        d + 1e-6 of the other face must too (fail-closed: an off-closure sample or a kernel failure is unclassified)."""
        Fc, Gc = _compound([f.face for f in Fm]), _compound([f.face for f in Gb])
        sols = _solutions(fm.face, fb.face)
        if not sols:
            return ("unclassified", lv, {"why": "the extremal points could not be measured"})
        for p, q in sols:
            a, b = _point_dist(p, Fc), _point_dist(q, Gc)
            if a is None or b is None:
                return ("unclassified", lv, {"why": "a closure distance query failed"})
            if a > PATCH_TOL or b > PATCH_TOL:
                return ("not", lv, {})
        counts = {"samples_moving": 0, "samples_base": 0, "checked_moving": 0, "checked_base": 0}
        lim = d + PATCH_TOL
        for face, other, decl, side in ((fm.face, fb.face, Fm, "moving"), (fb.face, fm.face, Gb, "base")):
            try:
                key = id(face)
                if key not in self._samples:
                    self._samples[key] = _face_samples(face)
                pts = self._samples[key][0]
            except Exception as e:  # noqa: BLE001
                return ("unclassified", lv, {"why": f"sampling the {side} face failed: {type(e).__name__}", **counts})
            counts[f"samples_{side}"] = len(pts)
            olim = _limits(_bnd(other))
            dlims = [f.lim for f in decl]
            dc = Fc if side == "moving" else Gc
            for p in pts:
                if _point_box_gap(p, olim) > lim:
                    continue
                dd = _point_dist(p, other)
                if dd is None:
                    return ("unclassified", lv, {"why": f"a {side} sample distance query failed", **counts})
                if dd > lim:
                    continue
                counts[f"checked_{side}"] += 1
                if min(_point_box_gap(p, L) for L in dlims) > PATCH_TOL:
                    return ("unclassified", lv, {"why": f"the {side} sample {_rv(p, 6)} lies {dd:.6f} mm from the "
                                                 f"other face but off level {lv.name}'s declared {side} faces", **counts})
                dq = _point_dist(p, dc)
                if dq is None or dq > PATCH_TOL:
                    return ("unclassified", lv, {"why": (f"a {side} closure distance query failed" if dq is None else
                                                         f"the {side} sample {_rv(p, 6)} lies {dq:.6g} mm off level "
                                                         f"{lv.name}'s declared {side} faces"), **counts})
        return ("standoff", lv, counts)

    def _standoff_sliding(self, fm, fb, d, entry):
        """A standoff pair is separated when every part pair of its faces within g + band at t = 0 is separated;
        otherwise it slides along the standoff (1.3 (c): INCONCLUSIVE seat_unsupported) and that part pair is left
        out of the near-seat search."""
        bad = []
        for pm in self.m_pieces[id(fm)]:
            for pb in self.b_pieces[id(fb)]:
                if self._parts_separated(pm, pb):
                    continue
                if _gap(pm.lim, pb.lim) > self.g + self.band:
                    continue
                r = _dist(pm.face, pb.face)
                if r is None or r[0] < self.g + self.band:
                    bad.append((pm, pb))
        entry["separated"] = not bad
        for pm, pb in bad:
            self.excluded.append((pm, pb, {"class": "standoff", "witness_mm": entry["base_xyz_mm"]}))
            self.unproved.append({"interval_mm": [0.0, self.zn], "pair": [pm.key, pb.key], "code": "seat_unsupported",
                                  "stage": "near_seat"})

    # ---- 1.5 step 1: faces and evaluations of an unproved stretch ----------------------------------------
    def _absorb(self, res, stage, s_lo, s_hi, near, pair, mfrs, ofrs, word, piece=None):
        n0r, n0u = len(self.reasons), len(self.unproved)
        job = getattr(self, "_sliding_job", None) if near else None
        first = None
        if job is not None:                             # phase8/SPEC.md P8-E6 1: the sliding region
            pen_piece, first = self._sliding_convert(res, job)
            if pen_piece is not None:
                piece = pen_piece
        super()._absorb(res, stage, s_lo, s_hi, near, pair, mfrs, ofrs, word, piece=piece)
        for r in self.reasons[n0r:] + self.unproved[n0u:]:
            if first is not None and r.get("code") == "seat_unsupported":
                cl = self._closest(first, mfrs, ofrs, word)
                r["faces"] = (cl or {}).get("faces")
                r["sliding"] = True
            if r.get("code") not in ("search_limit", "coverage_gap"):
                continue
            iv = r.get("interval") or r.get("interval_mm")
            smp = [x for x in res.samples if iv and iv[0] - 1e-9 <= x.s <= iv[1] + 1e-9] or list(res.samples)
            r["evaluations"] = res.evals
            if smp:
                best = min(smp, key=lambda x: (x.d, x.s))
                cl = self._closest(best, mfrs, ofrs, word)
                r["faces"] = (cl or {}).get("faces")
                r["faces_at"] = {"t_mm": _r(best.s, 6), "distance_mm": _r(best.d, 6)}

    def _sliding_convert(self, res, job):
        """phase8/SPEC.md P8-E6 1: in a non-separated piece pair whose t = 0 contact includes sliding contact (an
        excluded touching patch_boundary or standoff pair), a near-seat floor finding is not a verified FAIL: the
        distances there converge on, or leave, the unsupported contact. It becomes INCONCLUSIVE seat_unsupported with
        its interval (and, in _absorb, the face pair). A verified penetration of the piece pair still FAILs: at the
        touching poses of such a finding the Boolean common volume of the two solid pieces is measured, and above
        VOL_TOL it is kept as an interference FAIL on those pieces. Returns (piece for that witness or None, the first
        violating sample or None)."""
        ct = self.st_local.contact_tol
        below = sorted([v for v in res.violations if v.get("kind") != "interference"], key=lambda v: v["s_from"])
        if not below:
            return None, None
        m, km, b, kb = job["sliding"]
        ms, bs = self.pieces[(id(m), km)]["shape"], self.pieces[(id(b), kb)]["shape"]
        pen, checked = None, 0
        for v in below:
            if v["min"] > ct:
                continue
            touch = [x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12 and x.d <= ct]
            for smp in touch[:8]:
                vol = _engine._common_volume(_translate(ms, self.n, smp.s) if smp.s else ms, bs)
                checked += 1
                if vol is not None and vol > VOL_TOL:
                    pen = (smp, vol)
                    break
            if pen is not None:
                break
        v0, v1 = below[0], max(below, key=lambda v: v["s_to"])
        job["sliding_runs"] = [{"interval_mm": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                "min_distance_mm": _r(v["min"], 6)} for v in below]
        job["sliding_volume_checks"] = checked
        res.violations = [v for v in res.violations if v.get("kind") == "interference"]
        out = []
        for r in res.reasons:
            if r.get("code") == "below_minimum":
                out.append({"code": "seat_unsupported", "status": "INCONCLUSIVE",
                            "message": (f"sliding contact (phase8/SPEC.md P8-E6 1): in the piece pair that holds the "
                                        f"sliding contact the distance falls below the near-seat floor {self.g:g} mm "
                                        f"(band {self.band:g}) from t = {v0['s_from']:.4f} to {v1['s_to']:.4f} mm (lowest "
                                        f"evaluated {min(v['min'] for v in below):.4f} mm): it converges on or leaves the "
                                        "unsupported contact, not a verified failure"),
                            "interval": [v0["s_from"], v1["s_to"]],
                            "next_step": "open a gap between the part and the edge it slides along, or treat the lift "
                                         "as guided (not certified here)"})
            else:
                out.append(r)
        res.reasons = out
        if pen is not None:
            smp, vol = pen
            smp.overlap = vol
            res.violations.append({"s_from": smp.s, "s_to": smp.s, "min": 0.0, "overlap_max": vol,
                                   "bracket_from": [smp.s, smp.s], "bracket_to": [smp.s, smp.s], "first": smp,
                                   "approach": None, "kind": "interference"})
            res.reasons.append({"code": "interference", "status": "FAIL",
                                "message": f"interference over stroke {smp.s:.4f}..{smp.s:.4f} mm (common volume of "
                                           f"the solid pieces {vol:.4f} mm^3, next to the sliding contact)",
                                "interval": [smp.s, smp.s]})
        res.status = ("FAIL" if any(r["status"] == "FAIL" for r in res.reasons) else
                      "INCONCLUSIVE" if any(r["status"] == "INCONCLUSIVE" for r in res.reasons) else "PASS")
        return ((m, f"slab:{km}", b, f"slab:{kb}") if pen is not None else None), v0.get("first")

    # ---- (c) over [0, z_n] and (d) over [z_n, T]: non-separated piece pairs ---------------------------------
    def _slab_label(self, k):
        a, b = self.slab_bounds[k]
        lo = "-inf" if math.isinf(a) else f"{a:g}"
        hi = "+inf" if math.isinf(b) else f"{b:g}"
        return f"slab {k}: n.x {lo}..{hi}"

    def _parts_in(self, frs, store, k, moving):
        """The face parts of slab k for a face-set search. A part within one closed slab that lies on a split plane
        (two closed slabs contain it) belongs to the higher slab on the moving side and to the lower one on the base
        side: then a moving part of slab i and a base part of slab j < i are separated, and every non-separated part
        pair meets in the job of its slab pair. A part kept whole across planes is in every slab it spans."""
        out = []
        for fr in frs:
            for p in store[id(fr)]:
                if p.within:
                    if (max(p.slabs) if moving else min(p.slabs)) == k:
                        out.append(p)
                elif k in p.slabs:
                    out.append(p)
        return out

    def _near_seat(self):
        ns = self.out["near_seat"]
        excl = {(id(pm), id(pb)) for pm, pb, _ in self.excluded}
        excl_cls = {(id(pm), id(pb)): c.get("class") for pm, pb, c in self.excluded}
        ns["excluded_pairs"] = [{"moving_face": pm.ref(), "base_face": pb.ref(), "class": c["class"]}
                                for pm, pb, c in self.excluded]
        if not self.split_ok:
            ns["status"] = "INCONCLUSIVE"
            self.unproved.append({"interval_mm": [self.a, self.a + self.zn], "pair": None, "code": "kernel_failure",
                                  "stage": "near_seat"})
            self.near_closest = None
            return
        jobs = []
        for pp in self.piece_pairs:
            if pp["separated"]:
                continue
            m, b, km, kb = pp["_m"], pp["_b"], pp["moving"][1], pp["base"][1]
            mfp = self._parts_in([fr for fr in self.mfaces if fr.leaf is m], self.m_pieces, km, True)
            bfp = self._parts_in([fr for fr in self.bfaces if fr.leaf is b], self.b_pieces, kb, False)
            bad = {}
            for pm in mfp:
                for pb in bfp:
                    if (id(pm), id(pb)) in excl:
                        bad.setdefault(id(pm), (pm, set()))[1].add(id(pb))
            lab = f"{m.path} ({self._slab_label(km)}) / {b.path} ({self._slab_label(kb)})"
            if not bad:
                jobs.append({"label": lab, "solid": True, "m": m, "b": b, "km": km, "kb": kb})
                continue
            # P8-E6 1: a piece pair whose t = 0 contact includes sliding contact is the sliding region
            sliding = (m, km, b, kb) if any(excl_cls.get((id(pm), q)) in ("patch_boundary", "standoff")
                                            for pm, qs in bad.values() for q in qs) else None
            main = [f for f in mfp if id(f) not in bad]
            if main:
                jobs.append({"label": lab + " (face parts, sliding pairs left out)", "solid": False, "ms": main,
                             "bs": bfp, "sliding": sliding})
            for pm, drop in bad.values():
                rest = [q for q in bfp if id(q) not in drop]
                if rest:
                    jobs.append({"label": f"{lab} ({pm.name()} without its excluded partner(s))", "solid": False,
                                 "ms": [pm], "bs": rest, "sliding": sliding})
        bounds, closest, status = [], None, "PASS"
        for job in jobs:
            self._sliding_job = job if job.get("sliding") else None
            try:
                res, cl, b = self._run_job(job, "near_seat", self.a, self.a + self.zn, self.g, self.st_local, True)
            finally:
                self._sliding_job = None
            if res is None:
                status = "INCONCLUSIVE"
                continue
            if job.get("sliding"):
                b["sliding_region"] = True
                if job.get("sliding_runs"):
                    b["sliding_findings"] = job["sliding_runs"]
                    b["sliding_volume_checks"] = job.get("sliding_volume_checks", 0)
                    ns.setdefault("sliding_findings", []).extend(
                        dict(x, set=job["label"]) for x in job["sliding_runs"])
            ns["searches"].append(b)
            for v in res.violations:
                ns["violations"].append({"interval_mm": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                         "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                         "min_distance_mm": _r(v["min"], 6), "set": job["label"]})
            for a, bb in res.unproven_near:
                ns["unproved"].append({"interval_mm": [_r(a, 6), _r(bb, 6)], "set": job["label"]})
            status = _worst(status, res.status)
            if res.certified_lower_bound is not None:
                bounds.append(res.certified_lower_bound)
            elif res.pruned_bound is not None:
                bounds.append(res.pruned_bound)
            if cl and (closest is None or cl["distance_mm"] < closest["distance_mm"]):
                closest = cl
        if not jobs:
            ns["note"] = ("every moving / base piece pair is separated by the split planes (1.3 (b)): the stage is "
                          "proved by separation, no search")
        bounds.append(min(x[0] for x in self.local_all) if self.local_all else
                      self.out["seated"].get("local_radius_mm") or self.zn)
        lm = self.local_min
        if self.excluded:
            status = _worst(status, "INCONCLUSIVE")
        status = _worst(status, self.local_status)
        ns["status"] = status
        ns["certified_lower_bound_mm"] = _r(min(bounds), 6) if bounds else None
        if lm is not None and (closest is None or lm[0] <= closest["distance_mm"]):
            d, fm, fb, p1, p2 = lm
            closest = {"t_mm": 0.0, "distance_mm": _r(d, 6), "moving_xyz_mm": _rv(p1, 4), "base_xyz_mm": _rv(p2, 4),
                       "faces": {"moving": fm.ref(), "base": fb.ref()}, "_frs": (fm, fb), "_s": 0.0, "_d": d,
                       "_ref": p2}
        self.near_closest = closest
        ns["closest"] = {k: v for k, v in closest.items() if not k.startswith("_")} if closest else None

    def _run_job(self, job, stage, s_lo, s_hi, floor, settings, near):
        """One engine search on a piece pair (or on face sets); returns (PairResult, closest, record) or None."""
        if self.out_of_time():
            self.reason("search_limit", "INCONCLUSIVE", f"{stage}: time budget spent before '{job['label']}' was "
                        "searched", stage=stage, interval=[s_lo, s_hi])
            self.unproved.append({"interval_mm": [s_lo, s_hi], "pair": None, "code": "search_limit", "stage": stage})
            return None, None, None
        if job["solid"]:
            m, b, km, kb = job["m"], job["b"], job["km"], job["kb"]
            ms, bs = self.pieces[(id(m), km)]["shape"], self.pieces[(id(b), kb)]["shape"]
            ps = _engine.PairSearch((f"{m.path} ({self._slab_label(km)})", ms), (f"{b.path} ({self._slab_label(kb)})", bs),
                                    tuple(self.n), s_lo, s_hi, floor, settings)
            mfrs, bfrs = _faces_of(m, self.cache), _faces_of(b, self.cache)
            piece = (m, f"slab:{km}", b, f"slab:{kb}")
            jpair = [solid_key(m), solid_key(b)]
            info = {"pieces": {"moving": [solid_key(m), f"slab:{km}"], "base": [solid_key(b), f"slab:{kb}"]}}
        else:
            ms, bs = job["ms"], job["bs"]
            ps = _FaceSetSearch((f"{self.sd.moving} ({len(ms)} faces)", _compound([f.face for f in ms])),
                                (f"{self.sd.base} ({len(bs)} faces)", _compound([f.face for f in bs])),
                                tuple(self.n), s_lo, s_hi, floor, settings)
            mfrs, bfrs, piece = ms, bs, None
            jpair = [ms[0].key, bs[0].key]
            info = {"moving_faces": len(ms), "base_faces": len(bs)}
        res = self._search(ps, stage)
        cl = self._closest(res.closest, mfrs, bfrs, "base")
        if cl is not None and piece is not None:
            cl["_piece"] = piece
        self.searches.append((stage, res))
        self._absorb(res, stage, s_lo, s_hi, near, jpair, mfrs, bfrs, "base", piece=piece)
        rec = {"set": job["label"], **info, "status": res.status, "certified_lower_bound_mm": res.certified_lower_bound,
               "pruned_bound_mm": res.pruned_bound, "poses": res.evals,
               "closest": {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None,
               "seconds": res.seconds}
        self.log(f"{stage} [{job['label']}]: {res.status}, proven >= {res.certified_lower_bound} mm "
                 f"({res.evals} poses, {res.seconds}s)")
        return res, cl, rec

    def _clear_segment(self):
        cs = self.out["clear_segment"]
        status, bounds, closest, best = "PASS", [], None, None
        if not self.split_ok:
            cs["status"] = "INCONCLUSIVE"
            self.unproved.append({"interval_mm": [self.a + self.zn, self.T], "pair": None, "code": "kernel_failure",
                                  "stage": "clear_segment"})
            self.clear_closest = (None, None)
            return
        need = self.floor + self.band
        credited, searched = [], 0
        for pp in self.piece_pairs:
            m, b, km, kb, s = pp["_m"], pp["_b"], pp["moving"][1], pp["base"][1], pp["_s"]
            if pp["separated"] and self.a + self.zn + s - 2 * SEP_EPS >= need:
                bnd = self.a + self.zn + s - 2 * SEP_EPS
                credited.append({"pieces": {"moving": [solid_key(m), f"slab:{km}"], "base": [solid_key(b), f"slab:{kb}"]},
                                 "status": "PASS", "certified_lower_bound_mm": _r(bnd, 6),
                                 "note": f"separated (s = {s:.6f} mm): distance >= t + s - {2 * SEP_EPS:g} mm"})
                bounds.append(bnd)
                continue
            job = {"label": f"{m.path} ({self._slab_label(km)}) / {b.path} ({self._slab_label(kb)})", "solid": True,
                   "m": m, "b": b, "km": km, "kb": kb}
            res, cl, rec = self._run_job(job, "clear_segment", self.a + self.zn, self.T, self.floor, self.st_floor,
                                         False)
            if res is None:
                status = "INCONCLUSIVE"
                continue
            searched += 1
            cs["pairs"].append({"pair": [solid_key(m), solid_key(b)], **rec})
            status = _worst(status, res.status)
            bounds.append(res.certified_lower_bound if res.certified_lower_bound is not None else res.pruned_bound)
            if cl and (closest is None or cl["distance_mm"] < closest["distance_mm"]):
                closest, best = cl, (m, b, res)
        cs["credited"] = credited
        if not searched and status == "PASS":
            cs["note"] = ("every moving / base piece pair is separated by the split planes and credited over the "
                          "stretch (1.3 (b), (d)): the stage is proved by separation, no search")
        cs["status"] = status
        bounds = [x for x in bounds if x is not None]
        cs["certified_lower_bound_mm"] = _r(min(bounds), 6) if bounds else None
        cs["closest"] = {k: v for k, v in closest.items() if not k.startswith("_")} if closest else None
        self.clear_closest = (closest, best)


def _worst(a, b):
    order = {"PASS": 0, "not_run": 1, "INCONCLUSIVE": 1, "FAIL": 2}
    return a if order.get(a, 1) >= order.get(b, 1) else b


def _plane_label(n, xyz):
    if xyz is None:
        return None
    i = max(range(3), key=lambda k: abs(n[k]))
    if abs(n[i]) < 0.999999:
        return None
    return f"{'XYZ'[i]} = {xyz[i]:.2f}"


def _abspath(p):
    import os
    return os.path.abspath(p)


def run_lift_off(prj, req, scene, matches, progress, budget=None):
    """SPEC6 2.4 / 2.5. Returns (result, items, LiftOffContext). Geometry and kernel problems become INCONCLUSIVE
    reasons (kernel_failure); only a definition problem (an undeclared seat) raises SetupError."""
    seat_id = getattr((req.context or {}).get("operation"), "seat", None) or (req.raw or {}).get("seat")
    sd = (getattr(prj, "seats", None) or {}).get(seat_id)
    if sd is not None and getattr(sd, "variation", None) is not None:      # phase7/SPEC.md 2: height variation
        why = variation_unsupported(prj, sd)
        if why:                                         # phase8/SPEC.md 1.6, P8-E3 7: the seat measurement only
            return _LiftOff(prj, req, scene, matches, progress, budget).run_seat_only("variation_unsupported", why)
        from .seat_variation import run as _run_variation
        return _run_variation(prj, req, scene, matches, progress, budget)
    if sd is not None and multi_level(sd):              # phase8/SPEC.md 1.3: >= 2 levels or a standoff level
        return _LevelsLiftOff(prj, req, scene, matches, progress, budget).run()
    return _LiftOff(prj, req, scene, matches, progress, budget).run()


def variation_unsupported(prj, sd):
    """phase8/SPEC.md 1.6: why height variation is not supported on this seat (a message), or None."""
    lv = getattr(sd, "levels", None)
    if lv and any(x.gap_mm > 0 for x in lv):
        return (f"seat {sd.id} has a height-variation table and a standoff level: height variation on a seat with a "
                "standoff level is not supported (phase8/SPEC.md 1.6)")
    if lv:
        return (f"seat {sd.id} has a height-variation table and declared levels: height variation on a seat with "
                "levels is not supported (phase8/SPEC.md 1.6)")
    groups = getattr(prj, "groups", None) or {}
    for role in ("moving", "base"):
        if getattr(sd, role, None) in groups:
            return (f"seat {sd.id} has a height-variation table and its {role} is the group {getattr(sd, role)!r}: "
                    "height variation on a seat whose moving or base is a group is not supported (phase8/SPEC.md 1.6)")
    return None


__all__ = ["parse_seats", "parse_lift_off", "semantic_seat", "resolve_seat", "binding_seat", "run_lift_off",
           "LiftOffContext", "multi_level", "variation_unsupported"]
