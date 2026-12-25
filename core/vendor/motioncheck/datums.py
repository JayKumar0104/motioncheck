"""Datums (phase5/SPEC.md 2.2): axes, planes and points that operations are placed by.

A declared datum is taken as written. A measured datum is found on the CAD of each revision:
  * axis from a cylinder: a cylindrical face of the alias's solids whose radius is radius_mm (+-0.005 mm),
    whose axis is parallel to the declared direction (within 1e-6) and passes within 0.5 mm of near_mm.
    The datum point is the point of that axis nearest near_mm; its direction carries the declared sign.
  * plane: a planar face whose outward normal equals the declared normal (within 1e-6) and whose point
    nearest near_mm is within 0.5 mm of it. The datum point is that nearest point.
Several qualifying faces on one axis (one plane), e.g. a bore split into two half-cylinders, are one
datum. Two qualifying faces whose axes (planes) differ by more than 1e-4 mm make it `ambiguous`; no
qualifying face, or an unresolved alias, makes it `missing`.
"""
from __future__ import annotations

import math

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt

from .project_types import solid_key

RADIUS_TOL = 0.005          # mm
NEAR_TOL = 0.5              # mm
PARALLEL_TOL = 1e-6         # |cross| for axes, |n - n_declared| for plane normals
SAME_TOL = 1e-4             # mm: two qualifying faces on the same axis / plane
_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
UNRESOLVED_IDENTITY = ("match_changed", "count_changed", "partial", "unresolved")


# ---- small vector helpers -----------------------------------------------------------------------

def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _norm(a):
    return math.sqrt(_dot(a, a))


def _r(x, k=9):
    return None if x is None else round(float(x), k) + 0.0


def _rv(v, k=9):
    return None if v is None else [_r(x, k) for x in v]


def line_distance(p, a, q):
    """Distance from point q to the line through p with unit direction a."""
    w = _sub(q, p)
    t = _dot(w, a)
    return _norm([w[i] - t * a[i] for i in range(3)])


def project_on_line(p, a, q):
    t = _dot(_sub(q, p), a)
    return [p[i] + t * a[i] for i in range(3)]


# ---- records ------------------------------------------------------------------------------------

def _base(defn):
    rec = {"id": defn.id, "kind": defn.kind, "source": defn.source, "point_mm": None, "status": "resolved",
           "measured_on": None, "message": None, "basis": defn.basis,
           "declared": declared_keys(defn)}
    if defn.kind == "axis":
        rec["direction"] = None
    elif defn.kind == "plane":
        rec["normal"] = None
    return rec


def declared_keys(defn):
    """The declared definition of a datum (part of semantic_sha256, SPEC 2.2); alias names are kept here,
    the procedure module maps them to selectors for the semantic hash."""
    out = {"kind": defn.kind, "source": defn.source}
    for k in ("part", "feature", "radius_mm", "near_mm", "direction", "normal", "point_mm"):
        v = getattr(defn, k)
        if v is not None:
            out[k] = list(v) if isinstance(v, (tuple, list)) else v
    return out


def resolve_datum(defn, scene, matches) -> dict:
    """SPEC 2.2 record of datum `defn` (project_types.DatumDef) on this revision. `matches` maps aliases to
    AliasMatch; a measured datum is measured on its alias's solids. `scene` is accepted for the interface
    (state view or Assembly) and used only when the alias is absent from `matches`."""
    rec = _base(defn)
    if defn.source == "declared":
        rec["point_mm"] = _rv(defn.point_mm)
        if defn.kind == "axis":
            rec["direction"] = _rv(defn.direction, 12)
        elif defn.kind == "plane":
            rec["normal"] = _rv(defn.normal, 12)
        rec["message"] = "declared datum: taken as written, not measured on the CAD"
        return rec
    m = (matches or {}).get(defn.part)
    if m is None or m.status != "matched" or getattr(m, "identity", None) in UNRESOLVED_IDENTITY:
        rec["status"] = "missing"
        st = "not in the project" if m is None else f"{m.status}, identity {m.identity}"
        rec["message"] = (f"datum {defn.id}: part alias {defn.part!r} is unresolved on this revision ({st}); "
                          "the datum cannot be measured")
        return rec
    leaves = list(m.leaves)
    if not leaves:
        rec["status"] = "missing"
        rec["message"] = f"datum {defn.id}: part alias {defn.part!r} has no solid"
        return rec
    if defn.kind == "axis":
        return _measure_axis(defn, rec, leaves)
    if defn.kind == "plane":
        return _measure_plane(defn, rec, leaves)
    rec["status"] = "missing"
    rec["message"] = f"datum {defn.id}: a {defn.kind} datum cannot be measured (declare point_mm)"
    return rec


