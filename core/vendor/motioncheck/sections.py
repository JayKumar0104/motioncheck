"""Cross-sections for the engineering report (phase4/SPEC.md 3.1).

    compute(req_out, ctx) -> list of section dicts, one per relevant pose of one requirement

`req_out` is the requirement dict project.py builds (items, margin, tolerance, result); `ctx` is
its MotionContext (insertion, usb_mating, static clearance) or HolesContext (pcb_mounting).

Which sections (SPEC 3.1):
  * nominal_limiting  the limiting item at nominal, if it is a pair or mating pair that reports both
                      closest points (where.xyz_mm and where.mover_xyz_mm), or a hole;
  * tolerance_worst   the item of tolerance.worst_evaluated, at its stroke and scenario;
  * nominal_failure   every FAIL item at nominal, at its first violating pose (the start of the
                      pair's first violation stretch in the engine result; else where.at_stroke_mm).

Pose (SPEC 2.2, 3.1): every solid of the item is posed as Translate(stroke + placements) o
Rotations (in tolerance file order, about each datum). The stroke only moves the mover of a motion
requirement: travel = start + stroke along the direction. Profile, position and diameter
tolerances are not drawn (`profile_mm` says how much the profiles eat).

Points: the exact closest points (BRepExtrema) of the posed pair. When several solutions exist,
the one nearest the item's reported obstacle point (moved with the obstacle) is used. Holes: the
board hole centre at the seat (obstacle) and the partner axis at the seat (mover); the board is cut
0.05 mm inside the board and the partner parts 0.05 mm on their side of the seat plane.

Loops: the plane, cut to the window rectangle, intersected with each solid (BRepAlgoAPI_Common of a
planar face and the solid). The boundary edges of the result are discretized with
GCPnts_QuasiUniformDeflection (chordal error <= 0.01 mm) and chained into closed loops; they are
therefore clipped to the window by construction. If that Boolean fails, the fallback is
BRepAlgoAPI_Section with the unbounded plane, chaining, and polygon clipping to the window.

u/v coordinates are absolute assembly coordinates along u_axis and v_axis (u = p . u_axis), so a
plane normal to Y is drawn in X (u) and Z (v) as read in CAD.

A geometry problem never fails the run: the section carries an "error" field and no loops.

Phase 5 (phase5/SPEC.md 4.1), added without changing the phase-4 fields:
  * cut: "transverse" (motion sections, plane normal to the motion), "longitudinal", or null (static
    pairs and holes). When the gap at a motion section's pose is axial (the closest-point vector's
    component along the motion is >= 0.7 of its length, or the transverse offset is <= 0.01 mm) a
    second section `<id>/longitudinal` with the same role is drawn in the plane containing the motion
    direction and the obstacle's closest point: normal = u x w, w the transverse offset (or, below
    1e-4 mm, the first assembly axis perpendicular to u). `gap_vector` records the split.
  * pose_detail: frame, motion direction, mover translation, and an envelope's tip position at the pose.
  * limiting_pose: the requirement's limiting item with its stroke and margin, and `same_pose`; the page
    prints both poses when they differ.
"""
from __future__ import annotations

import math
import time

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Extrema import Extrema_ExtFlag_MIN
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.gp import gp_Ax1, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

from .project_types import solid_key

DEFLECTION_MM = 0.01        # chordal error of the polylines (SPEC 3.1)
WINDOW_GROW_MM = 10.0       # the two points' box grown by this on every side (SPEC 3.1)
CHAIN_TOL_MM = 1e-3         # polyline ends closer than this are joined
COPLANAR_STEP_MM = 0.01    # a plane lying on a face of the part gives an empty cut: retry this far inside
HOLE_CUT_MM = 0.05          # holes: the board is cut this far inside the board from the seat face, the
                            # partner parts this far on their own side (a cut exactly on the seat face is
                            # coplanar with the mount's seat and degenerate)
ROUND = 4                   # decimals kept for loop vertices (0.1 um, far below the chordal error)
ROLES = ("nominal_limiting", "tolerance_worst", "nominal_failure")
AXIAL_FRACTION = 0.7        # phase5/SPEC.md 4.1: the gap is axial when the closest-point vector's component
AXIAL_TRANSVERSE_MM = 0.01  # along the motion is >= 0.7 of its length, or the transverse offset is <= 0.01 mm
OFF_PLANE_MM = 1e-6         # a part whose closest point lies farther than this off the plane is cut through it
SNAP_MM = 1e-7              # a closest point farther than this from its own posed solid is projected onto it
W_ZERO_MM = 1e-4            # a transverse offset below this is numerically zero: the cut then contains the
                            # first assembly axis perpendicular to the motion
FRAME = "assembly frame of input slot 1, mm"

_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face


# ============================================================================== public entry

def compute(req_out: dict, ctx) -> list:
    """The SPEC 3.1 `sections` list for one requirement result. Never raises."""
    rid = (req_out or {}).get("id") or "requirement"
    try:
        plans = plan(req_out)
    except Exception as e:  # noqa: BLE001 - a report problem never changes a verdict
        return [{"id": f"{rid}/error", "role": None, "item": None, "error": f"{type(e).__name__}: {e}"}]
    out = []
    lim = _limiting_reference(req_out)
    for p in plans:
        t0 = time.time()
        try:
            secs = _section(p, req_out, ctx)
        except Exception as e:  # noqa: BLE001
            secs = _error_section(p, f"{type(e).__name__}: {e}")
        secs = secs if isinstance(secs, list) else [secs]
        dt = round((time.time() - t0) / len(secs), 3)
        for sec in secs:
            sec["seconds"] = dt
            if lim is not None:
                try:
                    sec["limiting_pose"] = _compare_pose(sec, lim)
                except Exception:  # noqa: BLE001
                    pass
            out.append(sec)
    return out


