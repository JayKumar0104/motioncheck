"""Deterministic B-rep feature recognition for the Workbench (phase12/SPEC.md section 4, lane C).

    recognize(model_id, *, budget_s=120.0) -> dict    the "workbench.features" report of a loaded model
    suggest(report) -> list[dict]                      suggested-check drafts from such a report (pure: no geometry)

Inferred geometry is never engineering intent: every feature carries a confidence class ("definite" when every
geometric criterion below holds exactly, "probable" when one holds only within a looser tolerance or a secondary cue is
missing, "ambiguous" when another reading is as likely) and human-readable reasons. Suggestions are drafts the user must
confirm; every engineering floor, band or range in them is null.

Method (exact B-rep only; the display mesh is never read):
- every face of every solid is classified from BRepAdaptor_Surface (plane, cylinder, cone, sphere, torus); any other
  surface (bspline, bezier, revolution, extrusion, offset, other) is listed in `unsupported`, never guessed;
- cylinders and cones carry their exact axis, radius / half-angle, parameter bounds (BRepTools.UVBounds) and their side
  of material (BRepGProp_Face normal against the radial direction, as motioncheck.swing._cyl_info does): concave =
  material outside (a hole), convex = material inside (a pin, a shank, a boss);
- faces on one axis line (1e-3 mm, 1e-6 rad) and one radius (1e-4 mm) are merged; their angular intervals, put in one
  frame, must cover the full turn for a round bore (several partial faces covering it = a split bore); contiguous
  coaxial concave cylinders and cones of one solid form one hole;
- through / blind: the axis point just beyond each end is classified against the solid (BRepClass3d_SolidClassifier):
  outside = open end; a drill point is a concave cone reaching the axis; a flat bottom is a plane normal to the axis;
  entry / exit faces come from the B-rep edge adjacency of the bore's end edges;
- planar contacts: anti-parallel planar faces of two solids at gap <= 1e-3 mm whose exact common area
  (BRepAlgoAPI_Common of the two faces, brought into one plane) is positive; guide faces are the same within 0.6 mm;
- screws, hole groups, PCB patterns, hinges and slides are combinations of the above (see each function).

Face indices are 1-based TopExp_Explorer(leaf.shape, TopAbs_FACE) order (geometry._faces), solid keys "@slot:path" and
selectors as ModelInfo gives them. Coordinates are mm in the assembly frame at the CAD pose. All OCCT work holds
geometry.LOCK, taken per solid or per solid pair so the server stays responsive.
"""
from __future__ import annotations

import collections
import copy
import math
import time

import numpy as np

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepTools import BRepTools
from OCP.GCPnts import GCPnts_AbscissaPoint
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_OUT, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Pnt2d, gp_Trsf, gp_Vec

from . import geometry as G

_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face

LABEL = "inferred geometry, not engineering intent"
METHOD = ("exact B-rep: BRepAdaptor surface parameters, UV bounds, face orientation, edge adjacency, "
          "BRepClass3d point classification, BRepAlgoAPI_Common contact areas; display mesh not used")

# ---- tolerances (mm, rad) -------------------------------------------------------------------------------------
TOL_LINE_MM = 1e-3          # two axes are one line: distance between them
TOL_LINE_RAD = 1e-6         # and angle
TOL_PAR_RAD = 1e-4          # "parallel" for loose matches (screw in a clearance hole, PCB mounts)
TOL_R_MM = 1e-4             # one radius (split bore halves)
TOL_S_MM = 1e-3             # axial contiguity
TOL_TURN = 1e-4             # full-turn coverage (rad)
HALF_TURN_TOL = 0.02        # a slot end / half bore covers pi within this (rad)
CONTACT_GAP_MM = 1e-3       # planar contact
GUIDE_GAP_MM = 0.6          # planar guide face (slides) within this gap
GROUP_GAP_MM = 1.0          # axial gap between consecutive members of one hole group (a screw bridges larger gaps)
MOUNT_REACH_MM = 1.0        # a PCB mount feature reaches within this of the board
HINGE_GAP_MAX_MM = 0.3      # radial running clearance of a hinge candidate: <= max(0.3, 0.1 r)
HINGE_GAP_MIN_MM = -0.05    # below: an interference, not a joint
SCREW_HEAD_MAX_RATIO = 3.0  # a screw head is at most 3 shank diameters across (pan, cheese, hex, flange, countersunk:
                            # about 1.6 to 2.6); wider "heads" are other parts (a boss on a plate, a standoff on a tray)
MIN_AREA_MM2 = 1e-6
TURN = 2.0 * math.pi
GEOM_NAME = dict(G._GEOMABS_NAME)
ANALYSED = {"plane", "cylinder", "cone", "sphere", "torus"}
_CACHE: "collections.OrderedDict[tuple, dict]" = collections.OrderedDict()
_CACHE_MAX = 8


# =============================================================================================
# small helpers
# =============================================================================================

def _r6(x):
    if x is None:
        return None
    v = round(float(x), 6)
    return 0.0 if v == 0 else v


def _r9(x):
    v = round(float(x), 9)
    return 0.0 if v == 0 else v


def _p6(p):
    return None if p is None else [_r6(c) for c in p]


def _d9(d):
    return None if d is None else [_r9(c) for c in d]


def _unit(v):
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def _xyz(p):
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def _foot(o, d):
    """Foot of the origin on the line (o, d): a point of the line independent of o and of the sign of d."""
    return o - float(np.dot(o, d)) * d


def _canon(d):
    """Deterministic sign for an undirected axis: its largest component positive."""
    d = _unit(d)
    i = int(np.argmax(np.abs(d)))
    return d if d[i] > 0 else -d


def _frame(d):
    """(X, Y) completing d to a right-handed frame, deterministic for a given d."""
    d = _unit(d)
    e = np.zeros(3)
    e[int(np.argmin(np.abs(d)))] = 1.0
    x = _unit(np.cross(d, e))
    return x, np.cross(d, x)


def _line_dist(o1, d1, o2):
    """Distance from point o2 to the line (o1, d1), d1 a unit vector (plain floats: called very often)."""
    wx, wy, wz = float(o2[0]) - float(o1[0]), float(o2[1]) - float(o1[1]), float(o2[2]) - float(o1[2])
    dx, dy, dz = float(d1[0]), float(d1[1]), float(d1[2])
    t = wx * dx + wy * dy + wz * dz
    return math.sqrt(max(0.0, (wx - t * dx) ** 2 + (wy - t * dy) ** 2 + (wz - t * dz) ** 2))


def _angle(d1, d2):
    """Angle between two undirected axes (rad): atan2(|d1 x d2|, |d1 . d2|), exact near 0 (plain floats)."""
    ax, ay, az = float(d1[0]), float(d1[1]), float(d1[2])
    bx, by, bz = float(d2[0]), float(d2[1]), float(d2[2])
    cx, cy, cz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    return math.atan2(math.sqrt(cx * cx + cy * cy + cz * cz), abs(ax * bx + ay * by + az * bz))


def _same_line(o1, d1, o2, d2, tol_mm=TOL_LINE_MM, tol_rad=TOL_LINE_RAD):
    return _angle(d1, d2) <= tol_rad and _line_dist(o1, d1, o2) <= tol_mm


def _intervals_union(iv):
    """Union of angular intervals [a, b] (b - a <= 2 pi, any start) on the circle: (covered angle, merged list in
    [0, 2 pi))."""
    segs = []
    for a, b in iv:
        w = b - a
        if w >= TURN - 1e-12:
            return TURN, [(0.0, TURN)]
        a = a % TURN
        b = a + w
        if b > TURN:
            segs.append((a, TURN))
            segs.append((0.0, b - TURN))
        else:
            segs.append((a, b))
    segs.sort()
    out = []
    for a, b in segs:
        if out and a <= out[-1][1] + 1e-9:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return sum(b - a for a, b in out), out


def _face_area(f):
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, p)
    return float(p.Mass())


def _shape_area(s):
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(s, p)
    return float(p.Mass())


def _bbox_gap(a, b):
    d2 = 0.0
    for i in range(3):
        lo = max(a[i], b[i]) - min(a[i + 3], b[i + 3])
        if lo > 0:
            d2 += lo * lo
    return math.sqrt(d2)


def _axis_bbox(shape, o, d):
    """Exact bounding box of a shape in the frame (o; X, Y, d): (xmin, ymin, smin, xmax, ymax, smax)."""
    x, y = _frame(d)
    ax = gp_Ax3(gp_Pnt(*o), gp_Dir(*d), gp_Dir(*x))
    tr = gp_Trsf()
    tr.SetTransformation(ax)          # global -> local coordinates of ax
    return G.exact_bbox(shape.Moved(TopLoc_Location(tr)))


# =============================================================================================
# per-face analysis
# =============================================================================================

class _F:
    """One analysed face. kind: plane | cylinder | cone | sphere | torus | unsupported."""
    __slots__ = ("idx", "face", "kind", "geom", "area", "n", "off", "o", "d", "x", "y", "r", "semi", "R",
                 "uv", "convex", "bbox", "err", "center", "apex")

    def __init__(self, idx, face):
        self.idx, self.face = idx, face
        self.kind = self.geom = self.err = None
        self.area = self.n = self.off = self.o = self.d = self.x = self.y = None
        self.r = self.semi = self.R = self.uv = self.convex = self.bbox = self.center = self.apex = None


def _analyse_face(idx, f):
    rec = _F(idx, f)
    try:
        s = BRepAdaptor_Surface(f, True)
        t = s.GetType()
        rec.geom = GEOM_NAME.get(t, "other")
        if t == GeomAbs_Plane:
            pos = s.Plane().Position()
            n = np.cross(_xyz(pos.XDirection()), _xyz(pos.YDirection()))
            if f.Orientation() == TopAbs_REVERSED:
                n = -n
            rec.kind, rec.n = "plane", _unit(n)
            rec.off = float(np.dot(rec.n, _xyz(pos.Location())))
            rec.area = _face_area(f)
            rec.bbox = G.exact_bbox(f)
        elif t in (GeomAbs_Cylinder, GeomAbs_Cone):
            if t == GeomAbs_Cylinder:
                g = s.Cylinder()
                rec.kind, rec.r = "cylinder", float(g.Radius())
            else:
                g = s.Cone()
                rec.kind, rec.semi, rec.R = "cone", float(g.SemiAngle()), float(g.RefRadius())
                rec.apex = _xyz(g.Apex())
            pos = g.Position()
            rec.o, rec.d = _xyz(pos.Location()), _unit(_xyz(pos.Direction()))
            rec.x, rec.y = _unit(_xyz(pos.XDirection())), _unit(_xyz(pos.YDirection()))
            u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
            rec.uv = (float(u0), float(u1), float(v0), float(v1))
            P, N = gp_Pnt(), gp_Vec()
            BRepGProp_Face(f).Normal((u0 + u1) / 2.0, (v0 + v1) / 2.0, P, N)
            p = _xyz(P)
            w = p - rec.o
            w = w - float(np.dot(w, rec.d)) * rec.d
            rec.convex = bool(float(np.dot(w, _xyz(N))) > 0.0)
            rec.area = _face_area(f)
        elif t == GeomAbs_Sphere:
            g = s.Sphere()
            rec.kind, rec.center, rec.r = "sphere", _xyz(g.Location()), float(g.Radius())
        elif t == GeomAbs_Torus:
            g = s.Torus()
            ax = g.Axis()
            rec.kind, rec.o, rec.d = "torus", _xyz(ax.Location()), _unit(_xyz(ax.Direction()))
            rec.r, rec.R = float(g.MinorRadius()), float(g.MajorRadius())
        else:
            rec.kind = "unsupported"
    except Exception as e:  # noqa: BLE001 - an unreadable face is listed as unsupported, never dropped
        rec.kind, rec.err = "unsupported", f"{type(e).__name__}: {e}"
    return rec


class _Solid:
    __slots__ = ("key", "selector", "label", "shape", "faces", "recs", "bbox", "volume", "_adj", "_cls", "_index")

    def __init__(self, key, selector, label, shape, faces, bbox, volume):
        self.key, self.selector, self.label, self.shape, self.faces = key, selector, label, shape, faces
        self.recs, self.bbox, self.volume = [], bbox, volume
        self._adj = self._cls = self._index = None

    def rec(self, idx):
        return self.recs[idx - 1]

    def classify(self, p):
        """'in' | 'out' | 'on' for a point against this solid (exact B-rep classification)."""
        if self._cls is None:
            self._cls = BRepClass3d_SolidClassifier(self.shape)
        self._cls.Perform(gp_Pnt(*[float(c) for c in p]), 1e-7)
        st = self._cls.State()
        return "in" if st == TopAbs_IN else "out" if st == TopAbs_OUT else "on" if st == TopAbs_ON else "unknown"

    def adjacency(self):
        """[(edge, [face indices])] for every edge of the solid (IsSame buckets)."""
        if self._adj is None:
            buckets = {}
            for i, f in enumerate(self.faces, 1):
                e = TopExp_Explorer(f, TopAbs_EDGE)
                while e.More():
                    ed = _edge(e.Current())
                    e.Next()
                    b = buckets.setdefault(hash(ed), [])
                    for item in b:
                        if item[0].IsSame(ed):
                            if i not in item[1]:
                                item[1].append(i)
                            break
                    else:
                        b.append((ed, [i]))
            self._adj = [it for b in buckets.values() for it in b]
            self._index = collections.defaultdict(list)
            for k, (ed, idxs) in enumerate(self._adj):
                for i in idxs:
                    self._index[i].append(k)
        return self._adj

    def edges_of(self, idx):
        self.adjacency()
        return [self._adj[k] for k in self._index.get(idx, [])]


