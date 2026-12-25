"""Which of the kernel's distances are the closest place? (Phase 19)

Between flat faces and straight edges BRepExtrema solves closed forms. For everything else it searches and can miss the closest place: a ring
and a rod that are 0.482 mm apart read 3.138 mm, a lid that cuts 0.2 mm into the grip of a moulded cover reads 0.8 mm. This module took
such a number for exact, so both were a PASS. The Workbench has a search of its own that proves the closest place
(app/workbench/server/closest.py, with referee.py beside it), and this module now asks it, too:

- `measured`: the distance of two shapes with what is proven of it. `value` is the distance of two real points, `least` what no two points
  are closer than, None when nothing is proven (`why`). A PASS rests on `least`, a FAIL on `value` (and only when `real`);
- `stroke`: the same over a straight stroke, in one question for a pair;
- `hold`: a bounding box that holds its shape (the kernel's box of a tilted ring is up to 2 % too small).

Without that file beside the module nothing about curved parts is proven, and the outcome says so. Common volumes stay the kernel's."""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

MISSING = "the search that proves it (app/workbench/server/closest.py) is not beside this module"
_found = None


def _tools():
    """(closest, referee) of the Workbench that this module belongs to, or (None, None)."""
    global _found
    if _found is None:
        _found = (None, None)
        for app in (os.environ.get("MOTIONCHECK_REPO"), Path(__file__).resolve().parents[4] / "app"):
            if app and (Path(app) / "workbench" / "server" / "closest.py").is_file():
                sys.path.append(str(app))
                try:
                    from workbench.server import closest, referee
                    _found = (closest, referee)
                    break
                except ImportError:
                    sys.path.remove(str(app))
    return _found


def _too_much(referee, spent=0):
    referee.said.spent += referee.QUESTION + spent
    return referee.said.spent > referee.WORK


def measured(make, kernel, a, b):
    """`kernel`: the BRepExtrema_DistShapeShape of a and b, performed. `make`: occ.Dist."""
    closest, referee = _tools()
    done = kernel.IsDone() and kernel.NbSolution() > 0
    raw = None
    if done:
        p, q = kernel.PointOnShape1(1), kernel.PointOnShape2(1)
        raw = make(float(kernel.Value()), (p.X(), p.Y(), p.Z()), (q.X(), q.Y(), q.Z()), bool(kernel.InnerSolution()), None, "", True)

    def not_proven(why, real=True):
        return None if raw is None else make(raw.value, raw.p1, raw.p2, raw.inner, None, why, real)

    def inside(p):
        return make(0.0, tuple(p), tuple(p), True, 0.0, "", True)
    if closest is None:
        return not_proven(MISSING)
    x, y = closest.boundary(a), closest.boundary(b)
    if not (x.curved or y.curved):
        got = referee.plain(kernel, x, y) if done else (None,) * 4
        if got is None:
            return make(raw.value, raw.p1, raw.p2, raw.inner, raw.value, "", True)
        return inside(got[1]) if got[0] is not None else not_proven("whether one lies inside the other is not certain")
    q = closest.Search(x, y)
    if q.unknown or _too_much(referee):
        return not_proven(q.unknown or "there was too much to measure again")
    q.loose = q.loose if q.loose > referee.MODEL_MM else 0.0
    try:
        real = done and not raw.inner and referee.there(kernel, raw.value)
        if real and raw.value <= referee.TOUCH_MM:
            return make(raw.value, raw.p1, raw.p2, False, 0.0, "", True)
        low = max(raw.value - referee.agree(raw.value), 0.0) if real else 0.0
        if real and q.keeps(0.0, 0.0, low, referee.LIMIT):
            value, p1, p2, least = raw.value, raw.p1, raw.p2, low
        else:
            got = q.closest(0.0, 0.0, limit=referee.LIMIT)
            if got["found_mm"] is None:
                return not_proven("no closest place was found", real)
            if real and got["proven_mm"] > raw.value + closest.CLASH_MM:
                return not_proven(closest.CLASH)
            value, p1, p2, least = got["found_mm"], tuple(got["point_a"]), tuple(got["point_b"]), min(got["proven_mm"], got["found_mm"])
            if real and raw.value < value:
                value, p1, p2 = raw.value, raw.p1, raw.p2
        p = closest.within(x, y)
        if p:
            return inside(p)
        if p is None:
            return make(value, p1, p2, False, None, "whether one lies inside the other is not certain", True)
        return make(value, p1, p2, False, least, "", True)
    finally:
        referee.said.spent += q.spent