def _limiting_reference(req_out):
    """The requirement's limiting item at nominal and its pose: what a section's pose is compared with
    (phase5/SPEC.md 4.1: when a section's pose differs from the limiting item's, both are printed)."""
    m = _d(req_out.get("margin"))
    key = m.get("item")
    if not key:
        return None
    it = next((i for i in req_out.get("items") or [] if isinstance(i, dict) and i.get("key") == key), None)
    if it is None:
        return None
    w = _d(it.get("where"))
    return {"item": key, "stroke_mm": _num(w.get("at_stroke_mm")), "scenario": None,
            "margin_mm": _num(m.get("margin_mm")) if _num(m.get("margin_mm")) is not None else _num(it.get("margin_mm")),
            "margin_kind": it.get("margin_kind")}


def _compare_pose(sec, lim):
    pose = _d(sec.get("pose"))
    s, ls = _num(pose.get("stroke_mm")), lim.get("stroke_mm")
    same_stroke = (s is None and ls is None) or (s is not None and ls is not None and abs(s - ls) <= 1e-6)
    same = bool(same_stroke and not pose.get("scenario") and sec.get("item") == lim["item"])
    return {**lim, "same_pose": same}


# ============================================================================== which sections

def _d(x):
    return x if isinstance(x, dict) else {}


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _xyz(p):
    if isinstance(p, (list, tuple)) and len(p) == 3 and all(_num(c) is not None for c in p):
        return tuple(float(c) for c in p)
    return None


def _first_violation_stroke(req_out, item):
    """Stroke of the first violating pose of a FAIL pair: the start of its first violation stretch in
    the engine result (travel s_from minus start), as the engine's own `first_violation`."""
    res = _d(req_out.get("result"))
    parts = item.get("parts") or []
    if len(parts) != 2 or "pairs" not in res:
        return None
    mp, op = (k.split(":", 1)[1] if ":" in k else k for k in parts)
    start = _num(_d(res.get("stroke")).get("start_travel_mm"))
    if start is None:
        start = _num(_d(res.get("motion")).get("start_mm"))
    for p in res.get("pairs") or []:
        if not isinstance(p, dict) or p.get("moving") != mp or p.get("obstacle") != op:
            continue
        sf = [_num(v.get("s_from")) for v in p.get("violations") or [] if isinstance(v, dict)]
        sf = [s for s in sf if s is not None]
        if sf and start is not None:
            return round(min(sf) - start, 6)
    return None


def plan(req_out):
    """[(role, section id, item dict, stroke_mm or None, scenario or None, reported margin)]."""
    rid = req_out.get("id") or "requirement"
    items = [i for i in req_out.get("items") or [] if isinstance(i, dict)]
    by_key = {i.get("key"): i for i in items}
    out = []
    lim_key = _d(req_out.get("margin")).get("item")
    lim = by_key.get(lim_key)
    if lim is not None and lim.get("margin_mm") is not None:
        w = _d(lim.get("where"))
        ok = (lim.get("kind") == "hole" and _xyz(w.get("xyz_mm")) is not None) or (
            lim.get("kind") in ("pair", "mating_pair") and _xyz(w.get("xyz_mm")) and _xyz(w.get("mover_xyz_mm")))
        if ok:
            out.append({"role": "nominal_limiting", "id": f"{rid}/nominal_limiting", "item": lim,
                        "stroke": _num(w.get("at_stroke_mm")), "scenario": None,
                        "reported_margin": lim.get("margin_mm")})
    tol = req_out.get("tolerance")
    we = _d(_d(tol).get("worst_evaluated"))
    if we.get("item"):
        it = by_key.get(we["item"]) or _item_from_key(we["item"])
        out.append({"role": "tolerance_worst", "id": f"{rid}/tolerance_worst", "item": it,
                    "stroke": _num(we.get("at_stroke_mm")), "scenario": we.get("scenario") if isinstance(we.get("scenario"), dict) else None,
                    "reported_margin": we.get("margin_mm"), "where": _d(we.get("where"))})
    fails = [i for i in items if i.get("status") == "FAIL"]
    for n, it in enumerate(fails):
        w = _d(it.get("where"))
        s = None
        if it.get("kind") != "hole":
            s = _first_violation_stroke(req_out, it)
            if s is None:
                s = _num(w.get("at_stroke_mm"))
        out.append({"role": "nominal_failure", "id": f"{rid}/nominal_failure" + (f"_{n + 1}" if n else ""),
                    "item": it, "stroke": s, "scenario": None, "reported_margin": it.get("margin_mm")})
    return out


def _item_from_key(key):
    if str(key).startswith("hole:"):
        return {"key": key, "kind": "hole", "parts": [], "where": None}
    parts = [p.strip() for p in str(key).split(" | ")]
    return {"key": key, "kind": "pair", "parts": parts, "where": None}