# =============================================================================================
# coaxial segments (one solid)
# =============================================================================================

class _Seg:
    """Coaxial faces of one solid on one axis line, one radius (cylinder) or one cone, axially contiguous."""
    __slots__ = ("kind", "convex", "faces", "o", "d", "s0", "s1", "r0", "r1", "cover", "ivals", "semi", "single_full")

    def r_at(self, s):
        if self.kind == "cylinder" or abs(self.s1 - self.s0) < 1e-12:
            return self.r0
        return self.r0 + (self.r1 - self.r0) * (s - self.s0) / (self.s1 - self.s0)

    @property
    def rmax(self):
        return max(self.r0, self.r1)

    @property
    def rmin(self):
        return min(self.r0, self.r1)

    @property
    def length(self):
        return self.s1 - self.s0

    @property
    def full(self):
        return self.cover >= TURN - TOL_TURN


def _face_in_frame(rec, o, d, X, Y):
    """(s0, s1, r0, r1, angular interval) of a cylinder or cone face in the frame (o, d, X, Y); r0 at s0."""
    u0, u1, v0, v1 = rec.uv
    sense = 1.0 if float(np.dot(np.cross(rec.x, rec.y), d)) > 0 else -1.0
    th0 = math.atan2(float(np.dot(rec.x, Y)), float(np.dot(rec.x, X)))
    iv = (th0 + u0, th0 + u1) if sense > 0 else (th0 - u1, th0 - u0)
    base = float(np.dot(rec.o - o, d))
    dd = float(np.dot(rec.d, d))
    if rec.kind == "cylinder":
        sa, sb = base + v0 * dd, base + v1 * dd
        ra = rb = rec.r
    else:
        ca, sa_ = math.cos(rec.semi), math.sin(rec.semi)
        sa, sb = base + v0 * ca * dd, base + v1 * ca * dd
        ra, rb = rec.R + v0 * sa_, rec.R + v1 * sa_
    if sa > sb:
        sa, sb, ra, rb = sb, sa, rb, ra
    return sa, sb, ra, rb, iv


def _segments(sd):
    """Coaxial segments of a solid: (concave, convex) lists of _Seg."""
    recs = [r for r in sd.recs if r.kind in ("cylinder", "cone") and r.uv is not None]
    # cluster by (convexity, kind, axis line, radius or cone identity)
    clusters = []
    for r in recs:
        for c in clusters:
            h = c[0]
            if h.kind != r.kind or h.convex != r.convex or not _same_line(h.o, h.d, r.o, r.d):
                continue
            if r.kind == "cylinder" and abs(h.r - r.r) <= TOL_R_MM:
                c.append(r)
                break
            if r.kind == "cone" and abs(abs(h.semi) - abs(r.semi)) <= 1e-6:
                # same cone surface: same apex on the line
                if float(np.linalg.norm(h.apex - r.apex)) <= TOL_LINE_MM:
                    c.append(r)
                    break
        else:
            clusters.append([r])
    concave, convex = [], []
    for c in clusters:
        h = c[0]
        d = h.d
        o = _foot(h.o, d)
        X, Y = _frame(d)
        items = sorted((_face_in_frame(r, o, d, X, Y) + (r,) for r in c), key=lambda t: (t[0], t[1], t[5].idx))
        comp = []
        for it in items:
            if comp and it[0] <= max(x[1] for x in comp[-1]) + TOL_S_MM:
                comp[-1].append(it)
            else:
                comp.append([it])
        for cc in comp:
            sg = _Seg()
            sg.kind, sg.convex = h.kind, h.convex
            sg.faces = sorted(t[5].idx for t in cc)
            sg.o, sg.d = o, d
            lo = min(cc, key=lambda t: t[0])
            hi = max(cc, key=lambda t: t[1])
            sg.s0, sg.r0, sg.s1, sg.r1 = lo[0], lo[2], hi[1], hi[3]
            sg.cover, sg.ivals = _intervals_union([t[4] for t in cc])
            sg.semi = h.semi
            sg.single_full = any((t[4][1] - t[4][0]) >= TURN - TOL_TURN for t in cc)
            (convex if h.convex else concave).append(sg)
    return concave, convex


def _in_frame(seg, o, d):
    """(s0, s1) of a segment re-expressed in another frame on the same line."""
    a = float(np.dot(seg.o + seg.d * seg.s0 - o, d))
    b = float(np.dot(seg.o + seg.d * seg.s1 - o, d))
    return (a, b) if a <= b else (b, a)


# =============================================================================================
# holes (one solid)
# =============================================================================================

class _Hole:
    __slots__ = ("id", "solid", "shape", "faces", "kind", "r", "o", "d", "into", "s_lo", "s_hi", "entry", "entry_pt",
                 "exit_pt", "depth", "entry_face", "exit_face", "bottom", "bottom_face", "cbore", "csk", "split",
                 "confidence", "reasons", "segs", "main", "ends", "entry_rule", "far_cbore", "far_csk", "extra")

    def __init__(self):
        self.extra = {}
        self.reasons = []
        self.cbore = self.csk = self.far_cbore = self.far_csk = None


def _end_neighbours(sd, faces, seg_faces, o, d, s_end, lo_end):
    """Faces (not in `faces`) sharing an edge, at the end s_end, with one of seg_faces: {face_idx: edge length}."""
    out = collections.Counter()
    fs = set(faces)
    for i in seg_faces:
        for ed, idxs in sd.edges_of(i):
            others = [j for j in idxs if j not in fs]
            if not others:
                continue
            try:
                if BRep_Tool.Degenerated_s(ed):
                    continue
                c = BRepAdaptor_Curve(ed)
                a, b = c.FirstParameter(), c.LastParameter()
                ss = [float(np.dot(_xyz(c.Value(a + (b - a) * k / 4.0)) - o, d)) for k in range(5)]
                length = GCPnts_AbscissaPoint.Length_s(c)
            except Exception:  # noqa: BLE001 - an unreadable edge is skipped (the end then has fewer neighbours)
                continue
            near = (abs(min(ss) - s_end) <= 10 * TOL_S_MM) if lo_end else (abs(max(ss) - s_end) <= 10 * TOL_S_MM)
            if near:
                for j in others:
                    out[j] += float(length)
    return out


def _mouth(sd, faces, seg, o, d, s_end, lo_end):
    """(face index or None, axis point s at the mouth, neighbour count) for an open end."""
    nb = _end_neighbours(sd, faces, seg.faces, o, d, s_end, lo_end)
    if not nb:
        return None, s_end, 0
    best = sorted(nb.items(), key=lambda kv: (-round(kv[1], 9), kv[0]))[0][0]
    s_m = s_end
    r = sd.rec(best)
    if r.kind == "plane":
        nd = float(np.dot(r.n, d))
        if abs(nd) > 1e-6:
            s_m = (r.off - float(np.dot(r.n, o))) / nd
            if not (min(seg.s0, s_end) - 1e-6 - seg.length <= s_m <= max(seg.s1, s_end) + 1e-6 + seg.length):
                s_m = s_end
    return best, s_m, len(nb)


def _holes_of(sd, concave):
    """Round holes, slots and partial bores of one solid: list of _Hole, plus counts for the notes."""
    holes, stats = [], collections.Counter()
    full = [s for s in concave if s.full]
    partial = [s for s in concave if not s.full]
    # ---- stacks of contiguous coaxial concave segments
    lines = []
    for s in sorted(full, key=lambda s: (s.faces[0],)):
        for ln in lines:
            if _same_line(ln[0].o, ln[0].d, s.o, s.d):
                ln.append(s)
                break
        else:
            lines.append([s])
    for ln in lines:
        o, d = ln[0].o, ln[0].d
        segs = []
        for s in ln:
            a, b = _in_frame(s, o, d)
            if s.kind == "cone":
                ra, rb = (s.r0, s.r1) if float(np.dot(s.d, d)) > 0 else (s.r1, s.r0)
            else:
                ra = rb = s.r0
            segs.append((a, b, ra, rb, s))
        segs.sort(key=lambda t: (t[0], t[1], t[4].faces[0]))
        stacks = []
        for t in segs:
            if stacks and t[0] <= max(x[1] for x in stacks[-1]) + TOL_S_MM:
                stacks[-1].append(t)
            else:
                stacks.append([t])
        for st in stacks:
            h = _stack_hole(sd, st, o, d)
            if h is None:
                stats["cone_only"] += 1
            else:
                holes.append(h)
    # ---- slots: two half cylinders, same radius, parallel distinct axes, facing away from each other
    used = set()
    halves = [s for s in partial if s.kind == "cylinder" and abs(s.cover - math.pi) <= HALF_TURN_TOL]
    for i, a in enumerate(halves):
        if id(a) in used:
            continue
        for b in halves[i + 1:]:
            if id(b) in used or abs(a.r0 - b.r0) > TOL_R_MM or _angle(a.d, b.d) > TOL_LINE_RAD:
                continue
            c = _line_dist(a.o, a.d, b.o)
            if c <= 2 * TOL_LINE_MM:
                continue
            sa, sb = _in_frame(b, a.o, a.d)
            if abs(sa - a.s0) > TOL_S_MM or abs(sb - a.s1) > TOL_S_MM:
                continue
            w = b.o - a.o
            w = _unit(w - float(np.dot(w, a.d)) * a.d)
            if _mid_dir(a) @ w < -0.999 and _mid_dir(b) @ w > 0.999:
                holes.append(_slot_hole(sd, a, b, c))
                used.update((id(a), id(b)))
                break
    stack_holes = [h for h in holes if h.extra.get("shape") is None]
    for s in partial:
        if id(s) in used or s.kind != "cylinder":
            continue
        host = None
        for h in stack_holes:
            if _same_line(h.o, h.d, s.o, s.d):
                sa, sb = _in_frame(s, h.o, h.d)
                if sa <= h.s_hi + 10 * TOL_S_MM and sb >= h.s_lo - 10 * TOL_S_MM:
                    host = h
                    break
        if host is not None:
            host.extra.setdefault("partial", []).append({"diameter_mm": 2 * s.r0, "deg": math.degrees(s.cover),
                                                          "faces": list(s.faces)})
            host.faces = sorted(set(host.faces) | set(s.faces))
            stats["partial_attached"] += 1
            continue
        if s.cover > math.pi + HALF_TURN_TOL:
            holes.append(_partial_hole(sd, s))
        else:
            stats["partial_concave"] += 1
    return holes, stats


def _mid_dir(seg):
    """Radial unit direction of the middle of a partial segment's (single) angular interval."""
    X, Y = _frame(seg.d)
    a, b = seg.ivals[0]
    if len(seg.ivals) == 2 and seg.ivals[0][0] == 0.0:      # wrapped interval: [0, x] + [y, 2pi]
        a, b = seg.ivals[1][0], seg.ivals[0][1] + TURN
    m = (a + b) / 2.0
    return math.cos(m) * X + math.sin(m) * Y


def _stack_hole(sd, st, o, d):
    cyls = [t for t in st if t[4].kind == "cylinder"]
    if not cyls:
        return None
    rmin = min(t[2] for t in cyls)
    main_t = sorted([t for t in cyls if abs(t[2] - rmin) <= TOL_R_MM], key=lambda t: (-(t[1] - t[0]), t[0]))[0]
    main = main_t[4]
    r = rmin
    s_lo, s_hi = min(t[0] for t in st), max(t[1] for t in st)
    faces = sorted({i for t in st for i in t[4].faces})
    h = _Hole()
    h.solid, h.r, h.o, h.d, h.s_lo, h.s_hi, h.segs, h.main = sd.key, r, o, d, s_lo, s_hi, st, main_t
    h.split = len(main.faces) > 1 and not main.single_full
    reasons = h.reasons
    reasons.append(f"concave cylinder R {r:.4f} (material outside) about one axis, faces "
                   f"{', '.join(map(str, main.faces))}, covering the full turn"
                   + (" with several partial faces (split bore)" if h.split else ""))
    # ---- sanity: the bore's axis inside the main bore is void
    sm = (main_t[0] + main_t[1]) / 2.0
    inside = sd.classify(o + d * sm)
    if inside == "in":
        reasons.append("the axis point inside the bore classifies as material: not a hole (left out)")
        return None
    eps = min(0.05, 0.25 * r)
    ends = {}
    for lo_end in (True, False):
        t_end = min(st, key=lambda t: t[0]) if lo_end else max(st, key=lambda t: t[1])
        s_end = t_end[0] if lo_end else t_end[1]
        r_end = t_end[2] if lo_end else t_end[3]
        seg = t_end[4]
        info = {"s": s_end, "seg": t_end, "state": None, "bottom": None, "bottom_face": None, "face": None,
                "s_mouth": s_end}
        if seg.kind == "cone" and r_end <= max(1e-3, 0.05 * r):
            info["state"], info["bottom"] = "closed", "cone"
            info["bottom_face"] = seg.faces[0]
        else:
            p = o + d * (s_end - eps if lo_end else s_end + eps)
            cl = sd.classify(p)
            if cl == "out":
                info["state"] = "open"
                info["face"], info["s_mouth"], _n = _mouth(sd, faces, seg, o, d, s_end, lo_end)
            elif cl == "in":
                info["state"] = "closed"
                nb = _end_neighbours(sd, faces, seg.faces, o, d, s_end, lo_end)
                for j in sorted(nb, key=lambda j: (-nb[j], j)):
                    rj = sd.rec(j)
                    if rj.kind == "plane" and abs(abs(float(np.dot(rj.n, d))) - 1.0) <= 1e-9:
                        info["bottom"], info["bottom_face"] = "flat", j
                        break
            else:
                info["state"] = "unknown"
        ends["lo" if lo_end else "hi"] = info
    h.ends = ends
    lo, hi = ends["lo"], ends["hi"]
    states = (lo["state"], hi["state"])
    # ---- entry-side features at each open end
    feats = {}
    for key, info in ends.items():
        feats[key] = _mouth_features(sd, st, info, key == "lo", main_t, r, o, d)
    if states == ("open", "open"):
        h.kind = "through"
        wl = feats["lo"]["weight"]
        wh = feats["hi"]["weight"]
        if wl > wh:
            entry, h.entry_rule = "lo", "counterbore/countersink side"
        elif wh > wl:
            entry, h.entry_rule = "hi", "counterbore/countersink side"
        else:
            c = _canon(d)
            # convention: enter from the side the canonical axis points to (e.g. from +Z, drilling down)
            entry = "hi" if float(np.dot(c, d)) > 0 else "lo"
            h.entry_rule = "convention"
    elif "open" in states and "closed" in states:
        h.kind = "blind"
        entry = "lo" if lo["state"] == "open" else "hi"
        h.entry_rule = "open end"
    else:
        h.kind = "unknown"
        entry = None
        h.entry_rule = None
        reasons.append(f"end states {states[0]} / {states[1]} along the axis: neither a through nor a blind hole")
    h.entry = entry
    h.extra["feats"] = feats
    _orient(h, entry, feats)
    return h


