"""Exact B-rep helpers (OCCT through OCP 8). Every value AutoScan reports comes from these functions (SPEC A1):
BRepExtrema distances, BRepAlgoAPI Booleans (non-destructive, so a query never alters the shapes it reads),
BRepClass3d point classification, BRepGProp properties and exact surface parameters. Nothing here tessellates.

Failures are returned as None (or raise KernelError where a caller must not continue); callers turn them into
`unresolved` evidence, never into "no problem" (SPEC A5).
"""
from __future__ import annotations

import math

import numpy as np

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import (BRepExtrema_DistShapeShape, BRepExtrema_IsInFace, BRepExtrema_IsOnEdge,
                             BRepExtrema_IsVertex)
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.BRepTools import BRepTools
from OCP.Extrema import Extrema_ExtFlag_MIN
from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder,
                         GeomAbs_OffsetSurface, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_SurfaceOfExtrusion,
                         GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
from OCP.GProp import GProp_GProps
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds, ShapeAnalysis_ShapeTolerance
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_OUT, TopAbs_REVERSED, TopAbs_SHAPE,
                        TopAbs_SOLID, TopAbs_VERTEX)
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.gp import gp_Ax2, gp_Ax3, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

try:                                                    # OCP 8
    from OCP.collections import List_TopoDS_Shape as _ShapeList
except ImportError:                                     # pragma: no cover - OCP 7
    from OCP.TopTools import TopTools_ListOfShape as _ShapeList

_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
_vertex = getattr(TopoDS, "Vertex_s", None) or TopoDS.Vertex

SURFACE_NAME = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone", GeomAbs_Sphere: "sphere",
                GeomAbs_Torus: "torus", GeomAbs_BSplineSurface: "bspline", GeomAbs_BezierSurface: "bezier",
                GeomAbs_SurfaceOfRevolution: "revolution", GeomAbs_SurfaceOfExtrusion: "extrusion",
                GeomAbs_OffsetSurface: "offset"}
ANALYTIC = {"plane", "cylinder", "cone", "sphere", "torus"}


class KernelError(Exception):
    """An exact query that a caller cannot do without failed."""


# ------------------------------------------------------------------------------------------------ basics

def xyz(p):
    return (float(p.X()), float(p.Y()), float(p.Z()))


def unit(v):
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    if n == 0.0:
        raise ValueError("zero vector")
    return v / n


def faces_of(shape):
    """Faces in TopExp_Explorer order: index = position + 1 is the checker's and the Workbench's face_index."""
    out = []
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        out.append(_face(e.Current()))
        e.Next()
    return out


def compound(shapes):
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def translated(shape, d, s):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(float(d[0]) * s, float(d[1]) * s, float(d[2]) * s))
    return shape.Moved(TopLoc_Location(t))


def outer_box(shape):
    """Conservative box (BRepBndLib.Add, enlarged by shape tolerances): contains the shape. Used for rejection."""
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return np.array([lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()], dtype=float)


def optimal_box(shape):
    """Tight box from the exact geometry (BRepBndLib.AddOptimal, no tolerance): for reporting sizes."""
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return np.array([lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()], dtype=float)


def box_gap(a, b):
    """Euclidean distance between two boxes [xlo, ylo, zlo, xhi, yhi, zhi] (0 when they touch or overlap)."""
    d = np.maximum(0.0, np.maximum(a[:3] - b[3:], b[:3] - a[3:]))
    return float(math.sqrt(float(np.dot(d, d))))


def boxes_overlap(a, b, pad=0.0):
    return bool(np.all(a[:3] - pad <= b[3:]) and np.all(b[:3] - pad <= a[3:]))


def volume_props(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    vol = float(p.Mass())
    cen = xyz(p.CentreOfMass()) if abs(vol) > 0 else None
    m = p.MatrixOfInertia()
    mat = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)], dtype=float)
    return vol, cen, mat


def volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return float(p.Mass())


def area(shape):
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, p)
    return float(p.Mass())


def area_and_centre(shape):
    """(area, centre of area) of a face or compound of faces; (None, None) on failure."""
    try:
        p = GProp_GProps()
        BRepGProp.SurfaceProperties_s(shape, p)
        a = float(p.Mass())
        return a, (xyz(p.CentreOfMass()) if a > 0 else None)
    except Exception:  # noqa: BLE001
        return None, None