# ============================================================================== leaves and poses

def _all_leaves(ctx):
    seen, out = set(), []
    for name in ("movers", "obstacles", "receptacle", "stops", "board", "mounts"):
        for lf in getattr(ctx, name, None) or []:
            if id(lf) not in seen:
                seen.add(id(lf))
                out.append(lf)
    for lf in getattr(getattr(ctx, "asm", None), "leaves", None) or []:
        if id(lf) not in seen:
            seen.add(id(lf))
            out.append(lf)
    return out


def leaves_for_key(ctx, key):
    """Leaves of one solid key "@slot:path". A key naming an occurrence (a multi-solid part, or a
    holes-engine part name) gives every solid under it."""
    if not key or ":" not in key:
        return []
    leaves = _all_leaves(ctx)
    exact = [lf for lf in leaves if solid_key(lf) == key]
    if exact:
        return exact
    slot_s, path = key[1:].split(":", 1)
    try:
        slot = int(slot_s)
    except ValueError:
        return []
    return [lf for lf in leaves if lf.slot == slot and (lf.node_path == path or lf.path.split("#", 1)[0] == path
                                                          or lf.path.startswith(path + "/"))]


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-12:
        raise ValueError("zero vector")
    return tuple(c / n for c in v)


def _tol_by_id(ctx):
    return {rt.defn.id: rt for rt in getattr(ctx, "tolerances", None) or []}


def pose_trsf(leaf, scenario, ctx, travel=None, direction=None):
    """gp_Trsf for one solid: rotations first (file order), then placement translations and the stroke."""
    trsf = gp_Trsf()
    shift = [0.0, 0.0, 0.0]
    for rt in getattr(ctx, "tolerances", None) or []:
        val = _d((scenario or {}).get(rt.defn.id))
        if not val or id(leaf) not in rt.leaf_ids:
            continue
        if rt.kind == "rotation":
            ang = _num(val.get("angle_deg"))
            if ang and rt.defn.datum_point is not None and rt.defn.datum_axis is not None:
                r = gp_Trsf()
                r.SetRotation(gp_Ax1(gp_Pnt(*rt.defn.datum_point), gp_Dir(*_unit(rt.defn.datum_axis))), math.radians(ang))
                trsf = r.Multiplied(trsf)
        elif rt.kind == "placement":
            for i, k in enumerate(("x_mm", "y_mm", "z_mm")):
                shift[i] += _num(val.get(k)) or 0.0
    if travel is not None and direction is not None:
        for i in range(3):
            shift[i] += travel * direction[i]
    if any(shift):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*shift))
        trsf = t.Multiplied(trsf)
    return trsf


def _apply(trsf, p):
    q = gp_Pnt(*p)
    q.Transform(trsf)
    return (q.X(), q.Y(), q.Z())


def _compound(shapes):
    if len(shapes) == 1:
        return shapes[0]
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def _profile_mm(scenario, ctx, leaf_ids):
    tot = 0.0
    tols = _tol_by_id(ctx)
    for tid, val in (scenario or {}).items():
        rt = tols.get(tid)
        if rt is not None and rt.kind == "profile" and rt.leaf_ids & leaf_ids and _num(_d(val).get("offset_mm")) is not None:
            tot += float(val["offset_mm"])
    return round(tot, 6)


# ============================================================================== plane

def _plane(normal, origin, label_axis_only=False):
    n = _unit(normal)
    i = max(range(3), key=lambda k: abs(n[k]))
    if abs(n[i]) > 0.999999:
        n = tuple(1.0 if k == i and n[i] > 0 else -1.0 if k == i else 0.0 for k in range(3))
        others = [k for k in range(3) if k != i]
        u = tuple(1.0 if k == others[0] else 0.0 for k in range(3))
        v = tuple(1.0 if k == others[1] else 0.0 for k in range(3))
        label = f"{'XYZ'[i]} = {(origin[i] if abs(origin[i]) >= 0.005 else 0.0):.2f}"
    else:
        a, b = sorted(sorted(range(3), key=lambda k: abs(n[k]))[:2])
        ea = [1.0 if k == a else 0.0 for k in range(3)]
        eb = [1.0 if k == b else 0.0 for k in range(3)]
        u = _unit([ea[k] - n[a] * n[k] for k in range(3)])
        dv = [eb[k] - n[b] * n[k] - (eb[0] * u[0] + eb[1] * u[1] + eb[2] * u[2]) * u[k] for k in range(3)]
        v = _unit(dv)
        d = sum(n[k] * origin[k] for k in range(3))
        label = f"plane normal ({n[0]:.3f}, {n[1]:.3f}, {n[2]:.3f}) at {d:.2f}"
    return {"label": label, "origin_mm": [round(c, 6) for c in origin], "normal": [round(c, 9) for c in n],
            "u_axis": [round(c, 9) for c in u], "v_axis": [round(c, 9) for c in v]}


def _uv(plane, p):
    u, v = plane["u_axis"], plane["v_axis"]
    return (sum(u[k] * p[k] for k in range(3)), sum(v[k] * p[k] for k in range(3)))


def _xyz_of(plane, u, v, along_n):
    U, V, N = plane["u_axis"], plane["v_axis"], plane["normal"]
    return tuple(u * U[k] + v * V[k] + along_n * N[k] for k in range(3))


# ============================================================================== closest points