def _mouth_features(sd, st, info, lo_end, main_t, r, o, d):
    """Counterbore / countersink at one open end: {"cbore", "csk", "relief", "weight"}."""
    out = {"cbore": None, "csk": None, "relief": None, "weight": 0}
    if info["state"] != "open":
        return out
    seq = sorted(st, key=lambda t: t[0]) if lo_end else sorted(st, key=lambda t: -t[1])
    main_seg = main_t[4]
    before = []
    for t in seq:
        if t[4] is main_seg:
            break
        before.append(t)
    if not before:
        return out
    s_entry = info["s"]

    def near_r(t):          # radius of t at the end nearer the main bore
        return t[3] if lo_end else t[2]

    def far_r(t):
        return t[2] if lo_end else t[3]

    # countersink: a cone adjacent to the main bore (directly) narrowing to the bore radius
    cones = [t for t in before if t[4].kind == "cone"]
    cyl_big = [t for t in before if t[4].kind == "cylinder" and t[2] > r + TOL_R_MM]
    last = before[-1]
    if last[4].kind == "cone" and near_r(last) <= r + 1e-3 + 1e-6 and far_r(last) > near_r(last) + 1e-6:
        k = last[4]
        out["csk"] = {"mouth_diameter_mm": 2 * k.rmax, "angle_deg": 2 * abs(math.degrees(k.semi)), "faces": k.faces}
        out["weight"] += 1
        rel = [t for t in before[:-1] if t[4].kind == "cylinder" and abs(t[2] - k.rmax) <= 1e-3]
        if rel:
            out["relief"] = {"diameter_mm": 2 * rel[0][2], "faces": rel[0][4].faces,
                             "depth_mm": abs(rel[0][1] - rel[0][0])}
    # counterbore: a larger cylinder at the mouth, a step (planar annulus) to the next segment inward
    if cyl_big:
        cb = cyl_big[0]
        pre = before[:before.index(cb)]
        chamfer = bool(pre) and all(t[4].kind == "cone" and far_r(t) > near_r(t) for t in pre)
        if abs((cb[0] if lo_end else cb[1]) - s_entry) <= 10 * TOL_S_MM or cb is before[0] or chamfer:
            if chamfer:
                out["chamfer"] = sorted({i for t in pre for i in t[4].faces})
            s_step = cb[1] if lo_end else cb[0]
            nxt = before[before.index(cb) + 1] if before.index(cb) + 1 < len(before) else main_t
            if near_r(cb) > (far_r(nxt) if nxt is not main_t else r) + 1e-3:
                ann = []
                for rr in sd.recs:
                    if rr.kind == "plane" and abs(abs(float(np.dot(rr.n, d))) - 1.0) <= 1e-9:
                        sp = (rr.off - float(np.dot(rr.n, o))) / float(np.dot(rr.n, d))
                        facing = float(np.dot(rr.n, d)) * (-1 if lo_end else 1) > 0
                        if abs(sp - s_step) <= 10 * TOL_S_MM and facing:
                            c = np.array([(rr.bbox[i] + rr.bbox[i + 3]) / 2.0 for i in range(3)])
                            if _line_dist(o, d, c) <= cb[2] + 1e-6:
                                ann.append(rr.idx)
                if ann:
                    out["cbore"] = {"diameter_mm": 2 * cb[2], "depth_mm": abs(s_step - info["s_mouth"]),
                                    "faces": sorted(set(cb[4].faces) | set(ann))}
                    out["weight"] += 2
    return out


def _orient(h, entry, feats):
    """Set axis direction (entry mouth into the material), entry/exit points, depth, faces and confidence."""
    lo, hi = h.ends["lo"], h.ends["hi"]
    o, d = h.o, h.d
    if entry is None:
        c = _canon(d)
        h.into = -c
        h.entry_pt, h.exit_pt, h.entry_face, h.exit_face = None, None, None, None
        h.depth = h.s_hi - h.s_lo
        h.bottom, h.bottom_face = None, None
        h.cbore = h.csk = None
        h.confidence = "ambiguous"
    else:
        e, f = (lo, hi) if entry == "lo" else (hi, lo)
        h.into = d if entry == "lo" else -d
        h.entry_face = e["face"]
        h.entry_pt = o + d * e["s_mouth"]
        fe = feats[entry]
        ff = feats["hi" if entry == "lo" else "lo"]
        h.cbore, h.csk = fe["cbore"], fe["csk"]
        h.far_cbore, h.far_csk = ff["cbore"], ff["csk"]
        if fe["relief"]:
            h.extra["relief"] = fe["relief"]
        if fe.get("chamfer") and fe["cbore"]:
            h.extra["cbore_chamfer"] = fe["chamfer"]
        if h.kind == "through":
            h.bottom, h.bottom_face = "open", None
            h.exit_face = f["face"]
            h.exit_pt = o + d * f["s_mouth"]
            s_far = f["s_mouth"]
        else:
            h.bottom, h.bottom_face = f["bottom"], f["bottom_face"]
            h.exit_face, h.exit_pt = None, None
            if f["bottom"] == "cone":
                # depth to the shoulder: where the drill-point cone meets the bore
                t = f["seg"]
                s_far = t[0] if entry == "lo" else t[1]
            else:
                s_far = f["s"]
        h.depth = abs(s_far - e["s_mouth"])
        h.confidence = "definite"
        if h.kind == "blind" and h.bottom is None:
            h.confidence = "probable"
            h.reasons.append("closed end without a flat or conical bottom face (e.g. a spherical or freeform "
                             "bottom): bottom not classified")
        if e["face"] is None:
            h.confidence = "probable" if h.confidence == "definite" else h.confidence
            h.reasons.append("no entry face found by edge adjacency at the open end")
    h.faces = sorted({i for t in h.segs for i in t[4].faces} | ({h.bottom_face} if h.bottom_face else set()))
    h.id = f"hole:{h.solid}:{h.main[4].faces[0]}"


def _hole_reasons(h):
    r = list(h.reasons)
    if h.kind == "through":
        r.append("both ends open: the axis point just beyond each end classifies outside the solid")
        if h.entry_rule == "convention":
            r.append("through hole with the same mouth on both sides: the entry side is a convention "
                     "(from the side the axis' largest component points to) unless a screw fixes it")
        elif h.entry_rule:
            r.append(f"entry side: {h.entry_rule}")
    elif h.kind == "blind":
        r.append("one end open, the other closed: the axis point beyond it classifies inside the solid"
                 + (f", {h.bottom} bottom" if h.bottom else ""))
    if h.cbore:
        r.append(f"counterbore d {h.cbore['diameter_mm']:.4f} x {h.cbore['depth_mm']:.4f} at the entry "
                 "(larger coaxial concave cylinder with a planar step)")
    if h.extra.get("cbore_chamfer"):
        r.append(f"a mouth chamfer (cone face(s) {', '.join(map(str, h.extra['cbore_chamfer']))}) precedes the "
                 "counterbore")
    for pr in h.extra.get("partial", []):
        r.append(f"a coaxial concave partial cylinder d {pr['diameter_mm']:.4f} covering {pr['deg']:.1f} deg (faces "
                 f"{', '.join(map(str, pr['faces']))}) adjoins this hole: an open-sided relief or counterbore")
    if h.csk:
        ratio = h.csk["mouth_diameter_mm"] / (2 * h.r)
        r.append(f"countersink {h.csk['angle_deg']:.3f} deg, mouth d {h.csk['mouth_diameter_mm']:.4f} (concave cone "
                 "at the entry narrowing to the bore)" + (": small, may be an edge chamfer or lead-in"
                                                          if ratio < 1.3 else ""))
    if h.extra.get("relief"):
        rl = h.extra["relief"]
        r.append(f"a d {rl['diameter_mm']:.4f} relief bore continues the countersink mouth for "
                 f"{rl['depth_mm']:.4f} (no annular step: not a counterbore)")
    if h.far_cbore:
        r.append(f"also a counterbore d {h.far_cbore['diameter_mm']:.4f} at the far end")
    if h.far_csk:
        r.append(f"also a countersink (mouth d {h.far_csk['mouth_diameter_mm']:.4f}) at the far end")
    others = [t for t in h.segs if t is not h.main and t[4].kind == "cylinder" and
              not (h.cbore and set(t[4].faces) <= set(h.cbore["faces"])) and
              not (h.far_cbore and set(t[4].faces) <= set(h.far_cbore["faces"])) and
              not (h.extra.get("relief") and set(t[4].faces) <= set(h.extra["relief"]["faces"]))]
    if others:
        r.append("stepped bore: also coaxial concave cylinders d "
                 + ", ".join(f"{2 * t[2]:.4f}" for t in others))
    return r


def _slot_hole(sd, a, b, c):
    h = _Hole()
    h.solid, h.r, h.d = sd.key, a.r0, a.d
    mid = (a.o + b.o) / 2.0
    w = b.o - a.o
    w = w - float(np.dot(w, a.d)) * a.d
    h.o = _foot(mid, a.d)
    s0, s1 = _in_frame(a, h.o, a.d)
    h.s_lo, h.s_hi = s0, s1
    eps = min(0.05, 0.25 * a.r0)
    st = [sd.classify(h.o + a.d * (s0 - eps)), sd.classify(h.o + a.d * (s1 + eps))]
    h.kind = "through" if st == ["out", "out"] else ("blind" if "out" in st and "in" in st else "unknown")
    h.into = -_canon(a.d)
    h.entry = None
    h.faces = sorted(set(a.faces) | set(b.faces))
    flats = []
    side = _unit(np.cross(a.d, w))
    for rr in sd.recs:
        if rr.kind == "plane" and abs(abs(float(np.dot(rr.n, side))) - 1.0) <= 1e-9:
            pc = np.array([(rr.bbox[i] + rr.bbox[i + 3]) / 2.0 for i in range(3)])
            if abs(abs(float(np.dot(pc - mid, side))) - a.r0) <= 1e-3 and \
                    abs(float(np.dot(pc - mid, _unit(w)))) <= c / 2.0 + 1e-6:
                flats.append(rr.idx)
    h.extra["shape"] = "slot"
    h.extra["slot"] = {"width_mm": 2 * a.r0, "length_mm": c + 2 * a.r0, "centre_distance_mm": c,
                       "flats": sorted(flats)}
    h.faces = sorted(set(h.faces) | set(flats))
    h.entry_pt = h.exit_pt = None
    h.entry_face = h.exit_face = h.bottom_face = None
    h.bottom = None
    h.depth = s1 - s0
    h.split = False
    h.confidence = "ambiguous"
    h.id = f"hole:{sd.key}:{min(a.faces + b.faces)}"
    h.reasons = [f"two concave half cylinders R {a.r0:.4f} (faces {', '.join(map(str, a.faces + b.faces))}) on "
                 f"parallel axes {c:.4f} apart, facing away from each other"
                 + (f", joined by flats (faces {', '.join(map(str, flats))})" if flats else ", flats not found")
                 + f": a slot (width {2 * a.r0:.4f}, length {c + 2 * a.r0:.4f}), not a round hole",
                 f"{h.kind} by classification of the axis points beyond its ends; not used for hole groups or PCB "
                 "patterns"]
    return h