def max_tolerance(shape):
    try:
        return float(ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1, TopAbs_SHAPE))
    except Exception:  # noqa: BLE001
        return None


def is_valid(shape):
    try:
        return bool(BRepCheck_Analyzer(shape, True).IsValid())
    except Exception:  # noqa: BLE001 - an analyser crash is reported as "not validated"
        return None


def free_edge_count(shape):
    try:
        fb = ShapeAnalysis_FreeBounds(shape, 1e-3, False, False)
        n = 0
        for comp in (fb.GetClosedWires(), fb.GetOpenWires()):
            e = TopExp_Explorer(comp, TopAbs_EDGE)
            while e.More():
                n += 1
                e.Next()
        return n
    except Exception:  # noqa: BLE001
        return None


def a_point(shape):
    """A point on the shape (a vertex, else a face's mid-parameter point)."""
    e = TopExp_Explorer(shape, TopAbs_VERTEX)
    if e.More():
        return BRep_Tool.Pnt_s(_vertex(e.Current()))
    for f in faces_of(shape):
        try:
            u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
            s = BRepAdaptor_Surface(f)
            return s.Value((u0 + u1) / 2, (v0 + v1) / 2)
        except Exception:  # noqa: BLE001
            continue
    return None


_CLASSIFIERS = {}


def _classifier(solid):
    """One BRepClass3d_SolidClassifier per solid object (its face search structure is built once)."""
    key = id(solid)
    hit = _CLASSIFIERS.get(key)
    if hit is None or hit[0] is not solid:
        if len(_CLASSIFIERS) > 4096:
            _CLASSIFIERS.clear()
        hit = _CLASSIFIERS[key] = (solid, BRepClass3d_SolidClassifier(solid))
    return hit[1]


_UNTRUSTED = {}


def distrust(solid):
    """Point classification of this solid (and of every moved copy of it) is not trusted: an open shell or a solid with
    non-positive volume (inside-out) makes BRepClass3d's answers meaningless, so classify() answers 'unknown' for it,
    and no proof, witness or containment decision is drawn from it."""
    _UNTRUSTED[partner_key(solid)] = solid


def reset_trust():
    _UNTRUSTED.clear()
    ALIGNED.clear()


def trusted(solid):
    return not _UNTRUSTED or partner_key(solid) not in _UNTRUSTED


def classify(solid, p, tol=1e-7):
    """'in' | 'out' | 'on' | 'unknown' for point p against a solid (exact classification); 'unknown' for a solid
    whose classification is not trusted (distrust)."""
    if not trusted(solid):
        return "unknown"
    try:
        q = p if isinstance(p, gp_Pnt) else gp_Pnt(*map(float, p))
        if solid.ShapeType() == TopAbs_SOLID:
            c = _classifier(solid)
            c.Perform(q, tol)
        else:
            c = BRepClass3d_SolidClassifier(solid, q, tol)
        st = c.State()
    except Exception:  # noqa: BLE001
        return "unknown"
    return {TopAbs_IN: "in", TopAbs_OUT: "out", TopAbs_ON: "on"}.get(st, "unknown")


# ------------------------------------------------------------------------------------------------ distance

class Dist:
    __slots__ = ("value", "p1", "p2", "supports")

    def __init__(self, value, p1, p2, supports):
        self.value, self.p1, self.p2, self.supports = value, p1, p2, supports


def local_center(a, b):
    """A whole-millimetre point near both shapes. Queries run with both shapes translated by minus this point: exact
    results do not change under a translation, but coordinates near the origin keep the kernel's absolute
    tolerances meaningful for assemblies placed far from the origin."""
    ba, bb = outer_box(a), outer_box(b)
    c = (np.minimum(ba[:3], bb[:3]) + np.maximum(ba[3:], bb[3:])) / 2.0
    return np.round(c, 0)


def _shift(shape, c, sign=-1.0):
    if not np.any(c):
        return shape
    return translated(shape, c, sign)