def _inside(p, shape):
    """True when p lies inside or on one of the solids of `shape` (classifier tolerance SNAP_MM)."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_SOLID
    e = TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        st = BRepClass3d_SolidClassifier(e.Current(), gp_Pnt(*p), SNAP_MM).State()
        if st in (TopAbs_IN, TopAbs_ON):
            return True
        e.Next()
    return False


def _snap(p, shape):
    """(point on the boundary of `shape` nearest p, its distance from p, "inside" | "outside") when p lies more
    than SNAP_MM from that boundary, else (p, 0.0, None). At an overlapping pose the kernel's closest point of one
    part can lie inside it (a point of the other part's boundary) or a kernel tolerance outside it; a marker is
    drawn on the part's own surface. The boundary faces are measured, not the solid: a solid distance query
    counts a point inside or within tolerance as touching."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    faces = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(faces)
    e = TopExp_Explorer(shape, TopAbs_FACE)
    n = 0
    while e.More():
        bb.Add(faces, e.Current())
        n += 1
        e.Next()
    if not n:
        return p, 0.0, None
    d = BRepExtrema_DistShapeShape()
    d.LoadS1(BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex())
    d.LoadS2(faces)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1 or d.Value() <= SNAP_MM:
        return p, 0.0, None
    q = d.PointOnShape2(1)
    return (q.X(), q.Y(), q.Z()), d.Value(), ("inside" if _inside(p, shape) else "outside")


def closest(a, b, ref=None):
    """(distance, p_a, p_b) of two shapes; with several solutions, the one whose p_b is nearest ref."""
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.LoadS1(a)
    d.LoadS2(b)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        return None
    sols = []
    for k in range(1, d.NbSolution() + 1):
        p1, p2 = d.PointOnShape1(k), d.PointOnShape2(k)
        sols.append(((p1.X(), p1.Y(), p1.Z()), (p2.X(), p2.Y(), p2.Z())))
    if ref is not None and len(sols) > 1:
        sols.sort(key=lambda s: math.dist(s[1], ref))
    return d.Value(), sols[0][0], sols[0][1]


# ============================================================================== loops

def _edge_points(edge):
    if BRep_Tool.Degenerated_s(edge):
        return []
    a = BRepAdaptor_Curve(edge)
    q = GCPnts_QuasiUniformDeflection(a, DEFLECTION_MM)
    if not q.IsDone() or q.NbPoints() < 2:
        raise RuntimeError("edge discretization failed")
    return [(q.Value(i).X(), q.Value(i).Y(), q.Value(i).Z()) for i in range(1, q.NbPoints() + 1)]


def chain(polys, tol=CHAIN_TOL_MM):
    """Join 2D polylines end to end into closed loops. Returns (loops, open_count); an open chain is
    closed by its chord and counted."""
    polys = [p for p in polys if len(p) >= 2]
    cell = lambda q: (round(q[0] / tol), round(q[1] / tol))   # noqa: E731
    index = {}
    for i, p in enumerate(polys):
        for end, q in ((0, p[0]), (1, p[-1])):
            index.setdefault(cell(q), []).append((i, end))
    unused = set(range(len(polys)))

    def take(q):
        cx, cy = cell(q)
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i, end in index.get((cx + dx, cy + dy), ()):
                    if i in unused:
                        e = polys[i][0] if end == 0 else polys[i][-1]
                        dd = math.dist(e, q)
                        if dd <= tol and (best is None or dd < best[0]):
                            best = (dd, i, end)
        if best is None:
            return None
        unused.discard(best[1])
        p = polys[best[1]]
        return p if best[2] == 0 else p[::-1]

    loops, open_n = [], 0
    while unused:
        i = min(unused)
        unused.discard(i)
        cur = list(polys[i])
        flipped = False
        while True:
            if len(cur) > 2 and math.dist(cur[0], cur[-1]) <= tol:
                cur.pop()
                break
            nxt = take(cur[-1])
            if nxt is not None:
                cur.extend(nxt[1:])
                continue
            if not flipped:
                cur.reverse()
                flipped = True
                continue
            open_n += 1
            break
        loops.append(cur)
    return loops, open_n


def _clean(loop, window):
    umin, vmin, umax, vmax = window
    out = []
    for u, v in loop:
        q = (round(min(max(u, umin), umax), ROUND), round(min(max(v, vmin), vmax), ROUND))
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return [list(q) for q in out] if len(out) >= 3 and abs(_area(out)) > 1e-10 else None


def _area(loop):
    return 0.5 * sum(loop[i - 1][0] * loop[i][1] - loop[i][0] * loop[i - 1][1] for i in range(len(loop)))


def clip_polygon(loop, window):
    """Sutherland-Hodgman clipping of one closed polygon to the window rectangle (fallback path)."""
    umin, vmin, umax, vmax = window
    edges = ((0, umin, 1), (0, umax, -1), (1, vmin, 1), (1, vmax, -1))
    pts = list(loop)
    for axis, lim, sgn in edges:
        if not pts:
            break
        inside = lambda q: sgn * (q[axis] - lim) >= 0   # noqa: E731
        res = []
        for k in range(len(pts)):
            cur, prev = pts[k], pts[k - 1]
            if inside(cur):
                if not inside(prev):
                    res.append(_cross(prev, cur, axis, lim))
                res.append(cur)
            elif inside(prev):
                res.append(_cross(prev, cur, axis, lim))
        pts = res
    return pts


def _cross(a, b, axis, lim):
    t = (lim - a[axis]) / (b[axis] - a[axis])
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))


