"""OpenCASCADE (OCP) helpers: exact B-rep construction, transforms, distances, Boolean volumes and STEP reading.

Every number that decides a verdict comes from B-rep queries here: BRepExtrema distances, held against a proof (``mcecad.proof``), Boolean
common volumes and point classification, which are the kernel's alone. Tessellation is used only for display output (``mcecad.scene``).
"""
from __future__ import annotations

import gzip
import hashlib
import math
import os
import re
import tempfile
from dataclasses import dataclass, field

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Section
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (BRepBuilderAPI_GTransform, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire,
                                BRepBuilderAPI_Transform)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.Bnd import Bnd_Box
from OCP.GC import GC_MakeArcOfCircle
from OCP.GProp import GProp_GProps
from OCP.Geom import Geom_BezierCurve
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPControl import STEPControl_Reader
from OCP.ShapeFix import ShapeFix_Shape
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDF import TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_REVERSED, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Builder, TopoDS_Compound, TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.collections import Sequence_TDF_Label
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_GTrsf, gp_Mat, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec, gp_XYZ

from . import proof

try:
    from OCP.collections import Array1_gp_Pnt
except ImportError:          # pragma: no cover
    Array1_gp_Pnt = None

VOLUME_EPS = 1e-3            # mm^3: a common volume above this is an overlap (MotionCheck's threshold)


class KernelError(RuntimeError):
    """An OCCT query or construction failed; never resolved in favour of PASS."""


# ---------------------------------------------------------------------------------------------------------------- frames
def mat_identity():
    return np.eye(4)


def mat_translate(v):
    m = np.eye(4)
    m[:3, 3] = v
    return m


def mat_rot_axis(axis, deg):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    x, y, z = a
    R = np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                  [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                  [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])
    m = np.eye(4)
    m[:3, :3] = R
    return m


def mat_scale(s):
    m = np.eye(4)
    m[0, 0], m[1, 1], m[2, 2] = s
    return m


def is_rigid(M, tol=1e-6):
    R = np.asarray(M)[:3, :3]
    return np.allclose(R.T @ R, np.eye(3), atol=tol) and abs(np.linalg.det(R) - 1) < tol


def trsf(M) -> gp_Trsf:
    M = np.asarray(M, float)
    t = gp_Trsf()
    t.SetValues(M[0, 0], M[0, 1], M[0, 2], M[0, 3], M[1, 0], M[1, 1], M[1, 2], M[1, 3], M[2, 0], M[2, 1], M[2, 2], M[2, 3])
    return t


def apply(M, p):
    v = np.asarray(M) @ np.array([p[0], p[1], p[2], 1.0])
    return (float(v[0]), float(v[1]), float(v[2]))


def apply_dir(M, d):
    v = np.asarray(M)[:3, :3] @ np.asarray(d, float)
    return tuple(float(x) for x in v / np.linalg.norm(v))


def moved(shape, M):
    """A rigid transform as a location (shares the geometry); non-rigid matrices are applied as geometry."""
    if is_rigid(M, 1e-9):
        return shape.Moved(TopLoc_Location(trsf(M)))
    M = np.asarray(M, float)
    gt = gp_GTrsf()
    gt.SetVectorialPart(gp_Mat(*[float(M[i, j]) for i in range(3) for j in range(3)]))
    gt.SetTranslationPart(gp_XYZ(float(M[0, 3]), float(M[1, 3]), float(M[2, 3])))
    b = BRepBuilderAPI_GTransform(shape, gt, True)
    if not b.IsDone():
        raise KernelError("non-rigid transform failed")
    return b.Shape()


# ------------------------------------------------------------------------------------------------------------- queries
def bbox(shape, gap=0.0):
    """Enclosing axis-aligned box from exact geometry (no triangulation); (xmin, ymin, zmin, xmax, ymax, zmax)."""
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b, False)
    if b.IsVoid():
        raise KernelError("empty shape has no bounding box")
    proof.hold(shape, b)
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X() - gap, lo.Y() - gap, lo.Z() - gap, hi.X() + gap, hi.Y() + gap, hi.Z() + gap)


