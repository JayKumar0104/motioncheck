"""USB mating pairs (phase2/SPEC.md sections 2-4): a plug solid entering a receptacle solid.

Contact is allowed in a mating pair, interference is not. Sampling never certifies a pair. A pair
is clear only under one of two certificates:

A. Axial separation (as for a declared stop): the plug solid's leading extent stays behind the
   receptacle solid's facing extent for the whole stroke, so they never interleave.

B. Sections. For an axis-aligned approach, each solid is cut into axial slabs. Within a slab its
   cross-section, restricted to where the other solid can be, is constant except where
   non-prismatic faces vary it; those faces' lateral boxes widen the section (upper) or narrow
   it (lower). The common volume at travel s is then exactly

       V(s) = sum_ij area(section_i of plug  ∩  section_j of receptacle) * axial overlap_ij(s),

   a piecewise-linear function of s evaluated at its breakpoints. With upper sections it bounds
   the true common volume from above (V_up), with lower sections from below (V_lo).
   - V_up <= overlap_vol_tol over the stroke: certified clear.
   - V_lo > tol somewhere: interference, confirmed by a 3D Boolean at a pose with V_lo > tol.
   - Otherwise: 3D witness search, else INCONCLUSIVE `mating_unverified`.
   3D distances and Booleans at the seat and inside the engaged stretch must agree with V, or
   the pair is INCONCLUSIVE `kernel_disagreement`.

Why the restriction is sound: a section's boundary inside the other solid's lateral box is made
only of faces whose lateral box meets it ("relevant" faces), so slab breakpoints from those faces
suffice, and the common area cannot depend on the irrelevant rest of either section.
"""
from __future__ import annotations

import math
import time

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane, GeomAbs_SurfaceOfExtrusion
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.BRep import BRep_Builder

from .engine import PairResult, Sample, _axis_aligned, _common_volume, _distance, _translate, support
from .errors import EvaluationError
from .step_loader import limits

AXES = "XYZ"
_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge
_vertex = getattr(TopoDS, "Vertex_s", None) or TopoDS.Vertex
AREA_EPS = 1e-9      # mm^2: below this a 2D common is empty (pure boundary contact)
ZEPS = 1e-7          # mm: axial coordinates closer than this are one breakpoint


# ---- small geometry helpers ----------------------------------------------------------------

def opt_limits(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return limits(b)


def _area(shape):
    if shape is None:
        return 0.0
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, p)
    return abs(p.Mass())


def _compound(shapes):
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    for s in shapes:
        b.Add(comp, s)
    return comp


def _bool(op_cls, a, b):
    op = op_cls(a, b)
    if not op.IsDone():
        raise EvaluationError(f"2D Boolean ({op_cls.__name__}) failed")
    return op.Shape()


class Axis:
    """An axis-aligned approach: u = sgn * e_k. Axial coordinate z = sgn * p[k]; lateral
    coordinates are the other two indices in XYZ order."""

    def __init__(self, u):
        self.k = max(range(3), key=lambda i: abs(u[i]))
        self.sgn = 1.0 if u[self.k] > 0 else -1.0
        self.lat = tuple(i for i in range(3) if i != self.k)
        self.u = u

    def z_range(self, lim):
        a, b = self.sgn * lim[self.k], self.sgn * lim[self.k + 3]
        return (min(a, b), max(a, b))

    def lat_box(self, lim):
        i, j = self.lat
        return (lim[i], lim[j], lim[i + 3], lim[j + 3])

    def world(self, z, li, lj):
        p = [0.0, 0.0, 0.0]
        p[self.k] = self.sgn * z
        p[self.lat[0]], p[self.lat[1]] = li, lj
        return p


def _lat_hit(a, b, pad=0.0):
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _lat_union(boxes):
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


# ---- faces: axial range, lateral box, prismatic or not ---------------------------------------

def _classify(face, ax):
    """('prismatic' | 'other', surface description)."""
    k = ax.k
    try:
        ad = BRepAdaptor_Surface(face, True)
        t = ad.GetType()
        if t == GeomAbs_Plane:
            n = ad.Plane().Axis().Direction()
            c = abs((n.X(), n.Y(), n.Z())[k])
            if c > 1 - 1e-12:
                return "prismatic", "plane across the axis (cap)"
            if c >= 1e-9:
                return "other", "plane tilted to the axis"
            desc = "plane along the axis"
        elif t == GeomAbs_Cylinder:
            a = ad.Cylinder().Axis().Direction()
            if abs((a.X(), a.Y(), a.Z())[k]) < 1 - 1e-12:
                return "other", "cylinder not parallel to the axis"
            desc = "cylinder along the axis"
        elif t == GeomAbs_SurfaceOfExtrusion:
            d = ad.Direction()
            if abs((d.X(), d.Y(), d.Z())[k]) < 1 - 1e-12:
                return "other", "extrusion not along the axis"
            desc = "extrusion along the axis"
        else:
            names = {0: "plane", 1: "cylinder", 2: "cone", 3: "sphere", 4: "torus", 5: "Bezier surface",
                     6: "B-spline surface", 7: "surface of revolution", 8: "surface of extrusion",
                     9: "offset surface", 10: "other surface"}
            return "other", names.get(int(t), "surface type %s" % int(t))
    except Exception as e:  # noqa: BLE001 - an unreadable face is simply not certifiable
        return "other", f"unreadable face ({e.__class__.__name__})"
    # A side face's section is constant only if each of its edges runs along the axis or lies
    # in a plane across it (a slanted trimming edge makes the section vary).
    e = TopExp_Explorer(face, TopAbs_EDGE)
    while e.More():
        ed = _edge(e.Current())
        e.Next()
        if BRep_Tool.Degenerated_s(ed):
            continue
        try:
            c = BRepAdaptor_Curve(ed)
            if c.GetType() == GeomAbs_Line:
                d = c.Line().Direction()
                comp = abs((d.X(), d.Y(), d.Z())[k])
                if comp > 1 - 1e-9 or comp < 1e-9:
                    continue
                return "other", desc + " with a slanted edge"
        except Exception:  # noqa: BLE001
            return "other", desc + " with an unreadable edge"
        lo, hi = ax.z_range(opt_limits(ed))
        if hi - lo > ZEPS:
            return "other", desc + " with an edge that is neither along nor across the axis"
    return "prismatic", desc