def section_loops(shape, plane, window, cut_offset=0.0):
    """Closed loops (in u, v) of one solid cut by the plane, clipped to the window.
    Returns (loops, notes)."""
    n = plane["normal"]
    along = sum(n[k] * plane["origin_mm"][k] for k in range(3)) + cut_offset
    umin, vmin, umax, vmax = window
    corners = [_xyz_of(plane, u, v, along) for u, v in ((umin, vmin), (umax, vmin), (umax, vmax), (umin, vmax))]
    notes = []
    polys_by_face = None
    try:
        poly = BRepBuilderAPI_MakePolygon(*(gp_Pnt(*c) for c in corners), True)
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        op = BRepAlgoAPI_Common(shape, face)
        if not op.IsDone():
            raise RuntimeError("Common not done")
        polys_by_face = []
        fe = TopExp_Explorer(op.Shape(), TopAbs_FACE)
        while fe.More():
            f = _face(fe.Current())
            ee = TopExp_Explorer(f, TopAbs_EDGE)
            polys = []
            while ee.More():
                pts = _edge_points(_edge(ee.Current()))
                if pts:
                    polys.append([_uv(plane, p) for p in pts])
                ee.Next()
            polys_by_face.append(polys)
            fe.Next()
    except Exception as e:  # noqa: BLE001 - fall back to the unbounded section and polygon clipping
        notes.append(f"face/solid Common failed ({type(e).__name__}: {e}); used BRepAlgoAPI_Section and polygon clipping")
        polys_by_face = None
    loops, open_n = [], 0
    if polys_by_face is not None:
        for polys in polys_by_face:
            ls, o = chain(polys)
            open_n += o
            loops += ls
    else:
        sec = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(*_xyz_of(plane, 0.0, 0.0, along)), gp_Dir(*n)), False)
        sec.Approximation(True)
        sec.Build()
        if not sec.IsDone():
            raise RuntimeError("section failed")
        polys = []
        ee = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
        while ee.More():
            pts = _edge_points(_edge(ee.Current()))
            if pts:
                polys.append([_uv(plane, p) for p in pts])
            ee.Next()
        ls, open_n = chain(polys)
        loops = [clip_polygon(lp, window) for lp in ls]
    if open_n:
        notes.append(f"{open_n} section chain(s) did not close and were closed by their chord")
    out = [c for c in (_clean(lp, window) for lp in loops if lp) if c]
    return out, notes


def part_loops(shape, plane, window, cut_offset=0.0, name="part"):
    """section_loops, retried COPLANAR_STEP_MM to either side (the side of the part's box centre
    first) when the plane lies on a face of the part and the cut comes back empty."""
    loops, notes = section_loops(shape, plane, window, cut_offset)
    if loops:
        return loops, notes
    from .step_loader import bbox, limits
    lo = limits(bbox(shape))
    n = plane["normal"]
    along = sum(n[k] * plane["origin_mm"][k] for k in range(3)) + cut_offset
    corners = [sum(n[k] * (lo[k] if (m >> k) & 1 == 0 else lo[k + 3]) for k in range(3)) for m in range(8)]
    if not (min(corners) - COPLANAR_STEP_MM <= along <= max(corners) + COPLANAR_STEP_MM):
        return loops, notes                     # the part does not reach the plane at all
    centre = sum(n[k] * (lo[k] + lo[k + 3]) / 2 for k in range(3))
    first = 1.0 if centre >= along else -1.0
    for sgn in (first, -first):
        step = sgn * COPLANAR_STEP_MM
        ls, nt = section_loops(shape, plane, window, cut_offset + step)
        if ls:
            return ls, notes + nt + [f"{name}: the plane lies on one of its faces; cut {step:+g} mm along the normal"]
    return loops, notes


# ============================================================================== one section

def _window(a, b):
    return [round(min(a[0], b[0]) - WINDOW_GROW_MM, 4), round(min(a[1], b[1]) - WINDOW_GROW_MM, 4),
            round(max(a[0], b[0]) + WINDOW_GROW_MM, 4), round(max(a[1], b[1]) + WINDOW_GROW_MM, 4)]


def _error_section(p, msg, **known):
    it = _d(p.get("item"))
    parts = it.get("parts") or []
    sec = {"id": p.get("id"), "role": p.get("role"), "item": it.get("key"), "plane": None,
           "pose": _pose_json(p, None), "mover": {"part": parts[0] if parts else None, "loops": []},
           "obstacle": {"part": parts[1] if len(parts) > 1 else None, "loops": []}, "points": None,
           "gap_mm": None, "profile_mm": None, "requirement_mm": it.get("requirement_mm"), "margin_mm": None,
           "reported_margin_mm": p.get("reported_margin"), "window_mm": None, "error": msg}
    sec.update(known)
    return sec


def _pose_json(p, start):
    s = p.get("stroke")
    return {"stroke_mm": None if s is None else round(s, 6),
            "travel_mm": None if s is None or start is None else round(start + s, 6),
            "scenario": p.get("scenario")}