def _partial_hole(sd, s):
    h = _Hole()
    h.solid, h.r, h.o, h.d = sd.key, s.r0, s.o, s.d
    h.s_lo, h.s_hi = s.s0, s.s1
    h.kind = "unknown"
    h.into = -_canon(s.d)
    h.entry = None
    h.faces = list(s.faces)
    h.entry_pt = h.exit_pt = None
    h.entry_face = h.exit_face = h.bottom_face = None
    h.bottom = None
    h.depth = s.s1 - s.s0
    h.split = False
    h.extra["shape"] = "partial"
    h.confidence = "ambiguous"
    h.id = f"hole:{sd.key}:{s.faces[0]}"
    h.reasons = [f"concave cylinder R {s.r0:.4f} covering {math.degrees(s.cover):.2f} deg of the turn (faces "
                 f"{', '.join(map(str, s.faces))}): an open-sided bore (a hole broken through an edge, a clip seat or "
                 "a large round), not a round hole; not used for hole groups or PCB patterns"]
    return h


def _hole_json(h, sel):
    return {"id": h.id, "solid": h.solid, "selector": sel, "faces": h.faces, "kind": h.kind,
            "shape": h.extra.get("shape", "round"),
            "diameter_mm": _r6(2 * h.r), "axis_point_mm": _p6(h.o + h.d * ((h.s_lo + h.s_hi) / 2.0)),
            "axis_direction": _d9(h.into), "entry_point_mm": _p6(h.entry_pt) if h.entry_pt is not None else None,
            "depth_mm": _r6(h.depth), "entry_face": h.entry_face, "bottom": h.bottom,
            "counterbore": None if not h.cbore else {"diameter_mm": _r6(h.cbore["diameter_mm"]),
                                                     "depth_mm": _r6(h.cbore["depth_mm"]),
                                                     "faces": h.cbore["faces"]},
            "countersink": None if not h.csk else {"mouth_diameter_mm": _r6(h.csk["mouth_diameter_mm"]),
                                                   "angle_deg": _r6(h.csk["angle_deg"]), "faces": h.csk["faces"]},
            "split": bool(h.split), "slot": ({k: (_r6(v) if isinstance(v, float) else v)
                                              for k, v in h.extra["slot"].items()} if "slot" in h.extra else None),
            "exit_face": h.exit_face, "confidence": h.confidence,
            "reasons": _hole_reasons(h) if h.extra.get("shape") is None else list(h.reasons)}


# =============================================================================================
# screws (one solid)
# =============================================================================================

class _Screw:
    __slots__ = ("id", "solid", "o", "d", "r_s", "r_h", "head", "length", "head_top_face", "shank_face",
                 "head_cyl_face", "head_pt", "tip_pt", "s_head", "s_tip", "s_bear", "confidence", "reasons", "group",
                 "shank_faces")


def _screw_of(sd, concave, convex):
    shanks = sorted([s for s in convex if s.kind == "cylinder" and s.full],
                    key=lambda s: (-(s.s1 - s.s0), s.r0, s.faces[0]))
    for sh in shanks:
        res = _try_screw(sd, sh, concave, convex)
        if res is not None:
            return res
    return None


def _try_screw(sd, sh, concave, convex):
    o, d, r_s = sh.o, sh.d, sh.r0
    a, b = sh.s0, sh.s1
    if b - a < 0.8 * 2 * r_s:
        return None
    try:
        bb = _axis_bbox(sd.shape, o, d)
    except Exception:  # noqa: BLE001
        return None
    S0, S1 = bb[2], bb[5]
    lat = max(abs(bb[0]), abs(bb[1]), abs(bb[3]), abs(bb[4]))
    # coaxial round features of the solid
    co_cv = [s for s in convex if s is not sh and _same_line(o, d, s.o, s.d)]
    co_cc = [s for s in concave if _same_line(o, d, s.o, s.d)]
    tori = [r for r in sd.recs if r.kind == "torus" and _same_line(o, d, r.o, r.d)]

    def side_info(lo_side):
        lo, hi = (S0, a) if lo_side else (b, S1)
        rads = []
        for s in co_cv:
            sa, sb = _in_frame(s, o, d)
            if sa >= lo - TOL_S_MM and sb <= hi + TOL_S_MM and s.rmax > r_s * 1.15:
                rads.append(s.rmax)
        for t in tori:
            st = float(np.dot(t.o - o, d))
            if lo - TOL_S_MM <= st <= hi + TOL_S_MM:
                rads.append(t.R + t.r)
        bear = None
        s_j = a if lo_side else b
        for rr in sd.recs:
            if rr.kind != "plane":
                continue
            nd = float(np.dot(rr.n, d))
            if abs(abs(nd) - 1.0) > 1e-9:
                continue
            sp = (rr.off - float(np.dot(rr.n, o))) / nd
            toward_tip = nd > 0 if lo_side else nd < 0
            if abs(sp - s_j) <= 10 * TOL_S_MM and toward_tip:
                if (rr.bbox is not None and max(_line_dist(o, d, np.array(rr.bbox[:3])),
                                                _line_dist(o, d, np.array(rr.bbox[3:]))) > r_s * 1.1):
                    bear = rr.idx if bear is None or sd.rec(bear).area < rr.area else bear
        cone = None
        for s in co_cv:
            if s.kind != "cone":
                continue
            sa, sb = _in_frame(s, o, d)
            ra, rb = (s.r0, s.r1) if float(np.dot(s.d, d)) > 0 else (s.r1, s.r0)
            if lo_side and abs(sb - a) <= 10 * TOL_S_MM and abs(rb - r_s) <= max(0.05 * r_s, 1e-3) and ra > rb:
                cone = s
            if not lo_side and abs(sa - b) <= 10 * TOL_S_MM and abs(ra - r_s) <= max(0.05 * r_s, 1e-3) and rb > ra:
                cone = s
        ext = hi - lo
        return {"rads": rads, "bear": bear, "cone": cone, "ext": ext}

    L, H = side_info(True), side_info(False)

    def headed(si):
        return si["ext"] > 1e-3 and (bool(si["rads"]) or si["bear"] is not None or si["cone"] is not None)

    hl, hh = headed(L), headed(H)
    if not hl and not hh:
        return None
    reasons = []
    conf = "definite"
    if hl and hh:
        # the head is the side with the larger feature; a double-headed part is ambiguous
        ml, mh = max(L["rads"] or [0]), max(H["rads"] or [0])
        if abs(ml - mh) <= 1e-6:
            return None
        lo_head = ml > mh
        conf = "ambiguous"
        reasons.append("both ends of the shank carry larger features: the head side is the one with the larger "
                       "round feature")
    else:
        lo_head = hl
    hs, ts = (L, H) if lo_head else (H, L)
    r_h = max(hs["rads"]) if hs["rads"] else None
    if hs["cone"] is not None:
        r_h = max(r_h or 0.0, hs["cone"].rmax)
    if r_h is None:
        r_h = lat
        conf = "probable" if conf == "definite" else conf
        reasons.append("non-round head: its radius is the lateral extent of the solid (across corners or flats)")
    if r_h < 1.15 * r_s:
        return None
    if r_h > SCREW_HEAD_MAX_RATIO * r_s + 1e-9:
        return None                                   # the "head" is far wider than any screw head: not a screw
    if lat > 1.5 * r_h + 1e-3:
        return None                                   # something larger than the head: not a screw-like part
    # hollow parts (standoffs, sleeves, rivets) are not screws
    for s in co_cc:
        sa, sb = _in_frame(s, o, d)
        ov = min(sb, b) - max(sa, a)
        if s.rmin >= 0.4 * r_s and ov > 0.25 * (b - a):
            return None
    if hs["cone"] is not None and hs["bear"] is None:
        head = "countersunk"
    elif hs["bear"] is not None:
        head = "flat_bearing"
    else:
        head = "unknown"
        conf = "probable" if conf == "definite" else conf
        reasons.append("no bearing plane or countersunk cone at the head / shank junction")
    tip_len = ts["ext"]
    if tip_len > max(2 * r_s, 0.25 * (b - a)) + 1e-6:
        conf = "probable" if conf == "definite" else conf
        reasons.append(f"the solid continues {tip_len:.4f} beyond the shank on the tip side (stepped shank or "
                       "modelled thread)")
    sc = _Screw()
    sc.solid, sc.r_s, sc.r_h, sc.head = sd.key, r_s, r_h, head
    sc.s_head = S0 if lo_head else S1
    sc.s_tip = S1 if lo_head else S0
    sc.s_bear = a if lo_head else b
    tip_dir = d if lo_head else -d
    sc.d = tip_dir
    sc.o = o
    sc.head_pt = o + d * sc.s_head
    sc.tip_pt = o + d * sc.s_tip
    sc.length = abs(sc.s_tip - (sc.s_head if head != "flat_bearing" else sc.s_bear))
    top = None
    for rr in sd.recs:
        if rr.kind != "plane":
            continue
        nd = float(np.dot(rr.n, tip_dir))
        if nd > -1.0 + 1e-9:
            continue
        sp = (rr.off - float(np.dot(rr.n, o))) / float(np.dot(rr.n, d))
        if abs(sp - sc.s_head) <= 10 * TOL_S_MM:
            top = rr.idx if top is None or sd.rec(top).area < rr.area else top
    sc.head_top_face = top
    if top is None:
        reasons.append("no plane normal to the axis at the head end (domed or recessed head): head_top_face null")
    sc.shank_faces = sh.faces
    sc.shank_face = max(sh.faces, key=lambda i: (sd.rec(i).area, -i))
    hc = [s for s in co_cv if s.kind == "cylinder" and s.full and abs(s.r0 - r_h) <= 1e-6]
    sc.head_cyl_face = max(hc[0].faces, key=lambda i: (sd.rec(i).area, -i)) if hc else None
    sc.confidence = conf
    sc.reasons = [f"convex shank cylinder d {2 * r_s:.4f} x {b - a:.4f} (faces {', '.join(map(str, sh.faces))}) with "
                  f"a coaxial {head.replace('_', ' ')} head d {2 * r_h:.4f} at one end; length "
                  f"{sc.length:.4f} {'under the head' if head == 'flat_bearing' else 'overall'}",
                  "threads are not modelled: a headed pin, rivet or shoulder bolt looks the same"] + reasons
    sc.id = f"screw:{sd.key}"
    sc.group = None
    return sc


def _screw_json(sc, sel):
    return {"id": sc.id, "solid": sc.solid, "selector": sel, "axis_point_mm": _p6(sc.head_pt),
            "axis_direction": _d9(sc.d), "shank_diameter_mm": _r6(2 * sc.r_s), "head_diameter_mm": _r6(2 * sc.r_h),
            "head": sc.head, "length_mm": _r6(sc.length), "head_top_face": sc.head_top_face,
            "shank_face": sc.shank_face, "head_cylinder_face": sc.head_cyl_face,
            "head_top_point_mm": _p6(sc.head_pt), "tip_point_mm": _p6(sc.tip_pt), "hole_group": sc.group,
            "confidence": sc.confidence, "reasons": list(sc.reasons)}


# =============================================================================================
# hole groups (across solids)
# =============================================================================================

def _hole_groups(holes, screws):
    """Coaxial round holes of several solids (and a screw on the same axis). Returns (groups, notes)."""
    rounds = [h for h in holes if h.extra.get("shape") is None and h.kind in ("through", "blind", "unknown")]
    lines = []
    for h in sorted(rounds, key=lambda h: h.id):
        for ln in lines:
            if _same_line(ln["o"], ln["d"], h.o, h.d):
                ln["holes"].append(h)
                break
        else:
            lines.append({"o": _foot(h.o, _canon(h.d)), "d": _canon(h.d), "holes": [h], "screws": []})
    notes = collections.Counter()
    for sc in sorted(screws, key=lambda s: s.id):
        best = None
        for ln in lines:
            ang = _angle(ln["d"], sc.d)
            if ang > TOL_PAR_RAD:
                continue
            off = _line_dist(ln["o"], ln["d"], sc.o)
            if ang <= TOL_LINE_RAD and off <= TOL_LINE_MM:
                cand = (0, off, ln)
            else:
                room = min(h.r for h in ln["holes"]) - sc.r_s
                if off > max(room, 0.0) + TOL_LINE_MM or off > 0.25:
                    continue
                cand = (1, off, ln)
            # the screw must reach the holes axially
            ss = sorted([float(np.dot(sc.head_pt - ln["o"], ln["d"])), float(np.dot(sc.tip_pt - ln["o"], ln["d"]))])
            reach = any(min(ss[1], _hs(h, ln)[1]) - max(ss[0], _hs(h, ln)[0]) > -GROUP_GAP_MM for h in ln["holes"])
            if reach and (best is None or cand[:2] < best[:2]):
                best = cand
        if best is not None:
            best[2]["screws"].append((sc, best[0], best[1]))
    groups = []
    for ln in lines:
        o, d = ln["o"], ln["d"]
        items = [(*_hs(h, ln), "hole", h) for h in ln["holes"]]
        for sc, tier, off in ln["screws"]:
            ss = sorted([float(np.dot(sc.head_pt - o, d)), float(np.dot(sc.tip_pt - o, d))])
            items.append((ss[0], ss[1], "screw", (sc, tier, off)))
        items.sort(key=lambda t: (t[0], t[1], t[2]))
        chains = []
        for it in items:
            if chains and it[0] <= max(x[1] for x in chains[-1]) + GROUP_GAP_MM:
                chains[-1].append(it)
            else:
                chains.append([it])
        for ch in chains:
            hs = [t[3] for t in ch if t[2] == "hole"]
            scs = [t[3] for t in ch if t[2] == "screw"]
            solids = {h.solid for h in hs}
            if len(scs) > 1:
                notes["two_screws_on_one_axis"] += 1
            if not ((len(hs) >= 2 and len(solids) >= 2) or (hs and scs)):
                if len(hs) >= 1 and len(ln["holes"]) > len(hs):
                    notes["coaxial_apart"] += 1
                continue
            groups.append(_make_group(o, d, ch, hs, scs))
    return groups, notes