def _faces(solid, ax):
    out = []
    e = TopExp_Explorer(solid, TopAbs_FACE)
    while e.More():
        f = _face(e.Current())
        e.Next()
        lim = opt_limits(f)
        zs = []
        v = TopExp_Explorer(f, TopAbs_VERTEX)
        while v.More():
            p = BRep_Tool.Pnt_s(_vertex(v.Current()))
            zs.append(ax.sgn * (p.X(), p.Y(), p.Z())[ax.k])
            v.Next()
        out.append({"face": f, "z": ax.z_range(lim), "lat": ax.lat_box(lim), "vz": zs})
    return out


# ---- sections -----------------------------------------------------------------------------

def _rect(ax, box):
    li0, lj0, li1, lj1 = box
    if li1 - li0 <= 0 or lj1 - lj0 <= 0:
        return None
    poly = BRepBuilderAPI_MakePolygon()
    for a, b in ((li0, lj0), (li1, lj0), (li1, lj1), (li0, lj1)):
        poly.Add(gp_Pnt(*ax.world(0.0, a, b)))
    poly.Close()
    return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()


def _section(solid, ax, z, lim):
    """Cross-section of `solid` at axial z, as faces moved to the reference plane z = 0."""
    centre = [(lim[i] + lim[i + 3]) / 2 for i in range(3)]
    size = max(lim[i + 3] - lim[i] for i in range(3)) + 10.0
    centre[ax.k] = ax.sgn * z
    normal = [0.0, 0.0, 0.0]
    normal[ax.k] = 1.0
    plane = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*centre), gp_Dir(*normal)), -size, size, -size, size).Face()
    sec = _bool(BRepAlgoAPI_Common, solid, plane)
    return _translate(sec, ax.u, -z)


class Slab:
    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi
        self.exact = None
        self.upper = None
        self.lower = None
        self.widened = []        # descriptions of the non-prismatic faces that widen this slab


def _slabs(solid, faces, rel, window, ax, lim):
    pts = {window[0], window[1]}
    for f in rel:
        for z in list(f["z"]) + f["vz"]:
            if window[0] + ZEPS < z < window[1] - ZEPS:
                pts.add(z)
    pts = sorted(pts)
    merged = [pts[0]]
    for z in pts[1:]:
        if z - merged[-1] > ZEPS:
            merged.append(z)
    out = []
    for lo, hi in zip(merged, merged[1:]):
        sl = Slab(lo, hi)
        sec = _section(solid, ax, (lo + hi) / 2, lim)
        sl.exact = sec if _area(sec) > AREA_EPS else None
        wid = [f for f in rel if f["kind"] == "other" and f["z"][0] < hi - ZEPS and f["z"][1] > lo + ZEPS]
        if wid:
            boxes = [f["lat"] for f in wid]
            # A face seen edge-on has a flat lateral box; inflate it slightly so it still counts.
            boxes = [b if (b[2] - b[0] > 0 and b[3] - b[1] > 0) else
                     (b[0] - 1e-4, b[1] - 1e-4, b[2] + 1e-4, b[3] + 1e-4) for b in boxes]
            rects = [r for r in (_rect(ax, b) for b in boxes) if r is not None]
            # One rectangle at a time: OCCT Booleans need arguments that do not overlap themselves,
            # and these rectangles often overlap each other.
            up, low = sl.exact, sl.exact
            for rc in rects:
                up = rc if up is None else _bool(BRepAlgoAPI_Fuse, up, rc)
                if low is not None:
                    low = _bool(BRepAlgoAPI_Cut, low, rc)
                    if _area(low) <= AREA_EPS:
                        low = None
            sl.upper, sl.lower = up, low
            sl.widened = [f["desc"] for f in wid]
        else:
            sl.upper = sl.lower = sl.exact
        out.append(sl)
    return out


def _strips(region, ax, centre):
    """Each face of a 2D overlap region: (axis name, width, side '+'/'-', other extent, lo, hi)."""
    out = []
    e = TopExp_Explorer(region, TopAbs_FACE)
    i, j = ax.lat
    while e.More():
        f = e.Current()
        e.Next()
        if _area(f) <= AREA_EPS:
            continue
        lim = opt_limits(f)
        ext = {AXES[i]: (lim[i], lim[i + 3]), AXES[j]: (lim[j], lim[j + 3])}
        name, (e0, e1) = min(ext.items(), key=lambda kv: kv[1][1] - kv[1][0])
        other = [v for kk, v in ext.items() if kk != name][0]
        side = "+" if (e0 + e1) / 2 > centre[name] else "-"
        out.append({"axis": name, "width": e1 - e0, "side": side, "other": other[1] - other[0], "lo": e0, "hi": e1,
                    "centre": ax.world(0.0, (lim[i] + lim[i + 3]) / 2, (lim[j] + lim[j + 3]) / 2)})
    return out


def _perimeter(face):
    p = GProp_GProps()
    BRepGProp.LinearProperties_s(face, p)
    return abs(p.Mass())


def _thickness(region, ax):
    """(upper, definite) lateral thickness of a 2D overlap region, per face, worst face:
    upper = smaller bounding-box extent (never less than the true width); definite = True when
    some face is a real strip: box width > 2*delta-scale and 2*area/perimeter (a lower bound on the
    width of a convex face) agrees. The caller supplies delta."""
    out = []
    e = TopExp_Explorer(region, TopAbs_FACE)
    i, j = ax.lat
    while e.More():
        f = e.Current()
        e.Next()
        a = _area(f)
        if a <= AREA_EPS:
            continue
        lim = opt_limits(f)
        w = min(lim[i + 3] - lim[i], lim[j + 3] - lim[j])
        per = _perimeter(f)
        out.append((w, 2 * a / per if per > 0 else 0.0))
    return out


def _lat_centre(shape, ax):
    lim = opt_limits(shape)
    i, j = ax.lat
    return {AXES[i]: (lim[i] + lim[i + 3]) / 2, AXES[j]: (lim[j] + lim[j + 3]) / 2}


# ---- the volume function --------------------------------------------------------------------

def _olen(t, s):
    a, plo, phi, rlo, rhi = t[:5]
    return max(0.0, min(phi + s, rhi) - max(plo + s, rlo))


def V(terms, s):
    return sum(t[0] * _olen(t, s) for t in terms)


def _breaks(terms, lo, hi):
    pts = {lo, hi}
    for t in terms:
        _, plo, phi, rlo, rhi = t[:5]
        for x in (rlo - phi, rlo - plo, rhi - phi, rhi - plo):
            if lo < x < hi:
                pts.add(x)
    return sorted(pts)