def _section(p, req_out, ctx):
    it = _d(p.get("item"))
    if it.get("kind") == "hole":
        return _hole_section(p, req_out, ctx)
    parts = it.get("parts") or []
    if len(parts) != 2:
        parts = [x.strip() for x in str(it.get("key") or "").split(" | ")]
    if len(parts) != 2:
        return _error_section(p, f"item {it.get('key')!r} is not a pair")
    mk, ok = parts
    M, O = leaves_for_key(ctx, mk), leaves_for_key(ctx, ok)
    if not M or not O:
        return _error_section(p, f"solids not found for {mk if not M else ok}")
    rule = getattr(ctx, "rule", None)
    motion = rule is not None and getattr(ctx, "kind", None) in ("insertion", "usb_mating")
    start = float(rule.start) if motion else None
    direction = _unit(rule.direction) if motion else None
    stroke = p.get("stroke") if motion else None
    notes = []
    if motion and stroke is None:
        # no stroke in the result for this pose (e.g. a mating pair's worst scenario): the item's own
        # nominal stroke, else the end of travel (the seated position for USB mating)
        stroke = _num(_d(it.get("where")).get("at_stroke_mm"))
        src = "the item's nominal stroke"
        if stroke is None and _num(getattr(rule, "travel", None)) is not None:
            stroke, src = float(rule.travel), "the end of travel"
        if stroke is None:
            return _error_section(p, "no stroke position for this item")
        p = {**p, "stroke": stroke}
        notes.append(f"the result gives no stroke for this pose; drawn at {src}")
    travel = None if stroke is None else start + stroke
    sc = p.get("scenario")
    m_trsf = [pose_trsf(lf, sc, ctx, travel, direction) for lf in M]
    o_trsf = [pose_trsf(lf, sc, ctx) for lf in O]
    m_shapes = [lf.shape.Moved(TopLoc_Location(t)) for lf, t in zip(M, m_trsf)]
    o_shapes = [lf.shape.Moved(TopLoc_Location(t)) for lf, t in zip(O, o_trsf)]
    w = _d(p.get("where")) or _d(it.get("where"))
    ref = _xyz(w.get("xyz_mm"))
    if ref is not None:
        ref = _apply(o_trsf[0], ref)
    r = closest(_compound(m_shapes), _compound(o_shapes), ref)
    if r is None:
        return _error_section(p, "closest-point query failed")
    gap, pm0, po0 = r
    # markers lie on the surface of the part they name: a kernel point that is not (an overlapping pose) is shown
    # at the nearest point of that part's surface; the section's orientation keeps the kernel's points
    pm, dm, wm = _snap(pm0, _compound(m_shapes))
    po, do, wo = _snap(po0, _compound(o_shapes))
    for nm, dd, wh in (("mover", dm, wm), ("obstacle", do, wo)):
        if dd > SNAP_MM:
            notes.append(f"{nm}: the kernel's closest point lay {dd * 1000:.2f} um {wh} its surface (overlapping "
                         "pose); the marker is drawn at the nearest point of its surface")
    if motion:
        normal = direction
    else:
        vec = [po0[k] - pm0[k] for k in range(3)]
        if math.sqrt(sum(c * c for c in vec)) < 1e-9:
            a, b = _xyz(w.get("mover_xyz_mm")), _xyz(w.get("xyz_mm"))
            vec = [b[k] - a[k] for k in range(3)] if a and b else [0.0, 0.0, 0.0]
        if math.sqrt(sum(c * c for c in vec)) < 1e-9:
            normal = (0.0, 0.0, 1.0)
        else:
            i = min(range(3), key=lambda k: (abs(vec[k]), k))
            normal = tuple(1.0 if k == i else 0.0 for k in range(3))
    plane = _plane(normal, po)
    profile = _profile_mm(sc, ctx, {id(lf) for lf in M + O}) if sc else 0.0
    req = _num(it.get("requirement_mm"))
    if req is None:
        req = _num(getattr(ctx, "requirement_for", {}).get(id(M[0]))) or _num(getattr(ctx, "min_clearance", None))
    gap = round(gap, 6)
    sec = _drawn(p, it, mk, ok, m_shapes, o_shapes, plane, pm, po, gap, profile, req, start, notes)
    if not motion:
        sec["pose"]["stroke_mm"] = sec["pose"]["travel_mm"] = None
        sec["cut"] = None
        sec["pose_detail"] = {"frame": FRAME, "static": True}
        return sec
    sec["cut"] = "transverse"
    extra = _motion_pose(p, req_out, ctx, M, direction, travel)
    sec["pose_detail"] = extra
    ax = axial_gap(pm0, po0, direction)
    sec["gap_vector"] = ax
    if not ax["axial"]:
        return sec
    sec.setdefault("notes", []).append("the gap is axial (along the motion): this cut across the motion cannot show it; "
                                       "see the longitudinal section at the same pose")
    lnormal = longitudinal_normal(pm0, po0, direction)
    lplane = _plane(lnormal, po)
    lsec = _drawn({**p, "id": f"{p['id']}/longitudinal"}, it, mk, ok, m_shapes, o_shapes, lplane, pm, po, gap,
                  profile, req, start, [])
    lsec["pose_detail"] = dict(extra)
    lsec["cut"] = "longitudinal"
    lsec["gap_vector"] = ax
    lsec.setdefault("notes", []).append(
        "longitudinal cut: the plane contains the motion direction and the obstacle's closest point (normal = "
        "motion x transverse offset" + (", the offset being numerically zero: the first assembly axis perpendicular "
                                         "to the motion)" if ax["transverse_mm"] < W_ZERO_MM else ")"))
    return [sec, lsec]