def _hs(h, ln):
    a = float(np.dot(h.o + h.d * h.s_lo - ln["o"], ln["d"]))
    b = float(np.dot(h.o + h.d * h.s_hi - ln["o"], ln["d"]))
    return (a, b) if a <= b else (b, a)


def _make_group(o, d, ch, hs, scs):
    reasons = []
    conf = "definite"
    sc = None
    if scs:
        rank = {"definite": 0, "probable": 1, "ambiguous": 2}
        sc, tier, off = sorted(scs, key=lambda t: (t[1], rank.get(t[0].confidence, 3), t[2], t[0].id))[0]
        dirn = sc.d
        if tier == 1:
            conf = "probable"
            reasons.append(f"screw {sc.solid} is parallel to the holes but {off:.4f} off their axis (inside the "
                           "radial clearance)")
        else:
            reasons.append(f"screw {sc.solid} lies on the axis (within {TOL_LINE_MM} mm, {TOL_LINE_RAD} rad)")
        if len(scs) > 1:
            conf = "ambiguous"
            reasons.append("several screws on one axis: " + ", ".join(t[0].solid for t in scs))
    else:
        det = [h.into for h in hs if h.entry_rule not in (None, "convention")]
        if det:
            v = sum(np.sign(float(np.dot(x, d))) for x in det)
            dirn = d if v > 0 else -d if v < 0 else -_canon(d)
        else:
            dirn = -_canon(d)
        reasons.append("no screw on this axis: coaxial holes only (a pin, a stack or an unfastened pattern)")
        conf = "probable"
    s_vals = []
    for t in ch:
        a, b = t[0], t[1]
        s_vals += [a, b]
    if float(np.dot(dirn, d)) > 0:
        start = min(s_vals)
    else:
        start = max(s_vals)
    ap = o + d * start
    mem = []
    for h in hs:
        a = float(np.dot(h.o + h.d * h.s_lo - ap, dirn))
        b = float(np.dot(h.o + h.d * h.s_hi - ap, dirn))
        a, b = min(a, b), max(a, b)
        mem.append((a, b, h))
    mem.sort(key=lambda t: (t[0], t[1], t[2].id))
    gaps = [mem[i + 1][0] - mem[i][1] for i in range(len(mem) - 1)]
    big = [g for g in gaps if g > TOL_S_MM]
    if big:
        reasons.append("axial gaps between consecutive holes: " + ", ".join(f"{g:.4f}" for g in big)
                       + (" (bridged by the screw)" if any(g > GROUP_GAP_MM for g in big) else ""))
    reasons.append(f"{len(hs)} coaxial round hole(s) in {len({h.solid for h in hs})} solid(s), axes within "
                   f"{TOL_LINE_MM} mm and {TOL_LINE_RAD} rad")
    grp = {"o": o, "d": d, "dir": dirn, "ap": ap, "members": mem, "screw": sc, "confidence": conf, "reasons": reasons,
           "id": f"group:{mem[0][2].id}"}
    return grp


def _group_json(g):
    return {"id": g["id"], "axis_point_mm": _p6(g["ap"]), "axis_direction": _d9(g["dir"]),
            "members": [{"hole": h.id, "solid": h.solid, "s0_mm": _r6(a), "s1_mm": _r6(b),
                         "diameter_mm": _r6(2 * h.r), "kind": h.kind} for a, b, h in g["members"]],
            "screw": g["screw"].solid if g["screw"] is not None else None,
            "screw_s_mm": ([_r6(float(np.dot(g["screw"].head_pt - g["ap"], g["dir"]))),
                            _r6(float(np.dot(g["screw"].tip_pt - g["ap"], g["dir"])))]
                           if g["screw"] is not None else None),
            "confidence": g["confidence"], "reasons": list(g["reasons"])}


# =============================================================================================
# PCB patterns
# =============================================================================================

def _plate(sd):
    """(normal, thickness, lo_offset, hi_offset, in-plane min, in-plane max, pure) of a plate-like solid, or None."""
    planes = sorted([r for r in sd.recs if r.kind == "plane"], key=lambda r: (-r.area, r.idx))
    if len(planes) < 2:
        return None
    big = planes[0]
    opp = [r for r in planes[1:6] if float(np.dot(r.n, big.n)) < -1 + 1e-9]
    if not opp:
        return None
    other = opp[0]
    t = abs(big.off + other.off)
    try:
        bb = _axis_bbox(sd.shape, np.zeros(3), big.n)
    except Exception:  # noqa: BLE001
        return None
    ext = bb[5] - bb[2]
    w = sorted([bb[3] - bb[0], bb[4] - bb[1]])
    pure = abs(ext - t) <= 1e-3
    if t <= 0 or t > 0.25 * w[0] or t > 6.0:
        return None
    n = _canon(big.n)
    lo = min(big.off * float(np.dot(big.n, n)), -other.off * float(np.dot(big.n, n)))
    return {"n": n, "t": t, "lo": lo, "hi": lo + t, "w": w, "pure": pure, "ext": ext}


def _pcb_patterns(solids, holes_by_solid, screws, all_holes, convex_by_solid):
    out = []
    for sd in solids:
        hs = [h for h in holes_by_solid.get(sd.key, []) if h.extra.get("shape") is None and h.kind == "through"]
        if len(hs) < 3:
            continue
        pl = _plate(sd)
        if pl is None:
            continue
        n = pl["n"]
        hs = [h for h in hs if _angle(h.d, n) <= TOL_PAR_RAD and abs(h.depth - pl["t"]) <= 0.01]
        if len(hs) < 3:
            continue
        board_holes = []
        small = set()
        for h in sorted(hs, key=lambda h: h.id):
            c = _foot(h.o, n)
            mounts = {}

            def consider(solid, kind, o, d, s0, s1, ref, r=None):
                if solid == sd.key or _angle(d, n) > TOL_PAR_RAD:
                    return
                off = _line_dist(c, n, o)
                if off > h.r + TOL_LINE_MM:
                    return
                if r is not None and r < 0.5 * h.r:
                    small.add(solid)          # a cord or a pin much thinner than the hole: not a mount
                    return
                a = float(np.dot(o + d * s0, n))
                b = float(np.dot(o + d * s1, n))
                a, b = min(a, b), max(a, b)
                if b < pl["lo"] - MOUNT_REACH_MM or a > pl["hi"] + MOUNT_REACH_MM:
                    return
                cur = mounts.get(solid)
                if cur is None or off < cur["offset"] - 1e-12:
                    mounts[solid] = {"offset": off, "kind": kind, "ref": ref, "span": (a, b)}
            for sc in screws:
                consider(sc.solid, "screw", sc.tip_pt, _unit(sc.head_pt - sc.tip_pt), 0.0,
                         float(np.linalg.norm(sc.head_pt - sc.tip_pt)), sc.id, sc.r_s)
            for oh in all_holes:
                if oh.extra.get("shape") is None:
                    consider(oh.solid, "hole", oh.o, oh.d, oh.s_lo, oh.s_hi, oh.id, oh.r)
            for key, segs in convex_by_solid.items():
                for s in segs:
                    if s.kind == "cylinder" and s.full:
                        consider(key, "boss", s.o, s.d, s.s0, s.s1, None, s.r0)
            board_holes.append((h, mounts))
        mounted = [(h, m) for h, m in board_holes if m]
        if len(mounted) < 3:
            continue
        reasons = [f"plate {pl['t']:.4f} thick ({pl['w'][0]:.3f} x {pl['w'][1]:.3f} in plane) with {len(mounted)} "
                   "through holes normal to it, each coaxial (within its radius) with a feature of another solid "
                   "that reaches the board (screw shank, hole or boss)"]
        conf = "definite"
        if not (0.4 <= pl["t"] <= 2.5):
            conf = "probable" if pl["t"] <= 3.2 else "ambiguous"
            reasons.append(f"thickness {pl['t']:.4f} is outside the usual PCB range 0.4 to 2.5 mm")
        if not pl["pure"]:
            conf = "probable" if conf == "definite" else conf
            reasons.append(f"something on the solid stands {pl['ext'] - pl['t']:.4f} off the plate faces")
        offs = [m["offset"] for _, ms in mounted for m in ms.values()]
        if offs and max(offs) > TOL_LINE_MM:
            reasons.append(f"largest mount offset from its board hole axis: {max(offs):.4f} mm (measured, not judged)")
        lbl = (sd.label or "").lower()
        if any(k in lbl for k in ("pcb", "board", "carrier")):
            reasons.append(f"the solid's name ({sd.label}) also suggests a board (a name is not geometry)")
        if small:
            reasons.append(f"features thinner than half the hole radius are not mounts: {', '.join(sorted(small))}")
        unmounted = [h for h, m in board_holes if not m]
        if unmounted:
            reasons.append(f"{len(unmounted)} other through hole(s) of the board have no mount: not in the pattern")
        # normal: away from the support side (toward the screw heads)
        sgn = 0.0
        for _, ms in mounted:
            for m in ms.values():
                a, b = m["span"]
                if m["kind"] == "screw":
                    continue
                mid = (a + b) / 2.0
                sgn += 1.0 if mid < (pl["lo"] + pl["hi"]) / 2.0 else -1.0
        heads = [sc for sc in screws if any(m["kind"] == "screw" and m["ref"] == sc.id
                                            for _, ms in mounted for m in ms.values())]
        if heads:
            v = sum(-float(np.dot(sc.d, n)) for sc in heads)
            normal = n if v >= 0 else -n
        else:
            normal = n if sgn >= 0 else -n
        out.append({"id": f"pcb:{sd.key}", "board": sd.key, "holes": [h.id for h, _ in mounted],
                    "mounts": sorted([{"solid": k, "hole": (m["ref"] if m["kind"] == "hole" else None),
                                       "board_hole": h.id, "feature": m["kind"], "offset_mm": _r6(m["offset"])}
                                      for h, ms in mounted for k, m in ms.items()],
                                     key=lambda x: (x["board_hole"], x["solid"])),
                    "normal": _d9(normal), "thickness_mm": _r6(pl["t"]),
                    "hole_diameters_mm": sorted({_r6(2 * h.r) for h, _ in mounted}),
                    "confidence": conf, "reasons": reasons})
    return out


# =============================================================================================
# hinges
# =============================================================================================

def _hinges(convex_by_solid, concave_by_solid, screw_solids, screw_lines):
    pins = []
    for key, segs in convex_by_solid.items():
        for s in segs:
            if s.kind == "cylinder" and s.full:
                pins.append((key, s))
    bores = []
    for key, segs in concave_by_solid.items():
        for s in segs:
            if s.kind == "cylinder" and s.cover >= math.pi - HALF_TURN_TOL:
                bores.append((key, s))
    notes = collections.Counter()
    found = {}
    if not pins or not bores:
        return [], notes
    BO = np.array([_foot(s.o, s.d) for _, s in bores])
    BD = np.array([s.d for _, s in bores])
    BR = np.array([s.r0 for _, s in bores])
    for pk, p in pins:
        c = np.abs(BD @ p.d)
        cand = np.nonzero(c >= math.cos(TOL_PAR_RAD))[0]
        if not len(cand):
            continue
        for j in cand:
            bk, b = bores[j]
            if bk == pk:
                continue
            g = BR[j] - p.r0
            if g < HINGE_GAP_MIN_MM or g > max(HINGE_GAP_MAX_MM, 0.1 * p.r0):
                continue
            off = _line_dist(p.o, p.d, BO[j])
            if off > max(g, 0.0) + TOL_LINE_MM:
                continue
            ba, bb_ = _in_frame(b, p.o, p.d)
            ov = min(bb_, p.s1) - max(ba, p.s0)
            if ov <= 0.1:
                continue
            if pk in screw_solids:
                notes["screw_in_hole"] += 1
                continue
            if any(_same_line(o, d, p.o, p.d, 10 * TOL_LINE_MM, TOL_PAR_RAD) for o, d in screw_lines):
                notes["fastened_axis"] += 1
                continue
            k = (pk, bk)
            rec = found.setdefault(k, {"pin": pk, "bore": bk, "pairs": []})
            rec["pairs"].append((p, b, g, off, ov, (max(ba, p.s0) + min(bb_, p.s1)) / 2.0))
    out = []
    pins_of = collections.defaultdict(set)
    for (pk, bk) in found:
        pins_of[pk].add(bk)
    for (pk, bk), rec in sorted(found.items()):
        pairs = rec["pairs"]
        p0 = pairs[0][0]
        gmin = min(t[2] for t in pairs)
        offmax = max(t[3] for t in pairs)
        ovsum = sum(t[4] for t in pairs)
        pf = sorted({i for t in pairs for i in t[0].faces})
        bf = sorted({i for t in pairs for i in t[1].faces})
        full = all(t[1].full for t in pairs)
        b0 = sorted(pairs, key=lambda t: (t[1].faces[0]))[0]
        # near point: on the pin surface, at the middle of the first overlap, toward the bore face's material side
        X, Y = _frame(b0[1].d)
        mdir = _mid_dir(b0[1]) if not b0[1].full else X
        near = b0[0].o + b0[0].d * b0[5] + p0.r0 * mdir
        reasons = [f"convex cylinder of {pk} (R {p0.r0:.4f}, faces {', '.join(map(str, pf))}) coaxial with a concave "
                   f"cylinder of {bk} (faces {', '.join(map(str, bf))}), radial gap {gmin:.4f}, axial overlap "
                   f"{ovsum:.4f}", "motion intent is unknown from geometry: a fixed pin and a bearing look alike"]
        if gmin > 1e-6 and full:
            conf = "probable"
            reasons.append("running clearance: the pair can turn about the axis")
        else:
            conf = "ambiguous"
            if gmin <= 1e-6 and gmin >= -1e-6:
                reasons.append("line-to-line (radial gap 0): a press fit or a nominal bearing fit")
            elif gmin < 0:
                reasons.append(f"interference {-gmin:.4f}: a press fit")
            if not full:
                reasons.append("the concave side is open (covers less than the full turn): a clip or socket")
        if offmax > TOL_LINE_MM:
            reasons.append(f"axes {offmax:.4f} apart (inside the clearance)")
        others = sorted(pins_of[pk] - {bk})
        if others:
            reasons.append(f"{pk} also sits in {', '.join(others)}: those parts may turn relative to {bk} "
                           "about this axis")
        d = _canon(p0.d)
        ap = _foot(p0.o, d)
        out.append({"id": f"hinge:{pk}|{bk}", "solids": [pk, bk], "pin": pk, "bore": bk,
                    "axis_point_mm": _p6(ap), "axis_direction": _d9(d), "faces": {pk: pf, bk: bf},
                    "radius_mm": _r6(p0.r0), "radial_gap_mm": _r6(gmin), "axial_overlap_mm": _r6(ovsum),
                    "near_point_mm": _p6(near), "confidence": conf, "reasons": reasons})
    return out, notes