def _faces(shape):
    e = TopExp_Explorer(shape, TopAbs_FACE)
    i = 0
    while e.More():
        yield i, _face(e.Current())
        i += 1
        e.Next()


def _measure_axis(defn, rec, leaves):
    near = [float(x) for x in defn.near_mm]
    d = [float(x) for x in defn.direction]
    R = float(defn.radius_mm)
    hits, seen_cyl = [], []
    for lf in leaves:
        for idx, f in _faces(lf.shape):
            try:
                s = BRepAdaptor_Surface(f)
                if s.GetType() != GeomAbs_Cylinder:
                    continue
                c = s.Cylinder()
            except Exception:   # noqa: BLE001 - an unreadable face never qualifies
                continue
            ax = c.Axis()
            p = list(ax.Location().XYZ().Coord())
            a = list(ax.Direction().XYZ().Coord())
            r = c.Radius()
            dist = line_distance(p, a, near)
            par = _norm(_cross(a, d))
            seen_cyl.append((dist, r, par, lf, idx))
            if abs(r - R) > RADIUS_TOL or par > PARALLEL_TOL or dist > NEAR_TOL:
                continue
            if _dot(a, d) < 0:
                a = [-x for x in a]
            hits.append({"dist": dist, "leaf": lf, "idx": idx, "r": r, "p": p, "a": a})
    if not hits:
        rec["status"] = "missing"
        near_txt = "; ".join(f"{solid_key(lf)} face {i}: radius {r:.4f} mm, axis {dd:.4f} mm from near_mm"
                             + ("" if pp <= PARALLEL_TOL else f", not parallel (|cross| {pp:.2g})")
                             for dd, r, pp, lf, i in sorted(seen_cyl, key=lambda t: t[0])[:3])
        rec["message"] = (f"datum {defn.id}: no cylindrical face of {defn.part!r} has radius {R:g} +-{RADIUS_TOL} mm, "
                          f"an axis parallel to {list(defn.direction)} and passing within {NEAR_TOL} mm of "
                          f"{list(defn.near_mm)}" + (f" (nearest cylinders: {near_txt})" if near_txt else
                                                     " (the part has no cylindrical face)"))
        return rec
    groups = []
    for h in sorted(hits, key=lambda h: h["dist"]):
        for g in groups:
            if line_distance(g[0]["p"], g[0]["a"], h["p"]) <= SAME_TOL:
                g.append(h)
                break
        else:
            groups.append([h])
    best = groups[0][0]
    if len(groups) > 1:
        rec["status"] = "ambiguous"
        rec["candidates"] = [{"solid": solid_key(g[0]["leaf"]), "face_index": g[0]["idx"],
                              "radius_mm": _r(g[0]["r"], 6),
                              "point_mm": _rv(project_on_line(g[0]["p"], g[0]["a"], near), 6),
                              "distance_from_near_mm": _r(g[0]["dist"], 6)} for g in groups]
        rec["message"] = (f"datum {defn.id}: {len(groups)} different cylinder axes of radius {R:g} mm pass within "
                          f"{NEAR_TOL} mm of near_mm (they differ by more than {SAME_TOL} mm); move near_mm onto "
                          "the intended axis or name a narrower part")
        return rec
    rec["point_mm"] = _rv(project_on_line(best["p"], best["a"], near))
    rec["direction"] = _rv(best["a"], 12)
    rec["measured_on"] = {"alias": defn.part, "solid": solid_key(best["leaf"]), "face_index": best["idx"],
                          "radius_mm": _r(best["r"], 9), "distance_from_near_mm": _r(best["dist"], 9),
                          "faces_on_axis": len(groups[0])}
    rec["message"] = (f"measured: axis of the radius-{best['r']:.4f} mm cylinder of {solid_key(best['leaf'])} "
                      f"(face {best['idx']}), {best['dist']:.4f} mm from near_mm")
    return rec