def distance(a, b, *, all_solutions=False, multithread=True, local=True, center=None):
    """Exact minimum distance between two shapes (boundaries, for face compounds), computed in a local frame. None if
    the query fails. supports: [(kind1, shape1, kind2, shape2, p1, p2)] for each solution (kind: vertex | edge |
    face); support sub-shapes are the translated copies (IsPartner with the originals), points are in the assembly
    frame."""
    try:
        c = (np.asarray(center, dtype=float) if center is not None else local_center(a, b)) if local else np.zeros(3)
        a2, b2 = _shift(a, c), _shift(b, c)
        d = BRepExtrema_DistShapeShape()
        d.SetFlag(Extrema_ExtFlag_MIN)
        d.SetMultiThread(bool(multithread))
        d.LoadS1(a2)
        d.LoadS2(b2)
        d.Perform()
        if not d.IsDone() or d.NbSolution() < 1:
            return None
        back = lambda p: tuple(float(x) for x in (np.array(xyz(p)) + c))  # noqa: E731
        sup = []
        n = d.NbSolution() if all_solutions else 1
        for i in range(1, n + 1):
            sup.append((_kind(d.SupportTypeShape1(i)), d.SupportOnShape1(i), _kind(d.SupportTypeShape2(i)),
                        d.SupportOnShape2(i), back(d.PointOnShape1(i)), back(d.PointOnShape2(i))))
        return Dist(float(d.Value()), back(d.PointOnShape1(1)), back(d.PointOnShape2(1)), sup)
    except Exception:  # noqa: BLE001 - reported as unresolved by the caller
        return None


def _kind(t):
    return "vertex" if t == BRepExtrema_IsVertex else "edge" if t == BRepExtrema_IsOnEdge else \
        "face" if t == BRepExtrema_IsInFace else "unknown"


# ------------------------------------------------------------------------------------------------ Booleans

def _boolean(cls, a, b):
    op = cls()
    la, lb = _ShapeList(), _ShapeList()
    la.Append(a)
    lb.Append(b)
    op.SetArguments(la)
    op.SetTools(lb)
    op.SetNonDestructive(True)      # never alter the input shapes' tolerances (determinism, A9)
    op.SetRunParallel(False)
    op.Build()
    if not op.IsDone():
        return None
    return op.Shape()


_ROT = None
STATS = {"verified": 0, "disagreements": 0, "resolved_by_third": 0, "unresolved": 0, "zero_contradicted": 0,
         "aligned_rechecks": 0, "aligned_accepted": 0}


def _rotation():
    global _ROT
    if _ROT is None:
        t = gp_Trsf()
        ax = unit((0.31, 0.62, 0.72))
        from OCP.gp import gp_Ax1
        t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*ax)), 0.37)
        _ROT = TopLoc_Location(t)
    return _ROT


def _common_volume_raw(a, b, frame):
    """Volume of a AND b computed in one of three ways: 'local' (Common, local frame), 'rotated' (Common, local
    frame turned by a fixed rotation), 'cut' (volume(a) - volume(a CUT b), local frame)."""
    c = local_center(a, b)
    a2, b2 = _shift(a, c), _shift(b, c)
    if frame == "rotated":
        R = _rotation()
        a2, b2 = a2.Moved(R), b2.Moved(R)
    if frame == "cut":
        s = _boolean(BRepAlgoAPI_Cut, a2, b2)
        return None if s is None else (abs(volume(a2)) - abs(volume(s))), None, c
    s = _boolean(BRepAlgoAPI_Common, a2, b2)
    if s is None:
        return None, None, c
    return abs(volume(s)), (s if frame == "local" else None), c


def _agree(v1, v2, scale):
    return abs(v1 - v2) <= max(1e-4 * max(abs(v1), abs(v2)), 1e-6 * scale, 2e-4)


def depth_inside(point, solid, min_depth=1e-5):
    """The exact depth of a point inside a solid (distance to its boundary faces) when the classifier puts it
    inside and the depth exceeds min_depth; else 0.0. A point on (or within 1e-5 mm of) a face never counts."""
    if classify(solid, point) != "in":
        return 0.0
    try:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        v = BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, point))).Vertex()
        d = distance(v, _boundary(solid), multithread=False)   # the boundary faces: a solid would answer 0 inside
        return d.value if (d is not None and d.value > min_depth) else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def points_inside(points, solid):
    """Sample points lying inside the solid, deeper than 1e-5 mm (exact classification and distance)."""
    return [q for q in points if depth_inside(q, solid) > 0.0]


_BOUNDARIES = {}


def _boundary(solid):
    """The solid's faces as a compound (cached per solid object)."""
    key = id(solid)
    hit = _BOUNDARIES.get(key)
    if hit is None or hit[0] is not solid:
        if len(_BOUNDARIES) > 2048:
            _BOUNDARIES.clear()
        hit = _BOUNDARIES[key] = (solid, compound(faces_of(solid)))
    return hit[1]