# =============================================================================================
# planar contacts, mounting surfaces, slides
# =============================================================================================

def _common_area(fa, fb, shift):
    """Exact common area of two planar faces once fb is moved by `shift` (onto fa's plane). None if the Boolean
    fails."""
    try:
        b = fb
        if shift is not None and float(np.linalg.norm(shift)) > 1e-12:
            tr = gp_Trsf()
            tr.SetTranslation(gp_Vec(*[float(c) for c in shift]))
            b = fb.Moved(TopLoc_Location(tr))
        op = BRepAlgoAPI_Common()
        la, lb = TopTools_ListOfShape(), TopTools_ListOfShape()
        la.Append(fa)
        lb.Append(b)
        op.SetArguments(la)
        op.SetTools(lb)
        op.SetFuzzyValue(1e-6)
        op.SetRunParallel(False)
        op.Build()
        if not op.IsDone():
            return None
        return _shape_area(op.Shape())
    except Exception:  # noqa: BLE001
        return None


def _plane_pairs(solids, deadline, notes):
    """Anti-parallel planar face pairs of different solids within GUIDE_GAP_MM with a positive common area:
    [(a_key, a_idx, b_key, b_idx, gap, area)], a_key < b_key in model order. Returns (pairs, truncated)."""
    pl = {}
    for sd in solids:
        rs = [r for r in sd.recs if r.kind == "plane"]
        if rs:
            pl[sd.key] = (rs, np.array([r.n for r in rs]), np.array([r.off for r in rs]),
                          np.array([r.bbox for r in rs]))
    order = [sd for sd in solids if sd.key in pl]
    out = []
    for i, A in enumerate(order):
        ra, na, oa, ba = pl[A.key]
        for B in order[i + 1:]:
            if _bbox_gap(A.bbox, B.bbox) > GUIDE_GAP_MM + 1e-6:
                continue
            if time.time() > deadline:
                return out, True
            rb, nb, ob, bbx = pl[B.key]
            dots = na @ nb.T
            ii, jj = np.nonzero(dots <= -1.0 + 1e-9)
            if not len(ii):
                continue
            gaps = -(oa[ii] + ob[jj])
            keep = (gaps >= -CONTACT_GAP_MM) & (gaps <= GUIDE_GAP_MM + 1e-9)
            ii, jj, gaps = ii[keep], jj[keep], gaps[keep]
            if not len(ii):
                continue
            with G.LOCK:
                for a, b, g in zip(ii.tolist(), jj.tolist(), gaps.tolist()):
                    bxa, bxb = ba[a], bbx[b]
                    if _bbox_gap(bxa, bxb) > max(g, 0.0) + 2 * CONTACT_GAP_MM:
                        continue
                    # in-plane overlap of the boxes (cheap reject before the Boolean)
                    n = na[a]
                    lo = np.maximum(bxa[:3], bxb[:3]) - 1e-6
                    hi = np.minimum(bxa[3:], bxb[3:]) + 1e-6
                    span = hi - lo + np.abs(n) * (abs(g) + 1.0)
                    if np.any(span <= 0):
                        continue
                    shift = None if abs(g) <= 1e-12 else -g * n
                    area = _common_area(ra[a].face, rb[b].face, shift)
                    notes["booleans"] += 1
                    if area is None:
                        notes["boolean_failed"] += 1
                        out.append((A.key, ra[a].idx, B.key, rb[b].idx, g, None, n))
                    elif area > MIN_AREA_MM2:
                        out.append((A.key, ra[a].idx, B.key, rb[b].idx, g, area, n))
    return out, False


def _surfaces(pairs, sds):
    """Mounting surfaces from the contacts (|gap| <= CONTACT_GAP_MM), one per (solid, plane), both sides."""
    per = collections.defaultdict(list)       # (solid, plane key) -> contacts
    for ak, ai, bk, bi, g, area, n in pairs:
        if abs(g) > CONTACT_GAP_MM:
            continue
        for (s, i, o, j, nn) in ((ak, ai, bk, bi, n), (bk, bi, ak, ai, -n)):
            r = sds[s].rec(i)
            per[(s, tuple(np.round(r.n, 6)), round(r.off, 4))].append((i, o, j, g, area))
    out = []
    for (s, nk, offk), lst in per.items():
        faces = sorted({t[0] for t in lst})
        r0 = sds[s].rec(faces[0])
        by = collections.defaultdict(list)
        for i, o, j, g, area in lst:
            by[o].append((j, g, area, i))
        contacts = []
        conf = "definite"
        reasons = [f"planar face(s) {', '.join(map(str, faces))} of {s} on one plane, in area contact with "
                   f"{len(by)} other solid(s): opposite normals, gap <= {CONTACT_GAP_MM} mm, positive common area "
                   "(BRepAlgoAPI_Common)"]
        for o in sorted(by):
            js = by[o]
            g = max((t[1] for t in js), key=abs)
            areas = [t[2] for t in js]
            area = None if any(a is None for a in areas) else sum(areas)
            if area is None:
                conf = "ambiguous"
                reasons.append(f"the common area with {o} could not be computed (Boolean failed)")
            elif abs(g) > 1e-6:
                conf = "probable" if conf == "definite" else conf
            big = max(js, key=lambda t: (t[2] or 0.0, -t[3], -t[0]))
            contacts.append({"solid": o, "faces": sorted({t[0] for t in js}), "gap_mm": _r6(g),
                             "overlap_area_mm2": _r6(area), "point_mm": None, "_pair": (s, big[3], o, big[0])})
        if any(abs(c["gap_mm"]) > 1e-6 for c in contacts):
            reasons.append("some contacts are not exactly coplanar (gap up to "
                           f"{max(abs(c['gap_mm']) for c in contacts):.6f} mm)")
        out.append({"id": f"surface:{s}:{faces[0]}", "solid": s, "faces": faces, "normal": _d9(r0.n),
                    "offset_mm": _r6(r0.off), "area_mm2": _r6(sum(sds[s].rec(i).area for i in faces)),
                    "contacts": contacts, "confidence": conf, "reasons": reasons})
    return out


def _slides(pairs, sds, linked):
    """Slide candidates of one solid pair from its planar relations (contacts and guide faces with clearance).

    Every relation is one-sided: A may move along d only if d . n <= 0 for each of A's outward normals n (moving
    into a face is blocked, moving away is free). Candidate directions are the common lines of two non-parallel
    relation planes (or, for a part captured between opposed parallel planes, the directions in that plane). A
    direction is kept when it is admissible and A keeps sliding on at least one face it touches (d . n = 0 for a
    contact): that is a slide. With no contact at all but guides parallel to d it is an ambiguous channel. When every
    contact separates (d . n < 0) it is a lift-off, not a slide."""
    per = collections.defaultdict(list)
    rel = collections.defaultdict(list)            # solid -> [(other, its outward normal, gap)] over all solids
    for ak, ai, bk, bi, g, area, n in pairs:
        if area is None:
            continue
        per[(ak, bk)].append((ai, bi, g, area, np.asarray(n)))
        rel[ak].append((bk, np.asarray(n), g))
        rel[bk].append((ak, -np.asarray(n), g))
    out, notes = [], collections.Counter()
    for (ak, bk), lst in sorted(per.items()):
        ns = [t[4] for t in lst]
        uniq = []
        for x in ns:
            if not any(float(np.dot(x, y)) > 1 - 1e-9 for y in uniq):
                uniq.append(x)
        two_sided = any(float(np.dot(x, y)) < -1 + 1e-9 for x in uniq for y in uniq)
        sv = np.linalg.svd(np.array(uniq), compute_uv=False)
        rank = int(np.sum(sv > 1e-6))
        if rank == 1 and not two_sided:
            continue                                  # one resting plane: a seat (lift-off), not a guided slide
        plane_mode = rank == 1
        cands = []
        if plane_mode:
            x, y = _frame(uniq[0])
            cands = [x, y]
        else:
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    c = np.cross(uniq[i], uniq[j])
                    if float(np.linalg.norm(c)) > 1e-6:
                        for v in (_unit(c), -_unit(c)):
                            if not any(float(np.dot(v, w)) > 1 - 1e-9 for w in cands):
                                cands.append(v)
        kept = []
        for dv in cands:
            if not plane_mode and any(float(np.dot(dv, n)) > 1e-9 for n in ns):
                continue
            slid = [t for t in lst if abs(float(np.dot(dv, t[4]))) <= 1e-9]
            touching = [t for t in slid if abs(t[2]) <= CONTACT_GAP_MM]
            contacts = [t for t in lst if abs(t[2]) <= CONTACT_GAP_MM]
            if touching:
                kept.append((dv, "contact", slid))
            elif not contacts and slid:
                kept.append((dv, "guide", slid))
        if not kept:
            continue
        if linked.get(frozenset((ak, bk))):
            notes["linked"] += 1
            continue
        va, vb = sds[ak].volume or 0.0, sds[bk].volume or 0.0
        moving, base = (ak, bk) if va <= vb else (bk, ak)
        sgn = 1.0 if moving == ak else -1.0
        # the moving part must be free of every solid it touches or is guided by, not only of the base
        blocked = set()
        free = []
        for k in kept:
            senses = [k[0], -k[0]] if plane_mode else [k[0]]
            for v in senses:
                e = sgn * v
                hit = [o for o, nn, g in rel[moving] if o != base and float(np.dot(e, nn)) > 1e-9]
                if hit:
                    blocked.update(hit)
                else:
                    free.append((v, k[1], k[2]))
        if not free:
            notes["blocked"] += 1
            continue
        kept = free
        kind = "contact" if any(k[1] == "contact" for k in kept) else "guide"
        kept = [k for k in kept if k[1] == kind]
        dirs = sorted((_d9(sgn * k[0]) for k in kept), key=lambda v: [-c for c in v])
        slid = {(t[0], t[1]) for k in kept for t in k[2]}
        tight = [t for t in lst if (t[0], t[1]) in slid and abs(t[2]) <= CONTACT_GAP_MM]
        clamped = any(float(np.dot(x[4], y[4])) < -1 + 1e-9 for x in tight for y in tight)
        reasons = []
        if plane_mode:
            reasons.append("captured between two opposed parallel planes (a channel): free to translate in that plane "
                           "(the two directions given span it)")
        else:
            reasons.append("planar relations on non-parallel planes leave a translation along their common line; "
                           "each relation is one-sided (the part may leave a face, not enter it)")
            if len(dirs) == 1:
                reasons.append("only one sense is free: the other runs into a face")
        if blocked:
            reasons.append("some senses are blocked by other solids the part touches: " + ", ".join(sorted(blocked)))
        if kind == "contact" and clamped:
            conf = "ambiguous"
            reasons.append("in contact on two opposed faces with no clearance: a press fit or a nominal sliding fit")
        elif kind == "contact":
            conf = "probable"
            reasons.append(f"the part keeps sliding on {sum(1 for t in lst if (t[0], t[1]) in slid and abs(t[2]) <= CONTACT_GAP_MM)} "
                           f"contact face pair(s); guide faces with clearance <= {GUIDE_GAP_MM} mm bound it")
        else:
            conf = "ambiguous"
            reasons.append("no face is in contact (all guide faces have clearance): the part's support is elsewhere")
        reasons.append("whether the part is meant to slide is not known from geometry")
        planes = collections.defaultdict(lambda: {"a": set(), "b": set(), "g": [], "n": None, "off": None})
        for ai, bi, g, area, n in lst:
            if (ai, bi) not in slid:
                continue
            rm = sds[moving].rec(ai if moving == ak else bi)
            k = (tuple(np.round(rm.n, 6)), round(rm.off, 4))
            p = planes[k]
            p["a"].add(ai)
            p["b"].add(bi)
            p["g"].append(g)
            p["n"], p["off"] = rm.n, rm.off
            if p.get("best") is None or area > p["best"][0]:
                p["best"] = (area, ai, bi, g)
        pl = sorted(planes.values(), key=lambda p: (min(abs(g) for g in p["g"]) > CONTACT_GAP_MM,
                                                    min(p["a"] if moving == ak else p["b"])))
        out.append({"id": f"slide:{ak}|{bk}", "solids": [moving, base], "moving_guess": moving,
                    "planes": [{"normal": _d9(p["n"]), "offset_mm": _r6(p["off"]),
                                "gap_mm": _r6(max(p["g"], key=abs)),
                                "faces": {ak: sorted(p["a"]), bk: sorted(p["b"])},
                                "points_mm": {ak: None, bk: None},
                                "_pair": (ak, p["best"][1], bk, p["best"][2], p["best"][3])} for p in pl],
                    "normals_of": moving, "directions": dirs, "in_plane": plane_mode, "confidence": conf,
                    "reasons": reasons})
    return out, notes