def bbox_tight(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    if b.IsVoid():
        raise KernelError("empty shape has no bounding box")
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def box_distance(a, b) -> float:
    dx = max(0.0, a[0] - b[3], b[0] - a[3])
    dy = max(0.0, a[1] - b[4], b[1] - a[4])
    dz = max(0.0, a[2] - b[5], b[2] - a[5])
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def box_union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), min(b[2] for b in boxes),
            max(b[3] for b in boxes), max(b[4] for b in boxes), max(b[5] for b in boxes))


def box_translate(b, v):
    return (b[0] + v[0], b[1] + v[1], b[2] + v[2], b[3] + v[0], b[4] + v[1], b[5] + v[2])


def volume(shape) -> float:
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return abs(p.Mass())


def centroid(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    c = p.CentreOfMass()
    return (c.X(), c.Y(), c.Z())


def area(shape) -> float:
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, p)
    return p.Mass()


_FACE_BOXES: dict = {}


def face_boxes(shape):
    """Array (n, 6) of the bounding boxes of a shape's faces (cached per shape)."""
    key = id(shape)
    hit = _FACE_BOXES.get(key)
    if hit is not None and hit[0] is shape:
        return hit[1]
    rows = []
    for f in faces(shape):
        try:
            rows.append(bbox(f))
        except KernelError:
            continue
    arr = np.array(rows) if rows else np.zeros((0, 6))
    _FACE_BOXES[key] = (shape, arr)          # the reference keeps id(shape) from being reused
    return arr


def lower_bound(box, shape, solid=None, probe=None):
    """A rigorous lower bound on the distance from anything inside ``box`` to ``shape``: the smallest distance from the
    box to any face box. Returns 0 when ``probe`` (a point of the other body) lies inside the solid."""
    fb = face_boxes(shape)
    if len(fb) == 0:
        return 0.0
    lo = np.array(box[:3])
    hi = np.array(box[3:])
    d = np.maximum(0.0, np.maximum(fb[:, :3] - hi, lo - fb[:, 3:]))
    lb = float(np.sqrt((d ** 2).sum(1)).min())
    if lb > 0 and solid is not None and probe is not None and classify(solid, probe) == "in":
        return 0.0
    return lb


@dataclass
class Dist:
    value: float                       # the distance of p1 and p2
    p1: tuple
    p2: tuple
    inner: bool = False
    least: float | None = None         # no two points are closer than this; None: nothing is proven, and `why` says why
    why: str = "not asked"
    real: bool = True                  # do p1 and p2 lie on the two shapes? (the kernel's false zeros have points that do not)


def distance(s1, s2, prove=True) -> Dist:
    """The distance of two shapes, and what is proven of it. `prove` False: the kernel's answer alone, for a point on a face or a first look."""
    d = BRepExtrema_DistShapeShape()
    d.SetMultiThread(True)
    d.LoadS1(s1)
    d.LoadS2(s2)
    d.Perform()
    if prove:
        out = proof.measured(Dist, d, s1, s2)
        if out is None:
            raise KernelError("BRepExtrema distance failed")
        return out
    if not d.IsDone() or d.NbSolution() < 1:
        raise KernelError("BRepExtrema distance failed")
    a, b = d.PointOnShape1(1), d.PointOnShape2(1)
    return Dist(float(d.Value()), (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z()), bool(d.InnerSolution()))


def common_volume(s1, s2) -> tuple:
    """(volume, common shape) of the Boolean intersection; KernelError if the Boolean fails."""
    op = BRepAlgoAPI_Common(s1, s2)
    if not op.IsDone():
        raise KernelError("Boolean common failed")
    sh = op.Shape()
    try:
        v = volume(sh)
    except Exception as e:            # pragma: no cover
        raise KernelError(f"volume of a Boolean result failed: {e}") from e
    return v, sh