def cylinder_samples(origin, direction, radius, length, axial=9, radial=(0.0, 0.5, 0.8, 0.88, 0.94, 0.97),
                     angles=24):
    """Interior points of a cylinder on a regular grid (used only to contradict a zero Boolean, never to certify)."""
    d = unit(direction)
    e1, e2 = perp_frame(d)
    o = np.asarray(origin, dtype=float)
    out = []
    for i in range(axial):
        t = (i + 0.5) / axial * length
        for f in radial:
            if f == 0.0:
                out.append(o + t * d)
                continue
            for k in range(angles):
                a = 2 * math.pi * (k + 0.5 * (i % 2)) / angles
                out.append(o + t * d + f * radius * (math.cos(a) * e1 + math.sin(a) * e2))
    return out


def _axis_location(origin, zdir, xdir=None, spin=0.0):
    """The rigid motion taking model coordinates to a frame with its origin at `origin` and its z axis along zdir
    (x along xdir, or a fixed perpendicular, turned by `spin` radians about z)."""
    z = unit(zdir)
    x = np.asarray(xdir, dtype=float) if xdir is not None else perp_frame(z)[0]
    x = x - float(np.dot(x, z)) * z
    if float(np.linalg.norm(x)) < 1e-9:
        x = perp_frame(z)[0]
    x = unit(x)
    if spin:
        y = np.cross(z, x)
        x = unit(math.cos(spin) * x + math.sin(spin) * y)
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(gp_Pnt(*map(float, origin)), gp_Dir(*map(float, z)), gp_Dir(*map(float, x))))
    return TopLoc_Location(t)


def _common_at(a, b, loc):
    """(volume, shape in model coordinates) of a AND b, computed with both shapes moved by loc."""
    s = _boolean(BRepAlgoAPI_Common, a.Moved(loc), b.Moved(loc))
    if s is None:
        return None, None
    return abs(volume(s)), s.Moved(loc.Inverted())