# =============================================================================================
# points on faces (for suggestion drafts; the lead re-resolves them with the checker's resolver)
# =============================================================================================

def _common_point(sa, ia, sb, ib, g, n):
    """A point inside the common region of two anti-parallel planar faces, on sa's face (exact Boolean of the faces,
    then an interior point of its largest face); and the same point carried onto sb's face (+ g n)."""
    try:
        fa, fb = sa.faces[ia - 1], sb.faces[ib - 1]
        b = fb
        if abs(g) > 1e-12:
            tr = gp_Trsf()
            tr.SetTranslation(gp_Vec(*[float(-g * c) for c in n]))
            b = fb.Moved(TopLoc_Location(tr))
        op = BRepAlgoAPI_Common()
        la, lb = TopTools_ListOfShape(), TopTools_ListOfShape()
        la.Append(fa)
        lb.Append(b)
        op.SetArguments(la)
        op.SetTools(lb)
        op.SetFuzzyValue(1e-6)
        op.SetRunParallel(False)
        op.Build()
        if not op.IsDone():
            return None, None
        best = None
        e = TopExp_Explorer(op.Shape(), TopAbs_FACE)
        while e.More():
            f = _face(e.Current())
            e.Next()
            ar = _face_area(f)
            if best is None or ar > best[0]:
                best = (ar, f)
        if best is None:
            return None, None
        p = _face_point(best[1], 5)
        if p is None:
            return None, None
        return p, p + g * np.asarray(n)
    except Exception:  # noqa: BLE001
        return None, None


def _face_point(f, n=7):
    """A point inside the face, away from its boundary: the IN point of an n x n UV grid that is farthest from the
    face's edges (exact classification and distances). Thin faces get finer grids (up to 41 x 41)."""
    try:
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        s = BRepAdaptor_Surface(f, True)
        for k in sorted({n, 15, 41}):
            best = None
            for i in range(k):
                for j in range(k):
                    u = u0 + (u1 - u0) * (i + 0.5) / k
                    v = v0 + (v1 - v0) * (j + 0.5) / k
                    fc = BRepClass_FaceClassifier()
                    fc.Perform(f, gp_Pnt2d(u, v), 1e-7)
                    if fc.State() != TopAbs_IN:
                        continue
                    p = s.Value(u, v)
                    vx = BRepBuilderAPI_MakeVertex(p).Vertex()
                    dd = None
                    e = TopExp_Explorer(f, TopAbs_EDGE)
                    while e.More():
                        ds = BRepExtrema_DistShapeShape(vx, e.Current())
                        if ds.IsDone():
                            dd = ds.Value() if dd is None else min(dd, ds.Value())
                        e.Next()
                    if dd is not None and (best is None or dd > best[0] + 1e-12):
                        best = (dd, _xyz(p))
            if best is not None:
                return best[1]
        return None
    except Exception:  # noqa: BLE001
        return None


# =============================================================================================
# recognize
# =============================================================================================

def recognize(model_id: str, *, budget_s: float = 120.0) -> dict:
    """Feature report of a loaded model (geometry.get_model). Deterministic; cached per (model_id, budget)."""
    if not isinstance(budget_s, (int, float)) or isinstance(budget_s, bool) or not budget_s > 0:
        raise ValueError(f"budget_s must be a positive number of seconds, not {budget_s!r}")
    key = (model_id, float(budget_s))
    with G.LOCK:
        m = G.get_model(model_id)
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            out = copy.deepcopy(hit)
            out["cached"] = True
            return out
        info = m.info or {}
        meta = {s["key"]: s for s in info.get("solids", [])}
        files = [{"path": f.get("path"), "sha256": f.get("sha256")} for f in info.get("files", [])]
        keys = list(m.leaves)
    t0 = time.time()
    deadline = t0 + float(budget_s)
    notes, stages_skipped, errors = [], [], []
    truncated = False
    sds = collections.OrderedDict()
    unsupported = []
    counts = collections.Counter()
    # ---- 1. faces
    for k in keys:
        if time.time() > deadline:
            truncated = True
            stages_skipped.append(f"face analysis stopped after {len(sds)} of {len(keys)} solids")
            break
        with G.LOCK:
            lf = m.leaf(k)
            mt = meta.get(k, {})
            sd = _Solid(k, mt.get("selector", lf.path), lf.label, lf.shape, m.faces_of(k),
                        mt.get("bbox_mm") or G.exact_bbox(lf.shape), mt.get("volume_mm3"))
            sd.recs = [_analyse_face(i, f) for i, f in enumerate(sd.faces, 1)]
        for r in sd.recs:
            counts[r.kind if r.kind != "unsupported" else (r.geom or "other")] += 1
            if r.kind == "unsupported":
                unsupported.append({"solid": k, "face_index": r.idx, "surface": r.geom or "other",
                                    "reason": (f"face analysis failed: {r.err}" if r.err else
                                               f"{r.geom or 'other'} surfaces are not analysed by feature recognition: "
                                               "a feature made of them (a modelled thread, a freeform hole or head) "
                                               "is not reported")})
        sds[k] = sd
    # ---- 2. coaxial segments, holes, screws
    concave_by, convex_by, holes_by = {}, {}, {}
    holes, screws = [], []
    hstats = collections.Counter()
    for k, sd in sds.items():
        if time.time() > deadline:
            truncated = True
            stages_skipped.append(f"hole and screw recognition stopped at {k}")
            break
        try:
            with G.LOCK:
                cc, cv = _segments(sd)
                hs, st = _holes_of(sd, cc)
                sc = _screw_of(sd, cc, cv) if cv else None
        except Exception as e:  # noqa: BLE001 - one solid's failure is reported, never silent and never fatal
            errors.append({"stage": "holes and screws", "solid": k, "error": f"{type(e).__name__}: {e}"})
            continue
        concave_by[k], convex_by[k] = cc, cv
        hstats.update(st)
        holes_by[k] = hs
        holes.extend(hs)
        if sc is not None:
            screws.append(sc)
    # ---- 3. hole groups
    groups, gnotes = _hole_groups(holes, screws)
    for g in groups:
        if g["screw"] is not None:
            g["screw"].group = g["id"]
            # through holes whose entry side was only a convention take the screw's side
            for a, b, h in g["members"]:
                if h.kind == "through" and h.entry_rule == "convention":
                    _reorient(h, g["dir"], g["screw"].solid)
    # ---- 4. PCB patterns
    pcbs = []
    if not truncated:
        try:
            with G.LOCK:
                pcbs = _pcb_patterns(list(sds.values()), holes_by, screws, holes, convex_by)
        except Exception as e:  # noqa: BLE001
            errors.append({"stage": "pcb patterns", "solid": None, "error": f"{type(e).__name__}: {e}"})
    # ---- 5. hinges
    screw_solids = {sc.solid for sc in screws}
    screw_lines = [(g["o"], g["d"]) for g in groups if g["screw"] is not None]
    hinges, hn = [], collections.Counter()
    if not truncated:
        try:
            hinges, hn = _hinges(convex_by, concave_by, screw_solids, screw_lines)
        except Exception as e:  # noqa: BLE001
            errors.append({"stage": "hinges", "solid": None, "error": f"{type(e).__name__}: {e}"})
    # ---- 6. planar contacts, mounting surfaces, slides
    surfaces, slides, sn = [], [], collections.Counter()
    pnotes = collections.Counter()
    if not truncated:
        pairs, cut = _plane_pairs(list(sds.values()), deadline, pnotes)
        if cut:
            truncated = True
            stages_skipped.append("planar contact search stopped by the budget: mounting surfaces and slides are "
                                  "incomplete")
        surfaces = _surfaces(pairs, sds)
        linked = {}
        for g in groups:
            if g["screw"] is not None:
                ss = {h.solid for _, _, h in g["members"]} | {g["screw"].solid}
                for a in ss:
                    for b in ss:
                        if a != b:
                            linked[frozenset((a, b))] = "screw"
        pin_parts = collections.defaultdict(set)
        for hg in hinges:
            pin_parts[hg["pin"]].add(hg["bore"])
            linked[frozenset((hg["pin"], hg["bore"]))] = "pin"
        for pk, bs in pin_parts.items():
            for a in bs:
                for b in bs:
                    if a != b:
                        linked[frozenset((a, b))] = "pin"
        slides, sn = _slides(pairs, sds, linked)
    else:
        stages_skipped.append("planar contacts, mounting surfaces and slides not searched (budget)")
    # ---- 7. points on the faces suggestions bind
    want = set()
    for sc in screws:
        for i in (sc.shank_face, sc.head_top_face, sc.head_cyl_face):
            if i:
                want.add((sc.solid, i))
    for hg in hinges:
        for s, fs in hg["faces"].items():
            want.add((s, fs[0]))
    fastened = {frozenset(k) for k, v in linked.items() if v == "screw"} if not truncated else set()
    pnorm = {}
    for ak_, ai_, bk_, bi_, g_, area_, n_ in (pairs if not truncated or surfaces else []):
        pnorm[(ak_, ai_, bk_, bi_)] = (g_, n_)
        pnorm[(bk_, bi_, ak_, ai_)] = (g_, -np.asarray(n_))
    for sf in surfaces:
        for c in sf["contacts"]:
            sa_, ia_, sb_, ib_ = c.pop("_pair")
            c["point_faces"] = [ia_, ib_]
            if (frozenset((sa_, sb_)) in fastened or any(sl_ for sl_ in slides if set(sl_["solids"]) == {sa_, sb_})) \
                    and time.time() <= deadline:
                g_, n_ = pnorm[(sa_, ia_, sb_, ib_)]
                with G.LOCK:
                    pa, _pb = _common_point(sds[sa_], ia_, sds[sb_], ib_, g_, n_)
                c["point_mm"] = _p6(pa) if pa is not None else None
    for sl in slides:
        for p in sl["planes"]:
            sa_, ia_, sb_, ib_, g_ = p.pop("_pair")
            p["point_faces"] = {sa_: ia_, sb_: ib_}
            if time.time() <= deadline:
                _g, n_ = pnorm[(sa_, ia_, sb_, ib_)]
                with G.LOCK:
                    pa, pb = _common_point(sds[sa_], ia_, sds[sb_], ib_, _g, n_)
                p["points_mm"] = {sa_: _p6(pa) if pa is not None else None, sb_: _p6(pb) if pb is not None else None}
    face_points = []
    for s, i in sorted(want):
        if time.time() > deadline:
            truncated = True
            stages_skipped.append("face points for suggestions incomplete (budget)")
            break
        with G.LOCK:
            p = _face_point(sds[s].faces[i - 1])
        face_points.append({"solid": s, "face_index": i, "point_mm": _p6(p) if p is not None else None})
    # ---- report
    sel = {k: sd.selector for k, sd in sds.items()}
    notes.append(f"{sum(counts.values())} faces in {len(sds)} solids: "
                 + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())))
    if hstats["partial_concave"]:
        notes.append(f"{hstats['partial_concave']} concave partial cylinder(s) covering half a turn or less (fillets, "
                     "rounds, notches, slot ends not paired) are not holes")
    if hstats["cone_only"]:
        notes.append(f"{hstats['cone_only']} coaxial concave cone stack(s) without a cylinder (dimples, conical "
                     "recesses) are not reported as holes")
    if gnotes["coaxial_apart"]:
        notes.append(f"{gnotes['coaxial_apart']} coaxial hole chain(s) more than {GROUP_GAP_MM} mm from the next hole "
                     "on their axis and without a screw were not grouped")
    if hn["screw_in_hole"]:
        notes.append(f"{hn['screw_in_hole']} screw shank / head in a coaxial hole not reported as hinge candidates")
    if hn["fastened_axis"]:
        notes.append(f"{hn['fastened_axis']} pin-in-bore pair(s) on a screwed joint's axis (e.g. a spacer in its "
                     "cup) not reported as hinge candidates")
    if sn["blocked"]:
        notes.append(f"{sn['blocked']} guided pair(s) whose free directions are all blocked by a third solid the "
                     "moving part touches are not reported as slides")
    if sn["linked"]:
        notes.append(f"{sn['linked']} planar guide pair(s) between solids joined by a screw or a pin not reported as "
                     "slides")
    if pnotes["boolean_failed"]:
        notes.append(f"{pnotes['boolean_failed']} contact area Boolean(s) failed: those contacts carry "
                     "overlap_area_mm2 null")
    notes.append(f"tolerances: axis {TOL_LINE_MM} mm / {TOL_LINE_RAD} rad, radius {TOL_R_MM} mm, contact gap "
                 f"{CONTACT_GAP_MM} mm, guide gap {GUIDE_GAP_MM} mm, hole-group axial gap {GROUP_GAP_MM} mm")
    notes.extend(stages_skipped)
    if errors:
        notes.append(f"{len(errors)} recognition error(s): the affected solids or stages are missing from this report "
                     "(see errors)")
    report = {
        "kind": "workbench.features", "version": 1, "model_id": model_id, "files": files,
        "seconds": round(time.time() - t0, 3), "method": METHOD, "label": LABEL,
        "holes": sorted((_hole_json(h, sel[h.solid]) for h in holes), key=lambda x: x["id"]),
        "hole_groups": sorted((_group_json(g) for g in groups), key=lambda x: x["id"]),
        "mounting_surfaces": sorted(surfaces, key=lambda x: x["id"]),
        "screw_candidates": sorted((_screw_json(s, sel[s.solid]) for s in screws), key=lambda x: x["id"]),
        "pcb_patterns": [_pcb_json(p, sel) for p in pcbs],      # review12 D8: dicts are not orderable; sorted by id below
        "hinge_candidates": sorted(hinges, key=lambda x: x["id"]),
        "slide_candidates": sorted(slides, key=lambda x: x["id"]),
        "unsupported": sorted(unsupported, key=lambda x: (x["solid"], x["face_index"])),
        "face_points": face_points, "errors": errors,
        "notes": notes, "truncated": bool(truncated), "budget_s": float(budget_s), "cached": False,
    }
    report["pcb_patterns"] = sorted(report["pcb_patterns"], key=lambda x: x["id"])
    with G.LOCK:
        _CACHE[key] = copy.deepcopy(report)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return report