def axial_gap(pm, po, direction):
    """phase5/SPEC.md 4.1: the closest-point vector (mover -> obstacle) split along and across the motion."""
    u = _unit(direction)
    vec = [po[k] - pm[k] for k in range(3)]
    length = math.sqrt(sum(c * c for c in vec))
    along = sum(vec[k] * u[k] for k in range(3))
    w = [vec[k] - along * u[k] for k in range(3)]
    wl = math.sqrt(sum(c * c for c in w))
    axial = (length > 0 and abs(along) >= AXIAL_FRACTION * length) or wl <= AXIAL_TRANSVERSE_MM
    return {"vector_mm": [round(c, 6) for c in vec], "length_mm": round(length, 6), "along_motion_mm": round(along, 6),
            "transverse_mm": round(wl, 6), "axial": bool(axial),
            "criterion": f"axial when |along| >= {AXIAL_FRACTION} x length or transverse <= {AXIAL_TRANSVERSE_MM} mm"}


def longitudinal_normal(pm, po, direction):
    """normal = u x w (w: the transverse vector from the mover's closest point to the obstacle's, or the
    first assembly axis perpendicular to u when w is numerically zero); axis-aligned normals point +."""
    u = _unit(direction)
    vec = [po[k] - pm[k] for k in range(3)]
    along = sum(vec[k] * u[k] for k in range(3))
    w = [vec[k] - along * u[k] for k in range(3)]
    if math.sqrt(sum(c * c for c in w)) < W_ZERO_MM:
        w = None
        for i in range(3):
            if abs(u[i]) < 1e-9:
                w = [1.0 if k == i else 0.0 for k in range(3)]
                break
        if w is None:                       # no axis exactly perpendicular: the least aligned one, made so
            i = min(range(3), key=lambda k: abs(u[k]))
            e = [1.0 if k == i else 0.0 for k in range(3)]
            w = [e[k] - u[i] * u[k] for k in range(3)]
    n = _unit([u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]])
    i = max(range(3), key=lambda k: abs(n[k]))
    if n[i] < 0:
        n = [-c for c in n]
    return tuple(n)


def _motion_pose(p, req_out, ctx, M, direction, travel):
    """`pose_detail`: the pose beyond stroke and scenario (phase5/SPEC.md 4.1): the frame, the motion
    direction, the mover translation and, for an envelope, its tip position at this pose. Kept beside
    `pose` so the phase-4 `pose` object keeps its exact shape."""
    out = {"direction": [round(c, 12) for c in direction], "frame": FRAME,
           "mover_translation_mm": [round(travel * c, 9) + 0.0 for c in direction]}
    env = next((lf for lf in M if lf.slot == "env" or solid_key(lf).startswith("@env:")), None)
    if env is not None:
        try:
            from .witnesses import _envelope_record
            rec = _envelope_record(env, req_out, ctx, direction)
            out["tip_xyz_mm"] = [round(rec["tip_mm"][k] + travel * direction[k], 9) + 0.0 for k in range(3)]
            out["envelope"] = rec.get("name")
        except Exception:  # noqa: BLE001 - the tip is a label; its absence is not an error
            pass
    return out


def _drawn(p, it, mk, ok, m_shapes, o_shapes, plane, pm, po, gap, profile, req, start, notes):
    """One drawn section: loops of both sides in `plane`, clipped to the points' window."""
    notes = list(notes)
    muv, ouv = _uv(plane, pm), _uv(plane, po)
    window = _window(muv, ouv)
    mloops, oloops = [], []
    for s in m_shapes:
        ls, nt = part_loops(s, plane, window, name="mover")
        mloops += ls
        notes += nt
    for s in o_shapes:
        ls, nt = part_loops(s, plane, window, name="obstacle")
        oloops += ls
        notes += nt
    side_cut = {}
    n = plane["normal"]
    for name, shapes, loops, pt in (("mover", m_shapes, mloops, pm), ("obstacle", o_shapes, oloops, po)):
        off = sum(n[k] * (pt[k] - po[k]) for k in range(3))
        if abs(off) < OFF_PLANE_MM:
            continue
        # the part's closest point lies off the plane (it does not reach the plane, or the gap has a component
        # along the normal): cut that part through its own closest point, so its marker lies on its drawn loops
        # (phase-4 convention, NOTES A12; phase5 FIXES_AFTER_RUN1)
        reached = bool(loops)
        cut = []
        for sh in shapes:
            ls, nt = part_loops(sh, plane, window, off, name=name)
            cut += ls
            notes += nt
        if cut:
            loops[:] = cut
            side_cut[name] = round(off, 6)
            notes.append(f"{name}: " + ("its closest point lies off the section plane" if reached
                                        else "does not reach the section plane")
                         + f"; drawn cut through its own closest point, {off:+.3f} mm along the normal")
    sec = {"id": p["id"], "role": p["role"], "item": it.get("key"), "plane": plane, "pose": _pose_json(p, start),
           "mover": {"part": mk, "loops": mloops, **({"cut_offset_mm": side_cut["mover"]} if "mover" in side_cut else {})},
           "obstacle": {"part": ok, "loops": oloops,
                        **({"cut_offset_mm": side_cut["obstacle"]} if "obstacle" in side_cut else {})},
           "points": {"mover_uv": [round(c, 6) for c in muv], "obstacle_uv": [round(c, 6) for c in ouv]},
           "points_xyz_mm": {"mover": [round(c, 4) for c in pm], "obstacle": [round(c, 4) for c in po]},
           "gap_mm": gap, "profile_mm": profile, "requirement_mm": req,
           "margin_mm": None if req is None else round(gap - profile - req, 6),
           "reported_margin_mm": p.get("reported_margin"), "window_mm": window}
    if notes:
        sec["notes"] = notes
    return sec