def crop(shape, box_):
    """The part of a shape inside an axis-aligned box (exact Boolean), or None when nothing is inside."""
    if box_distance(bbox(shape), box_) > 0:
        return None
    try:
        vol, sh = common_volume(shape, box(box_[:3], box_[3:]))
    except KernelError:
        return shape
    if vol <= 1e-12 and not faces(sh):
        return None
    return sh


def cut(s1, s2):
    op = BRepAlgoAPI_Cut(s1, s2)
    if not op.IsDone():
        raise KernelError("Boolean cut failed")
    return op.Shape()


def classify(solid, p, tol=1e-6) -> str:
    c = BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), tol)
    st = c.State()
    return "in" if st == TopAbs_IN else "on" if st == TopAbs_ON else "out"


def valid(shape) -> bool:
    return BRepCheck_Analyzer(shape).IsValid()


def solids(shape) -> list:
    out = []
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(TopoDS.Solid(ex.Current()))
        ex.Next()
    return out


def faces(shape) -> list:
    out = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(TopoDS.Face(ex.Current()))
        ex.Next()
    return out


def edges(shape) -> list:
    out = []
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        out.append(TopoDS.Edge(ex.Current()))
        ex.Next()
    return out


def compound(shapes):
    c = TopoDS_Compound()
    bld = TopoDS_Builder()
    bld.MakeCompound(c)
    for s in shapes:
        bld.Add(c, s)
    return c


# -------------------------------------------------------------------------------------------------------- construction
def _p(x, y, z=0.0):
    return gp_Pnt(float(x), float(y), float(z))


def wire_from_loop(loop, z=0.0):
    """Exact wire from a geom2d.Loop at height z (arcs as circular arcs, Beziers as Bezier curves)."""
    prims = loop.prims
    if len(prims) == 1 and prims[0].kind == "circle":
        c, r = prims[0].pts[0], prims[0].pts[1][0]
        e = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(_p(c[0], c[1], z), gp_Dir(0, 0, 1)), r)).Edge()
        return BRepBuilderAPI_MakeWire(e).Wire()
    n = len(prims)
    nodes = []
    for i in range(n):
        a, b = prims[i - 1].end, prims[i].start
        nodes.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    verts = [BRepBuilderAPI_MakeVertex(_p(x, y, z)).Vertex() for x, y in nodes]
    w = BRepBuilderAPI_MakeWire()
    for i, pr in enumerate(prims):
        s, e = nodes[i], nodes[(i + 1) % n]
        v1, v2 = verts[i], verts[(i + 1) % n]
        if pr.kind == "seg":
            me = BRepBuilderAPI_MakeEdge(v1, v2)
        elif pr.kind == "arc":
            m = pr.pts[1]
            crv = GC_MakeArcOfCircle(_p(s[0], s[1], z), _p(m[0], m[1], z), _p(e[0], e[1], z))
            if not crv.IsDone():
                me = BRepBuilderAPI_MakeEdge(v1, v2)
            else:
                me = BRepBuilderAPI_MakeEdge(crv.Value(), v1, v2)
        elif pr.kind == "bezier":
            arr = Array1_gp_Pnt(1, 4)
            pts = [s] + list(pr.pts[1:3]) + [e]
            for k, q in enumerate(pts, 1):
                arr.SetValue(k, _p(q[0], q[1], z))
            me = BRepBuilderAPI_MakeEdge(Geom_BezierCurve(arr), v1, v2)
        else:
            raise KernelError(f"cannot build an edge of kind {pr.kind}")
        if not me.IsDone():
            raise KernelError(f"edge construction failed ({pr.src})")
        w.Add(me.Edge())
        if not w.IsDone():
            raise KernelError(f"wire construction failed at {pr.src}")
    return w.Wire()