def first_above(terms, lo, hi, tol):
    """First travel in [lo, hi] with V > tol (V is linear between breakpoints), or None."""
    pts = _breaks(terms, lo, hi)
    prev = None
    for x in pts:
        v = V(terms, x)
        if v > tol:
            if prev is None:
                return x
            x0, v0 = prev
            return x0 + (tol - v0) / (v - v0) * (x - x0) if v != v0 else x
        prev = (x, v)
    return None


def max_on(terms, lo, hi):
    pts = _breaks(terms, lo, hi)
    return max(((V(terms, x), x) for x in pts), default=(0.0, lo))


def above_hull(terms, lo, hi, tol):
    """Smallest interval containing every travel in [lo, hi] with V > tol, or None."""
    a = first_above(terms, lo, hi, tol)
    if a is None:
        return None
    rev = [(-t[2], -t[1], -t[4], -t[3]) for t in terms]   # mirror s -> -s
    rev = [(t[0],) + r for t, r in zip(terms, rev)]
    b = first_above(rev, -hi, -lo, tol)
    return [a, -b if b is not None else hi]


# ---- one mating pair --------------------------------------------------------------------------

class MatingSearch:
    def __init__(self, moving, receptacle, u, s_lo, s_hi, st, frame_names=AXES):
        self.m_name, self.m = moving
        self.r_name, self.r = receptacle
        self.u, self.s_lo, self.s_hi, self.st = u, s_lo, s_hi, st
        self.res = PairResult(self.m_name, self.r_name, 0.0, "usb_mating")
        self.res.mating = {"certificate": None, "engagement_mm": None, "lateral_fit_mm": None,
                           "sliding_contact": None, "entry_stroke_mm": None,
                           "first_interference_stroke_mm": None, "max_common_volume_mm3": None,
                           "non_prismatic_faces": [], "cross_checks": [], "seat_distance_mm": None,
                           "seat_overlap_mm3": None}
        self.res.dimension = None
        self.samples = {}

    # -- 3D evaluations (also the pair's profile) ----------------------------------------------
    def pose(self, s, want_volume=False):
        self.res.evals += 1
        r = _distance(_translate(self.m, self.u, s), self.r)
        if r is None:
            raise EvaluationError(f"distance query failed for {self.m_name} / {self.r_name} at travel {s:.6g}", s=s)
        d, p1, p2 = r
        smp = Sample(s=s, d=d, p_moving=p1, p_obstacle=p2)
        if d <= self.st.contact_tol or want_volume:
            smp.d = d if d > self.st.contact_tol else 0.0
            smp.overlap = _common_volume(_translate(self.m, self.u, s), self.r)
            smp.overlap_failed = smp.overlap is None
        self.samples[s] = smp
        return smp

    def _reason(self, status, code, message, **extra):
        self.res.reasons.append({"code": code, "status": status, "message": message, **extra})

    def _stroke(self, s):
        return round(s - self.s_lo, 6)

    def run(self):
        t0 = time.time()
        r, st, mt = self.res, self.st, self.res.mating
        try:
            self._run()
        except EvaluationError as e:
            self._reason("INCONCLUSIVE", "evaluation_failure", e.message, s=e.s,
                         next_step="re-export the plug and the receptacle; check for broken solids")
        r.samples = sorted(self.samples.values(), key=lambda x: x.s)
        fails = [x for x in r.reasons if x["status"] == "FAIL"]
        incs = [x for x in r.reasons if x["status"] == "INCONCLUSIVE"]
        r.status = "FAIL" if fails else "INCONCLUSIVE" if incs else "PASS"
        r.reason = "; ".join(x["message"] for x in (fails or incs)) if (fails or incs) else (
            f"no interference over the stroke ({mt['certificate']} certificate)")
        r.seconds = round(time.time() - t0, 3)
        return r

    def _run(self):
        st, mt, tol = self.st, self.res.mating, self.st.overlap_vol_tol
        seat = self.pose(self.s_hi, want_volume=True)
        mt["seat_distance_mm"] = round(seat.d, 6)
        mt["seat_overlap_mm3"] = None if seat.overlap is None else round(seat.overlap, 6)

        lead, lead_box, _ = support(self.m, self.u)
        fneg, fbox, _ = support(self.r, tuple(-x for x in self.u))
        aligned = _axis_aligned(self.u)
        axial = max(lead, lead_box) if aligned else lead
        facing = min(-fneg, -fbox) if aligned else -fneg
        g = axial + self.s_hi - facing
        mt["engagement_mm"] = round(max(0.0, g), 6)
        s_cross = facing - axial
        mt["entry_stroke_mm"] = self._stroke(s_cross) if self.s_lo <= s_cross <= self.s_hi else None

        if g <= st.axial_eps:
            mt["certificate"] = "separated"
            mt["max_common_volume_mm3"] = 0.0
            self._cross_check_seat(seat)
            return
        if not aligned:
            self._witness([max(self.s_lo, s_cross), self.s_hi],
                          "the section certificate needs an axis-aligned approach")
            return
        self._sections(seat, max(self.s_lo, s_cross))

    def _cross_check_seat(self, seat):
        mt, tol = self.res.mating, self.st.overlap_vol_tol
        mt["cross_checks"].append({"stroke_mm": self._stroke(seat.s), "distance_mm": round(seat.d, 6),
                                   "common_volume_mm3": seat.overlap, "predicted_max_mm3": 0.0})
        if seat.overlap_failed and seat.d <= self.st.contact_tol:
            self._reason("INCONCLUSIVE", "overlap_unknown", f"the Boolean at the seat failed for {self.r_name}",
                         s=seat.s)
        elif seat.overlap is not None and seat.overlap > tol:
            self._reason("INCONCLUSIVE", "kernel_disagreement",
                         f"the certificate allows no overlap with {self.r_name}, but the Boolean at the seat reports "
                         f"{seat.overlap:.4f} mm^3", s=seat.s, interval=[seat.s, seat.s],
                         next_step="inspect the seat faces in CAD; re-export if the solids are damaged")

    # -- certificate B ----------------------------------------------------------------------------
    def _sections(self, seat, s_from):
        st, mt, tol, ax = self.st, self.res.mating, self.st.overlap_vol_tol, Axis(self.u)
        ml, rl = opt_limits(self.m), opt_limits(self.r)
        pz, rz = ax.z_range(ml), ax.z_range(rl)
        wp = (max(pz[0], rz[0] - self.s_hi), min(pz[1], rz[1] - self.s_lo))
        wr = (max(rz[0], pz[0] + self.s_lo), min(rz[1], pz[1] + self.s_hi))
        if wp[1] - wp[0] <= ZEPS or wr[1] - wr[0] <= ZEPS:
            mt["certificate"] = "separated"
            self._cross_check_seat(seat)
            return
        mf, rf = _faces(self.m, ax), _faces(self.r, ax)

        def within(f, w):
            return f["z"][0] <= w[1] + ZEPS and f["z"][1] >= w[0] - ZEPS
        lb_m = _lat_union([f["lat"] for f in mf if within(f, wp)])
        lb_r = _lat_union([f["lat"] for f in rf if within(f, wr)])
        pad = st.contact_tol
        rel_m = [f for f in mf if within(f, wp) and lb_r and _lat_hit(f["lat"], lb_r, pad)]
        rel_r = [f for f in rf if within(f, wr) and lb_m and _lat_hit(f["lat"], lb_m, pad)]
        npf = []
        for who, rel in (("plug", rel_m), ("receptacle", rel_r)):
            for f in rel:
                f["kind"], f["desc"] = _classify(f["face"], ax)
                if f["kind"] == "other":
                    li0, lj0, li1, lj1 = f["lat"]
                    i, j = ax.lat
                    npf.append({"solid": who, "surface": f["desc"],
                                "axial_range_mm": [round(ax.sgn * f["z"][0], 4), round(ax.sgn * f["z"][1], 4)],
                                "axis": AXES[ax.k],
                                "lateral_box_mm": {AXES[i]: [round(li0, 4), round(li1, 4)],
                                                   AXES[j]: [round(lj0, 4), round(lj1, 4)]}})
        mt["non_prismatic_faces"] = npf
        ps = _slabs(self.m, mf, rel_m, wp, ax, ml)
        rs = _slabs(self.r, rf, rel_r, wr, ax, rl)
        up, lo, fit = [], [], []
        for a in ps:
            for b in rs:
                if a.upper is None or b.upper is None:
                    continue
                ru = _bool(BRepAlgoAPI_Common, a.upper, b.upper)
                au = _area(ru)
                if au > AREA_EPS:
                    up.append((au, a.lo, a.hi, b.lo, b.hi, a, b, _thickness(ru, ax)))
                if a.lower is not None and b.lower is not None:
                    rl_ = _bool(BRepAlgoAPI_Common, a.lower, b.lower)
                    al = _area(rl_)
                    if al > AREA_EPS:
                        lo.append((al, a.lo, a.hi, b.lo, b.hi, a, b, _thickness(rl_, ax)))
                # lateral fit: only pairs that sit inside each other's axial range during the stroke
                s0, s1 = b.lo - a.hi, b.hi - a.lo
                if min(s1, self.s_hi) - max(s0, self.s_lo) > ZEPS and au <= AREA_EPS:
                    dd = _distance(a.upper, b.upper)
                    if dd is not None:
                        fit.append((dd[0], max(s0, self.s_lo), min(s1, self.s_hi)))
        mt["slabs"] = {"plug": len(ps), "receptacle": len(rs),
                       "widened": sorted({w for sl in ps + rs for w in sl.widened})}
        vmax_up, _ = max_on(up, self.s_lo, self.s_hi)
        mt["max_common_volume_mm3"] = round(vmax_up, 6)
        if fit:
            best = min(x[0] for x in fit)
            mt["lateral_fit_mm"] = round(best, 6)
            touch = [x for x in fit if x[0] <= st.contact_tol]
            if touch:
                mt["sliding_contact"] = [self._stroke(min(x[1] for x in touch)), self._stroke(max(x[2] for x in touch))]
            if npf:
                mt["lateral_fit_note"] = "lower bound: some sections were widened by non-prismatic faces"

        # Interference = common volume > tol (SPEC 2) OR penetration deeper than delta (VERDICT_POLICY;
        # SPEC erratum E2): a thin rib can stay under the volume threshold and still be deep.
        d = st.band
        s_vol = first_above(lo, self.s_lo, self.s_hi, tol) if lo else None
        s_dep = self._first_deep(lo, d, definite=True)
        cands = [x for x in (s_vol, s_dep) if x is not None]
        if cands:
            s_star = min(cands)
            mt["first_interference_stroke_mm"] = self._stroke(s_star)
            mt["interference_by"] = "depth" if s_star == s_dep and s_star != s_vol else "volume"
            self._confirm(lo, up, s_star, ax, by_depth=(s_star == s_dep and s_star != s_vol))
            return
        s_dep_up = self._first_deep(up, d, definite=False)
        if vmax_up <= tol and s_dep_up is None:
            mt["certificate"] = "sections"
            mt["max_overlap_thickness_mm"] = round(max((w for t in up for w, _ in t[7]), default=0.0), 6)
            self._cross_check_seat(seat)
            self._cross_check_inside(up, s_from)
            return
        hull = above_hull(up, self.s_lo, self.s_hi, tol) if vmax_up > tol else None
        if s_dep_up is not None:
            hull = [min(hull[0], s_dep_up) if hull else s_dep_up, hull[1] if hull else self.s_hi]
        why = ("the widened sections overlap by up to "
               f"{vmax_up:.4f} mm^3" if vmax_up > tol else "an overlap strip wider than the band could exist")
        self._witness(hull, f"non-prismatic faces in the engaged region: {why}, so the path cannot be proven clear",
                      npf=npf)

    def _first_deep(self, terms, d, definite):
        """First travel in the stroke at which a slab pair overlaps deeper than delta: the 2D overlap
        is thicker than delta (definite: a real strip, > 2*delta wide by box and > delta by 2A/P) and
        the slabs share more than delta (definite: 2*delta) of axial length."""
        best = None
        for t in terms:
            _, plo, phi, rlo, rhi = t[:5]
            th = t[7]
            if definite:
                thick = any(w > 2 * d and h > d for w, h in th)
                need = 2 * d
            else:
                thick = any(w > d for w, _ in th)
                need = d
            if not thick or min(phi - plo, rhi - rlo) <= need:
                continue
            s0, s1 = rlo - phi + need, rhi - plo - need     # co-occupancy longer than `need`
            a, b = max(s0, self.s_lo), min(s1, self.s_hi)
            if b > a + 1e-12 or (b >= a and a < self.s_hi):
                best = a if best is None else min(best, a)
        return best

    def _cross_check_inside(self, up, s_from):
        mt, tol, ct = self.res.mating, self.st.overlap_vol_tol, self.st.contact_tol
        L = self.s_hi - s_from
        if L <= 1e-6:
            return
        for f in (0.25, 0.75):
            s = s_from + f * L
            x = self.pose(s, want_volume=True)
            pred = V(up, s)
            mt["cross_checks"].append({"stroke_mm": self._stroke(s), "distance_mm": round(x.d, 6),
                                       "common_volume_mm3": None if x.overlap is None else round(x.overlap, 6),
                                       "predicted_max_mm3": round(pred, 6)})
            if x.overlap is not None and x.overlap > tol + 1.1 * pred:
                self._reason("INCONCLUSIVE", "kernel_disagreement",
                             f"the section certificate allows at most {pred:.4f} mm^3 with {self.r_name} at stroke "
                             f"{self._stroke(s):.4f} mm, but the 3D Boolean reports {x.overlap:.4f} mm^3",
                             s=s, interval=[s, s], next_step="inspect both solids in CAD; re-export if damaged")
                mt["certificate"] = None

    def _confirm(self, lo, up, s_star, ax, by_depth=False):
        st, mt, tol = self.st, self.res.mating, self.st.overlap_vol_tol
        slope = sum(t[0] for t in lo if _olen(t, s_star + 1e-6) > 0) or 1.0
        cands = [min(self.s_hi, s_star + max(4 * tol / slope, d)) for d in (0.0, 0.01, 0.05, 0.2, 1.0)] + [self.s_hi]
        if by_depth:
            s_w = max_on(lo, s_star, self.s_hi)[1]       # the pose where the thin overlap is fullest
        else:
            s_w = next((s for s in cands if V(lo, s) >= 5 * tol), max_on(lo, s_star, self.s_hi)[1])
        x = self.pose(s_w, want_volume=True)
        vlo, vup = V(lo, s_w), V(up, s_w)
        mt["cross_checks"].append({"stroke_mm": self._stroke(s_w), "distance_mm": round(x.d, 6),
                                   "common_volume_mm3": None if x.overlap is None else round(x.overlap, 6),
                                   "predicted_min_mm3": round(vlo, 6), "predicted_max_mm3": round(vup, 6)})
        if x.overlap is None:
            self._reason("INCONCLUSIVE", "overlap_unknown",
                         f"sections predict interference with {self.r_name} from stroke {self._stroke(s_star):.4f} mm, "
                         "but the 3D Boolean that should confirm it failed", s=s_w, interval=[s_star, s_w])
            return
        floor = 1e-9 if by_depth else tol
        if x.overlap <= floor or x.overlap < 0.9 * vlo - tol or x.overlap > 1.1 * vup + tol:
            self._reason("INCONCLUSIVE", "kernel_disagreement",
                         f"sections predict {vlo:.4f}..{vup:.4f} mm^3 of overlap with {self.r_name} at stroke "
                         f"{self._stroke(s_w):.4f} mm; the 3D Boolean reports {x.overlap:.4f} mm^3",
                         s=s_w, interval=[s_star, s_w], next_step="inspect both solids in CAD; re-export if damaged")
            return
        t = max((t for t in lo if _olen(t, s_w) > 0), key=lambda t: max((w for w, _ in t[7]), default=0.0)
                if by_depth else t[0])
        self.res.dimension = self._mating_dimension(t, s_star, ax)
        before = self.s_hi - s_star
        deep = (f"; the overlap is only {x.overlap:.5f} mm^3 but {self.res.dimension.get('overlap_mm') or 0:.3f} mm "
                f"deep, more than the {st.band} mm band" if by_depth else "")
        self._reason("FAIL", "blocked_before_seat",
                     f"{_leaf(self.m_name)} is blocked by {_leaf(self.r_name)} {before:.3f} mm before the seat: "
                     f"interference from stroke {self._stroke(s_star):.4f} mm (3D Boolean {x.overlap:.4f} mm^3 at "
                     f"stroke {self._stroke(s_w):.4f} mm){deep}", s=s_star, interval=[s_star, self.s_hi])
        self.res.violations.append({"s_from": s_star, "s_to": self.s_hi, "min": 0.0, "kind": "interference",
                                    "overlap_max": x.overlap, "bracket_from": [s_star, s_star],
                                    "bracket_to": [self.s_hi, self.s_hi], "first": x, "approach": None})

    def _mating_dimension(self, t, s_star, ax):
        a, plo, phi, rlo, rhi, ps, rs = t[:7]
        region = _bool(BRepAlgoAPI_Common, ps.lower, rs.lower)
        strips = _strips(region, ax, _lat_centre(ps.lower, ax))
        z_face = ax.sgn * rlo
        m, r = _leaf(self.m_name), _leaf(self.r_name)
        feature = round(z_face, 4)
        before = self.s_hi - s_star
        if not strips or any(x["width"] > 1.0 and x["other"] > 1.0 for x in strips):
            lim = opt_limits(region)
            xyz = ax.world(rlo, *(((lim[i] + lim[i + 3]) / 2) for i in ax.lat))
            return {"kind": "mating", "part": r, "axis": None, "overlap_mm": None, "requirement_mm": 0.0,
                    "change_mm": None, "direction": None, "receptacle_feature": feature,
                    "receptacle_feature_axis": AXES[ax.k], "xyz_mm": [round(c, 4) for c in xyz],
                    "text": (f"{m} runs into {r} across its whole section at {AXES[ax.k]} = {z_face:.3f} mm, "
                             f"{before:.3f} mm before the declared seat: either the plug really stops here (then "
                             f"the declared seat or the plug's length is wrong) or a face of {r} blocks the opening "
                             f"(missing, too small in both directions, or misplaced)")}
        top = max(strips, key=lambda x: x["width"])
        name = top["axis"]
        same = [x for x in strips if x["axis"] == name]
        sides = sorted({x["side"] for x in same})
        w = max(x["width"] for x in same)
        xyz = list(top["centre"])
        xyz[ax.k] = z_face
        if len(sides) == 2:
            total = sum(max(x["width"] for x in same if x["side"] == sd) for sd in sides)
            text = (f"at {AXES[ax.k]} = {z_face:.3f} mm the {r} faces overlap {m} on both {name} sides (up to "
                    f"{w:.3f} mm each): the opening is {total:.3f} mm too small in {name} for {m}; open each face by "
                    f"{w:.3f} mm (toward +{name} and -{name}), or make {m} {total:.3f} mm smaller in {name}")
            direction = max(same, key=lambda x: (x["width"], x["side"] == "+"))["side"] + name
        else:
            sd = sides[0]
            opp = "-" if sd == "+" else "+"
            text = (f"at {AXES[ax.k]} = {z_face:.3f} mm the {r} face overlaps {m} by {w:.3f} mm in {name} "
                    f"({name} {top['lo']:.3f}..{top['hi']:.3f} mm): open that face by {w:.3f} mm toward {sd}{name}, "
                    f"or move or shrink {m} by {w:.3f} mm toward {opp}{name} (check the opening's {name} size and "
                    f"position against the plug's)")
            direction = sd + name
        return {"kind": "mating", "part": r, "axis": name, "overlap_mm": round(w, 4), "requirement_mm": 0.0,
                "change_mm": round(w, 4), "direction": direction, "sides": [sd + name for sd in sides],
                "receptacle_feature": feature, "receptacle_feature_axis": AXES[ax.k],
                "xyz_mm": [round(c, 4) for c in xyz], "text": text}

    def _deep_3d(self, s):
        """A 3D overlap that surely penetrates deeper than the band: one overlap solid whose box is more
        than 2*delta in every direction and which fills at least half of that box."""
        from OCP.TopAbs import TopAbs_SOLID
        d = self.st.band
        try:
            common = _bool(BRepAlgoAPI_Common, _translate(self.m, self.u, s), self.r)
        except EvaluationError:
            return False
        e = TopExp_Explorer(common, TopAbs_SOLID)
        while e.More():
            sol = e.Current()
            e.Next()
            lim = opt_limits(sol)
            ext = [lim[i + 3] - lim[i] for i in range(3)]
            p = GProp_GProps()
            BRepGProp.VolumeProperties_s(sol, p)
            if min(ext) > 2 * d and abs(p.Mass()) >= 0.5 * ext[0] * ext[1] * ext[2]:
                return True
        return False

    def _first_overlap_edge(self, s, ka):
        """Where the overlap begins on the receptacle: the leading edge, along the axis, of the
        overlap solid at the first interfering pose (spec section 4, receptacle_feature)."""
        try:
            common = _bool(BRepAlgoAPI_Common, _translate(self.m, self.u, s), self.r)
        except EvaluationError:
            return None
        if _area(common) <= AREA_EPS:
            return None
        lim = opt_limits(common)
        return lim[ka] if self.u[ka] > 0 else lim[ka + 3]

    def _solid_dimension(self, poses, w):
        """Dimension from the 3D common solid (no section could be trusted): measured at the first
        of `poses` where the overlap exceeds the tolerance (the seat first: fully developed)."""
        tol = self.st.overlap_vol_tol
        m, r = _leaf(self.m_name), _leaf(self.r_name)
        for s in poses:
            try:
                common = _bool(BRepAlgoAPI_Common, _translate(self.m, self.u, s), self.r)
            except EvaluationError:
                continue
            p = GProp_GProps()
            BRepGProp.VolumeProperties_s(common, p)
            if abs(p.Mass()) <= tol:
                continue
            lim = opt_limits(common)
            mlim = opt_limits(_translate(self.m, self.u, s))
            ext = {AXES[i]: (lim[i], lim[i + 3]) for i in range(3) if abs(self.u[i]) < 0.5}
            name, (e0, e1) = min(ext.items(), key=lambda kv: kv[1][1] - kv[1][0])
            k = AXES.index(name)
            sd = "+" if (e0 + e1) / 2 > (mlim[k] + mlim[k + 3]) / 2 else "-"
            opp = "-" if sd == "+" else "+"
            w_ = e1 - e0
            xyz = [round((lim[i] + lim[i + 3]) / 2, 4) for i in range(3)]
            ka = max(range(3), key=lambda i: abs(self.u[i]))
            feat = self._first_overlap_edge(w.s, ka)
            if feat is None:
                feat = lim[ka] if self.u[ka] > 0 else lim[ka + 3]
            return {"kind": "mating", "part": r, "axis": name, "overlap_mm": round(w_, 4), "requirement_mm": 0.0,
                    "change_mm": round(w_, 4), "direction": sd + name, "xyz_mm": xyz,
                    "receptacle_feature": round(feat, 4), "receptacle_feature_axis": AXES[ka],
                    "measured_at_stroke_mm": self._stroke(s),
                    "text": (f"{r} reaches {w_:.3f} mm into {m} in {name} ({name} {e0:.3f}..{e1:.3f} mm, measured on the "
                             f"3D overlap at stroke {self._stroke(s):.3f} mm, near XYZ ({xyz[0]:.2f}, {xyz[1]:.2f}, "
                             f"{xyz[2]:.2f})): remove or move that feature by {w_:.3f} mm toward {sd}{name}, or move "
                             f"{m} by {w_:.3f} mm toward {opp}{name}")}
        x = w.p_obstacle
        return {"kind": "mating", "part": r, "axis": None, "overlap_mm": None, "requirement_mm": 0.0,
                "change_mm": None, "direction": None, "xyz_mm": [round(c, 4) for c in x] if x else None,
                "text": (f"{m} first overlaps {r} near stroke {self._stroke(w.s):.3f} mm; the overlap could not be "
                         "measured, so inspect the faces near the XYZ given")}

    # -- no certificate: look for a witness --------------------------------------------------------
    def _witness(self, interval, why, npf=None):
        st, mt, tol = self.st, self.res.mating, self.st.overlap_vol_tol
        lo, hi = interval
        n = max(2, st.witness_budget)
        hits = []
        for q in range(n + 1):
            s = lo + (hi - lo) * q / n
            x = self.pose(s, want_volume=True)
            if x.overlap is not None and (x.overlap > tol or (x.overlap > 1e-9 and self._deep_3d(s))):
                hits.append(x)
                break
        if hits:
            w = hits[0]
            # bisect back toward the first interfering pose (reporting only)
            a = max((x for x in self.samples.values() if x.s < w.s and not (x.overlap and x.overlap > tol)),
                    key=lambda x: x.s, default=None)
            if a is not None:
                for _ in range(14):
                    if w.s - a.s <= st.boundary_res:
                        break
                    m = self.pose((a.s + w.s) / 2, want_volume=True)
                    if m.overlap is not None and (m.overlap > tol or (m.overlap > 1e-9 and self._deep_3d(m.s))):
                        w = m
                    else:
                        a = m
            mt["first_interference_stroke_mm"] = self._stroke(w.s)
            self._reason("FAIL", "blocked_before_seat",
                         f"{_leaf(self.m_name)} is blocked by {_leaf(self.r_name)} {self.s_hi - w.s:.3f} mm before "
                         f"the seat: interference at stroke {self._stroke(w.s):.4f} mm (3D Boolean {w.overlap:.4f} "
                         f"mm^3; found by witness search, {why})", s=w.s, interval=[w.s, self.s_hi])
            self.res.violations.append({"s_from": w.s, "s_to": self.s_hi, "min": 0.0, "kind": "interference",
                                        "overlap_max": w.overlap, "bracket_from": [a.s if a else w.s, w.s],
                                        "bracket_to": [self.s_hi, self.s_hi], "first": w, "approach": a})
            self.res.dimension = self._solid_dimension([self.s_hi, w.s], w)
            return
        self.res.unproven = [(lo, hi)]
        self._reason("INCONCLUSIVE", "mating_unverified",
                     f"{_leaf(self.m_name)} entering {_leaf(self.r_name)} could not be proven free of interference "
                     f"over stroke {self._stroke(lo):.4f}..{self._stroke(hi):.4f} mm ({why}); no overlap was found at "
                     f"{n + 1} evaluated poses, which is not a proof",
                     interval=[lo, hi], non_prismatic_faces=npf or [],
                     next_step=("check these faces in CAD; if they are cosmetic (chamfers, latches, rounded tabs), "
                                "check the fit with a physical sample or a simplified receptacle model whose cavity "
                                "faces run straight along the insertion axis"))


