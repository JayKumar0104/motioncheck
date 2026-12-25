"""Direct OCCT helpers of make_enclosure.py: they read a STEP file back and measure it.

INDEPENDENT OF THE CHECKER: no MotionCheck module is imported (not even its STEP loader). STEP files are read here with
OCP's XCAF reader (labels -> names, component locations applied), and every value comes from plain OCP calls.

Conventions:
- Face indices are TopExp_Explorer(solid, FACE) order from 1, on the solids read back
  from the written STEP files.
- The hinge axis L is the line through AXIS_P along AXIS_A (declared: x 125, y -2, +Z; measured on every file by
  enclosure_measure.py). R(theta) turns a shape by theta degrees about L, right-hand rule about AXIS_A.
- rho(x) and z(x) are the distance to L and the coordinate along L; both are invariant under R(theta).

Nothing in this module certifies anything. Exact values are B-rep distances (BRepExtrema_DistShapeShape) and Booleans at
named poses; any scan over angles is a SAMPLE (information only) and is labelled so where it is used."""
import hashlib
import math

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex, BRepBuilderAPI_Transform
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDF import TDF_Label
from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec, gp_Pnt2d

# ---- declared test values (SPEC 8 demonstration; phases 6-9 values) ----
FLOOR = 0.2            # min_clearance_mm
BAND = 0.005           # band_mm
TARGET = FLOOR + BAND  # proof target (engine rule)
FAIL_BELOW = FLOOR - BAND
CONTACT_TOL = 1e-4
AXIS_P = (125.0, -2.0, 0.0)   # declared hinge axis point (make_enclosure.py AXIS_XY)
AXIS_A = (0.0, 0.0, 1.0)


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ---------------- STEP reading (XCAF, no MotionCheck code) ----------------
def _name(label):
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return attr.Get().ToExtString()
    return None


def read_step_solids(path):
    """[(name, solid in the assembly frame)] in file order: every leaf label of the free shapes, with the component
    locations composed. Names are the product labels (the leaf's own label name, else its referring component's)."""
    doc = TDocStd_Document(TCollection_ExtendedString("mc-example"))
    rd = STEPCAFControl_Reader()
    rd.SetNameMode(True)
    assert rd.ReadFile(path) == IFSelect_RetDone, path
    assert rd.Transfer(doc), path
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    free = TDF_LabelSequence()
    tool.GetFreeShapes(free)
    out = []

    def walk(label, loc, comp_name):
        if XCAFDoc_ShapeTool.IsAssembly_s(label):
            comps = TDF_LabelSequence()
            XCAFDoc_ShapeTool.GetComponents_s(label, comps, False)
            for i in range(1, comps.Length() + 1):
                c = comps.Value(i)
                ref = TDF_Label()
                XCAFDoc_ShapeTool.GetReferredShape_s(c, ref)
                walk(ref, loc.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(c)), _name(c))
            return
        shape = XCAFDoc_ShapeTool.GetShape_s(label)
        if not loc.IsIdentity():
            shape = shape.Moved(loc)
        e = TopExp_Explorer(shape, TopAbs_SOLID)
        sols = []
        while e.More():
            sols.append(TopoDS.Solid(e.Current()))
            e.Next()
        assert len(sols) == 1, (path, _name(label), len(sols))
        out.append((_name(label) or comp_name, sols[0]))

    for i in range(1, free.Length() + 1):
        walk(free.Value(i), TopLoc_Location(), None)
    return out


# ---------------- basic queries ----------------
def faces(shape):
    e, out = TopExp_Explorer(shape, TopAbs_FACE), []
    while e.More():
        out.append(TopoDS.Face(e.Current()))
        e.Next()
    return out


def volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return abs(p.Mass())


def area(shape):
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, p)
    return abs(p.Mass())