def prim_wire(prim, z=0.0):
    """A wire of one open (or full-circle) primitive at height z."""
    if prim.kind == "circle":
        c, r = prim.pts[0], prim.pts[1][0]
        return circle_wire(c[0], c[1], r, z)
    s, e = prim.start, prim.end
    if prim.kind == "seg":
        me = BRepBuilderAPI_MakeEdge(_p(s[0], s[1], z), _p(e[0], e[1], z))
    elif prim.kind == "arc":
        m = prim.pts[1]
        crv = GC_MakeArcOfCircle(_p(s[0], s[1], z), _p(m[0], m[1], z), _p(e[0], e[1], z))
        me = BRepBuilderAPI_MakeEdge(crv.Value()) if crv.IsDone() else BRepBuilderAPI_MakeEdge(_p(s[0], s[1], z), _p(e[0], e[1], z))
    else:
        arr = Array1_gp_Pnt(1, 4)
        for k, q in enumerate(prim.pts, 1):
            arr.SetValue(k, _p(q[0], q[1], z))
        me = BRepBuilderAPI_MakeEdge(Geom_BezierCurve(arr))
    if not me.IsDone():
        raise KernelError(f"edge construction failed ({prim.src})")
    return BRepBuilderAPI_MakeWire(me.Edge()).Wire()


def vertex(p):
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*[float(v) for v in p])).Vertex()


def flat(face):
    """Is it a flat face with straight edges alone?"""
    if BRepAdaptor_Surface(face, False).GetType() != GeomAbs_Plane:
        return False
    return all(not BRep_Tool.Degenerated_s(e) and BRepAdaptor_Curve(e).GetType() == GeomAbs_Line for e in edges(face))


def circle_wire(cx, cy, r, z=0.0):
    e = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(_p(cx, cy, z), gp_Dir(0, 0, 1)), r)).Edge()
    return BRepBuilderAPI_MakeWire(e).Wire()


def slot_loop(cx, cy, d, length, angle_deg):
    """A stadium (oblong hole) as a geom2d.Loop."""
    from . import geom2d as g
    r = d / 2
    h = max(0.0, (length - d) / 2)
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)
    vx, vy = -uy, ux

    def P(s, t):
        return (cx + s * ux + t * vx, cy + s * uy + t * vy)
    return g.Loop([g.Prim("seg", (P(-h, -r), P(h, -r))), g.Prim("arc", (P(h, -r), P(h + r, 0), P(h, r))),
                   g.Prim("seg", (P(h, r), P(-h, r))), g.Prim("arc", (P(-h, r), P(-h - r, 0), P(-h, -r)))])


def planar_face(outer_wire, inner_wires=()):
    mf = BRepBuilderAPI_MakeFace(outer_wire, True)
    if not mf.IsDone():
        raise KernelError("planar face construction failed")
    for w in inner_wires:
        mf.Add(TopoDS.Wire(w))
    face = mf.Face()
    fix = ShapeFix_Shape(face)
    fix.Perform()
    return fix.Shape()


def prism(face, vec):
    mp = BRepPrimAPI_MakePrism(face, gp_Vec(*vec))
    if not mp.IsDone():
        raise KernelError("prism construction failed")
    return mp.Shape()


def box(lo, hi):
    lo = [float(v) for v in lo]
    hi = [float(v) for v in hi]
    if any(h - l <= 1e-9 for l, h in zip(lo, hi)):
        raise KernelError(f"degenerate box {lo} {hi}")
    return BRepPrimAPI_MakeBox(gp_Pnt(*lo), gp_Pnt(*hi)).Shape()


def cylinder(base, axis, radius, height):
    ax = gp_Ax2(gp_Pnt(*[float(v) for v in base]), gp_Dir(*[float(v) for v in axis]))
    return BRepPrimAPI_MakeCylinder(ax, float(radius), float(height)).Shape()


def polygon_prism(poly, z0, z1):
    """A vertical prism over a 2D polygon (list of (x, y)), from z0 to z1, in the frame it is given in."""
    mp = BRepBuilderAPI_MakePolygon()
    for x, y in poly:
        mp.Add(_p(x, y, z0))
    mp.Close()
    face = BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()
    return prism(face, (0, 0, z1 - z0))


def plane_section(shape, origin, normal):
    op = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), False)
    op.ComputePCurveOn1(True)
    op.Approximation(False)
    op.Build()
    if not op.IsDone():
        raise KernelError("plane section failed")
    return op.Shape()