def _leaf(path):
    return path.split("/")[-1] if path else path


# ---- "what dimension to change" for an ordinary pair -----------------------------------------------

def ordinary_dimension(m_shape, o_shape, m_name, o_name, u, run, T, s_lo, closest=None, samples=()):
    """Spec section 4 for an ordinary-pair FAIL. `run` is the first violating stretch (its
    'approach' / 'first' samples), T the requirement, `samples` the pair's evaluated poses."""
    first = run.get("first")
    appr = run.get("approach") or first
    if appr is None or appr.p_moving is None:
        return None
    reaches = run.get("min", 1.0) <= 1e-4 or run.get("kind") == "interference" or \
        any(x.overlap is not None and x.overlap > 1e-3 for x in samples)
    if reaches:
        # The parts really overlap: measure the overlap solid where it is deepest among the evaluated
        # poses. (A section at first contact can catch only a lead-in ramp and understate the change.)
        deep = sorted((x for x in samples if x.overlap is not None and x.overlap > 1e-3),
                      key=lambda x: -x.overlap)[:2]
        for x in deep:
            d = _overlap_solid_dimension(m_shape, o_shape, m_name, o_name, u, x.s, T, s_lo)
            if d is not None:
                return d
        if _axis_aligned(u):
            d = _head_on(m_shape, o_shape, m_name, o_name, u, appr, T)
            if d is not None:
                return d
    # no overlap: the clearance shortfall along the gap direction at the lowest pose of the stretch
    in_run = [x for x in samples if run["s_from"] - 1e-9 <= x.s <= run["s_to"] + 1e-9 and x.p_moving is not None]
    low = closest if (closest is not None and run["s_from"] - 1e-9 <= closest.s <= run["s_to"] + 1e-9) else first
    if low is None or low.p_moving is None:
        return None
    g = [low.p_obstacle[i] - low.p_moving[i] for i in range(3)]
    if math.sqrt(sum(c * c for c in g)) < 1e-9:
        # touching: no gap direction at that pose; take it from the closest pose that is not touching
        apart = [x for x in in_run + ([appr] if appr is not None else []) if x.d > 1e-6]
        if apart:
            low2 = min(apart, key=lambda x: x.d)
            g = [low2.p_obstacle[i] - low2.p_moving[i] for i in range(3)]
        if math.sqrt(sum(c * c for c in g)) < 1e-9:
            dmin = run.get("min", 0.0)
            return {"kind": "lateral", "part": _leaf(o_name), "axis": None, "overlap_mm": round(-dmin, 4),
                    "requirement_mm": T, "change_mm": round(T - dmin, 4), "direction": None,
                    "xyz_mm": [round(c, 4) for c in low.p_obstacle],
                    "text": (f"{_leaf(o_name)} touches {_leaf(m_name)} near XYZ {tuple(round(c, 3) for c in low.p_obstacle)}; "
                             f"the requirement is {T} mm, so open the gap there by {T - dmin:.3f} mm")}
    k = max(range(3), key=lambda i: abs(g[i]))
    sign = "+" if g[k] > 0 else "-"
    dmin = run.get("min", low.d)
    along = abs(u[k]) > 0.5
    return {"kind": "head-on" if along else "lateral", "part": _leaf(o_name), "axis": AXES[k],
            "overlap_mm": round(-dmin, 4), "requirement_mm": T, "change_mm": round(T - dmin, 4),
            "direction": sign + AXES[k], "xyz_mm": [round(c, 4) for c in low.p_obstacle],
            "text": (f"{_leaf(o_name)} comes within {dmin:.3f} mm of {_leaf(m_name)}, mostly along {AXES[k]} "
                     f"(near {AXES[k]} = {low.p_obstacle[k]:.3f} mm); the requirement is {T} mm, so open that gap by "
                     f"{T - dmin:.3f} mm: move the {_leaf(o_name)} face toward {sign}{AXES[k]}"
                     + (", or end the stroke earlier" if along else f", or make {_leaf(m_name)} smaller there"))}