def _within_both(shape, a, b, tol=1e-4):
    """Every vertex of a Boolean result lies in or on both arguments (within tol): a necessary condition for a
    correct common, used to reject a spurious result. False when a classification is unknown."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    e = TopExp_Explorer(shape, TopAbs_VERTEX)
    n = 0
    while e.More() and n < 400:
        p = BRep_Tool.Pnt_s(_vertex(e.Current()))
        for x in (a, b):
            if classify(x, p, tol) not in ("in", "on"):
                return False
        n += 1
        e.Next()
    return n > 0


ALIGNED_SPIN = 0.7
ALIGNED = []          # every accepted aligned-frame volume of the current scan (coverage.kernel_verification.aligned)


def common_decided(a, b, vol_tol, frame=None, label=None):
    """The common volume of a and b as AutoScan decides it. First common(verify=True): two general frames (a local
    frame and a rotated one, a Cut deciding a disagreement). A result above vol_tol stands. A result at or below vol_tol
    is rechecked, when `frame` = (origin, axis, xdir or None) names an axis of the geometry (a corridor's axis, the axis
    of a cylinder at the contact), in a frame aligned with that axis: OCCT was seen to return zero in general frames
    for overlaps it measures in aligned frames (a hole corridor against a misaligned plate in a rotated, far-from-origin
    file: 0.0 against 0.3375 mm^3 true 0.338, and 1.764 true 1.765). If the aligned frame also finds at most vol_tol,
    the result stands, confirmed. If it finds more, a second aligned frame (turned by ALIGNED_SPIN about the axis)
    decides: the aligned value is accepted when the two aligned values agree and every vertex of the result lies in or
    on both solids; otherwise the volume is withheld (unresolved, never read as zero).
    Returns (shape, volume, note): volume None = failed or withheld; note says how a recheck decided (or None)."""
    shp, vol = common(a, b, verify=True)
    if vol is None or vol > vol_tol or frame is None:
        return shp, vol, None
    origin, axis, xdir = frame
    STATS["aligned_rechecks"] = STATS.get("aligned_rechecks", 0) + 1
    try:
        v1, s1 = _common_at(a, b, _axis_location(origin, axis, xdir))
    except Exception:  # noqa: BLE001
        v1, s1 = None, None
    if v1 is None or v1 <= vol_tol:
        return shp, vol, None            # confirmed (or the recheck itself failed: two general frames agreed)
    scale = max(abs(volume(a)), 1.0)
    try:
        v2, _s2 = _common_at(a, b, _axis_location(origin, axis, xdir, spin=ALIGNED_SPIN))
    except Exception:  # noqa: BLE001
        v2 = None
    if v2 is not None and _agree(v1, v2, scale) and _within_both(s1, a, b):
        STATS["aligned_accepted"] = STATS.get("aligned_accepted", 0) + 1
        ALIGNED.append({"what": label, "volume_mm3": v1, "second_frame_mm3": v2, "general_frames_mm3": vol,
                        "frame_origin_mm": [float(x) for x in origin], "frame_axis": [float(x) for x in unit(axis)]})
        return s1, v1, (f"the common volume was measured in two frames aligned with the geometry's axis ({v1:.6g} and "
                         f"{v2:.6g} mm^3); the two general frames returned {vol:.3g} mm^3 (kernel failure), so the "
                         "aligned value is used")
    STATS["unresolved"] += 1
    return None, None, (f"the general frames returned {vol:.3g} mm^3 but a frame aligned with the geometry's axis "
                        f"returned {v1:.6g} mm^3" + (f" and a second one {v2:.6g} mm^3" if v2 is not None else "")
                        + ": the volume is withheld")


def common_checked(a, b, samples_in_a, depth_in_a, vol_tol, frame=None, label=None):
    """common_decided(a, b) whose small or zero result is also checked by exact points: samples_in_a are interior
    points of `a` whose exact depth in a is depth_in_a(q). A sample p classified strictly inside b, with depths dA and
    dB (to b's boundary faces), proves the ball of radius min(dA, dB) around p inside both solids, so a common volume of
    at least 4/3 pi min(dA, dB)^3. When that bound exceeds vol_tol, the result is a kernel failure: no alternative
    Boolean is trusted (a Cut gave 67.98 against a true 1.765 mm^3 in lane Q's case) and the overlap is reported as
    proven, its volume not measured. When a sample lies inside both but no ball proves more than vol_tol while the
    decided volume is zero, the zero is contradicted and the volume unknown: withheld (unresolved).
    Returns (shape, volume, proof, note); volume None with a proof = proven above the tolerance, not measured; volume
    None without a proof = failed or withheld."""
    shp, vol, note = common_decided(a, b, vol_tol, frame, label=label)
    if vol is None or vol > vol_tol:
        return shp, vol, None, note
    best, evidence = None, None
    for q in samples_in_a:
        da = depth_in_a(q)
        if da <= 1e-5:
            continue
        db = depth_inside(q, b)
        if db <= 0.0:
            continue
        r = min(da, db)
        if evidence is None:
            evidence = q
        if best is None or r > best[1]:
            best = (q, r)
    if best is not None and 4.0 / 3.0 * math.pi * best[1] ** 3 > vol_tol:
        STATS["zero_contradicted"] = STATS.get("zero_contradicted", 0) + 1
        q, r = best
        return None, None, {"point_mm": [float(x) for x in q], "ball_radius_mm": r,
                            "volume_lower_bound_mm3": 4.0 / 3.0 * math.pi * r ** 3,
                            "note": f"the Booleans reported {vol:.3g} mm^3, but a ball of radius {r:.4g} mm lies in "
                                    "both solids (exact classification and distances): the overlap is proven above "
                                    "the volume tolerance; its volume was not measured (kernel failure)"}, note
    if evidence is not None and vol <= 1e-9:
        STATS["unresolved"] += 1
        return None, None, None, (f"every Boolean returned zero, but the point {[round(float(x), 4) for x in evidence]}"
                                  " lies strictly inside both solids: the volume is withheld (unresolved)")
    return shp, vol, None, note


def common(a, b, verify=False):
    """(shape, volume) of a AND b, computed in a local frame, or (None, None) when the Boolean fails or, with
    verify=True, when independent recomputations disagree (never read as zero; SPEC A5). verify recomputes the
    volume with the shapes turned by a fixed rotation; on disagreement a third, Cut-based value decides by
    agreement with one of the two, else the result is withheld."""
    try:
        v1, s1, c = _common_volume_raw(a, b, "local")
        if v1 is None:
            return None, None
        if verify:
            scale = max(abs(volume(a)), 1.0)
            v2, _s, _c = _common_volume_raw(a, b, "rotated")
            STATS["verified"] += 1
            if v2 is None or not _agree(v1, v2, scale):
                STATS["disagreements"] += 1
                v3, _s3, _c3 = _common_volume_raw(a, b, "cut")
                if v3 is not None and _agree(v1, v3, scale):
                    STATS["resolved_by_third"] += 1
                elif v3 is not None and v2 is not None and _agree(v2, v3, scale):
                    STATS["resolved_by_third"] += 1
                    # the local-frame shape disagrees with two other computations: recompute it rotated and use
                    # the agreeing value; the shape (for locations) comes from the rotated frame turned back
                    c2 = local_center(a, b)
                    R = _rotation()
                    sr = _boolean(BRepAlgoAPI_Common, _shift(a, c2).Moved(R), _shift(b, c2).Moved(R))
                    if sr is None:
                        STATS["unresolved"] += 1
                        return None, None
                    s1 = sr.Moved(R.Inverted())
                    v1 = v2
                else:
                    STATS["unresolved"] += 1
                    return None, None
        return _shift(s1, c, +1.0), v1
    except Exception:  # noqa: BLE001
        return None, None


def cut(a, b):
    try:
        c = local_center(a, b)
        s = _boolean(BRepAlgoAPI_Cut, _shift(a, c), _shift(b, c))
        if s is None:
            return None, None
        return _shift(s, c, +1.0), abs(volume(s))
    except Exception:  # noqa: BLE001
        return None, None


def solids_of(shape):
    out = []
    if shape is None:
        return out
    e = TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


# ------------------------------------------------------------------------------------------------ extents

def _far_plane_face(center, n, off, size):
    n = unit(n)
    p = np.asarray(center, dtype=float) + off * n
    pln = gp_Pln(gp_Pnt(*p), gp_Dir(*n))
    return BRepBuilderAPI_MakeFace(pln, -size, size, -size, size).Face()


def extent(shape, n, box=None):
    """Exact (min, max) of p . n over the shape, from the distances to two planes beyond it (as the checker's
    engine.support does). None if a distance query fails."""
    n = unit(n)
    box = outer_box(shape) if box is None else box
    c = (box[:3] + box[3:]) / 2.0
    r = float(np.linalg.norm(box[3:] - box[:3])) / 2.0 + 1.0
    size = 4.0 * r + 10.0
    hi_face = _far_plane_face(c, n, r + 1.0, size)
    lo_face = _far_plane_face(c, n, -(r + 1.0), size)
    dh = distance(shape, hi_face, multithread=False)
    dl = distance(shape, lo_face, multithread=False)
    if dh is None or dl is None:
        return None
    c_n = float(np.dot(c, n))
    return (c_n - (r + 1.0) + dl.value, c_n + (r + 1.0) - dh.value)


def box_extent(box, n):
    """(min, max) of p . n over a box's corners: an outer bound of the shape's extent."""
    xs = (box[0], box[3])
    ys = (box[1], box[4])
    zs = (box[2], box[5])
    vals = [x * n[0] + y * n[1] + z * n[2] for x in xs for y in ys for z in zs]
    return min(vals), max(vals)


def perp_frame(d):
    d = unit(d)
    a = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = unit(np.cross(d, a))
    e2 = unit(np.cross(d, e1))
    return e1, e2


# ------------------------------------------------------------------------------------------------ primitives

def cylinder_solid(origin, direction, radius, length):
    ax = gp_Ax2(gp_Pnt(*map(float, origin)), gp_Dir(*map(float, unit(direction))))
    return BRepPrimAPI_MakeCylinder(ax, float(radius), float(length)).Shape()


def annulus_solid(origin, direction, r_in, r_out, length):
    outer = cylinder_solid(origin, direction, r_out, length)
    if r_in <= 0:
        return outer
    inner = cylinder_solid(np.asarray(origin) - 0.01 * unit(direction), direction, r_in, length + 0.02)
    s, _v = cut(outer, inner)
    return s


def slab_solid(n, lo, hi, center, half_size):
    """The slab lo <= p . n <= hi, clipped to a big box around center (an oriented box)."""
    n = unit(n)
    e1, e2 = perp_frame(n)
    c = np.asarray(center, dtype=float)
    base = c - float(np.dot(c, n)) * n + lo * n - half_size * e1 - half_size * e2
    ax = gp_Ax2(gp_Pnt(*base), gp_Dir(*n), gp_Dir(*e1))
    return BRepPrimAPI_MakeBox(ax, 2 * half_size, 2 * half_size, max(hi - lo, 1e-9)).Shape()


# ------------------------------------------------------------------------------------------------ faces

class FaceGeom:
    """Exact parameters of one face. kind: plane | cylinder | cone | sphere | torus | other (unsupported here)."""
    __slots__ = ("idx", "face", "kind", "surface", "n", "off", "o", "d", "r", "convex", "box", "area", "z0", "z1")

    def __init__(self, idx, face):
        self.idx, self.face = idx, face
        self.kind = self.surface = None
        self.n = self.off = self.o = self.d = self.r = self.convex = None
        self.box = self.area = None
        self.z0 = self.z1 = None


def face_geom(idx, f):
    g = FaceGeom(idx, f)
    try:
        s = BRepAdaptor_Surface(f, True)
        t = s.GetType()
        g.surface = SURFACE_NAME.get(t, "other")
        g.box = outer_box(f)
        if t == GeomAbs_Plane:
            pos = s.Plane().Position()
            n = np.cross(xyz(pos.XDirection()), xyz(pos.YDirection()))
            if f.Orientation() == TopAbs_REVERSED:
                n = -n
            g.kind, g.n = "plane", unit(n)
            g.off = float(np.dot(g.n, xyz(pos.Location())))
        elif t == GeomAbs_Cylinder:
            cy = s.Cylinder()
            pos = cy.Position()
            g.kind, g.r = "cylinder", float(cy.Radius())
            g.o, g.d = np.array(xyz(pos.Location())), unit(xyz(pos.Direction()))
            u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
            P, N = gp_Pnt(), gp_Vec()
            BRepGProp_Face(f).Normal((u0 + u1) / 2.0, (v0 + v1) / 2.0, P, N)
            p = np.array(xyz(P))
            w = p - g.o
            w = w - float(np.dot(w, g.d)) * g.d
            g.convex = bool(float(np.dot(w, xyz(N))) > 0.0)     # material inside: shank, pin, boss
            g.z0, g.z1 = sorted((float(v0), float(v1)))           # axial parameter range (v along the axis)
        else:
            g.kind = g.surface if g.surface in ANALYTIC else "other"
    except Exception:  # noqa: BLE001 - an unreadable face is "other", never dropped
        g.kind = g.kind or "other"
        g.surface = g.surface or "other"
    return g


def face_area(f):
    return area(f)


_IDENTITY = TopLoc_Location()


def partner_key(s):
    """Hash of the shape's TShape only (location and orientation stripped): equal for IsPartner shapes."""
    return hash(s.Located(_IDENTITY))


class FaceIndex:
    """Maps sub-shapes (faces, edges, vertices) of a solid back to its 1-based face indices, robust to the
    location of the queried copy (IsPartner: same TShape)."""

    def __init__(self, faces):
        self.faces = faces
        self._by_hash = {}
        for i, f in enumerate(faces, 1):
            self._by_hash.setdefault(partner_key(f), []).append((f, i))
        self._edge_faces = None
        self._vertex_faces = None

    def face_index(self, f):
        for g, i in self._by_hash.get(partner_key(f), []):
            if g.IsPartner(f):
                return i
        return None

    def _build_adjacency(self):
        self._edge_faces = {}
        self._vertex_faces = {}
        for i, f in enumerate(self.faces, 1):
            e = TopExp_Explorer(f, TopAbs_EDGE)
            while e.More():
                self._edge_faces.setdefault(partner_key(e.Current()), set()).add(i)
                e.Next()
            v = TopExp_Explorer(f, TopAbs_VERTEX)
            while v.More():
                self._vertex_faces.setdefault(partner_key(v.Current()), set()).add(i)
                v.Next()

    def faces_of_support(self, kind, sub):
        """Face indices touching a support sub-shape of a distance solution."""
        if sub is None:
            return []
        if kind == "face":
            i = self.face_index(sub)
            return [i] if i else []
        if self._edge_faces is None:
            self._build_adjacency()
        h = partner_key(sub)
        if kind == "edge":
            return sorted(self._edge_faces.get(h, ()))
        if kind == "vertex":
            return sorted(self._vertex_faces.get(h, ()))
        return []