# ------------------------------------------------------------------------------------------------------------- features
@dataclass
class CylFeature:
    """A cylindrical face: axis point and direction, radius, axial extent, convex (a boss or shank) or concave (a hole)."""
    point: tuple
    axis: tuple
    radius: float
    t0: float
    t1: float
    convex: bool
    angle_deg: float          # angular extent of the face around its axis
    owner: str = ""


def cylinders(shape, owner="", min_r=0.3, max_r=15.0) -> list:
    out = []
    for f in faces(shape):
        s = BRepAdaptor_Surface(f, True)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        r = cyl.Radius()
        if not (min_r <= r <= max_r):
            continue
        ax = cyl.Axis()
        loc, d = ax.Location(), ax.Direction()
        p0 = np.array([loc.X(), loc.Y(), loc.Z()])
        dv = np.array([d.X(), d.Y(), d.Z()])
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        # axial extent from the face's bounding box corners projected on the axis (robust for trimmed faces)
        bb = bbox(f)
        corners = np.array([[bb[i], bb[j], bb[k]] for i in (0, 3) for j in (1, 4) for k in (2, 5)])
        ts = (corners - p0) @ dv
        # the box projection over-estimates the extent for tilted axes; use the V parameters when finite
        if math.isfinite(v0) and math.isfinite(v1) and abs(v1 - v0) < 1e5:
            t0, t1 = sorted((v0, v1))
        else:
            t0, t1 = float(ts.min()), float(ts.max())
        convex = f.Orientation() != TopAbs_REVERSED
        if not cyl.Direct():
            convex = not convex
        out.append(CylFeature(tuple(p0), tuple(dv), r, t0, t1, convex, math.degrees(abs(u1 - u0)), owner))
    return out


def planar_faces(shape):
    """(face, point, outward normal, area) of every planar face."""
    out = []
    for f in faces(shape):
        s = BRepAdaptor_Surface(f, True)
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        n = pl.Axis().Direction()
        nv = np.array([n.X(), n.Y(), n.Z()])
        if f.Orientation() == TopAbs_REVERSED:
            nv = -nv
        if not pl.Direct():
            nv = -nv
        c = pl.Location()
        out.append((f, (c.X(), c.Y(), c.Z()), tuple(nv), area(f)))
    return out


def circle_edges(shape):
    """(centre, normal, radius) of every circular edge."""
    out = []
    for e in edges(shape):
        c = BRepAdaptor_Curve(e)
        if c.GetType() != GeomAbs_Circle:
            continue
        ci = c.Circle()
        p, d = ci.Location(), ci.Axis().Direction()
        out.append(((p.X(), p.Y(), p.Z()), (d.X(), d.Y(), d.Z()), ci.Radius()))
    return out