def _hole_json(req_out, it):
    name = str(it.get("key") or "")[5:]
    for h in _d(req_out.get("result")).get("holes") or []:
        if isinstance(h, dict) and (h.get("name") == name or h.get("id") == name or h.get("mount_label") == name):
            return h
    return {}


def _hole_section(p, req_out, ctx):
    it = _d(p.get("item"))
    if not it.get("parts"):
        it = next((i for i in req_out.get("items") or [] if isinstance(i, dict) and i.get("key") == it.get("key")), it)
    h = _hole_json(req_out, it)
    w = _d(it.get("where"))
    centre = _xyz(w.get("xyz_mm")) or _xyz(h.get("center_seat_xyz"))
    if centre is None:
        return _error_section(p, "no hole centre in the result")
    axis = _xyz(_d(h.get("board_hole")).get("axis")) or (0.0, 0.0, 1.0)
    parts = it.get("parts") or []
    bkey, pkeys = (parts[0], parts[1:]) if parts else (None, [])
    B = leaves_for_key(ctx, bkey) if bkey else list(getattr(ctx, "board", []) or [])
    P = [lf for k in pkeys for lf in leaves_for_key(ctx, k)]
    if not B:
        return _error_section(p, f"board solids not found for {bkey}")
    sc = p.get("scenario")
    b_trsf = [pose_trsf(lf, sc, ctx) for lf in B]
    b_shapes = [lf.shape.Moved(TopLoc_Location(t)) for lf, t in zip(B, b_trsf)]
    p_shapes = [lf.shape.Moved(TopLoc_Location(pose_trsf(lf, sc, ctx))) for lf in P]
    centre_p = _apply(b_trsf[0], centre)
    partner = _xyz(_d(h.get("partner")).get("axis_point_at_seat_xyz"))
    if partner is None:
        off = _xyz(h.get("offset_vector_seat_xyz")) or (0.0, 0.0, 0.0)
        partner = tuple(centre[k] + off[k] for k in range(3))
    if P:
        partner = _apply(pose_trsf(P[0], sc, ctx), partner)
    plane = _plane(axis, centre_p)
    # cut inside the board: the side of the seat plane where the board's material lies
    from .step_loader import bbox, limits
    lo = limits(bbox(_compound(b_shapes)))
    bc = [(lo[k] + lo[k + 3]) / 2 for k in range(3)]
    n = plane["normal"]
    side = 1.0 if sum(n[k] * (bc[k] - centre_p[k]) for k in range(3)) >= 0 else -1.0
    thick = _num(_d(h.get("board_hole")).get("thickness_mm"))
    cut = side * min(HOLE_CUT_MM, thick / 2 if thick else HOLE_CUT_MM)
    muv, ouv = _uv(plane, partner), _uv(plane, centre_p)
    window = _window(muv, ouv)
    notes = [f"board cut {abs(cut):g} mm inside the board, partner parts cut {abs(cut):g} mm on their side of the seat "
             "plane (a cut on the seat face itself is degenerate)"]
    oloops, mloops = [], []
    for s in b_shapes:
        ls, nt = part_loops(s, plane, window, cut, name="board")
        oloops += ls
        notes += nt
    for s in p_shapes:
        ls, nt = part_loops(s, plane, window, -cut, name="partner")
        mloops += ls
        notes += nt
    req = _num(it.get("requirement_mm"))
    gap = _num(it.get("value_mm"))
    margin = _num(p.get("reported_margin"))
    if sc:
        notes.append("position and diameter tolerances are not drawn; margin_mm is the worst evaluated margin")
    sec = {"id": p["id"], "role": p["role"], "item": it.get("key"), "plane": plane,
           "pose": {"stroke_mm": None, "travel_mm": None, "scenario": sc},
           "mover": {"part": ", ".join(pkeys) if pkeys else None, "parts": list(pkeys), "loops": mloops,
                     "cut_offset_mm": round(-cut, 6)},
           "obstacle": {"part": bkey, "loops": oloops, "cut_offset_mm": round(cut, 6)},
           "points": {"mover_uv": [round(c, 6) for c in muv], "obstacle_uv": [round(c, 6) for c in ouv]},
           "points_xyz_mm": {"mover": [round(c, 4) for c in partner], "obstacle": [round(c, 4) for c in centre_p]},
           "gap_mm": gap, "profile_mm": _profile_mm(sc, ctx, {id(lf) for lf in B + P}) if sc else 0.0,
           "requirement_mm": req, "margin_mm": margin, "reported_margin_mm": p.get("reported_margin"),
           "window_mm": window, "notes": notes, "cut": None, "pose_detail": {"frame": FRAME, "static": True}}
    return sec