def _pcb_json(p, sel):
    q = dict(p)
    q["board_selector"] = sel.get(p["board"])
    return q


def _reorient(h, dirn, screw):
    """A through hole whose entry side was a convention takes the side its screw enters from."""
    want_lo = float(np.dot(dirn, h.d)) > 0
    entry = "lo" if want_lo else "hi"
    if entry != h.entry:
        h.entry = entry
        _orient(h, entry, h.extra["feats"])
    h.entry_rule = f"the side screw {screw} enters from"


def clear_cache():
    with G.LOCK:
        _CACHE.clear()


# =============================================================================================
# suggest
# =============================================================================================

FORM_ORDER = ["pcb_mounting", "fastener_joint", "tool_approach", "move", "swing", "slide", "lift_off", "clearance",
              "interference"]


def suggest(report: dict) -> list:
    """Suggested-check drafts from a recognize() report. Pure: reads the report only. Every engineering floor,
    band and range is null; measured values are given as measured."""
    if not isinstance(report, dict) or report.get("kind") != "workbench.features":
        raise ValueError("suggest() needs a workbench.features report from recognize()")
    pts = {(p["solid"], p["face_index"]): p["point_mm"] for p in report.get("face_points", [])}
    holes = {h["id"]: h for h in report.get("holes", [])}
    groups = {g["id"]: g for g in report.get("hole_groups", [])}
    out = []

    def face(role, solid, idx):
        return {"role": role, "solid": solid, "face_index": idx, "point_mm": pts.get((solid, idx))}

    def pface(role, solid, idx, p):
        return {"role": role, "solid": solid, "face_index": idx, "point_mm": p}

    def neg(vec):
        return [0.0 if c == 0 else -c for c in vec]

    def draft(form, fid, title, feature_ids, parts, faces, params, conf, reasons, ambiguities):
        missing = [f"{f['solid']} face {f['face_index']}" for f in faces if f["point_mm"] is None]
        if missing:
            ambiguities = list(ambiguities) + ["no interior point was computed for " + ", ".join(missing)
                                               + ": pick the face in the viewer"]
        return {"id": f"suggest:{form}:{fid}", "form": form, "title": title, "feature_ids": feature_ids,
                "parts": parts, "faces": faces, "params": params, "confidence": conf, "reasons": list(reasons),
                "ambiguities": list(ambiguities), "label": LABEL}

    # ---- PCB mounting
    for p in report.get("pcb_patterns", []):
        ds = [holes[h]["diameter_mm"] for h in p["holes"] if h in holes]
        mounts = sorted({m["solid"] for m in p["mounts"]})
        sdia = sorted({s["shank_diameter_mm"] for s in report.get("screw_candidates", []) if s["solid"] in mounts})
        out.append(draft("pcb_mounting", p["id"], f"PCB mounting holes of {p['board']}", [p["id"]] + p["holes"],
                         [{"role": "board", "solids": [p["board"]]}, {"role": "mounts", "solids": mounts}], [],
                         {"hole_diameter_range_mm": [min(ds), max(ds)] if ds else None,
                          "expected_holes": len(p["holes"]),
                          "screw_diameter_mm": sdia[0] if len(sdia) == 1 else None,
                          "normal": p["normal"], "min_radial_clearance_mm": None, "max_offset_mm": None,
                          "max_angle_deg": None, "max_seating_gap_mm": None},
                         p["confidence"], p["reasons"],
                         ["hole_diameter_range_mm is the measured range of these holes; widen it to the drawing's "
                          "tolerance"] + (["several screw diameters among the mounts"] if len(sdia) > 1 else [])))
    # ---- fastener joints, tool approach, screw withdrawal
    screws = {s["solid"]: s for s in report.get("screw_candidates", [])}
    for g in sorted(groups.values(), key=lambda g: g["id"]):
        sc = screws.get(g["screw"]) if g["screw"] else None
        if sc is None:
            continue
        mem = g["members"]
        tip = g["screw_s_mm"][1] if g.get("screw_s_mm") else None
        female_i = None
        if tip is not None:
            inside = [i for i, m in enumerate(mem) if m["s0_mm"] - 1e-6 <= tip <= m["s1_mm"] + 1e-6]
            female_i = inside[-1] if inside else None
        amb = []
        if female_i is None:
            female_i = len(mem) - 1
            amb.append("the screw tip is not inside any member: the female part is taken as the last one on the axis")
        if len(mem) == 1:
            amb.append("one hole only: the screw may clamp a part with no modelled hole")
        layers = [m for i, m in enumerate(mem) if i < female_i]
        fem = mem[female_i]
        ld = [m["diameter_mm"] for m in layers]
        amb.append("female kind (tapped hole, thread-forming pilot, nut, insert) is not known from geometry")
        out.append(draft("fastener_joint", g["id"], f"Fastener joint of {sc['solid']}", [g["id"], sc["id"]],
                         [{"role": "screw", "solids": [sc["solid"]]}]
                         + [{"role": "layer", "solids": [m["solid"]], "hole": m["hole"]} for m in layers]
                         + [{"role": "female", "solids": [fem["solid"]], "hole": fem["hole"]}], [],
                         {"screw_diameter_mm": sc["shank_diameter_mm"], "head_diameter_mm": sc["head_diameter_mm"],
                          "screw_length_mm": sc["length_mm"], "head": sc["head"],
                          "hole_diameter_range_mm": [min(ld), max(ld)] if ld else None,
                          "female_hole_diameter_mm": fem["diameter_mm"],
                          "axis_point_mm": g["axis_point_mm"], "axis_direction": g["axis_direction"],
                          "min_engagement_mm": None, "min_overlap_mm": None},
                         g["confidence"], g["reasons"], amb))
    for s in sorted(screws.values(), key=lambda s: s["id"]):
        axis_face = s["head_cylinder_face"] or s["shank_face"]
        faces = [face("axis_cylinder", s["solid"], axis_face)]
        amb = []
        if s["head_top_face"]:
            faces.append(face("target_plane", s["solid"], s["head_top_face"]))
        else:
            amb.append("no planar head top: pick the target face by hand")
        out.append(draft("tool_approach", s["id"], f"Driver access to {s['solid']}", [s["id"]],
                         [{"role": "screw", "solids": [s["solid"]]}], faces,
                         {"axis_point_mm": s["head_top_point_mm"], "axis_direction": s["axis_direction"],
                          "approach_direction": s["axis_direction"], "head_diameter_mm": s["head_diameter_mm"],
                          "tool_diameter_mm": None, "tool_length_mm": None, "from_mm": None, "to_mm": None,
                          "min_clearance_mm": None},
                         s["confidence"], s["reasons"],
                         amb + ["the tool (diameter, length) and the approach range are yours to set"]))
        g = groups.get(s["hole_group"]) if s["hole_group"] else None
        travel = s["length_mm"]
        amb2 = ["the stroke must at least clear the screw from its holes; the clearance floor is yours to set"]
        if g and g.get("screw_s_mm"):
            s_tip = g["screw_s_mm"][1]
            s_head = g["screw_s_mm"][0]
            first = min(m["s0_mm"] for m in g["members"])
            travel = max(0.0, s_tip - max(first, s_head))
        out.append(draft("move", f"withdraw:{s['id']}", f"Withdraw {s['solid']} along its axis", [s["id"]],
                         [{"role": "moving", "solids": [s["solid"]]}], [],
                         {"direction": neg(s["axis_direction"]), "travel_mm": round(travel, 6),
                          "from_mm": None, "to_mm": None, "min_clearance_mm": None},
                         s["confidence"], s["reasons"] + [
                             "travel_mm: from the tip to the entry of the first hole on the axis (the length to clear)"],
                         amb2))
    # ---- swing
    for h in report.get("hinge_candidates", []):
        a, b = h["pin"], h["bore"]
        out.append(draft("swing", h["id"], f"Rotation of {b} about {a}", [h["id"]],
                         [{"role": "moving", "solids": [b]}, {"role": "base", "solids": [a]}],
                         [face("interface", a, h["faces"][a][0]), face("interface", b, h["faces"][b][0])],
                         {"axis_point_mm": h["axis_point_mm"], "axis_direction": h["axis_direction"],
                          "radius_mm": h["radius_mm"], "radial_gap_mm": h["radial_gap_mm"], "from_deg": 0.0,
                          "to_deg": None, "min_clearance_mm": None},
                         h["confidence"], h["reasons"],
                         ["which part moves (the bored part is assumed) and the swing range are yours to set",
                          "from_deg 0 is the CAD pose"]))
    # ---- slides
    for sl in report.get("slide_candidates", []):
        if sl["confidence"] == "ambiguous":
            continue
        mv, bs = sl["solids"]
        p0 = sl["planes"][0]
        amb = ["which part moves is a guess (the smaller one)"]
        if len(sl["directions"]) > 1:
            amb.append("the part can translate in a plane: choose the direction")
        out.append(draft("slide", sl["id"], f"Slide of {mv} on {bs}", [sl["id"]],
                         [{"role": "moving", "solids": [mv]}, {"role": "base", "solids": [bs]}],
                         [pface("guide_moving", mv, p0["point_faces"][mv], p0["points_mm"][mv]),
                          pface("guide_base", bs, p0["point_faces"][bs], p0["points_mm"][bs])],
                         {"directions": sl["directions"],
                          "direction": sl["directions"][0] if len(sl["directions"]) == 1 else None,
                          "travel_mm": None, "to_mm": None, "min_clearance_mm": None},
                         sl["confidence"], sl["reasons"], amb + ["the travel is yours to set"]))
    # ---- lift-off of fastened parts (the screws come out first)
    fastened = collections.defaultdict(set)
    for g in groups.values():
        if g["screw"]:
            ss = {m["solid"] for m in g["members"]}
            for x in ss:
                fastened[x] |= ss - {x}
    seen = set()
    head_side = {}
    for g in groups.values():
        if g["screw"] and g["members"]:
            head_side[g["members"][0]["solid"]] = True
    for sf in report.get("mounting_surfaces", []):
        for c in sf["contacts"]:
            a, b = sf["solid"], c["solid"]
            if b not in fastened.get(a, ()) or not head_side.get(a) or head_side.get(b):
                continue
            k = (a, b)
            if k in seen:
                continue
            seen.add(k)
            out.append(draft("lift_off", f"{sf['id']}|{b}", f"Lift {a} off {b} (after its screws are out)",
                             [sf["id"]], [{"role": "moving", "solids": [a]}, {"role": "base", "solids": [b]}],
                             [pface("seat_moving", a, c["point_faces"][0], c["point_mm"]),
                              pface("seat_base", b, c["point_faces"][1], c["point_mm"])],
                             {"direction": neg(sf["normal"]), "normal": neg(sf["normal"]),
                              "to_mm": None, "min_clearance_mm": None},
                             sf["confidence"], sf["reasons"] + [
                                 f"{a} is the head-side layer of a screwed joint with {b}"],
                             ["the screws must be removed in an earlier state", "the lift distance is yours to set"]))
    # ---- static interference over everything (modelled threads show up here)
    thread = [g["id"] for g in groups.values() if g["screw"] and screws.get(g["screw"]) and any(
        m["diameter_mm"] < screws[g["screw"]]["shank_diameter_mm"] - 1e-6 for m in g["members"])]
    out.append(draft("interference", "all", "No interference at the CAD pose", sorted(thread),
                     [{"role": "parts", "solids": ["*"]}], [], {},
                     "probable", ["a static interference check over every solid is a common first check"],
                     (["screw shanks larger than their holes (modelled threads in tap-drill holes) will be reported as "
                       "interference: " + ", ".join(sorted(thread))] if thread else [])))
    out.sort(key=lambda d: (FORM_ORDER.index(d["form"]) if d["form"] in FORM_ORDER else 99, d["id"]))
    return out