def keeps(a, b, level):
    """Is it proven that no two points of a and b are closer than `level`, and that none lies in the other? A question for a pair that is far
    away: it costs less than the closest place."""
    closest, referee = _tools()
    if closest is None:
        return False
    x, y = closest.boundary(a), closest.boundary(b)
    if x.curved or y.curved:
        q = closest.Search(x, y)
        if q.unknown or _too_much(referee):
            return False
        q.loose = q.loose if q.loose > referee.MODEL_MM else 0.0
        kept = q.keeps(0.0, 0.0, level, referee.LIMIT)
        referee.said.spent += q.spent
        if not kept:
            return False
    return closest.within(x, y) is False


def stroke(a, b, u, s0, s1, level):
    """Do they keep the distance `level` while `a` moves along the unit vector u from s0 to s1? (least, None, "") when no pose is closer than
    `least` >= level; (least or None, {"s", "distance", "p1", "p2"}, "") for two real points that are closer, not always the first ones;
    (least or None, None, why) when it is not decided. Of two flat shapes only whether one lies in the other is asked: (inf, None, "")."""
    closest, referee = _tools()
    if closest is None:
        return None, None, MISSING
    x, y = closest.boundary(a), closest.boundary(b)
    p = closest.within(x, y, tuple(s0 * float(c) for c in u))
    if p:
        return 0.0, {"s": s0, "distance": 0.0, "p1": tuple(p), "p2": tuple(p)}, ""
    if p is None and not (x.build().unknown or y.build().unknown):
        return None, None, "whether one lies inside the other is not certain"
    if not (x.curved or y.curved):
        return (math.inf, None, "") if p is False else (None, None, "a face could not be read")
    q = closest.Search(x, y, u)
    if q.unknown or _too_much(referee):
        return None, None, q.unknown or "there was too much to measure again"
    q.loose = q.loose if q.loose > referee.MODEL_MM else 0.0
    got = q.closest(s0, s1, enough=level + 1e-6)
    referee.said.spent += q.spent
    if got["proven_mm"] >= level:
        return got["proven_mm"], None, ""
    if got["found_mm"] is not None and got["found_mm"] < level:
        return got["proven_mm"], {"s": got["s_mm"], "distance": got["found_mm"], "p1": tuple(got["point_a"]), "p2": tuple(got["point_b"])}, ""
    return got["proven_mm"], None, f"no pose was found that is closer, and only {math.floor(got['proven_mm'] * 1e4) / 1e4:.4f} mm is proven"


def hold(shape, box):
    """Enlarge the box until it holds the shape. (Of planes, cylinders, cones, balls and their lines and circles the kernel's box is right.)"""
    if _simple(shape):
        return
    _closest, referee = _tools()
    if referee is not None:
        referee.hold(shape, box)


def _simple(shape):
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Ellipse, GeomAbs_Line, GeomAbs_Plane, GeomAbs_Sphere)
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    key = shape.TShape()
    known = _shapes.get(hash(key))
    if known is not None and known[0].IsPartner(shape):
        return known[1]
    as_edge, as_face = (getattr(TopoDS, k + "_s", None) or getattr(TopoDS, k) for k in ("Edge", "Face"))
    faces, edges = (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere), (GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse)
    out, e = True, TopExp_Explorer(shape, TopAbs_FACE)
    while out and e.More():
        out = BRepAdaptor_Surface(as_face(e.Current()), False).GetType() in faces
        e.Next()
    e = TopExp_Explorer(shape, TopAbs_EDGE)
    while out and e.More():
        out = BRep_Tool.Degenerated_s(as_edge(e.Current())) or BRepAdaptor_Curve(as_edge(e.Current())).GetType() in edges
        e.Next()
    _shapes[hash(key)] = shape, out
    return out


_shapes = {}                            # hash of what is drawn -> (a shape of it, is every face and edge simple?)