def _nearest_on(face, q):
    v = BRepBuilderAPI_MakeVertex(gp_Pnt(*q)).Vertex()
    ex = BRepExtrema_DistShapeShape(v, face)
    if not ex.IsDone() or ex.NbSolution() < 1:
        return None
    return ex.Value(), list(ex.PointOnShape2(1).XYZ().Coord())


def _measure_plane(defn, rec, leaves):
    near = [float(x) for x in defn.near_mm]
    N = [float(x) for x in defn.normal]
    hits, seen = [], []
    for lf in leaves:
        for idx, f in _faces(lf.shape):
            try:
                s = BRepAdaptor_Surface(f)
                if s.GetType() != GeomAbs_Plane:
                    continue
                n = list(s.Plane().Axis().Direction().XYZ().Coord())
            except Exception:   # noqa: BLE001
                continue
            if f.Orientation() == TopAbs_REVERSED:
                n = [-x for x in n]
            if _norm(_sub(n, N)) > PARALLEL_TOL:
                continue
            r = _nearest_on(f, near)
            if r is None:
                continue
            dist, pt = r
            seen.append((dist, lf, idx))
            if dist > NEAR_TOL:
                continue
            hits.append({"dist": dist, "leaf": lf, "idx": idx, "pt": pt, "n": n, "off": _dot(n, pt)})
    if not hits:
        rec["status"] = "missing"
        near_txt = "; ".join(f"{solid_key(lf)} face {i}: {dd:.4f} mm from near_mm"
                             for dd, lf, i in sorted(seen, key=lambda t: t[0])[:3])
        rec["message"] = (f"datum {defn.id}: no planar face of {defn.part!r} with outward normal {list(defn.normal)} "
                          f"comes within {NEAR_TOL} mm of {list(defn.near_mm)}"
                          + (f" (nearest faces with that normal: {near_txt})" if near_txt else
                             " (the part has no planar face with that outward normal)"))
        return rec
    groups = []
    for h in sorted(hits, key=lambda h: h["dist"]):
        for g in groups:
            if abs(g[0]["off"] - h["off"]) <= SAME_TOL:
                g.append(h)
                break
        else:
            groups.append([h])
    best = groups[0][0]
    if len(groups) > 1:
        rec["status"] = "ambiguous"
        rec["candidates"] = [{"solid": solid_key(g[0]["leaf"]), "face_index": g[0]["idx"],
                              "point_mm": _rv(g[0]["pt"], 6), "distance_from_near_mm": _r(g[0]["dist"], 6)}
                             for g in groups]
        rec["message"] = (f"datum {defn.id}: {len(groups)} different planes with outward normal {list(defn.normal)} "
                          f"come within {NEAR_TOL} mm of near_mm (they differ by more than {SAME_TOL} mm); move "
                          "near_mm onto the intended face or name a narrower part")
        return rec
    rec["point_mm"] = _rv(best["pt"])
    rec["normal"] = _rv(best["n"], 12)
    rec["measured_on"] = {"alias": defn.part, "solid": solid_key(best["leaf"]), "face_index": best["idx"],
                          "radius_mm": None, "distance_from_near_mm": _r(best["dist"], 9),
                          "faces_on_plane": len(groups[0])}
    rec["message"] = (f"measured: plane of face {best['idx']} of {solid_key(best['leaf'])}, "
                      f"{best['dist']:.4f} mm from near_mm")
    return rec


def moved_mm(before, after):
    """How far a measured datum moved between two records (SPEC 2.2 `datum_moved`, > 1e-4 mm): the point
    displacement for points and planes (along the normal) and the axis offset for axes; None if either
    record is unresolved."""
    if not before or not after or before.get("point_mm") is None or after.get("point_mm") is None:
        return None
    p0, p1 = before["point_mm"], after["point_mm"]
    if after.get("kind") == "axis" and after.get("direction"):
        return line_distance(p1, after["direction"], p0)
    if after.get("kind") == "plane" and after.get("normal"):
        return abs(_dot(after["normal"], _sub(p0, p1)))
    return _norm(_sub(p0, p1))