def _overlap_solid_dimension(m_shape, o_shape, m_name, o_name, u, s, T, s_lo):
    """Dimension from the 3D overlap solid at travel s: per overlap solid, its smaller extent
    across the motion; the largest of those on one axis is the change to make."""
    try:
        common = _bool(BRepAlgoAPI_Common, _translate(m_shape, u, s), o_shape)
    except EvaluationError:
        return None
    from OCP.TopAbs import TopAbs_SOLID
    mlim = opt_limits(_translate(m_shape, u, s))
    lat = [i for i in range(3) if abs(u[i]) < 0.5]
    strips = []
    e = TopExp_Explorer(common, TopAbs_SOLID)
    while e.More():
        sol = e.Current()
        e.Next()
        p = GProp_GProps()
        BRepGProp.VolumeProperties_s(sol, p)
        if abs(p.Mass()) <= 1e-3:
            continue
        lim = opt_limits(sol)
        ext = {AXES[i]: (lim[i], lim[i + 3]) for i in lat}
        name, (e0, e1) = min(ext.items(), key=lambda kv: kv[1][1] - kv[1][0])
        k = AXES.index(name)
        other = max(v[1] - v[0] for kk, v in ext.items() if kk != name) if len(ext) > 1 else 0.0
        side = "+" if (e0 + e1) / 2 > (mlim[k] + mlim[k + 3]) / 2 else "-"
        strips.append({"axis": name, "width": e1 - e0, "other": other, "side": side, "lo": e0, "hi": e1,
                       "xyz": [round((lim[i] + lim[i + 3]) / 2, 4) for i in range(3)]})
    if not strips:
        return None
    stroke = s - s_lo
    m, o = _leaf(m_name), _leaf(o_name)
    if any(x["width"] > 1.0 and x["other"] > 1.0 for x in strips):
        x = max(strips, key=lambda x: x["width"])
        return {"kind": "head-on", "part": o, "axis": None, "overlap_mm": None, "requirement_mm": T,
                "change_mm": None, "direction": None, "xyz_mm": x["xyz"], "measured_at_stroke_mm": round(stroke, 6),
                "text": (f"{m} runs into {o} across its whole section (3D overlap at stroke {stroke:.3f} mm, near XYZ "
                         f"{tuple(x['xyz'])}): the opening is missing, too small in both directions, or misplaced")}
    top = max(strips, key=lambda x: x["width"])
    name = top["axis"]
    same = [x for x in strips if x["axis"] == name]
    w = max(x["width"] for x in same)
    sides = sorted({x["side"] for x in same})
    if len(sides) == 2:
        text = (f"{o} reaches into the path of {m} on both {name} sides (up to {w:.3f} mm, measured on the 3D overlap "
                f"at stroke {stroke:.3f} mm): move each face outward by at least {w + T:.3f} mm ({w:.3f} mm overlap + "
                f"{T} mm requirement), or make {m} smaller in {name}")
        direction = max(same, key=lambda x: (x["width"], x["side"] == "+"))["side"] + name
    else:
        sd = sides[0]
        edge = top["hi"] if sd == "-" else top["lo"]
        mover_edge = top["lo"] if sd == "-" else top["hi"]
        text = (f"{o} reaches {w:.3f} mm into the path of {m} in {name} (its face at {name} = {edge:.3f} mm, the "
                f"plug's edge at {name} = {mover_edge:.3f} mm; measured on the 3D overlap at stroke {stroke:.3f} mm, "
                f"near XYZ ({top['xyz'][0]:.2f}, {top['xyz'][1]:.2f}, {top['xyz'][2]:.2f})): move that {o} face by at "
                f"least {w + T:.3f} mm toward {sd}{name} ({w:.3f} mm overlap + {T} mm requirement), or make {m} "
                f"smaller in {name}")
        direction = sd + name
    return {"kind": "head-on", "part": o, "axis": name, "overlap_mm": round(w, 4), "requirement_mm": T,
            "change_mm": round(w + T, 4), "direction": direction, "sides": [sd + name for sd in sides],
            "xyz_mm": top["xyz"],
            "measured_at_stroke_mm": round(stroke, 6), "text": text}