def tight_box(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def compound(shapes):
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def vertex(p):
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()


def face_info(f):
    """surface type and its analytic parameters"""
    s = BRepAdaptor_Surface(f, True)
    t = s.GetType()
    if t == GeomAbs_Plane:
        pl = s.Plane()
        n = pl.Axis().Direction()
        if f.Orientation() == 1:   # TopAbs_REVERSED: outward normal flips
            n = n.Reversed()
        o = pl.Location()
        return {"type": "plane", "normal": (n.X(), n.Y(), n.Z()), "offset": n.X() * o.X() + n.Y() * o.Y() + n.Z() * o.Z()}
    if t == GeomAbs_Cylinder:
        c = s.Cylinder()
        ax = c.Axis()
        p, d = ax.Location(), ax.Direction()
        # convex (material inside the cylinder) when the face is FORWARD on a direct cylinder
        direct = c.Position().Direct()
        forward = f.Orientation() == 0
        return {"type": "cylinder", "radius": c.Radius(), "axis_point": (p.X(), p.Y(), p.Z()),
                "axis_dir": (d.X(), d.Y(), d.Z()), "convex": forward == direct,
                "u_range_deg": (math.degrees(s.FirstUParameter()), math.degrees(s.LastUParameter())),
                "v_range": (s.FirstVParameter(), s.LastVParameter())}
    return {"type": str(t)}


# ---------------- distances and Booleans ----------------
def dist(a, b):
    d = BRepExtrema_DistShapeShape(a, b)
    d.Perform()
    assert d.IsDone()
    return d.Value()


def dist_detail(a, b):
    """(value, [(point on a, point on b)])"""
    d = BRepExtrema_DistShapeShape(a, b)
    d.Perform()
    assert d.IsDone()
    sols = []
    for i in range(1, d.NbSolution() + 1):
        p, q = d.PointOnShape1(i), d.PointOnShape2(i)
        sols.append(((p.X(), p.Y(), p.Z()), (q.X(), q.Y(), q.Z())))
    return d.Value(), sols


def on_face(f, p, tol=1e-6):
    """True when point p lies on face f within tol (projection + classifier)"""
    v = vertex(p)
    d = BRepExtrema_DistShapeShape(v, f)
    d.Perform()
    return d.IsDone() and d.Value() <= tol


def common(a, b):
    o = BRepAlgoAPI_Common(a, b)
    o.Build()
    if not o.IsDone():
        return None
    return o.Shape()


def common_volume(a, b):
    s = common(a, b)
    return None if s is None else volume(s)


def common_area(fa, fb):
    s = common(fa, fb)
    return None if s is None else area(s)


# ---------------- rotation about the hinge axis ----------------
def rot_trsf(theta_deg, p=AXIS_P, a=AXIS_A):
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*p), gp_Dir(*a)), math.radians(theta_deg))
    return t


def rotated(shape, theta_deg, p=AXIS_P, a=AXIS_A):
    if theta_deg == 0:
        return shape
    return BRepBuilderAPI_Transform(shape, rot_trsf(theta_deg, p, a), True).Shape()


def rho_z(x, p=AXIS_P, a=AXIS_A):
    v = [x[i] - p[i] for i in range(3)]
    z = sum(v[i] * a[i] for i in range(3))
    r = [v[i] - z * a[i] for i in range(3)]
    return math.sqrt(sum(c * c for c in r)), z


def polar_deg(x, p=AXIS_P):
    """angle about L (+Z) from +X toward +Y, degrees in [0, 360)"""
    return math.degrees(math.atan2(x[1] - p[1], x[0] - p[0])) % 360.0


def line_line_distance(p1, d1, p2, d2):
    """distance between two lines (parallel-safe)"""
    w = [p2[i] - p1[i] for i in range(3)]
    c = [d1[1] * d2[2] - d1[2] * d2[1], d1[2] * d2[0] - d1[0] * d2[2], d1[0] * d2[1] - d1[1] * d2[0]]
    nc = math.sqrt(sum(x * x for x in c))
    if nc < 1e-12:   # parallel: distance from p2 to line 1
        n1 = math.sqrt(sum(x * x for x in d1))
        u = [x / n1 for x in d1]
        t = sum(w[i] * u[i] for i in range(3))
        return math.sqrt(max(0.0, sum(x * x for x in w) - t * t))
    return abs(sum(w[i] * c[i] for i in range(3))) / nc


def cross_norm(a, b):
    c = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    return math.sqrt(sum(x * x for x in c))


# ---------------- the tool envelope (phase5/SPEC.md 2.3, 2.5) ----------------
def driver_envelope(tip, direction, diameter, length):
    """cylinder of the given diameter whose tip (centre of one end face) is at `tip`, extending `length` behind it,
    opposite to the approach direction"""
    d = direction
    base = tuple(tip[i] - length * d[i] for i in range(3))
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*base), gp_Dir(*d)), diameter / 2.0, length).Shape()


def swept_driver(target, direction, diameter, length, s_from, s_to):
    """the exact union of the envelope over the stroke s in [s_from, s_to] (a translation along its own axis): one
    cylinder from (tip at s_from) - length to (tip at s_to)"""
    tip0 = tuple(target[i] + s_from * direction[i] for i in range(3))
    return driver_envelope(tuple(target[i] + s_to * direction[i] for i in range(3)), direction, diameter,
                           length + (s_to - s_from)), tip0