# ------------------------------------------------------------------------------------------------------------ STEP I/O
LENGTH_UNITS = [
    (re.compile(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.\s*\)"), "mm", 1.0),
    (re.compile(r"SI_UNIT\s*\(\s*\.CENTI\.\s*,\s*\.METRE\.\s*\)"), "cm", 10.0),
    (re.compile(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.\s*\)"), "m", 1000.0),
    (re.compile(r"SI_UNIT\s*\(\s*\.MICRO\.\s*,\s*\.METRE\.\s*\)"), "um", 0.001),
    (re.compile(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", re.I), "inch", 25.4),
    (re.compile(r"CONVERSION_BASED_UNIT\s*\(\s*'FOOT'", re.I), "foot", 304.8),
]


def step_header(path) -> dict:
    """Declared length units, schema and originating system, read from the STEP text (no geometry)."""
    with open(path, "rb") as fh:
        head = fh.read(8192).decode("latin-1", "replace")
        fh.seek(0)
        text = fh.read().decode("latin-1", "replace")
    units = []
    for rx, name, f in LENGTH_UNITS:
        if rx.search(text):
            units.append({"unit": name, "to_mm": f})
    schema = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']*)'", head)
    fname = re.search(r"FILE_NAME\s*\((.*?)\);", head, re.S)
    system = ""
    if fname:
        parts = re.findall(r"'([^']*)'", fname.group(1))
        system = " | ".join(p for p in parts[-3:] if p)
    return {"declared_length_units": units, "schema": schema.group(1) if schema else "", "originating_system": system}


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class StepSolid:
    path: str                 # name path, e.g. "assembly/base" or "assembly/carrier/R1#2"
    shape: TopoDS_Shape       # located in the file frame (mm)
    file_index: int
    kind: str = "solid"       # solid | shell (open body)
    bbox: tuple = ()
    volume: float = 0.0
    role: str = ""
    role_basis: str = ""
    index: int = 0

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]


@dataclass
class StepFile:
    path: str
    sha256: str
    header: dict
    solids: list = field(default_factory=list)
    load_seconds: float = 0.0


def _label_name(lab):
    a = TDataStd_Name()
    if lab.FindAttribute(TDataStd_Name.GetID_s(), a):
        return a.Get().ToExtString()
    return ""


def load_step(path, file_index=0) -> StepFile:
    import time
    t0 = time.time()
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    r.SetColorMode(False)
    r.SetLayerMode(False)
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise KernelError(f"STEP read failed: {path}")
    r.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = Sequence_TDF_Label()
    st.GetFreeShapes(roots)
    sf = StepFile(str(path), file_sha256(path), step_header(path))
    seen = {}

    def walk(lab, loc, trail):
        nm = _label_name(lab)
        target = lab
        if st.IsReference_s(lab):
            ref = TDF_Label()
            st.GetReferredShape_s(lab, ref)
            loc = loc.Multiplied(st.GetLocation_s(lab))
            nm = nm or _label_name(ref)
            target = ref
        nm = (nm or "unnamed").replace("/", "_")
        tr = trail + [nm]
        if st.IsAssembly_s(target):
            ch = Sequence_TDF_Label()
            st.GetComponents_s(target, ch)
            for i in range(1, ch.Length() + 1):
                walk(ch.Value(i), loc, tr)
            return
        shp = st.GetShape_s(target).Moved(loc)
        sols = solids(shp)
        base = "/".join(tr)
        if sols:
            for k, s in enumerate(sols):
                p = base if len(sols) == 1 else f"{base}#{k + 1}"
                _add(p, s, "solid")
        else:
            ex = TopExp_Explorer(shp, TopAbs_SHELL)
            k = 0
            while ex.More():
                k += 1
                _add(f"{base}#shell{k}", ex.Current(), "shell")
                ex.Next()

    def _add(p, s, kind):
        if p in seen:
            seen[p] += 1
            p = f"{p}[{seen[p]}]"
        else:
            seen[p] = 1
        try:
            bb = bbox(s)
        except KernelError:
            return
        sf.solids.append(StepSolid(p, s, file_index, kind, bb, volume(s) if kind == "solid" else 0.0,
                                   index=len(sf.solids)))

    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), TopLoc_Location(), [])
    sf.load_seconds = round(time.time() - t0, 3)
    return sf


_MODEL_CACHE: dict = {}


def load_model_shape(path):
    """A component model file (STEP, STEPZ/gzip, IGES) as one shape in its own frame (mm). Cached per path and mtime."""
    key = (path, os.path.getmtime(path))
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    low = path.lower()
    src = path
    tmp = None
    if low.endswith((".stpz", ".step.gz", ".stp.gz")):
        with gzip.open(path, "rb") as fh:
            data = fh.read()
        tmp = tempfile.NamedTemporaryFile(suffix=".step", delete=False)
        tmp.write(data)
        tmp.close()
        src = tmp.name
    try:
        if low.endswith((".igs", ".iges")):
            from OCP.IGESControl import IGESControl_Reader
            rd = IGESControl_Reader()
        else:
            rd = STEPControl_Reader()
        if rd.ReadFile(src) != IFSelect_RetDone:
            raise KernelError(f"model read failed: {path}")
        rd.TransferRoots()
        shp = rd.OneShape()
    finally:
        if tmp is not None:
            os.unlink(tmp.name)
    _MODEL_CACHE[key] = shp
    return shp