def _head_on(m_shape, o_shape, m_name, o_name, u, appr, T):
    ax = Axis(u)
    zo = ax.sgn * appr.p_obstacle[ax.k]
    zm = ax.sgn * appr.p_moving[ax.k] - appr.s     # body frame of the mover
    ol, ml = opt_limits(o_shape), opt_limits(m_shape)
    for eps in (0.02, 0.1, 0.5):
        try:
            osec = _section(o_shape, ax, zo + eps, ol)
            msec = _section(m_shape, ax, zm - eps, ml)
            if _area(osec) <= AREA_EPS or _area(msec) <= AREA_EPS:
                continue
            region = _bool(BRepAlgoAPI_Common, osec, msec)
        except EvaluationError:
            continue
        if _area(region) <= 1e-6:
            continue
        strips = _strips(region, ax, _lat_centre(msec, ax))
        lim = opt_limits(region)
        xyz = ax.world(zo, *(((lim[i] + lim[i + 3]) / 2) for i in ax.lat))
        if not strips or any(x["width"] > 1.0 and x["other"] > 1.0 for x in strips):
            return {"kind": "head-on", "part": _leaf(o_name), "axis": None, "overlap_mm": None,
                    "requirement_mm": T, "change_mm": None, "direction": None,
                    "xyz_mm": [round(c, 4) for c in xyz],
                    "text": (f"{_leaf(m_name)} runs into {_leaf(o_name)} across its whole section at {AXES[ax.k]} = "
                             f"{ax.sgn * zo:.3f} mm: the opening is missing, too small in both directions, or misplaced")}
        top = max(strips, key=lambda x: x["width"])
        name = top["axis"]
        same = [x for x in strips if x["axis"] == name]
        sides = sorted({x["side"] for x in same})
        w = max(x["width"] for x in same)
        xyz = list(top["centre"])
        xyz[ax.k] = ax.sgn * zo
        if len(sides) == 2:
            direction = max(same, key=lambda x: (x["width"], x["side"] == "+"))["side"] + name
            text = (f"{_leaf(o_name)} reaches into the path of {_leaf(m_name)} on both {name} sides (up to {w:.3f} mm), "
                    f"met at {AXES[ax.k]} = {ax.sgn * zo:.3f} mm: move each face outward by at least {w + T:.3f} mm "
                    f"({w:.3f} mm overlap + {T} mm requirement), or make {_leaf(m_name)} smaller in {name}")
        else:
            # the obstacle intrudes from this side; its face must move further that way
            sign = sides[0]
            edge = top["lo"] if sign == "+" else top["hi"]
            mover_edge = top["hi"] if sign == "+" else top["lo"]
            direction = sign + name
            text = (f"{_leaf(o_name)} reaches {w:.3f} mm into the path of {_leaf(m_name)} in {name} (its face at "
                    f"{name} = {edge:.3f} mm, the plug's edge at {name} = {mover_edge:.3f} mm), met at "
                    f"{AXES[ax.k]} = {ax.sgn * zo:.3f} mm: move that {_leaf(o_name)} face by at least {w + T:.3f} mm "
                    f"toward {sign}{name} ({w:.3f} mm overlap + {T} mm requirement), or make {_leaf(m_name)} smaller "
                    f"in {name}")
        return {"kind": "head-on", "part": _leaf(o_name), "axis": name, "overlap_mm": round(w, 4),
                "requirement_mm": T, "change_mm": round(w + T, 4), "direction": direction,
                "xyz_mm": [round(c, 4) for c in xyz], "text": text}
    return None
