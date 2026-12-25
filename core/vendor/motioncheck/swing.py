"""Rotation about one fixed axis: a hinged cover or swing-out door (phase10/SPEC.md sections 1-7, erratum P10-E1).
Phase-10 development feature: only projects that declare [hinges], an operation of kind "swing" or a state `pose`
reach this module.

Interfaces (called from procedure.py and project.py):
  parse_hinges(d, prj, *, err, num, alias_list) -> {name: HingeDef}
  parse_swing(ov, op, prj, hinges, *, err, num, group_list, w)      fills a swing OperationDef
  semantic_hinge(prj, hinge_id) -> dict      declared keys (part of the operation's semantic_sha256)
  resolve_hinge(hinge, scene, matches) -> dict   faces, axis, interfaces, separators, allowance, binding (SPEC 1.2)
  binding_hinge(record) -> list              context.binding.hinge entries
  pose_axis(hinge, asm, matches) -> (axis dict | None, [reasons])   the axis a state pose turns about (P10-E1 10)
  posed_shape(shape, axis, angle_deg)        a shape turned by angle_deg about the axis
  run_swing(prj, req, scene, matches, progress, budget) -> (result, items, SwingContext)

The certificate (SPEC 3 with P10-E1). M = moving solid(s), B = base solid(s), L the hinge axis (measured from the first
resolved base cylinder face, P10-E1 4), pose at theta: M turned by theta about L, theta from from_deg to to_deg.
Separators S_k: cylinders {rho = r} and planes {z = c}; z and rho are invariant under the rotation.
  (a) start pose theta0: Boolean common volume of M and B (> 1e-3 mm^3: FAIL hinge_penetration, bracketed by bisection
      on the Boolean along theta to 0.001 deg); touching original face pairs listed with a class (information).
  (b) cells: every solid of M and B clipped to the regions of the separators' sign vectors at the CAD pose (P10-E1 6),
      verified (volumes sum; outside pieces by exact min rho, inside pieces by the analytic-or-box bound of max rho or
      the labelled extremum; planes by exact support); original faces clipped to the cells (areas sum).
  (c) separated pairs: face parts classed D / G / U / H; G by the exact intersection with S_k (P10-E1 1: the per-surface
      table, interior extrema included) within 1e-6 of the declared closure, or inside the radial region over D (M3);
      searches c1 U_M vs all base parts, c2 every moving part vs U_B + H_B (floor), c3 H_M vs D_B + G_B (contact floor).
  (d) non-separated cell pairs and (e) other obstacles: the rotational interval search with containment and Boolean.
The rotational interval search (P10-E1 3): face parts split into search-only radial bands; channels per piece pair,
pruned over the whole stroke by sqrt(zgap^2 + rhogap^2) (P10-E1 2) and by swept boxes; per-channel Lipschitz bound
L_c = min(rho_bar(moving piece), rho_bar(obstacle piece) + R); exact per-interval swept-box pruning (corner arcs); lazy
evaluation; one decision evaluation = one angle, at most 1200 per search.
"""
from __future__ import annotations

import heapq
import itertools
import math
import re
import time

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Ellipse, GeomAbs_Line, GeomAbs_Plane,
                         GeomAbs_Sphere, GeomAbs_Torus)
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location

from . import engine as _engine
from . import seat as _seat
from .errors import EvaluationError, SetupError
from .project_types import HingeDef, HingeInterfaceDef, SwingContext, pair_key, solid_key

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
HINGE_KEYS = {"moving", "base", "axis_direction", "axis_point_mm", "basis", "note", "interface"}
INTERFACE_KEYS = {"name", "kind", "moving_near_mm", "base_near_mm", "note"}
SWING_KEYS = {"hinge", "from_deg", "to_deg", "obstacles", "exclude"}
INTERFACE_KINDS = ("cylinder", "plane")
MAX_SEPARATORS = 3
NEAR_TOL = 0.5            # mm: an interface face passes within this of its near point (SPEC 1.2)
AMBIG_TOL = 1e-4          # mm: two faces this close to the minimum distance are ambiguous
TIE_TOL = 1e-9
PAR_TOL = 1e-6            # |a x a_face| (SPEC 1.2, P10-E1 4)
COAX_TOL = 1e-4           # mm: line-to-line distance of an interface cylinder to the axis
POINT_TOL = 0.5           # mm: the declared axis point to the measured axis
SEAT_TOL = 1e-4           # mm: radii / offsets agree (seated)
SAME_SEP = 1e-4           # mm: interfaces on one separator
EPS = 1e-6                # mm: cell sides, reach, closure containment (SPEC 3.2 b, P10-E1 5)
CONTACT_TOL = 1e-4
VOL_TOL = 1e-3
AREA_TOL = 1e-4
MAX_EVALS = 1200          # SPEC 3.2 g
ACCURACY_EVALS = 40       # sharpening (separate from the decision budget, as the engine)
BRACKET_DEG = 0.001       # P10-E1 3
SPLIT_DEG = 0.0005        # P10-E1 3
ACCURACY_MM = 0.005       # P10-E1 3
MARGIN = 1.0              # R = near + 1 mm (the engine's cap)
LADDER = [2.0 ** k for k in range(-1, 11)]          # radial band rungs (search only), 0.5 .. 1024 mm
RUN_SAMPLES = 16
FRAME = ("assembly frame of input slot 1, mm; theta = right-hand rotation about the hinge axis from the CAD pose, "
         "degrees; angle intervals are written ascending [lo, hi] as sets, and 'first' means first in traversal order "
         "from from_deg towards to_deg (P10-E1 8)")
NOT_CLAIMED = ["support, torque, friction or the hinge's own retention (the pin captured along the axis): the motion is "
               "prescribed",
               "deflection, sag or play of the moving part or the hinge",
               "the interface neighbourhood (faces that meet a separator only on the declared faces' closures, or lie "
               "over them) is held only to non-penetration",
               "fit range of printed parts"]
REVERSE_CLAIM = "the same poses traversed back from {t1:g} to {t0:g} deg (closing), with the same status"
_PRIORITY = {"hinge_penetration": 0, "undeclared_contact": 1, "interference": 2, "below_minimum": 3}
_FACE_CODES = {"missing": "hinge_face_missing", "ambiguous": "hinge_face_ambiguous", "unsupported": "hinge_unsupported",
               "kernel_failure": "hinge_face_missing"}

_r, _rv, _dot, _unit = _seat._r, _seat._rv, _seat._dot, _seat._unit
_compound, _dist, _area, _volume = _seat._compound, _seat._dist, _seat._area, _seat._volume
_gap, _point_box_gap = _seat._gap, _seat._point_box_gap
_as_edge, _as_vertex, _face = _seat._as_edge, _seat._as_vertex, _seat._face


# =============================================================================================
# parsing (phase10/SPEC.md 1.1, 2; P10-E1 10)
# =============================================================================================

def _vec(v, what, err, num, unit=True):
    if not isinstance(v, list) or len(v) != 3:
        raise err(f"{what} must be three numbers, e.g. [0, 0, 1]", "bad_range")
    x = [num(c, f"{what} component") for c in v]
    if not all(math.isfinite(c) for c in x):
        raise err(f"{what} must be finite", "bad_range")
    if not unit:
        return tuple(x)
    n = math.sqrt(sum(c * c for c in x))
    if not n > 0:
        raise err(f"{what} must not be [0, 0, 0]", "bad_range")
    return tuple(c / n for c in x)


def parse_hinges(d, prj, *, err, num, alias_list):
    """[hinges.NAME] tables -> {name: HingeDef}. Problems raise err(message, code) before any geometry."""
    raw = d.get("hinges")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise err("[hinges] must be a table of hinge tables", "bad_range")
    groups = getattr(prj, "groups", None) or {}
    out = {}
    for name, hv in raw.items():
        w = f"[hinges.{name}]"
        if not NAME_RE.match(name):
            raise err(f"hinge name {name!r} must be lower case letters, digits and _", "bad_range")
        if not isinstance(hv, dict):
            raise err(f"{w} must be a table", "bad_range")
        extra = set(hv) - HINGE_KEYS
        if extra:
            raise err(f"{w}: unknown key(s) {sorted(extra)} (known: {sorted(HINGE_KEYS)})", "unknown_key")
        al = {}
        for k in ("moving", "base"):
            if k not in hv:
                raise err(f"{w}: missing {k} (one part alias or group)", "bad_range")
            lst = alias_list(hv[k], f"{w}: {k}", groups_ok=True) if groups else alias_list(hv[k], f"{w}: {k}")
            if len(lst) != 1:
                raise err(f"{w}: {k} must be one part alias or one group", "bad_range")
            if lst[0] not in groups and prj.parts[lst[0]].many:
                raise err(f"{w}: {k} must name one part (alias {lst[0]!r} has many = true)", "bad_range")
            al[k] = lst[0]
        if al["moving"] == al["base"]:
            raise err(f"{w}: moving and base must be different parts", "bad_range")
        if groups:
            from .groups import expand
            both = [a for a in expand(groups, al["moving"]) if a in expand(groups, al["base"])]
            if both:
                raise err(f"{w}: moving and base share {', '.join(both)}; they must share no solid", "bad_range")
        for k in ("axis_direction", "axis_point_mm"):
            if k not in hv:
                raise err(f"{w}: missing {k} (the hinge axis: a direction and a point on it, mm)", "bad_range")
        a = _vec(hv["axis_direction"], f"{w}: axis_direction", err, num)
        p = _vec(hv["axis_point_mm"], f"{w}: axis_point_mm", err, num, unit=False)
        basis = hv.get("basis")
        if basis is not None and (not isinstance(basis, str) or not basis.strip()):
            raise err(f"{w}: basis must be a short text", "bad_range")
        iraw = hv.get("interface", [])
        if not isinstance(iraw, list):
            raise err(f"{w}: interface must be an array of tables ([[hinges.{name}.interface]])", "bad_range")
        ifaces, names = [], set()
        for i, iv in enumerate(iraw, 1):
            iw = f"{w} interface {i}"
            if not isinstance(iv, dict):
                raise err(f"{iw} must be a table", "bad_range")
            extra = set(iv) - INTERFACE_KEYS
            if extra:
                raise err(f"{iw}: unknown key(s) {sorted(extra)} (known: {sorted(INTERFACE_KEYS)})", "unknown_key")
            iname = iv.get("name", f"interface_{i}")
            if not isinstance(iname, str) or not NAME_RE.match(iname):
                raise err(f"{iw}: name {iname!r} must be lower case letters, digits and _", "bad_range")
            if iname in names:
                raise err(f"{w}: duplicate interface name {iname!r}", "duplicate_id")
            names.add(iname)
            kind = iv.get("kind")
            if kind not in INTERFACE_KINDS:
                raise err(f"{iw}: kind must be \"cylinder\" or \"plane\" (got {kind!r})", "bad_range")
            pts = {}
            for k in ("moving_near_mm", "base_near_mm"):
                v = iv.get(k)
                if not isinstance(v, list) or len(v) != 3:
                    raise err(f"{iw}: {k} must be three numbers (mm), a point on the face", "bad_range")
                pts[k] = tuple(num(x, f"{iw}: {k} component") for x in v)
            ifaces.append(HingeInterfaceDef(name=iname, kind=kind, moving_near_mm=pts["moving_near_mm"],
                                            base_near_mm=pts["base_near_mm"], raw=dict(iv)))
        out[name] = HingeDef(id=name, moving=al["moving"], base=al["base"], axis_direction=a, axis_point_mm=p,
                             interfaces=ifaces, basis=basis.strip() if isinstance(basis, str) else None,
                             raw={k: v for k, v in hv.items() if k != "interface"})
    return out


def parse_swing(ov, op, prj, hinges, *, err, num, group_list, w):
    """Fill a swing OperationDef (SPEC 2): op.hinge, op.aliases (moving, base, obstacles, exclude), op.values (from_deg,
    to_deg). min_clearance_mm and band_mm are already in op.values."""
    hid = ov.get("hinge")
    if not isinstance(hid, str) or hid not in hinges:
        raise err(f"{w}: hinge must name a hinge in [hinges] ({', '.join(hinges) or 'none declared'})", "bad_range")
    h = hinges[hid]
    op.hinge = hid
    v = op.values
    v["from_deg"] = num(ov.get("from_deg", 0.0), f"{w}: from_deg")
    if "to_deg" not in ov:
        raise err(f"{w}: missing to_deg (the swing's end angle, degrees from the CAD pose)", "bad_range")
    v["to_deg"] = num(ov["to_deg"], f"{w}: to_deg")
    for k in ("from_deg", "to_deg"):
        if not math.isfinite(v[k]):
            raise err(f"{w}: {k} must be finite", "bad_range")
    if v["from_deg"] == v["to_deg"]:
        raise err(f"{w}: from_deg and to_deg must differ (a swing needs a stroke)", "bad_range")
    if abs(v["to_deg"] - v["from_deg"]) > 360.0:
        raise err(f"{w}: |to_deg - from_deg| must be at most 360 degrees", "bad_range")
    op.aliases = {"moving": [h.moving], "base": [h.base],
                  "obstacles": group_list(ov.get("obstacles", "*"), f"{w}: obstacles", allow_star=True)}
    if "exclude" in ov:
        op.aliases["exclude"] = group_list(ov["exclude"], f"{w}: exclude") if ov["exclude"] else []
    groups = getattr(prj, "groups", None) or {}
    from .groups import expand
    mv = set(expand(groups, h.moving))
    for role in ("obstacles", "exclude"):
        al = op.aliases.get(role)
        if not al or al == "*":
            continue
        both = sorted({m for a in al for m in expand(groups, a) if m in mv})
        if both:
            raise err(f"{w}: {role} names {', '.join(both)}, a moving part of hinge {hid}; the moving part is never "
                      "its own obstacle", "bad_range")


def semantic_hinge(prj, hid):
    """Declared keys of a hinge (part of the operation's semantic_sha256; basis and notes are not hashed)."""
    h = prj.hinges[hid]

    def sel(a):
        if a in (getattr(prj, "groups", None) or {}):
            from .groups import selector
            return selector(prj, a)
        pd = prj.parts[a]
        return {"input": pd.input, "select": list(pd.select), "many": pd.many}
    return {"moving": sel(h.moving), "base": sel(h.base),
            "axis_direction": [round(float(x), 12) + 0.0 for x in h.axis_direction],
            "axis_point_mm": [float(x) for x in h.axis_point_mm],
            "interfaces": [{"name": i.name, "kind": i.kind, "moving_near_mm": list(i.moving_near_mm),
                            "base_near_mm": list(i.base_near_mm)} for i in h.interfaces]}


# =============================================================================================
# geometry helpers
# =============================================================================================

def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _norm(a):
    return math.sqrt(sum(x * x for x in a))


def _sub_shapes(shape, kind):
    out, e = [], TopExp_Explorer(shape, kind)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


def _length(shape):
    g = GProp_GProps()
    BRepGProp.LinearProperties_s(shape, g)
    return abs(g.Mass())


def _box(shape):
    return _seat._limits(_seat._bnd(shape))


def _corners(lim):
    return [(x, y, z) for x in (lim[0], lim[3]) for y in (lim[1], lim[4]) for z in (lim[2], lim[5])]


def _max_tol(shape):
    t = 0.0
    for k, f in ((TopAbs_EDGE, lambda s: BRep_Tool.Tolerance_s(_as_edge(s))),
                 (TopAbs_VERTEX, lambda s: BRep_Tool.Tolerance_s(_as_vertex(s)))):
        for s in _sub_shapes(shape, k):
            try:
                t = max(t, f(s))
            except Exception:  # noqa: BLE001
                continue
    for s in _sub_shapes(shape, TopAbs_FACE):
        try:
            t = max(t, BRep_Tool.Tolerance_s(_face(s)))
        except Exception:  # noqa: BLE001
            continue
    return t


class Axis:
    """The hinge axis L = {p + s a}: z(x) = a.(x - p), rho(x) = |(x - p) - z a| (both invariant under the rotation)."""

    def __init__(self, p, a):
        self.p = [float(x) for x in p]
        self.a = _unit(a)
        t = [1.0, 0.0, 0.0] if abs(self.a[0]) < 0.9 else [0.0, 1.0, 0.0]
        e1 = _sub(t, [self.a[i] * _dot(t, self.a) for i in range(3)])
        self.e1 = _unit(e1)
        self.e2 = _cross(self.a, self.e1)
        self._trsf = {}
        self._edge = None

    def z(self, x):
        return _dot(self.a, _sub(x, self.p))

    def perp(self, x):
        v = _sub(x, self.p)
        z = _dot(self.a, v)
        return [v[i] - z * self.a[i] for i in range(3)]

    def rho(self, x):
        return _norm(self.perp(x))

    def phi(self, x):
        w = self.perp(x)
        return math.atan2(_dot(w, self.e2), _dot(w, self.e1))

    def point(self, z, r=0.0, phi=0.0):
        return [self.p[i] + z * self.a[i] + r * (math.cos(phi) * self.e1[i] + math.sin(phi) * self.e2[i])
                for i in range(3)]

    def trsf(self, deg):
        key = round(float(deg), 12)
        if key not in self._trsf:
            t = gp_Trsf()
            t.SetRotation(gp_Ax1(gp_Pnt(*self.p), gp_Dir(*self.a)), math.radians(deg))
            self._trsf[key] = t
        return self._trsf[key]

    def turn(self, shape, deg):
        if not deg:
            return shape
        return shape.Moved(TopLoc_Location(self.trsf(deg)))

    def turn_point(self, x, deg):
        if not deg:
            return list(x)
        q = gp_Pnt(*x).Transformed(self.trsf(deg))
        return [q.X(), q.Y(), q.Z()]

    def edge(self, half=1e5):
        if self._edge is None:
            p0, p1 = self.point(-half), self.point(half)
            self._edge = BRepBuilderAPI_MakeEdge(gp_Pnt(*p0), gp_Pnt(*p1)).Edge()
        return self._edge

    def cylinder_solid(self, r, z0, z1):
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*self.point(z0)), gp_Dir(*self.a)), r, z1 - z0).Shape()

    def cylinder_face(self, r, z0, z1):
        return _sub_shapes(self.cylinder_solid(r, z0, z1), TopAbs_FACE)[0]

    def record(self):
        return {"point_mm": _rv(self.p, 9), "direction": _rv(self.a, 12)}


def _lin_rho_range(ax, p0, p1):
    """(min, max) of rho over the segment p0..p1 (exact: rho^2 is a quadratic along a line)."""
    w0, w1 = ax.perp(p0), ax.perp(p1)
    d = _sub(w1, w0)
    dd = _dot(d, d)
    r0, r1 = _norm(w0), _norm(w1)
    if dd <= 1e-24:
        return r0, r0, None
    t = max(0.0, min(1.0, -_dot(w0, d) / dd))
    rt = _norm([w0[i] + t * d[i] for i in range(3)])
    return min(r0, r1, rt), max(r0, r1), t


def _conic(ax, c):
    """(centre, A, B, U, V, t0, t1) of a circle or ellipse edge's curve, or None."""
    t = c.GetType()
    if t == GeomAbs_Circle:
        g = c.Circle()
        A = B = g.Radius()
    elif t == GeomAbs_Ellipse:
        g = c.Ellipse()
        A, B = g.MajorRadius(), g.MinorRadius()
    else:
        return None
    pos = g.Position()
    o, xd, yd = pos.Location(), pos.XDirection(), pos.YDirection()
    return ([o.X(), o.Y(), o.Z()], A, B, [xd.X(), xd.Y(), xd.Z()], [yd.X(), yd.Y(), yd.Z()], c.FirstParameter(),
            c.LastParameter())


def _conic_fn(ax, cn, mode="rho"):
    """h(t) along a conic: rho (mode "rho") or z (mode "z"), with precomputed components."""
    C, A, B, U, V = cn[:5]
    if mode == "z":
        z0, zu, zv = ax.z(C), A * _dot(ax.a, U), B * _dot(ax.a, V)
        return lambda t: z0 + zu * math.cos(t) + zv * math.sin(t)
    c0 = ax.perp(C)
    up = _sub(U, [_dot(U, ax.a) * x for x in ax.a])
    vp = _sub(V, [_dot(V, ax.a) * x for x in ax.a])
    cx, cy, cz = c0
    ux, uy, uz = A * up[0], A * up[1], A * up[2]
    vx, vy, vz = B * vp[0], B * vp[1], B * vp[2]

    def h(t):
        c, s_ = math.cos(t), math.sin(t)
        return math.sqrt((cx + ux * c + vx * s_) ** 2 + (cy + uy * c + vy * s_) ** 2 + (cz + uz * c + vz * s_) ** 2)
    return h


def _conic_point(cn, t):
    C, A, B, U, V = cn[:5]
    return [C[i] + A * math.cos(t) * U[i] + B * math.sin(t) * V[i] for i in range(3)]


def _conic_ub(ax, cn):
    """|c_perp| + sqrt(lambda_max) (exact when the centre is on L; sound by the triangle inequality otherwise)."""
    C, A, B, U, V = cn[:5]
    up, vp = ax.perp([ax.p[i] + U[i] for i in range(3)]), ax.perp([ax.p[i] + V[i] for i in range(3)])
    m11, m22, m12 = A * A * _dot(up, up), B * B * _dot(vp, vp), A * B * _dot(up, vp)
    tr, det = m11 + m22, m11 * m22 - m12 * m12
    lam = tr / 2.0 + math.sqrt(max(0.0, tr * tr / 4.0 - det))
    return ax.rho(C) + math.sqrt(max(0.0, lam))


def _conic_extrema(ax, cn, mode="rho", n=720):
    """Sampled-and-refined extrema of h (rho or z) on a conic arc. h^2 (rho) or h (z) is a trigonometric polynomial of
    degree <= 2, so there are at most four critical points; constant stretches have none. Returns ([(t, h, point,
    'max'|'min'|'end')], lo, hi)."""
    h = _conic_fn(ax, cn, mode)
    t0, t1 = cn[5], cn[6]
    ts = [t0 + (t1 - t0) * k / n for k in range(n + 1)]
    vals = [h(t) for t in ts]
    out = []
    for k in range(1, n):
        for kind in ("max", "min"):
            if kind == "max":
                hit = vals[k] > vals[k - 1] and vals[k] >= vals[k + 1]
            else:
                hit = vals[k] < vals[k - 1] and vals[k] <= vals[k + 1]
            if not hit or len(out) >= 16:
                continue
            a, b = ts[k - 1], ts[k + 1]
            for _ in range(100):                     # golden section
                m1, m2 = a + (b - a) * 0.381966, a + (b - a) * 0.618034
                f1, f2 = h(m1), h(m2)
                if (f1 > f2) == (kind == "max"):
                    b = m2
                else:
                    a = m1
                if b - a < 1e-13:
                    break
            tm = (a + b) / 2.0
            out.append((tm, h(tm), _conic_point(cn, tm), kind))
    for t in (t0, t1):
        out.append((t, h(t), _conic_point(cn, t), "end"))
    rs = [x[1] for x in out] + vals
    return out, min(rs), max(rs)


def edge_rho_ub(ax, e):
    """A sound upper bound of rho over an edge: line -> endpoints; conic -> |c_perp| + sqrt(lambda_max); else the corners
    of its as-built box (rho^2 is convex)."""
    try:
        c = BRepAdaptor_Curve(_as_edge(e))
        t = c.GetType()
        if t == GeomAbs_Line:
            p0, p1 = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
            return _lin_rho_range(ax, [p0.X(), p0.Y(), p0.Z()], [p1.X(), p1.Y(), p1.Z()])[1]
        cn = _conic(ax, c)
        if cn is not None:
            return min(_conic_ub(ax, cn), _box_rho_max(ax, _box(e)))
    except Exception:  # noqa: BLE001
        pass
    return _box_rho_max(ax, _box(e))


def _box_rho_max(ax, lim):
    return max(ax.rho(c) for c in _corners(lim))


def _box_rho_min(ax, lim):
    """A sound lower bound of rho over a box: the distance from the axis to the box's projection on the plane
    perpendicular to a (a convex polygon)."""
    pts = []
    for c in _corners(lim):
        w = ax.perp(c)
        pts.append((_dot(w, ax.e1), _dot(w, ax.e2)))
    pts = sorted(set(pts))
    if len(pts) < 3:
        return min(math.hypot(*q) for q in pts) if pts else 0.0

    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in pts:
        while len(lower) >= 2 and cr(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(pts):
        while len(upper) >= 2 and cr(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        return min(math.hypot(*q) for q in pts)
    inside = all(cr(hull[i], hull[(i + 1) % len(hull)], (0.0, 0.0)) >= -1e-12 for i in range(len(hull)))
    if inside:
        return 0.0
    best = float("inf")
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 <= 0 else max(0.0, min(1.0, -(a[0] * dx + a[1] * dy) / L2))
        best = min(best, math.hypot(a[0] + t * dx, a[1] + t * dy))
    return max(0.0, best - 1e-9)


def _surface(f):
    try:
        return BRepAdaptor_Surface(_face(f))
    except Exception:  # noqa: BLE001
        return None


def _parallel(u, a, tol=1e-12):
    return _norm(_cross(_unit(u), a)) <= tol


def face_rho_ub(ax, f):
    """M1.3 / M5: a sound upper bound of rho over one face, (value, method). Coaxial or parallel cylinder: R + e; plane
    and coaxial cone: the max over its boundary edges (convexity / monotone); sphere: rho(centre) + R; torus: rho(centre)
    + R + r; anything else: the corners of its as-built box. Never above the box bound."""
    lim = _box(f)
    box = _box_rho_max(ax, lim)
    s = _surface(f)
    if s is None:
        return box, "box"
    t = s.GetType()
    try:
        if t == GeomAbs_Cylinder:
            cy = s.Cylinder()
            ax1 = cy.Axis()
            d = [ax1.Direction().X(), ax1.Direction().Y(), ax1.Direction().Z()]
            if _parallel(d, ax.a, 1e-12):
                o = ax1.Location()
                return min(box, cy.Radius() + ax.rho([o.X(), o.Y(), o.Z()])), "analytic"
        elif t == GeomAbs_Plane or (t == GeomAbs_Cone and _coaxial_cone(ax, s)):
            es = _sub_shapes(f, TopAbs_EDGE)
            if es:
                return min(box, max(edge_rho_ub(ax, e) for e in es)), "analytic"
        elif t == GeomAbs_Sphere:
            sp = s.Sphere()
            o = sp.Location()
            return min(box, ax.rho([o.X(), o.Y(), o.Z()]) + sp.Radius()), "analytic"
        elif t == GeomAbs_Torus:
            to = s.Torus()
            o = to.Location()
            return min(box, ax.rho([o.X(), o.Y(), o.Z()]) + to.MajorRadius() + to.MinorRadius()), "analytic"
    except Exception:  # noqa: BLE001
        pass
    return box, "box"


def _coaxial_cone(ax, s):
    try:
        co = s.Cone()
        a1 = co.Axis()
        d = [a1.Direction().X(), a1.Direction().Y(), a1.Direction().Z()]
        o = a1.Location()
        return _parallel(d, ax.a, 1e-9) and ax.rho([o.X(), o.Y(), o.Z()]) <= 1e-9
    except Exception:  # noqa: BLE001
        return False


def rho_max_bound(ax, shape):
    """(sound upper bound of max rho over a shape (faces, else edges, else box), method)."""
    faces = _sub_shapes(shape, TopAbs_FACE)
    tol = _max_tol(shape)
    if faces:
        vals = [face_rho_ub(ax, f) for f in faces]
        return max(v for v, _ in vals) + tol, ("analytic" if all(m == "analytic" for _, m in vals) else "box")
    edges = _sub_shapes(shape, TopAbs_EDGE)
    if edges:
        return max(edge_rho_ub(ax, e) for e in edges) + tol, "analytic"
    return _box_rho_max(ax, _box(shape)) + tol, "box"


def rho_max_extremum(ax, shape):
    """P10-E1 6 fallback: R_out - dist(shape, a coaxial cylinder face of radius R_out), R_out = box bound + 1 mm, the face
    longer than the model. None on a kernel failure."""
    lim = _box(shape)
    rout = _box_rho_max(ax, lim) + 1.0
    zs = [ax.z(c) for c in _corners(lim)]
    try:
        f = ax.cylinder_face(rout, min(zs) - 10.0, max(zs) + 10.0)
        r = _dist(shape, f)
    except Exception:  # noqa: BLE001
        return None
    return None if r is None else rout - r[0]


def face_rho_lb(ax, f):
    """A sound analytic lower bound of rho over one face, or None: a cylinder parallel to the axis (axis offset e) has
    rho >= |R - e| (exact for a face spanning its near generatrix); a sphere rho >= rho(centre) - R; a torus with its axis
    parallel rho >= rho(centre) - R - r (coaxial: R - r)."""
    s = _surface(f)
    if s is None:
        return None
    t = s.GetType()
    try:
        if t == GeomAbs_Cylinder:
            cy = s.Cylinder()
            a1 = cy.Axis()
            d = [a1.Direction().X(), a1.Direction().Y(), a1.Direction().Z()]
            if _parallel(d, ax.a, 1e-12):
                o = a1.Location()
                return abs(cy.Radius() - ax.rho([o.X(), o.Y(), o.Z()]))
        elif t == GeomAbs_Sphere:
            sp = s.Sphere()
            o = sp.Location()
            return max(0.0, ax.rho([o.X(), o.Y(), o.Z()]) - sp.Radius())
        elif t == GeomAbs_Torus:
            to = s.Torus()
            a1 = to.Position().Axis()
            d = [a1.Direction().X(), a1.Direction().Y(), a1.Direction().Z()]
            if _parallel(d, ax.a, 1e-12):
                o = a1.Location()
                e = ax.rho([o.X(), o.Y(), o.Z()])
                return max(0.0, to.MajorRadius() - e - to.MinorRadius())
    except Exception:  # noqa: BLE001
        return None
    return None


def rho_min_exact(ax, shape):
    """The min rho of a shape: the BRepExtrema distance to an axis segment longer than the model, guarded by the minimum
    over the shape's vertices (STEP_A A6) and by every face's analytic lower bound (face_rho_lb). The guard matters:
    BRepExtrema returns R + e, the far side, for a cylinder face parallel to the axis with a small offset e (measured: e
    up to 1e-3; P10-E4 D1). None on a kernel failure."""
    r = _dist(shape, ax.edge())
    if r is None:
        return None
    v = [ax.rho(_seat._pt(BRep_Tool.Pnt_s(_as_vertex(x)))) for x in _sub_shapes(shape, TopAbs_VERTEX)]
    lb = [x for x in (face_rho_lb(ax, f) for f in _sub_shapes(shape, TopAbs_FACE)) if x is not None]
    return min([r[0]] + v + lb)


def z_range(ax, lim):
    """A sound z-range of anything in the box (the projections of its corners on a)."""
    zs = [ax.z(c) for c in _corners(lim)]
    return min(zs), max(zs)


def z_support(ax, shape):
    """Exact support extents along a (engine.support, as P9): (min, max)."""
    hi = _engine.support(shape, list(ax.a))[0]
    lo = -_engine.support(shape, [-x for x in ax.a])[0]
    return lo - _dot(ax.a, ax.p), hi - _dot(ax.a, ax.p)


def swept_box(ax, lim, lo_deg, hi_deg):
    """The exact AABB of everything the box `lim` sweeps when turned by any angle in [lo, hi] (degrees): for each angle
    the AABB of the turned box is attained at its corners, so the swept AABB is the AABB of the 8 corner arcs; each
    arc's AABB is its endpoints plus the axis directions it crosses (STEP_A 3.1.4)."""
    full = hi_deg - lo_deg >= 360.0 - 1e-9
    a0, a1 = math.radians(lo_deg), math.radians(hi_deg)
    mins, maxs = [float("inf")] * 3, [-float("inf")] * 3
    for c in _corners(lim):
        z = ax.z(c)
        w = ax.perp(c)
        r = _norm(w)
        ph = math.atan2(_dot(w, ax.e2), _dot(w, ax.e1))
        for k in range(3):
            base = ax.p[k] + z * ax.a[k]
            A = math.hypot(ax.e1[k], ax.e2[k])
            if r * A <= 0.0:
                mins[k] = min(mins[k], base)
                maxs[k] = max(maxs[k], base)
                continue
            psi = math.atan2(ax.e2[k], ax.e1[k])        # value = base + r A cos(phi + theta - psi)
            vals = [base + r * A * math.cos(ph + a0 - psi), base + r * A * math.cos(ph + a1 - psi)]
            if full:
                vals += [base + r * A, base - r * A]
            else:
                for target, v in ((0.0, base + r * A), (math.pi, base - r * A)):
                    # is there theta in [a0, a1] with ph + theta - psi = target (mod 2 pi)?
                    x0 = ph + a0 - psi - target
                    k2 = math.ceil(x0 / (2 * math.pi) - 1e-15)
                    if x0 <= 2 * math.pi * k2 <= ph + a1 - psi - target:
                        vals.append(v)
            mins[k] = min(mins[k], min(vals))
            maxs[k] = max(maxs[k], max(vals))
    return (mins[0], mins[1], mins[2], maxs[0], maxs[1], maxs[2])


def turned_box(ax, lim, deg):
    return swept_box(ax, lim, deg, deg)


def posed_shape(shape, axis, angle_deg):
    """A shape turned by angle_deg about the axis record {"point_mm", "direction"} (a state pose, SPEC 6.1)."""
    return Axis(axis["point_mm"], axis["direction"]).turn(shape, float(angle_deg))


# =============================================================================================
# measurement on every revision (SPEC 1.2, P10-E1 4, 5, 8)
# =============================================================================================

def _member_of(matches, alias, key):
    m = (matches or {}).get(alias)
    mo = getattr(m, "member_of", None) or {}
    return mo.get(key)


def _cyl_info(f):
    """(radius, axis point, axis direction, convex) of a cylindrical face; convex = material inside (outward normal
    pointing away from the face's own axis)."""
    s = BRepAdaptor_Surface(_face(f))
    cy = s.Cylinder()
    a1 = cy.Axis()
    o, d = a1.Location(), a1.Direction()
    o, d = [o.X(), o.Y(), o.Z()], [d.X(), d.Y(), d.Z()]
    u0, u1, v0, v1 = BRepTools.UVBounds_s(_face(f))
    P, N = gp_Pnt(), gp_Vec()
    BRepGProp_Face(_face(f)).Normal((u0 + u1) / 2.0, (v0 + v1) / 2.0, P, N)
    w = _sub([P.X(), P.Y(), P.Z()], o)
    w = _sub(w, [_dot(w, d) * x for x in d])
    return cy.Radius(), o, d, _dot(w, [N.X(), N.Y(), N.Z()]) > 0.0


def _resolve_face(alias, side, near, kind, matches, cache):
    """One side of one interface (SPEC 1.2): the face nearest the near point within 0.5 mm, ambiguity within 1e-4 mm,
    cylindrical (kind cylinder) or planar (kind plane). Returns (record, _Face or None). Never raises."""
    rec = _seat._face_record(alias)
    label = f"{side}_near_mm {list(near)}"
    m = (matches or {}).get(alias)
    if not _seat._alias_usable(m):
        st = "not in the project" if m is None else f"{m.status}, identity {getattr(m, 'identity', None)}"
        rec["message"] = (f"part alias {alias!r} is unresolved on this revision ({st}); the {side} interface face at "
                          f"{label} cannot be measured")
        return rec, None
    cands, failed = [], 0
    for lf in m.leaves:
        for fr in _seat._faces_of(lf, cache):
            if _point_box_gap(near, fr.lim) > NEAR_TOL + 1e-6:
                continue
            d = _seat._point_dist(near, fr.face)
            if d is None:
                failed += 1
                continue
            if d <= NEAR_TOL:
                cands.append((d, fr))
    if not cands:
        rec["message"] = (f"no face of {alias!r} comes within {NEAR_TOL} mm of {label}"
                          + (f" ({failed} distance queries failed)" if failed else ""))
        return rec, None
    dmin = min(d for d, _ in cands)
    close = sorted([c for c in cands if c[0] <= dmin + AMBIG_TOL], key=lambda c: (c[0], c[1].key, c[1].idx))
    d, fr = close[0]
    _seat._fill(rec, fr, d, [0.0, 0.0, 1.0])
    rec["plane_offset_mm"] = None
    rec["normal"] = None
    if len(close) > 1:
        rec["status"] = "ambiguous"
        rec["candidates"] = [{"solid": f.key, "face_index": f.idx, "distance_from_near_mm": _r(x, 9),
                              "surface": _seat._surface_name(f.face)} for x, f in close]
        rec["message"] = (f"{len(close)} faces of {alias!r} lie within {AMBIG_TOL} mm of the minimum distance from "
                          f"{label} ({', '.join(f.name() for _, f in close)}); give a point inside one face")
        return rec, None
    s = _surface(fr.face)
    t = s.GetType() if s is not None else None
    want = GeomAbs_Cylinder if kind == "cylinder" else GeomAbs_Plane
    if t != want:
        rec["status"] = "unsupported"
        rec["message"] = (f"the face at {label} is a {rec['surface']} ({fr.name()}); a {kind} interface needs a "
                          f"{'cylindrical' if kind == 'cylinder' else 'planar'} face")
        return rec, None
    if kind == "cylinder":
        R, o, dvec, convex = _cyl_info(fr.face)
        rec.update(radius_mm=_r(R, 9), convex=convex, face_axis={"point_mm": _rv(o, 9), "direction": _rv(dvec, 12)})
    else:
        pl = fr.plane
        rec["normal"] = _rv(pl[0], 12)
    rec["status"] = "resolved"
    rec["message"] = f"measured: {rec['surface']} {fr.name()}, {d:.6f} mm from {label}"
    return rec, fr


def _line_dist(p1, d1, p2):
    """Distance from point p2 to the line p1 + s d1 (d1 unit)."""
    w = _sub(p2, p1)
    return _norm(_cross(w, d1))


def _angle_deg(u, v):
    c = abs(_dot(_unit(u), _unit(v)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def resolve_hinge(hinge, scene, matches):
    """SPEC 1.2 with P10-E1 4, 5 and 8 on this revision: interface faces, the axis (measured or declared), interface
    statuses, separators with their exactness, the allowance and the binding entries. Never raises for geometry."""
    rec = {"id": hinge.id, "moving": hinge.moving, "base": hinge.base, "axis": None, "interfaces": [], "separators": [],
           "allowance": "withheld", "withheld_because": [], "reasons": [], "binding": [], "flags": {}}
    reasons = rec["reasons"]
    cache = {}
    faces = {}

    def why(code, message, **extra):
        reasons.append({"code": code, "status": "INCONCLUSIVE", "message": message,
                        **{k: v for k, v in extra.items() if v is not None}})

    hint = {"missing": "check the alias and the near point against `motioncheck project parts` and the CAD; the point "
                       "must lie within 0.5 mm of the interface face",
            "ambiguous": "give a point inside one face (moving_near_mm / base_near_mm), away from its edges",
            "unsupported": "a cylinder interface needs a cylindrical face, a plane interface a planar face"}
    rows = []
    for it in hinge.interfaces:
        row = {"name": it.name, "kind": it.kind, "status": None, "moving_face": None, "base_face": None,
               ("radius_mm" if it.kind == "cylinder" else "offset_mm"): None, "gap_mm": None, "area_start_mm2": None,
               "contact_possible_deg": None, "message": None, "exact": None, "depth_mm": None}
        sides = {}
        for side, near, alias in (("moving", it.moving_near_mm, hinge.moving), ("base", it.base_near_mm, hinge.base)):
            try:
                frec, fr = _resolve_face(alias, side, [float(c) for c in near], it.kind, matches, cache)
            except Exception as e:  # noqa: BLE001 - a kernel failure: the face is not measured
                frec, fr = _seat._face_record(alias), None
                frec.update(status="kernel_failure", message=f"measuring the {side} face failed: {type(e).__name__}: {e}")
            if fr is not None:
                mem = _member_of(matches, alias, fr.key)
                if mem is not None:
                    frec["member"] = mem
            row[f"{side}_face"] = frec
            sides[side] = fr
            if frec["status"] != "resolved":
                why(_FACE_CODES.get(frec["status"], "hinge_face_missing"),
                    f"hinge {hinge.id} interface {it.name}: {side} face {frec['status']}: {frec['message']}",
                    interface=it.name, side=side, next_step=hint.get(frec["status"]))
        if sides["moving"] is None or sides["base"] is None:
            st = row["moving_face"]["status"] if row["moving_face"]["status"] != "resolved" else row["base_face"]["status"]
            row["status"] = "missing" if st == "kernel_failure" else st
        rows.append(row)
        faces[it.name] = (sides["moving"], sides["base"])
    rec["interfaces"] = rows
    da = list(hinge.axis_direction)
    dp = [float(x) for x in hinge.axis_point_mm]
    cyl = [it for it in hinge.interfaces if it.kind == "cylinder"]
    not_coax, no_axis = [], False
    axis = None
    if not cyl:
        axis = Axis(dp, da)
        rec["axis"] = {"point_mm": _rv(dp, 9), "direction": _rv(axis.a, 12), "source": "declared", "from_face": None,
                       "note": "no cylinder interface: the declared axis (a declared test value, SPEC 1.2)"}
    else:
        nonpar = []
        for it in cyl:
            fr = faces[it.name][1]
            if fr is None:
                continue
            _, o, d, _ = _cyl_info(fr.face)
            if _norm(_cross(_unit(d), _unit(da))) <= PAR_TOL:
                if axis is None:
                    sgn = 1.0 if _dot(d, da) >= 0 else -1.0
                    a = [sgn * x for x in _unit(d)]
                    foot = [o[i] + _dot(_sub(dp, o), a) * a[i] for i in range(3)]
                    axis = Axis(foot, a)
                    rec["axis"] = {"point_mm": _rv(foot, 9), "direction": _rv(a, 12), "source": "measured",
                                   "from_face": dict(rows[hinge.interfaces.index(it)]["base_face"]),
                                   "interface": it.name}
            else:
                nonpar.append((it, fr, d))
        for it, fr, d in nonpar:
            ang = _angle_deg(d, da)
            not_coax.append(it.name)
            why("hinge_not_coaxial", f"hinge {hinge.id} interface {it.name}: the base cylinder face {fr.name()} is not "
                f"parallel to the declared axis direction {_rv(_unit(da), 6)}: {ang:.6g} deg apart (limit {PAR_TOL} "
                "rad)", interface=it.name, side="base", angle_deg=_r(ang, 9),
                next_step="give the hinge's real axis direction, or declare the interface on the bearing face")
        if axis is None:
            no_axis = True
            if not nonpar:
                why("hinge_face_missing", f"hinge {hinge.id}: no base cylinder face resolves, so the axis cannot be "
                    "measured; nothing that needs the motion is evaluated (P10-E1 4)",
                    next_step="fix the base near points of the cylinder interfaces")
    if axis is not None and rec["axis"]["source"] == "measured":
        off = _line_dist(axis.p, axis.a, dp)
        rec["axis"]["declared_point_offset_mm"] = _r(off, 9)
        rec["axis"]["declared_direction_angle_deg"] = _r(_angle_deg(axis.a, da), 9)
        if off > POINT_TOL:
            not_coax.append(None)
            why("hinge_not_coaxial", f"hinge {hinge.id}: the declared axis_point_mm {_rv(dp, 6)} is {off:.6f} mm from the "
                f"measured axis (limit {POINT_TOL} mm)", offset_mm=_r(off, 9),
                next_step="correct axis_point_mm to a point on the modelled hinge axis")
        for it, row in zip(hinge.interfaces, rows):
            if it.kind != "cylinder":
                continue
            for side, fr in zip(("moving", "base"), faces[it.name]):
                if fr is None:
                    continue
                _, o, d, _ = _cyl_info(fr.face)
                par = _norm(_cross(_unit(d), axis.a))
                dist = _line_dist(axis.p, axis.a, o)
                row[f"{side}_face"]["axis_offset_mm"] = _r(dist, 9)
                row[f"{side}_face"]["axis_angle_deg"] = _r(_angle_deg(d, axis.a), 9)
                if par > PAR_TOL or dist > COAX_TOL:
                    if (it.name, side) not in [(n, "base") for n in not_coax if n]:
                        not_coax.append(it.name)
                        why("hinge_not_coaxial", f"hinge {hinge.id} interface {it.name}: the {side} face {fr.name()} is "
                            f"{dist:.6f} mm and {_angle_deg(d, axis.a):.6g} deg off the measured axis (limits "
                            f"{COAX_TOL} mm, {PAR_TOL} rad)", interface=it.name, side=side, offset_mm=_r(dist, 9),
                            angle_deg=_r(_angle_deg(d, axis.a), 9),
                            next_step="every cylinder interface face must lie on the hinge axis")
                    row["status"] = "not_coaxial"
    rec["_axis"] = axis
    # P10-E1 5: a face of the wrong surface type is hinge_unsupported, which stops (b)-(d)
    unsupported = any(r[f"{side}_face"]["status"] == "unsupported" for r in rows for side in ("moving", "base"))
    seps = []
    if axis is not None:
        a = axis.a
        for it, row in zip(hinge.interfaces, rows):
            mfr, bfr = faces[it.name]
            if mfr is None or bfr is None or row["status"] == "not_coaxial":
                continue
            if it.kind == "cylinder":
                rm, _, _, cm = _cyl_info(mfr.face)
                rb, _, _, cb = _cyl_info(bfr.face)
                row["moving_face"]["convex"], row["base_face"]["convex"] = cm, cb
                if cm == cb:
                    unsupported = True
                    row["status"] = "unsupported"
                    why("hinge_unsupported", f"hinge {hinge.id} interface {it.name}: both faces are "
                        f"{'convex' if cm else 'concave'} (two faces on one side); a bearing pairs a pin with a bore",
                        interface=it.name)
                    continue
                gap = (rm - rb) if not cm else (rb - rm)          # concave radius - convex radius
                row["gap_mm"] = _r(gap, 9)
                row["radius_mm"] = _r(rb, 9)
                row["moving_side"] = "inside" if cm else "outside"
                if abs(rm - rb) > SEAT_TOL:
                    row["status"] = "not_seated"
                    why("hinge_not_seated", f"hinge {hinge.id} interface {it.name}: the radii differ by {gap:+.6f} mm "
                        f"(limit {SEAT_TOL} mm): not a line-to-line bearing", interface=it.name, gap_mm=_r(gap, 9),
                        next_step="model the pin and the bore line-to-line, or declare no interface")
                    continue
                row["status"] = "seated"
            else:
                nm, nb = mfr.plane[0], bfr.plane[0]
                bad = (_norm(_cross(nm, a)) > PAR_TOL or _norm(_cross(nb, a)) > PAR_TOL or _dot(nm, nb) > -1 + 1e-9)
                if bad:
                    unsupported = True
                    row["status"] = "unsupported"
                    why("hinge_unsupported", f"hinge {hinge.id} interface {it.name}: a plane interface needs two planar "
                        f"faces facing each other with normals along the axis (moving {_rv(nm, 6)}, base {_rv(nb, 6)}, "
                        f"axis {_rv(a, 6)}; limit {PAR_TOL})", interface=it.name)
                    continue
                om, ob = axis.z(mfr.plane[1]), axis.z(bfr.plane[1])
                sb = 1.0 if _dot(nb, a) > 0 else -1.0
                gap = (om - ob) * sb
                row["gap_mm"] = _r(gap, 9)
                row["offset_mm"] = _r(ob, 9)
                row["moving_side"] = "+" if _dot(nm, a) < 0 else "-"
                if abs(om - ob) > SEAT_TOL:
                    row["status"] = "not_seated"
                    why("hinge_not_seated", f"hinge {hinge.id} interface {it.name}: the thrust faces' axial offsets differ "
                        f"by {gap:+.6f} mm (limit {SEAT_TOL} mm)", interface=it.name, gap_mm=_r(gap, 9),
                        next_step="the declared thrust faces must be coplanar (facing) at the CAD pose")
                    continue
                row["status"] = "seated"
            # separators: same kind, value within 1e-4, same moving side (first appearance in declaration order)
            val = row.get("radius_mm") if it.kind == "cylinder" else row.get("offset_mm")
            side = row["moving_side"]
            hit = next((s for s in seps if s["kind"] == it.kind and abs(s["_v0"] - val) <= SAME_SEP), None)
            if hit is not None and hit["moving_side"] != side:
                unsupported = True
                why("hinge_unsupported", f"hinge {hinge.id}: interfaces {', '.join(hit['interfaces'])} and {it.name} lie "
                    f"on one {'radius' if it.kind == 'cylinder' else 'plane'} with opposite moving sides (P10-E1 5)",
                    interface=it.name)
                continue
            if hit is None:
                hit = {"index": len(seps), "kind": it.kind, "moving_side": side, "_v0": val, "interfaces": [],
                       "_m": [], "_b": []}
                seps.append(hit)
            hit["interfaces"].append(it.name)
            hit["_m"].append(mfr)
            hit["_b"].append(bfr)
            row["separator"] = hit["index"]
        if len(seps) > MAX_SEPARATORS:
            unsupported = True
            why("hinge_unsupported", f"hinge {hinge.id} has {len(seps)} distinct separators; at most {MAX_SEPARATORS} are "
                "supported (SPEC 1.2)", separators=len(seps))
        # exactness (P10-E1 5): the separator value from its base faces; every moving face on its side within 1e-6
        for s in seps:
            try:
                _separator_exactness(axis, s)
            except Exception as e:  # noqa: BLE001
                s.update(value=None, exact=False, depth_mm=None, kernel=f"{type(e).__name__}: {e}")
                why("kernel_failure", f"hinge {hinge.id} separator {s['index']}: its extents could not be measured "
                    f"({s['kernel']})", separator=s["index"])
            for nm in s["interfaces"]:
                rw = rows[[i.name for i in hinge.interfaces].index(nm)]
                rw["exact"] = s.get("exact")
                rw["depth_mm"] = s.get("depth_mm")
    rec["_seps"] = seps
    rec["separators"] = [{"index": s["index"], "kind": s["kind"],
                          ("radius_mm" if s["kind"] == "cylinder" else "offset_mm"):
                              None if s.get("value") is None else _r(s["value"], 9),
                          "moving_side": s["moving_side"], "interfaces": list(s["interfaces"]),
                          "exact": bool(s.get("exact")), "depth_mm": None if s.get("depth_mm") is None else
                          _r(s["depth_mm"], 9), "verification": s.get("method"),
                          **({"deepest_moving_face": s["deepest"]} if s.get("deepest") else {})} for s in seps]
    rec["_faces"] = faces
    codes = list(dict.fromkeys(r["code"] for r in reasons))
    nonexact = [s for s in seps if not s.get("exact")]
    rec["flags"] = {"no_axis": no_axis, "not_coaxial": bool(not_coax), "unsupported": unsupported,
                    "nonexact": [s["index"] for s in nonexact]}
    if nonexact and "hinge_not_seated" not in codes:
        codes.append("hinge_not_seated")
    rec["withheld_because"] = codes
    rec["allowance"] = ("granted" if not codes and all(r["status"] == "seated" for r in rows) else "withheld")
    if not hinge.interfaces:
        rec["allowance"] = "granted" if not codes else "withheld"
    rec["binding_complete"] = all(r["moving_face"]["status"] == "resolved" and r["base_face"]["status"] == "resolved"
                                  for r in rows)
    rec["binding"] = _binding_entries(hinge, rows, faces, axis)
    return rec


def _separator_exactness(axis, s):
    """P10-E1 5 / M7: the separator's value from its declared base faces, and exactness of its declared moving faces."""
    side = s["moving_side"]
    if s["kind"] == "cylinder":
        if side == "inside":            # base outside: r = min over base faces of exact min rho
            vals = [rho_min_exact(axis, f.face) for f in s["_b"]]
            if any(v is None for v in vals):
                raise RuntimeError("min rho query failed")
            r = min(vals)
            worst, deepest, method = 0.0, None, "analytic"
            for f in s["_m"]:
                hi, m = rho_max_bound(axis, f.face)
                if hi > r + EPS:
                    ex = rho_max_extremum(axis, f.face)
                    if ex is not None and ex < hi:
                        hi, m = ex, "extremum"
                if m != "analytic":
                    method = m
                if hi - r > worst:
                    worst, deepest = hi - r, {"solid": f.key, "face_index": f.idx}
        else:                           # base inside: r = max over base faces of max rho
            r, method = None, "analytic"
            for f in s["_b"]:
                hi, m = rho_max_bound(axis, f.face)
                hi -= _max_tol(f.face)          # the separator radius is geometric; tolerances enter the 1e-6 checks
                if m != "analytic":
                    ex = rho_max_extremum(axis, f.face)
                    if ex is not None:
                        hi, m = min(hi, ex), "extremum"
                    method = m
                r = hi if r is None else max(r, hi)
            worst, deepest = 0.0, None
            for f in s["_m"]:
                lo = rho_min_exact(axis, f.face)
                if lo is None:
                    raise RuntimeError("min rho query failed")
                if r - lo > worst:
                    worst, deepest = r - lo, {"solid": f.key, "face_index": f.idx}
    else:
        method = "support"
        if side == "+":                 # base below (outward +a): c = max over base faces of support max
            r = max(z_support(axis, f.face)[1] for f in s["_b"])
            worst, deepest = 0.0, None
            for f in s["_m"]:
                lo = z_support(axis, f.face)[0]
                if r - lo > worst:
                    worst, deepest = r - lo, {"solid": f.key, "face_index": f.idx}
        else:
            r = min(z_support(axis, f.face)[0] for f in s["_b"])
            worst, deepest = 0.0, None
            for f in s["_m"]:
                hi = z_support(axis, f.face)[1]
                if hi - r > worst:
                    worst, deepest = hi - r, {"solid": f.key, "face_index": f.idx}
    s.update(value=r, exact=worst <= EPS, depth_mm=worst, deepest=deepest, method=method)


def _binding_entries(hinge, rows, faces, axis):
    """context.binding.hinge: one entry per interface and side (status, solid, member, radius or offset rounded to
    1e-6 mm, the face's axis line and z-extent for the P10-E1 10 'moved' rule, area rounded to 1e-4 mm^2)."""
    out = []
    for it, row in zip(hinge.interfaces, rows):
        for side, fr in zip(("moving", "base"), faces[it.name]):
            f = row[f"{side}_face"]
            e = {"interface": it.name, "side": side, "kind": it.kind, "status": f["status"], "solid": f["solid"],
                 "area_mm2": None if f["area_mm2"] is None else _r(f["area_mm2"], 4)}
            if f.get("member") is not None:
                e["member"] = f["member"]
            if fr is not None and axis is not None:
                try:
                    zlo, zhi = z_range(axis, fr.lim)
                    e["z_extent_mm"] = [_r(zlo, 6), _r(zhi, 6)]
                    if it.kind == "cylinder":
                        R, o, d, _ = _cyl_info(fr.face)
                        d = _unit(d) if _dot(d, axis.a) >= 0 else [-x for x in _unit(d)]
                        foot = [o[i] + _dot(_sub(axis.p, o), d) * d[i] for i in range(3)]
                        e.update(radius_mm=_r(R, 6), axis_point_mm=_rv(foot, 6), axis_direction=_rv(d, 9))
                    else:
                        e["offset_mm"] = _r(axis.z(fr.plane[1]), 6)
                except Exception:  # noqa: BLE001
                    pass
            out.append(e)
    return out


def binding_hinge(record):
    return None if record is None else record.get("binding")


def public_record(rec):
    return {k: v for k, v in (rec or {}).items() if not k.startswith("_")}


def axis_lines_differ(p_entry, c_entry, zext):
    """P10-E1 10: two axis lines (point, direction) differ by more than 1e-4 mm at either end of the z-extent? Returns the
    larger displacement (mm), or None when either line is missing."""
    try:
        P, D = [float(x) for x in p_entry["axis_point_mm"]], _unit(p_entry["axis_direction"])
        C, E = [float(x) for x in c_entry["axis_point_mm"]], _unit(c_entry["axis_direction"])
    except Exception:  # noqa: BLE001
        return None
    out = 0.0
    for z in zext:
        q1 = [P[i] + z * D[i] for i in range(3)]
        s = _dot(_sub(q1, C), E)
        q2 = [C[i] + s * E[i] for i in range(3)]
        out = max(out, math.dist(q1, q2))
        # the same axial station on the current line (direction change)
        q3 = [C[i] + z * E[i] for i in range(3)]
        out = max(out, _line_dist(P, D, q3))
    return out


def pose_axis(hinge, asm, matches):
    """P10-E1 10: the axis a state pose turns about, measured on the CAD revision: (axis record {"point_mm",
    "direction", "source", "z_extent_mm"}, []) or (None, [reasons]) when the axis itself fails (a missing, ambiguous or
    unsupported base cylinder face, no measured axis, or hinge_not_coaxial)."""
    rec = resolve_hinge(hinge, asm, matches)
    ax = rec.get("_axis")
    bad = []
    cyl_names = [i.name for i in hinge.interfaces if i.kind == "cylinder"]
    for r in rec.get("interfaces") or []:
        if r["name"] in cyl_names and r["base_face"]["status"] in ("missing", "ambiguous", "unsupported",
                                                                   "kernel_failure"):
            bad.append(f"interface {r['name']}: base face {r['base_face']['status']}")
    fl = rec.get("flags") or {}
    if ax is None or fl.get("no_axis"):
        bad.append("no axis can be measured")
    if fl.get("not_coaxial"):
        bad.append("hinge_not_coaxial: " + "; ".join(x["message"] for x in rec["reasons"]
                                                      if x["code"] == "hinge_not_coaxial"))
    if bad:
        return None, bad
    out = dict(rec["axis"])
    out.pop("from_face", None)
    zext = None
    for e in rec.get("binding") or []:
        if e.get("side") == "base" and e.get("z_extent_mm"):
            zext = e["z_extent_mm"]
            break
    out["z_extent_mm"] = zext or [-1.0, 1.0]
    return out, []


# =============================================================================================
# the rotational interval search (P10-E1 3; STEP_A 3.1)
# =============================================================================================

class _Piece:
    """A search-only piece: one face (or a radial band of one) of a searched part, with sound ranges."""
    __slots__ = ("shape", "lim", "zr", "rlo", "rhi", "owner", "band")

    def __init__(self, shape, lim, zr, rlo, rhi, owner, band):
        self.shape, self.lim, self.zr, self.rlo, self.rhi, self.owner, self.band = shape, lim, zr, rlo, rhi, owner, band


class _Channel:
    __slots__ = ("i", "j", "L", "Lrad", "refines")

    def __init__(self, i, j, Lrad):
        self.i, self.j, self.Lrad = i, j, Lrad
        self.L = Lrad * math.pi / 180.0          # mm per degree
        self.refines = 0


def _inv_bound(p, q):
    zg = max(0.0, max(p.zr[0], q.zr[0]) - min(p.zr[1], q.zr[1]))
    rg = max(0.0, max(p.rlo, q.rlo) - min(p.rhi, q.rhi))
    return math.hypot(zg, rg)


class RotSearch:
    """The 1-Lipschitz interval search in the angle theta (degrees, ascending [lo, hi]) with channels (P10-E1 3).

    msrc / osrc: the searched parts, objects with `.shape` (moving: at the CAD pose; obstacle: as placed) and `.ref()`.
    solids = (moving solid, obstacle solid) at the CAD pose adds the containment test and the common volume, as
    engine.PairSearch.evaluate; None searches face sets (as seat._FaceSetSearch). Returns an engine.PairResult with
    s = theta in degrees, plus `stats`, `travel` and `drivers`."""

    def __init__(self, sw, names, msrc, osrc, lo, hi, st, solids=None):
        self.sw, self.ax = sw, sw.axis
        self.msrc, self.osrc = msrc, osrc
        self.lo, self.hi = float(lo), float(hi)
        self.st = st
        self.near, self.viol = st.min_clearance + st.band, st.min_clearance - st.band
        self.R = max(st.min_clearance, 0.0) + st.band + MARGIN
        self.solids = solids
        self.res = _engine.PairResult(names[0], names[1], st.min_clearance, None)
        self.samples, self.F = {}, {}
        self.turned = {}
        self.evals = self.acc_evals = self.queries = 0
        self.box_pruned_intervals = 0
        self.cert = float("inf")
        self.leaves = []
        self._sbox = {}

    # ---- channels ---------------------------------------------------------------------------------
    def _prepare(self):
        self.mp = [p for k, s in enumerate(self.msrc) for p in self.sw.pieces(s, k)]
        self.op = [p for k, s in enumerate(self.osrc) for p in self.sw.pieces(s, k)]
        whole = (self.lo, self.hi)
        self.channels, n_inv, n_box = [], 0, 0
        self.bound_pruned = float("inf")
        msw = [swept_box(self.ax, p.lim, *whole) for p in self.mp]
        for i, p in enumerate(self.mp):
            for j, q in enumerate(self.op):
                b = _inv_bound(p, q)
                if b >= self.near:
                    n_inv += 1
                    self.bound_pruned = min(self.bound_pruned, b)
                    continue
                g = _gap(msw[i], q.lim)
                if g >= self.R:
                    n_box += 1
                    self.bound_pruned = min(self.bound_pruned, g)
                    continue
                self.channels.append(_Channel(i, j, min(p.rhi, q.rhi + self.R)))
        self.n_inv, self.n_box = n_inv, n_box
        self.Lmax = max((c.L for c in self.channels), default=max((p.rhi for p in self.mp), default=1.0) * math.pi / 180)
        self.Lmax = max(self.Lmax, 1e-9)

    def _boxed(self, c, a, b):
        key = (c.i, a, b)
        if key not in self._sbox:
            self._sbox[key] = swept_box(self.ax, self.mp[c.i].lim, a, b)
        if _gap(self._sbox[key], self.op[c.j].lim) >= self.R:
            self.box_pruned_intervals += 1
            self.cert = min(self.cert, self.R)
            return True
        return False

    # ---- one angle --------------------------------------------------------------------------------
    def _turned(self, i, deg):
        key = (i, deg)
        if key not in self.turned:
            self.turned[key] = self.ax.turn(self.mp[i].shape, deg)
        return self.turned[key]

    def _eval(self, deg, chans, accuracy=False):
        new = deg not in self.samples
        if new:
            if accuracy:
                self.acc_evals += 1
            else:
                self.evals += 1
            self.samples[deg] = _engine.Sample(s=deg, d=float("inf"))
            self.F[deg] = {}
        smp, f = self.samples[deg], self.F[deg]
        for c in chans:
            k = id(c)
            if k in f:
                continue
            r = _dist(self._turned(c.i, deg), self.op[c.j].shape)
            self.queries += 1
            if r is None:
                raise EvaluationError(f"distance query failed for {self.res.moving} / {self.res.obstacle} at theta = "
                                      f"{deg:.6g} deg", pair=(self.res.moving, self.res.obstacle), s=deg)
            f[k] = r[0]
            if r[0] < smp.d or smp.p_moving is None:
                if r[0] <= smp.d:
                    smp.d, smp.p_moving, smp.p_obstacle = r[0], tuple(r[1]), tuple(r[2])
        if new:
            self._contact(smp)
        return smp

    def _contact(self, smp):
        ct = self.st.contact_tol
        if self.solids is None:
            if smp.d <= ct:
                smp.d = 0.0
            return
        m_full = self.ax.turn(self.solids[0], smp.s)
        if smp.d > ct:
            if _engine._inside(_engine._a_vertex(m_full), self.solids[1]) or \
                    _engine._inside(_engine._a_vertex(self.solids[1]), m_full):
                smp.d, smp.contained = 0.0, True
        else:
            smp.d = 0.0
        if smp.d == 0.0:
            smp.overlap = _engine._common_volume(m_full, self.solids[1])
            smp.overlap_failed = smp.overlap is None

    def _lb(self, c, a, b):
        fa, fb = self.F[a][id(c)], self.F[b][id(c)]
        return (min(self.R, fa) + min(self.R, fb) - c.L * (b - a)) / 2.0

    def _interval(self, a, b, chans):
        """(open channels, their bounds, min open bound or None): channels proven on [a, b] by their own bound or by the
        swept box are dropped (P10-E1 3: a channel proven on an interval stays proven on every sub-interval)."""
        op, lbs = [], {}
        for c in chans:
            if self._boxed(c, a, b):
                continue
            lb = self._lb(c, a, b)
            if lb >= self.near:
                self.cert = min(self.cert, lb)
                continue
            op.append(c)
            lbs[id(c)] = lb
        return op, lbs, (min(lbs.values()) if lbs else None)

    # ---- the search -------------------------------------------------------------------------------
    def run(self):
        t0 = time.time()
        r = self.res
        try:
            self._prepare()
        except EvaluationError as e:
            r.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE", "message": e.message})
            return self._finish(t0)
        if not self.channels:
            if self.solids is not None:
                smp = _engine.Sample(s=self.lo, d=float("inf"))
                self.samples[self.lo] = smp
                self.F[self.lo] = {}
                self.evals += 1
                self._contact(smp)
                if smp.contained:
                    self._classify([])
                    return self._finish(t0)
                self.samples.clear()
                self.evals = 0
            r.pruned_bound = round(self.bound_pruned, 4) if math.isfinite(self.bound_pruned) else round(self.R, 4)
            r.certified_lower_bound = r.pruned_bound
            r.reason = f"every channel is proved over the whole stroke without evaluation (bound {r.pruned_bound} mm)"
            return self._finish(t0)
        try:
            unresolved = self._search()
        except EvaluationError as e:
            r.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE", "message": e.message,
                              "s": getattr(e, "s", None),
                              "next_step": "re-export the parts; check for broken or self-intersecting solids"})
            unresolved = []
        if self.samples:
            self._classify(unresolved)
        return self._finish(t0)

    def _search(self):
        st, ct = self.st, self.st.contact_tol
        near, viol = self.near, self.viol
        span = self.hi - self.lo
        n = min(64, max(1, math.ceil(self.Lmax * span / max(near, 0.5))))
        grid = [self.lo + span * k / n for k in range(n + 1)]
        grid[-1] = self.hi
        cand = {}
        for a, b in zip(grid, grid[1:]):
            cand[(a, b)] = [c for c in self.channels if not self._boxed(c, a, b)]
        for k, th in enumerate(grid):
            need = {}
            if k > 0:
                need.update({id(c): c for c in cand[(grid[k - 1], th)]})
            if k < n:
                need.update({id(c): c for c in cand[(th, grid[k + 1])]})
            self._eval(th, list(need.values()))
        touch = lambda x: x.d <= ct           # noqa: E731
        bad = lambda x: x.d < viol            # noqa: E731

        def vol_edge(x, y):
            return (touch(x) and touch(y) and x.overlap is not None and y.overlap is not None
                    and (x.overlap > st.overlap_vol_tol) != (y.overlap > st.overlap_vol_tol))
        heap, seq = [], itertools.count()

        def push(a, b, chans):
            op, lbs, lbmin = self._interval(a, b, chans)
            heapq.heappush(heap, (lbmin if lbmin is not None else float("inf"), next(seq), a, b, op, lbs))
        for a, b in zip(grid, grid[1:]):
            push(a, b, cand[(a, b)])
        unresolved = []
        while heap:
            lbmin, _, a, b, op, lbs = heapq.heappop(heap)
            A, B = self.samples[a], self.samples[b]
            width = b - a
            edge = touch(A) != touch(B) or bad(A) != bad(B) or vol_edge(A, B)
            if edge:
                if width <= BRACKET_DEG:
                    self.leaves.append((a, b, op, lbs, "edge"))
                    continue
            elif bad(A) and bad(B):
                self.leaves.append((a, b, op, lbs, "bad"))
                continue
            elif not op:
                self.leaves.append((a, b, op, lbs, "proven"))
                continue
            elif lbmin >= viol and any(x.d < near for x in self.samples.values()):
                self.leaves.append((a, b, op, lbs, "not_pass"))
                continue
            if width <= SPLIT_DEG or self.evals >= st.max_evals or self.sw.out_of_time():
                unresolved.append((a, b))
                self.leaves.append((a, b, op, lbs, "unresolved"))
                continue
            chans = op if op else [c for c in self.channels if not self._boxed(c, a, b)]
            if op:
                worst = min(op, key=lambda c: lbs[id(c)])
                worst.refines += 1
            m = (a + b) / 2.0
            left = [c for c in chans if not self._boxed(c, a, m)]
            right = [c for c in chans if not self._boxed(c, m, b)]
            self._eval(m, list({id(c): c for c in left + right}.values()))
            push(a, m, left)
            push(m, b, right)
        # sharpening the reported minimum (separate from the decision budget, as the engine)
        for _ in range(ACCURACY_EVALS):
            best = min(x.d for x in self.samples.values())
            cands = [(lbm, k) for k, (a, b, op, lbs, kind) in enumerate(self.leaves)
                     if op and kind not in ("bad",) and b - a > SPLIT_DEG
                     for lbm in [min(lbs.values())]]
            if not cands or min(cands)[0] >= best - ACCURACY_MM or self.sw.out_of_time():
                break
            _, k = min(cands)
            a, b, op, lbs, kind = self.leaves.pop(k)
            m = (a + b) / 2.0
            self._eval(m, op, accuracy=True)
            for x, y in ((a, m), (m, b)):
                o2, l2, _ = self._interval(x, y, op)
                self.leaves.append((x, y, o2, l2, kind if o2 else "proven"))
        return unresolved

    # ---- classification (as engine.PairSearch._classify) ---------------------------------------------
    def _runs(self, order, pred, level):
        # a sample's distance is exact below near; above it, channels not evaluated there are only proven >= near, so
        # min(d, near) is the sound lower bound the bracket uses
        cap, L = min(self.R, self.near), self.Lmax
        out, cur, prev = [], None, None
        for x in order:
            if pred(x):
                if cur is None:
                    lo = x.s if prev is None else min(x.s, prev.s + max(0.0, min(prev.d, cap) - level) / L)
                    cur = {"s_from": x.s, "s_to": x.s, "min": x.d, "overlap_max": 0.0,
                           "bracket_from": [lo, x.s], "first": x, "approach": prev}
                cur["s_to"] = x.s
                if x.d < cur["min"]:
                    cur["min"] = x.d
                if x.overlap is not None:
                    cur["overlap_max"] = max(cur["overlap_max"], x.overlap)
                if x.overlap_failed:
                    cur["overlap_unknown"] = True
            elif cur is not None:
                cur["bracket_to"] = [cur["s_to"], max(cur["s_to"], x.s - max(0.0, min(x.d, cap) - level) / L)]
                cur["after"] = x
                out.append(cur)
                cur = None
            prev = x
        if cur is not None:
            cur["bracket_to"] = [cur["s_to"], cur["s_to"]]
            out.append(cur)
        return out

    def _classify(self, unresolved):
        st, r, ct = self.st, self.res, self.st.contact_tol
        near, viol = self.near, self.viol
        order = sorted(self.samples.values(), key=lambda x: x.s)
        r.samples = order
        r.closest = min(order, key=lambda x: (x.d, x.s))
        self._full(r.closest)
        bounds = [x.d for x in order] + [self.cert, self.bound_pruned]
        for a, b, op, lbs, kind in self.leaves:
            if lbs:
                bounds.append(min(lbs.values()))
        r.certified_lower_bound = round(max(0.0, min(bounds)), 6)

        def open_(kind):
            return kind in ("proven", "not_pass", "unresolved")
        r.unproven = [(a, b) for a, b, op, lbs, kind in self.leaves if open_(kind) and lbs and min(lbs.values()) < viol]
        r.unproven_near = [(a, b) for a, b, op, lbs, kind in self.leaves
                           if open_(kind) and lbs and min(lbs.values()) < near]
        tol = st.overlap_vol_tol
        kinds = (("interference", lambda x: x.overlap is not None and x.overlap > tol),
                 ("contact; overlap volume could not be computed", lambda x: x.d <= ct and x.overlap_failed),
                 ("contact (touching; any overlap within the volume tolerance)",
                  lambda x: x.d <= ct and x.overlap is not None and x.overlap <= tol))
        runs = []
        for kind, pred in kinds:
            for run in self._runs(order, pred, ct):
                run["kind"] = kind
                runs.append(run)
        r.contact_runs = sorted(runs, key=lambda x: x["s_from"])
        for run in r.contact_runs:
            if run["kind"] == "interference":
                r.reasons.append({"code": "interference", "status": "FAIL",
                                  "message": f"interference over theta {run['s_from']:.4f}..{run['s_to']:.4f} deg "
                                             f"(sampled common volume up to {run['overlap_max']:.4f} mm^3)",
                                  "interval": [run["s_from"], run["s_to"]]})
        below = self._runs(order, lambda x: x.d < viol, viol)
        for run in below:
            run["kind"] = ("below minimum clearance, reaching contact" if run["min"] <= ct else "below minimum clearance")
            r.violations.append(run)
        r.violations += [dict(x) for x in r.contact_runs if x["kind"] == "interference"]
        if below:
            r.reasons.append({"code": "below_minimum", "status": "FAIL",
                              "message": f"clearance below {st.min_clearance} mm over {len(below)} angle interval(s)",
                              "interval": [below[0]["s_from"], below[-1]["s_to"]]})
        if any(x["status"] == "FAIL" for x in r.reasons):
            return
        if any(x["kind"].startswith("contact; overlap") for x in r.contact_runs):
            r.reasons.append({"code": "overlap_unknown", "status": "INCONCLUSIVE",
                              "message": "contact found but the overlap Boolean failed"})
        near_hit = r.closest.d < near
        if near_hit:
            r.reasons.append({"code": "near_threshold", "status": "INCONCLUSIVE",
                              "message": f"closest approach {r.closest.d:.4f} mm is inside the +/-{st.band} mm band around "
                                         f"{st.min_clearance} mm", "s": r.closest.s,
                              "next_step": ("the clearance sits on the requirement: decide in CAD whether to open the "
                                            "gap; widening the band or lowering min only to obtain a PASS hides the "
                                            "question")})
        if r.unproven or r.unproven_near:
            span = sorted(r.unproven_near + r.unproven)
            r.reasons.append({"code": "coverage_gap", "status": "INCONCLUSIVE",
                              "message": f"not proven >= {near:.4f} mm between evaluated angles over theta "
                                         f"{span[0][0]:.4f}..{span[-1][1]:.4f} deg (proven >= "
                                         f"{r.certified_lower_bound:.4f} mm)",
                              "interval": [span[0][0], span[-1][1]],
                              **({} if near_hit else {"next_step": "check the geometry in this stretch"})})
        elif unresolved:
            drv = self.drivers()
            r.reasons.append({"code": "search_limit", "status": "INCONCLUSIVE",
                              "message": f"search limit ({st.max_evals} angles) reached before the stroke was proven",
                              "interval": [min(a for a, _ in unresolved), max(b for _, b in unresolved)],
                              "drivers": drv})

    def _full(self, smp):
        """The fully evaluated distance at a sample's angle: every moving part against every obstacle part (one query);
        the sample keeps the smaller value and its points (P10-E1 8: faces and at_deg from a fully evaluated sample)."""
        try:
            m = _compound([self.ax.turn(s.shape, smp.s) for s in self.msrc])
            o = _compound([s.shape for s in self.osrc])
            r = _dist(m, o)
            self.queries += 1
        except Exception:  # noqa: BLE001
            return
        if r is None:
            return
        if smp.d > self.st.contact_tol and r[0] < smp.d:
            smp.d, smp.p_moving, smp.p_obstacle = r[0], tuple(r[1]), tuple(r[2])
        elif smp.p_moving is None:
            smp.p_moving, smp.p_obstacle = tuple(r[1]), tuple(r[2])
        smp.probe = False

    def drivers(self, n=3):
        top = sorted(self.channels, key=lambda c: -c.refines)[:n]
        out = []
        for c in top:
            if not c.refines:
                continue
            p, q = self.mp[c.i], self.op[c.j]
            ds = [f[id(c)] for f in self.F.values() if id(c) in f]
            out.append({"moving": self.msrc[p.owner].ref(), "obstacle": self.osrc[q.owner].ref(), "refinements":
                        c.refines, "lipschitz_mm_per_rad": _r(c.Lrad, 6),
                        "min_sampled_mm": _r(min(ds), 6) if ds else None})
        return out

    def _finish(self, t0):
        r = self.res
        fails = [x for x in r.reasons if x["status"] == "FAIL"]
        incs = [x for x in r.reasons if x["status"] == "INCONCLUSIVE"]
        r.status = "FAIL" if fails else "INCONCLUSIVE" if incs else "PASS"
        r.reason = "; ".join(x["message"] for x in (fails or incs)) if (fails or incs) else (r.reason or "")
        r.evals = self.evals
        r.seconds = round(time.time() - t0, 3)
        evaluated = [c for c in getattr(self, "channels", []) if any(id(c) in f for f in self.F.values())]
        r.stats = {"poses": self.evals, "accuracy_poses": self.acc_evals, "distance_queries": self.queries,
                   "pieces": [len(getattr(self, "mp", [])), len(getattr(self, "op", []))],
                   "channels": len(getattr(self, "channels", [])), "channels_evaluated": len(evaluated),
                   "channels_pruned_invariant": getattr(self, "n_inv", 0), "channels_pruned_box": getattr(self, "n_box", 0),
                   "channel_intervals_pruned_box": self.box_pruned_intervals,
                   "max_evals": self.st.max_evals}
        r.travel = [{"set": dict(self.msrc[self.mp[c.i].owner].ref(), band=self.mp[c.i].band),
                     "obstacle": dict(self.osrc[self.op[c.j].owner].ref(), band=self.op[c.j].band),
                     "travel_bound_mm_per_rad": _r(self.mp[c.i].rhi, 6), "lipschitz_used_mm_per_rad": _r(c.Lrad, 6)}
                    for c in evaluated]
        r.drivers = self.drivers() if evaluated else []
        return r


# =============================================================================================
# where a face part meets a separator (M2, P10-E1 1)
# =============================================================================================

class _Sep:
    """One separator for the classification: kind, value (r for a cylinder, c = z for a plane), the axis."""

    def __init__(self, axis, kind, value):
        self.ax, self.kind, self.v = axis, kind, float(value)

    def h(self, x):
        return self.ax.rho(x) if self.kind == "cylinder" else self.ax.z(x)


def _ext_of(sep_kind, sign):
    """The extreme a part on side `sign` reaches the separator with: inside (rho <= r) and '-' (z <= c): the maximum;
    outside and '+': the minimum."""
    return "max" if sign in ("i", "-") else "min"


def _edge_band(sep, e, ext):
    """Where an edge comes within 1e-6 of a separator, from its extreme side: ("none", None) | ("whole", edge) |
    ("points", [xyz]) | (None, why) when the edge type cannot be analysed (fails closed)."""
    ax, v = sep.ax, sep.v
    try:
        c = BRepAdaptor_Curve(_as_edge(e))
        t = c.GetType()
    except Exception as ex:  # noqa: BLE001
        return None, f"edge unreadable: {ex}"
    if t == GeomAbs_Line:
        P0, P1 = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
        p0, p1 = [P0.X(), P0.Y(), P0.Z()], [P1.X(), P1.Y(), P1.Z()]
        if sep.kind == "cylinder":
            lo, hi, ts = _lin_rho_range(ax, p0, p1)
        else:
            z0, z1 = ax.z(p0), ax.z(p1)
            lo, hi, ts = min(z0, z1), max(z0, z1), None
        if lo >= v - EPS and hi <= v + EPS:
            return "whole", e
        pts = [p for p in (p0, p1) if abs(sep.h(p) - v) <= EPS]
        if sep.kind == "cylinder" and ext == "min" and ts is not None:
            q = [p0[i] + ts * (p1[i] - p0[i]) for i in range(3)]
            if abs(ax.rho(q) - v) <= EPS:
                pts.append(q)
        return ("points", pts) if pts else ("none", None)
    cn = _conic(ax, c)
    if cn is not None:
        ex_, lo, hi = _conic_extrema(ax, cn, "rho" if sep.kind == "cylinder" else "z")
        if lo >= v - EPS and hi <= v + EPS:
            return "whole", e
        pts = [x for (_, val, x, kind) in ex_ if abs(val - v) <= EPS and (kind == "end" or kind == ext)]
        return ("points", pts) if pts else ("none", None)
    # any other curve: decided only when it provably stays off the separator
    try:
        if sep.kind == "cylinder":
            lo = rho_min_exact(ax, e)
            hi = edge_rho_ub(ax, e)
        else:
            lo, hi = z_support(ax, e)
    except Exception as ex:  # noqa: BLE001
        return None, f"extent query failed: {ex}"
    if lo is None or (ext == "min" and lo <= v + EPS) or (ext == "max" and hi >= v - EPS):
        return None, f"a {c.GetType()} edge reaches the separator: not analysed exactly (fails closed)"
    return "none", None


def _clip_line(ax, base, direction, f, span):
    """The part of the infinite line base + s*direction inside face f (Boolean common edge-face), or None."""
    p0 = [base[i] - span * direction[i] for i in range(3)]
    p1 = [base[i] + span * direction[i] for i in range(3)]
    e = BRepBuilderAPI_MakeEdge(gp_Pnt(*p0), gp_Pnt(*p1)).Edge()
    op = BRepAlgoAPI_Common(e, f)
    if not op.IsDone():
        raise RuntimeError("line clip Boolean failed")
    sh = op.Shape()
    return sh if _sub_shapes(sh, TopAbs_EDGE) else None


def _clip_circle(ax, z, radius, f):
    """The part of the circle {z, rho = radius} about the axis inside face f, or None."""
    circ = gp_Circ(gp_Ax2(gp_Pnt(*ax.point(z)), gp_Dir(*ax.a)), radius)
    e = BRepBuilderAPI_MakeEdge(circ).Edge()
    op = BRepAlgoAPI_Common(e, f)
    if not op.IsDone():
        raise RuntimeError("circle clip Boolean failed")
    sh = op.Shape()
    return sh if _sub_shapes(sh, TopAbs_EDGE) else None


def face_band(sep, f, ext):
    """M2 (P10-E1 1): the exact intersection of one face with the separator from its extreme side, as ("insurface",
    None) for a face lying on S (coaxial |R - r| <= 1e-6, or in the thrust plane), ("ok", [edges / points]) otherwise,
    or (None, why) when the surface type is not in the table (the part is U as a whole)."""
    ax, v = sep.ax, sep.v
    s = _surface(f)
    if s is None:
        return None, "unreadable surface"
    t = s.GetType()
    lim = _box(f)
    span = math.dist(lim[:3], lim[3:]) + 10.0
    pieces = []
    try:
        if t == GeomAbs_Plane:
            pl = s.Plane()
            n = [pl.Axis().Direction().X(), pl.Axis().Direction().Y(), pl.Axis().Direction().Z()]
            q = [pl.Location().X(), pl.Location().Y(), pl.Location().Z()]
            if sep.kind == "plane":
                if _norm(_cross(n, ax.a)) <= 1e-12 and abs(ax.z(q) - v) <= EPS:
                    return "insurface", None
            elif abs(_dot(n, ax.a)) <= 1e-12 and ext == "min":
                # a plane parallel to the axis: rho^2 = d^2 + w^2, its minimum is the interior tangent line at w = 0
                n = _unit(n)
                d = _dot(n, _sub(q, ax.p))
                if abs(abs(d) - v) <= EPS:
                    foot = [ax.p[i] + d * n[i] for i in range(3)]
                    ln = _clip_line(ax, foot, ax.a, f, span + abs(ax.z(foot)))
                    if ln is not None:
                        pieces.append(ln)
        elif t == GeomAbs_Cylinder:
            cy = s.Cylinder()
            a1 = cy.Axis()
            d = [a1.Direction().X(), a1.Direction().Y(), a1.Direction().Z()]
            o = [a1.Location().X(), a1.Location().Y(), a1.Location().Z()]
            R = cy.Radius()
            if sep.kind == "cylinder":
                if not _parallel(d, ax.a, 1e-9):
                    return None, "a cylinder face not parallel to the axis"
                w = ax.perp(o)
                e_ = _norm(w)
                if max(abs(R + e_ - v), abs(R - e_ - v)) <= EPS:
                    return "insurface", None
                if e_ > 1e-12:
                    wu = [x / e_ for x in w]
                    r_line = (e_ + R) if ext == "max" else (e_ - R)
                    if abs(abs(r_line) - v) <= EPS:
                        base = [ax.p[i] + ax.z(o) * ax.a[i] + r_line * wu[i] for i in range(3)]
                        ln = _clip_line(ax, base, ax.a, f, span + abs(ax.z(o)))
                        if ln is not None:
                            pieces.append(ln)
            else:
                if abs(_dot(_unit(d), ax.a)) <= 1e-12:
                    zl = ax.z(o) - R if ext == "min" else ax.z(o) + R
                    if abs(zl - v) <= EPS:
                        base = [o[i] + (-R if ext == "min" else R) * ax.a[i] for i in range(3)]
                        ln = _clip_line(ax, base, _unit(d), f, span)
                        if ln is not None:
                            pieces.append(ln)
        elif t == GeomAbs_Sphere:
            sp = s.Sphere()
            o = [sp.Location().X(), sp.Location().Y(), sp.Location().Z()]
            R = sp.Radius()
            if sep.kind == "cylinder":
                if ax.rho(o) > 1e-9:
                    return None, "a sphere not centred on the axis"
                if ext == "max" and abs(R - v) <= EPS:
                    c = _clip_circle(ax, ax.z(o), R, f)
                    if c is not None:
                        pieces.append(c)
            else:
                pz = [o[i] + (-R if ext == "min" else R) * ax.a[i] for i in range(3)]
                if abs(ax.z(pz) - v) <= EPS:
                    dd = _seat._point_dist(pz, f)
                    if dd is None:
                        return None, "point query failed"
                    if dd <= 1e-7:
                        pieces.append(pz)
        elif t == GeomAbs_Torus and sep.kind == "cylinder":
            to = s.Torus()
            a1 = to.Position().Axis()
            d = [a1.Direction().X(), a1.Direction().Y(), a1.Direction().Z()]
            o = [a1.Location().X(), a1.Location().Y(), a1.Location().Z()]
            if not _parallel(d, ax.a, 1e-9) or ax.rho(o) > 1e-9:
                return None, "a torus not coaxial with the hinge axis"
            Rm, rm = to.MajorRadius(), to.MinorRadius()
            rr = Rm + rm if ext == "max" else Rm - rm
            if abs(rr - v) <= EPS:
                c = _clip_circle(ax, ax.z(o), rr, f)
                if c is not None:
                    pieces.append(c)
        elif t == GeomAbs_Cone and sep.kind == "cylinder" and _coaxial_cone(ax, s):
            pass                                        # rho is monotone along a generatrix: edges only
        else:
            return None, f"surface type {t} is not in the M2 table (U as a whole)"
    except RuntimeError as ex:
        return None, str(ex)
    for e in _sub_shapes(f, TopAbs_EDGE):
        kind, data = _edge_band(sep, e, ext)
        if kind is None:
            return None, data
        if kind == "whole":
            pieces.append(e)
        elif kind == "points":
            pieces += [list(p) for p in data]
    return "ok", pieces


def contained_in(pieces_or_faces, D):
    """Every piece within 1e-6 of the closure of D (a compound of declared faces): an edge by Boolean common length
    (deficit <= 2e-6), a point by distance."""
    for sh in pieces_or_faces:
        if isinstance(sh, list):
            d = _seat._point_dist(sh, D)
            if d is None or d > EPS:
                return False
            continue
        try:
            L = _length(sh)
            op = BRepAlgoAPI_Common(sh, D)
            if not op.IsDone():
                return False
            if L - _length(op.Shape()) > 2 * EPS:
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


def rectangular_domain(ax, f, r):
    """M3: may the radial region over this declared cylinder face be built? One wire, and every edge a circle
    perpendicular to the axis centred on it, or a line parallel to it."""
    try:
        from OCP.TopAbs import TopAbs_WIRE
        if len(_sub_shapes(f, TopAbs_WIRE)) != 1:
            return False
        for e in _sub_shapes(f, TopAbs_EDGE):
            c = BRepAdaptor_Curve(_as_edge(e))
            t = c.GetType()
            if t == GeomAbs_Line:
                d = c.Line().Direction()
                if not _parallel([d.X(), d.Y(), d.Z()], ax.a, 1e-9):
                    return False
            elif t == GeomAbs_Circle:
                g = c.Circle()
                n = g.Axis().Direction()
                o = g.Location()
                if not _parallel([n.X(), n.Y(), n.Z()], ax.a, 1e-9) or ax.rho([o.X(), o.Y(), o.Z()]) > 1e-9:
                    return False
            else:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


# =============================================================================================
# the certificate
# =============================================================================================

class _Src:
    """A searched shape with a reference (a solid's or cell's face, for (d) / (e))."""
    __slots__ = ("shape", "_ref", "lim")

    def __init__(self, shape, ref):
        self.shape, self._ref = shape, ref
        self.lim = _box(shape)

    def ref(self):
        return dict(self._ref)


class _SPart:
    """A face part: an original face of a solid (TopExp_Explorer order, from 1) clipped to one cell, possibly split by
    the region over a separator's declared faces. `spec` is its replay part spec (replay.swing_part_shape)."""
    __slots__ = ("src", "leaf", "key", "idx", "shape", "signs", "clipped", "regions", "lim", "area", "role", "member",
                 "info")

    def __init__(self, src, shape, signs, clipped, role, member=None, regions=()):
        self.src, self.leaf, self.key, self.idx = src, src.leaf, src.key, src.idx
        self.shape, self.signs, self.clipped, self.role, self.member = shape, signs, clipped, role, member
        self.regions = list(regions)
        self.lim = src.lim if not clipped and not self.regions else _box(shape)
        self.area = None
        self.info = {}

    def spec(self):
        s = {"solid": self.key, "face_index": self.idx, "cell": self.signs if self.clipped else None}
        if self.regions:
            s["regions"] = [dict(r) for r in self.regions]
        return s

    def ref(self):
        r = {"solid": self.key, "face_index": self.idx}
        if self.clipped:
            r["cell"] = self.signs
        if self.regions:
            r["region"] = self.regions[-1]["mode"]
        if self.member is not None:
            r["member"] = self.member
        return r

    def name(self):
        return (f"{self.key} face {self.idx}" + (f" (cell {self.signs})" if self.clipped else "")
                + (f" ({self.regions[-1]['mode']} the region over separator {self.regions[-1]['separator']})"
                   if self.regions else ""))


class _Swing:
    def __init__(self, prj, req, scene, matches, progress, budget):
        self.prj, self.req, self.scene, self.matches = prj, req, scene, matches
        self.progress = progress or (lambda *_: None)
        self.t0 = time.time()
        mx = getattr(budget, "max_seconds_per_requirement", None) if budget is not None else None
        self.deadline = self.t0 + float(mx) if mx else None
        v = req.values
        self.th0, self.th1 = float(v.get("from_deg", 0.0)), float(v["to_deg"])
        self.lo, self.hi = min(self.th0, self.th1), max(self.th0, self.th1)
        self.sign = 1.0 if self.th1 > self.th0 else -1.0
        self.floor = float(v["min_clearance_mm"])
        self.band = float(v.get("band_mm", 0.005))
        self.rid = req.id
        self.opid = self.rid.split("/", 1)[-1]
        self.reasons, self.fail_cands, self.unproved, self.witness_plans = [], [], [], []
        self.cache, self.pcache = {}, {}
        self.evals = 0
        self.searches = []
        self.limit_cands = []
        self.travel, self.search_stats = [], []
        self.M, self.B, self.obstacles = [], [], []
        self.st_floor = _engine.Settings(min_clearance=self.floor, band=self.band, max_evals=MAX_EVALS)
        self.st_contact = _engine.Settings(min_clearance=CONTACT_TOL + self.band / 2.0, band=self.band / 2.0,
                                           max_evals=MAX_EVALS)
        self.cells, self.parts, self.regions = {}, {}, {}
        self.split_ok = True
        self.spec = {"separators": []}
        self._lim = None
        self.non_hinge_closest = []
        self.dropped_points = 0
        self.axis = None

    # ---- bookkeeping ----------------------------------------------------------------------------
    def log(self, msg):
        try:
            self.progress("    swing: " + msg)
        except Exception:  # noqa: BLE001
            pass

    def reason(self, code, status, message, **extra):
        r = {"code": code, "status": status, "message": message}
        r.update({k: v for k, v in extra.items() if v is not None})
        self.reasons.append(r)
        return r

    def kernel(self, stage, message, **extra):
        th = extra.get("angle_deg")
        self.unproved.append({"interval_deg": [th, th] if th is not None else [self.lo, self.hi],
                              "pair": extra.get("pair"), "code": "kernel_failure", "stage": stage})
        return self.reason("kernel_failure", "INCONCLUSIVE", f"{stage}: {message}", stage=stage,
                           next_step="re-export the parts; check for broken or self-intersecting solids", **extra)

    def out_of_time(self):
        return self.deadline is not None and time.time() > self.deadline

    def trav(self, th):
        """Position of an angle in traversal order (from from_deg towards to_deg)."""
        return (th - self.th0) * self.sign

    def first_of(self, iv):
        """The first angle of an ascending interval in traversal order (P10-E1 8: the hi end for a negative stroke)."""
        return iv[0] if self.sign > 0 else iv[1]

    def leaves(self, role):
        v = self.req.aliases.get(role)
        if v is None:
            return []
        if v == "*":
            return list(self.scene.leaves)
        present = {id(lf) for lf in self.scene.leaves}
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

    def member(self, key):
        for role in ("moving", "base"):
            al = (self.req.aliases.get(role) or [None])[0]
            m = _member_of(self.matches, al, key)
            if m is not None:
                return m
        return None

    # ---- search pieces (radial bands, P10-E1 3) ---------------------------------------------------------
    def pieces(self, src, owner):
        """The search-only pieces of one searched part: each of its faces split at the radial-band rungs it crosses
        (Common / Cut with coaxial solid cylinders), verified by area sums and band rho-extents, else kernel_failure."""
        key = id(src)
        if key in self.pcache:
            return [_Piece(p.shape, p.lim, p.zr, p.rlo, p.rhi, owner, p.band) for p in self.pcache[key]]
        ax = self.axis
        out = []
        faces = _sub_shapes(src.shape, TopAbs_FACE) or [src.shape]
        for f in faces:
            lim = _box(f)
            zr = z_range(ax, lim)
            rhi = rho_max_bound(ax, f)[0]
            rlo = _box_rho_min(ax, lim)
            if rlo < rhi:
                ex = rho_min_exact(ax, f)
                if ex is None:
                    raise EvaluationError(f"min rho query failed on {src.ref()}")
                rlo = ex
            rungs = [r for r in LADDER if rlo + 1e-3 < r < rhi - 1e-3]
            if not rungs:
                out.append(_Piece(f, lim, zr, rlo, rhi, owner, None))
                continue
            zlo, zhi = zr
            todo = [(f, rlo, rhi)]
            for r in rungs:
                C = self._band_cyl(r, zlo - 10.0, zhi + 10.0)
                nxt = []
                for sh, lo_, hi_ in todo:
                    if not (lo_ < r < hi_):
                        nxt.append((sh, lo_, hi_))
                        continue
                    a = _area(sh)
                    ins = BRepAlgoAPI_Common(sh, C)
                    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
                    outs = BRepAlgoAPI_Cut(sh, C)
                    if not ins.IsDone() or not outs.IsDone():
                        raise EvaluationError(f"radial band split failed on {src.ref()}")
                    ai, ao = _area(ins.Shape()), _area(outs.Shape())
                    if abs(ai + ao - a) > 1e-6 * max(1.0, a):
                        raise EvaluationError(f"radial band areas {ai:.9f} + {ao:.9f} differ from {a:.9f} mm^2 on "
                                              f"{src.ref()}")
                    if ai > 0.0:
                        nxt.append((ins.Shape(), lo_, r))
                    if ao > 0.0:
                        nxt.append((outs.Shape(), r, hi_))
                todo = nxt
            for sh, lo_, hi_ in todo:
                for g in _sub_shapes(sh, TopAbs_FACE):
                    gl = _box(g)
                    ghi = rho_max_bound(ax, g)[0]
                    glo = rho_min_exact(ax, g)
                    if glo is None or glo < lo_ - EPS - 1e-6:
                        raise EvaluationError(f"radial band piece of {src.ref()} reaches rho {glo} below its band "
                                              f"[{lo_}, {hi_}]")
                    if ghi > hi_ + EPS + 1e-6:
                        exv = rho_max_extremum(ax, g)
                        if exv is not None and exv <= hi_ + EPS + 1e-6:
                            ghi = min(ghi, hi_ + EPS + 1e-6)
                        else:
                            # its own sound bound (larger than the band) is what enters L: sound, only looser
                            self.cache["bands_upper_unverified"] = self.cache.get("bands_upper_unverified", 0) + 1
                    out.append(_Piece(g, gl, z_range(ax, gl), glo, ghi, owner, [_r(lo_, 6), _r(hi_, 6)]))
        self.pcache[key] = out
        return [_Piece(p.shape, p.lim, p.zr, p.rlo, p.rhi, owner, p.band) for p in out]

    def _band_cyl(self, r, z0, z1):
        k = ("band", r, round(z0, 3), round(z1, 3))
        if k not in self.cache:
            self.cache[k] = self.axis.cylinder_solid(r, z0, z1)
        return self.cache[k]

    def search(self, names, msrc, osrc, st, solids=None):
        rs = RotSearch(self, names, msrc, osrc, self.lo, self.hi, st, solids)
        try:
            res = rs.run()
        except Exception as e:  # noqa: BLE001
            res = rs.res
            res.status = "INCONCLUSIVE"
            res.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE",
                                "message": f"{type(e).__name__}: {e}"})
            res.stats, res.travel, res.drivers = {"poses": rs.evals, "distance_queries": rs.queries}, [], []
        self.evals += res.evals
        self.travel += [dict(t, search=names[0] + " / " + names[1]) for t in res.travel]
        self.search_stats.append({"search": f"{names[0]} / {names[1]}", **res.stats})
        return res

    # ---- the run ----------------------------------------------------------------------------------
    def run(self):
        req = self.req
        ctx = req.context or {}
        op = ctx.get("operation")
        hid = getattr(op, "hinge", None) or (req.raw or {}).get("hinge")
        hd = (getattr(self.prj, "hinges", None) or {}).get(hid)
        if hd is None:
            raise SetupError(f"{req.id}: hinge {hid!r} is not declared in [hinges]", code="bad_range")
        rec = ctx.get("hinge")
        if not isinstance(rec, dict) or "_seps" not in rec:
            rec = resolve_hinge(hd, self.scene, self.matches)
        self.hd, self.rec = hd, rec
        self.M, self.B = self.leaves("moving"), self.leaves("base")
        mb = {id(lf) for lf in self.M + self.B}
        excl = {id(lf) for lf in self.leaves("exclude")}
        self.obstacles = [lf for lf in self.leaves("obstacles") if id(lf) not in mb and id(lf) not in excl]
        self.excluded_base = [solid_key(lf) for lf in self.leaves("exclude") if any(lf is b for b in self.B)]
        self.axis = rec.get("_axis")
        self.seps = list(rec.get("_seps") or [])
        flags = rec.get("flags") or {}
        self.out = self._skeleton()
        self.log(f"hinge {hd.id}: {len(rec['interfaces'])} interface(s) on {len(self.seps)} separator(s), axis "
                 f"{(rec.get('axis') or {}).get('source')}, allowance {rec['allowance']}; {len(self.M)} moving / "
                 f"{len(self.B)} base solid(s), {len(self.obstacles)} other obstacle(s)")
        for r in rec.get("reasons") or []:
            self.reasons.append(dict(r, stage="hinge"))
            self.unproved.append({"interval_deg": [self.lo, self.hi] if r["code"] != "hinge_not_seated" else
                                  [self.th0, self.th0], "pair": None, "code": r["code"], "stage": "hinge"})
        self.withheld = rec.get("allowance") != "granted"
        self.withheld_code = (rec.get("withheld_because") or ["hinge_not_seated"])[0]
        if not self.M or not self.B:
            self.reason("hinge_face_missing", "INCONCLUSIVE", "the moving or base part has no usable solid in this state",
                        stage="hinge")
            self.unproved.append({"interval_deg": [self.lo, self.hi], "pair": None, "code": "hinge_face_missing",
                                  "stage": "hinge"})
            for k in ("start", "split"):
                self.out[k]["status"] = "not_run"
            return self._finish()
        self.mfaces = [fr for lf in self.M for fr in _seat._faces_of(lf, self.cache)]
        self.bfaces = [fr for lf in self.B for fr in _seat._faces_of(lf, self.cache)]
        if self.axis is None:                           # P10-E1 4: no measured axis
            if abs(self.th0) <= 1e-12:
                self._declared()
                self._start(static_only=True)
            else:
                self.out["start"]["status"] = "not_run"
                self.out["start"]["note"] = "not run: no axis is measured and the stroke does not start at the CAD pose"
            self.out["split"]["status"] = "not_run"
            self.out["split"]["note"] = "not run: no axis is measured (P10-E1 4)"
            self.out["others_status"] = "not_run"
            return self._finish()
        self._declared()
        self._interface_fields()
        self._start()
        if flags.get("unsupported") or flags.get("not_coaxial"):
            self.out["split"]["status"] = "not_run"
            self.out["split"]["note"] = ("not run: " + ("hinge_unsupported" if flags.get("unsupported") else
                                                        "hinge_not_coaxial") + " (P10-E1 5)")
        elif flags.get("nonexact"):
            self._not_exact()
        else:
            self._split()
            if self.split_ok:
                self._pairs()
        self._others()
        return self._finish()

    def _not_exact(self):
        """P10-E1 5: a separator whose declared moving faces cross it beyond 1e-6: (b)-(d) do not run; FAIL
        hinge_penetration when the start volume exceeds 1e-3 mm^3 (already reasoned by (a)), else hinge_not_seated."""
        self.out["split"]["status"] = "not_run"
        self.out["split"]["note"] = "not run: a separator is not exact (P10-E1 5)"
        if self.out["start"].get("penetration") is not None:
            return
        for s in self.seps:
            if s.get("exact"):
                continue
            depth = s.get("depth_mm")
            self.reason("hinge_not_seated", "INCONCLUSIVE",
                        f"separator {s['index']} ({s['kind']}, interfaces {', '.join(s['interfaces'])}) is not exact: a "
                        "declared moving face crosses it by "
                        + (f"{depth:.9f} mm (limit {EPS} mm)" if depth is not None else "an unmeasured depth")
                        + "; the cells cannot be separated exactly", stage="hinge", separator=s["index"],
                        depth_mm=None if depth is None else _r(depth, 9), faces=s.get("deepest"),
                        next_step="model the declared faces exactly line-to-line and on the axis")
            self.unproved.append({"interval_deg": [self.lo, self.hi], "pair": None, "code": "hinge_not_seated",
                                  "stage": "hinge"})

    # ---- skeleton, declared faces, interface fields ------------------------------------------------
    def _skeleton(self):
        rec = self.rec
        ax = rec.get("axis") or {}
        return {
            "kind": "swing", "verdict": "INCONCLUSIVE", "reasons": [],
            "hinge": {"id": self.hd.id, "moving": self.hd.moving, "base": self.hd.base,
                      "axis": dict(ax) if ax else None,
                      "interfaces": [dict(i) for i in rec.get("interfaces") or []],
                      "separators": [dict(s) for s in rec.get("separators") or []],
                      "allowance": rec.get("allowance"), "withheld_because": list(rec.get("withheld_because") or []),
                      "binding_complete": rec.get("binding_complete")},
            "path": {"from_deg": self.th0, "to_deg": self.th1, "axis_point_mm": ax.get("point_mm"),
                     "axis_direction": ax.get("direction"), "frame": FRAME},
            "requirement": {"min_clearance_mm": self.floor, "band_mm": self.band, "contact_floor_mm": CONTACT_TOL,
                            "basis": self.req.values.get("basis")},
            "solids": {"moving": [solid_key(lf) for lf in self.M], "base": [solid_key(lf) for lf in self.B],
                       "obstacles": [solid_key(lf) for lf in self.obstacles],
                       **({"excluded_base": self.excluded_base} if self.excluded_base else {})},
            "start": {"status": None, "angle_deg": self.th0, "common_volume_mm3": None, "boolean_ok": None,
                      "contacts": [], "penetration": None},
            "split": {"status": None, "verified": None, "separators": None, "cells": {"moving": [], "base": []},
                      "face_parts": None},
            "separated": [], "traces": [], "non_separated": [], "others": [],
            "travel_bounds": [],
            "first_failure": None, "first_unproved": None, "limiting": None, "reverse": None,
            "end_pose": {"angle_deg": self.th1,
                         "rotation": {"point_mm": ax.get("point_mm"), "axis": ax.get("direction"),
                                      "angle_deg": self.th1}},
            "search_budget": {"max_evals": MAX_EVALS, "basis": "phase10/SPEC.md 3.2 (g), P10-E1 3: decision evaluations "
                              "(angles) per search; the proof rules are unchanged"},
            "witnesses": [],
        }

    def _declared(self):
        """The declared interface faces (global, on the original solids) per separator and side."""
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        self.dm, self.db = {}, {}
        for s in self.seps:
            k = s["index"]
            self.dm[k] = [byref.get((f.key, f.idx), f) for f in s["_m"]]
            self.db[k] = [byref.get((f.key, f.idx), f) for f in s["_b"]]
        self.dm_all = {(f.key, f.idx) for fs in self.dm.values() for f in fs}
        self.db_all = {(f.key, f.idx) for fs in self.db.values() for f in fs}
        self.pair_faces = self.rec.get("_faces") or {}
        self.sep_of_face = {}
        for s in self.seps:
            for f in self.dm[s["index"]] + self.db[s["index"]]:
                self.sep_of_face[(f.key, f.idx)] = s["index"]

    def _interface_fields(self):
        """Per interface: area_start_mm2 (Boolean common of the two faces at the start pose) and contact_possible_deg
        (M4, one hull window within the stroke, ascending; null for planes)."""
        ax = self.axis
        for it, row in zip(self.hd.interfaces, self.out["hinge"]["interfaces"]):
            mfr, bfr = self.pair_faces.get(it.name, (None, None))
            if mfr is None or bfr is None:
                continue
            try:
                mf = ax.turn(mfr.face, self.th0)
                if it.kind == "plane" and row.get("gap_mm") is not None:
                    from OCP.gp import gp_Trsf as _T
                    t = _T()
                    sb = 1.0 if _dot(bfr.plane[0], ax.a) > 0 else -1.0
                    sh = -float(row["gap_mm"]) * sb
                    t.SetTranslation(gp_Vec(*[sh * x for x in ax.a]))
                    mf = mf.Moved(TopLoc_Location(t))
                op = BRepAlgoAPI_Common(mf, bfr.face)
                row["area_start_mm2"] = _r(_area(op.Shape()), 6) if op.IsDone() else None
            except Exception:  # noqa: BLE001
                row["area_start_mm2"] = None
            if it.kind == "cylinder":
                try:
                    row["contact_possible_deg"] = self._contact_window(mfr.face, bfr.face)
                except Exception:  # noqa: BLE001
                    row["contact_possible_deg"] = None
                row["contact_possible_note"] = ("a window that contains every angle of overlap (u-ranges are bounding "
                                                "ranges; the hull within the stroke, ascending)")

    def _contact_window(self, mf, bf):
        from .replay import swing_face_domain
        spec = {"axis": self.axis.record()}
        zm1, zm2, m1, m2 = swing_face_domain(mf, spec)
        zb1, zb2, b1, b2 = swing_face_domain(bf, spec)
        zs_m, zs_b = z_support(self.axis, mf), z_support(self.axis, bf)
        if zs_m[0] > zs_b[1] + EPS or zs_b[0] > zs_m[1] + EPS:
            return None
        if m1 is None or b1 is None:
            return [_r(self.lo, 6), _r(self.hi, 6)]
        lo_d = math.degrees(b1 - m2)
        hi_d = math.degrees(b2 - m1)
        got = []
        for k in range(-3, 4):
            a, b = lo_d + 360.0 * k, hi_d + 360.0 * k
            x, y = max(a, self.lo), min(b, self.hi)
            if x <= y:
                got.append((x, y))
        if not got:
            return None
        return [_r(min(g[0] for g in got), 6), _r(max(g[1] for g in got), 6)]

    # ---- (a) the start pose ------------------------------------------------------------------------
    def _volume_at(self, th):
        tot = 0.0
        for m in self.M:
            mm = self.axis.turn(m.shape, th) if self.axis is not None else m.shape
            mlim = _box(mm)
            for b in self.B:
                if _gap(mlim, _box(b.shape)) > 0.0:
                    continue
                v = _engine._common_volume(mm, b.shape)
                if v is None:
                    return None
                tot += v
        return tot

    def _start(self, static_only=False):
        st = self.out["start"]
        th0 = self.th0
        v = self._volume_at(th0)
        st["boolean_ok"] = v is not None
        st["common_volume_mm3"] = None if v is None else _r(v, 9)
        if v is None:
            st["status"] = "INCONCLUSIVE"
            self.kernel("start", f"the Boolean common of the moving and base solids failed at theta = {th0:g} deg; "
                        "penetration cannot be excluded", angle_deg=th0)
            return
        self.witness_plans.append({"kind": "start_volume", "th": th0,
                                   "m": [{"solid": solid_key(lf), "face_index": None, "cell": None} for lf in self.M],
                                   "o": [{"solid": solid_key(lf), "face_index": None, "cell": None} for lf in self.B],
                                   "measure": ["distance", "common_volume"],
                                   "claim": "penetration" if v > VOL_TOL else "no_penetration",
                                   "source": "result.start.common_volume_mm3", "item": "hinge"})
        faces = None
        if v > VOL_TOL:
            last, clear, vclear = th0, None, None
            if not static_only and not self.out_of_time():
                vt = self._volume_at(self.th1)
                if vt is not None and vt <= VOL_TOL:
                    clear, vclear = self.th1, vt
                elif vt is not None:
                    last = self.th1
                while clear is not None and abs(clear - last) > BRACKET_DEG and not self.out_of_time():
                    mid = (last + clear) / 2.0
                    vm = self._volume_at(mid)
                    if vm is None:
                        break
                    if vm > VOL_TOL:
                        last = mid
                    else:
                        clear, vclear = mid, vm
            faces = self._penetration_faces()
            whole = clear is None
            iv = sorted([th0, self.th1 if whole else last])
            br = sorted([th0, self.th1 if whole else clear])
            pen = {"angle_deg": th0, "common_volume_mm3": _r(v, 9), "interval_deg": [_r(x, 6) for x in iv],
                   "bracket_deg": [_r(x, 6) for x in br],
                   "end_bracket_deg": sorted([_r(last, 6), _r(clear if clear is not None else last, 6)]),
                   "volume_at_end_bracket_mm3": None if vclear is None else _r(vclear, 9), "faces": faces,
                   "note": ("overlap measured by the Boolean at the start pose; its end bracketed by bisection on the "
                            "Boolean along theta to 0.001 deg" + ("; still overlapping at to_deg (the whole stroke)"
                                                                  if whole else ""))}
            st["penetration"] = pen
            pair = [solid_key(self.M[0]), solid_key(self.B[0])]
            if faces.get("pairs"):
                pair = [faces["pairs"][0]["moving_face"]["solid"], faces["pairs"][0]["base_face"]["solid"]]
            self.reason("hinge_penetration", "FAIL",
                        f"the moving and base solids overlap at the start pose theta = {th0:g} deg: common volume "
                        f"{v:.6f} mm^3 (> {VOL_TOL} mm^3); overlapping over theta {iv[0]:.4f}..{iv[1]:.4f} deg",
                        angle_deg=th0, interval_deg=pen["interval_deg"], bracket_deg=pen["bracket_deg"], pair=pair,
                        faces=faces.get("pairs"), stage="start",
                        next_step="a face of the base reaches into the moving part at the start pose: correct it in CAD")
            fp = faces.get("pairs") or []
            ffaces = {"moving": fp[0]["moving_face"] if fp else None, "base": fp[0]["base_face"] if fp else None,
                      "pairs": fp}
            self.fail_cands.append({"th": th0, "kind": "hinge_penetration", "interval_deg": pen["interval_deg"],
                                    "bracket_deg": pen["bracket_deg"], "pair": pair, "faces": ffaces,
                                    "common_volume_mm3": _r(v, 9), "distance_mm": 0.0, "stage": "start",
                                    "witness_id": f"{self.rid}/start_volume"})
        self._start_contacts(faces)
        st["status"] = "FAIL" if st["penetration"] else "PASS"

    def _penetration_faces(self):
        mset, bset = set(), set()
        for m in self.M:
            mm = self.axis.turn(m.shape, self.th0) if self.axis is not None else m.shape
            for b in self.B:
                try:
                    op = BRepAlgoAPI_Common(mm, b.shape)
                    if not op.IsDone():
                        continue
                    for fr in _seat._faces_of(m, self.cache):
                        f = self.axis.turn(fr.face, self.th0) if self.axis is not None else fr.face
                        if not op.IsDeleted(f):
                            mset.add((fr.key, fr.idx))
                    for fr in _seat._faces_of(b, self.cache):
                        if not op.IsDeleted(fr.face):
                            bset.add((fr.key, fr.idx))
                except Exception:  # noqa: BLE001 - reporting only
                    continue
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        pairs = []
        for mk in sorted(mset):
            for bk in sorted(bset):
                fm, fb = byref.get(mk), byref.get(bk)
                if fm is None or fb is None:
                    continue
                mf = self.axis.turn(fm.face, self.th0) if self.axis is not None else fm.face
                if _gap(_box(mf), fb.lim) > CONTACT_TOL:
                    continue
                r = _dist(mf, fb.face)
                if r is not None and r[0] <= CONTACT_TOL:
                    pairs.append({"moving_face": fm.ref(), "base_face": fb.ref(), "witness_mm": _rv(r[1], 6)})
        self._pen_sets = (mset, bset)
        return {"moving": [{"solid": k, "face_index": i} for k, i in sorted(mset)],
                "base": [{"solid": k, "face_index": i} for k, i in sorted(bset)], "pairs": pairs}

    def _start_contacts(self, pen_faces):
        """Touching original face pairs at the start pose with a class (information only; P10-E1 8 R11: `interface`
        when both faces are declared faces of interfaces on one separator)."""
        from .slide import usable_solutions
        st = self.out["start"]
        pm, pb = getattr(self, "_pen_sets", (set(), set()))
        ax = self.axis
        dm = _compound([f.face for fs in self.dm.values() for f in fs]) if self.dm_all else None
        db = _compound([f.face for fs in self.db.values() for f in fs]) if self.db_all else None
        dm_t = ax.turn(dm, self.th0) if (dm is not None and ax is not None) else dm
        n_cls = {}
        for fm in self.mfaces:
            mf = ax.turn(fm.face, self.th0) if ax is not None else fm.face
            mlim = _box(mf) if (ax is not None and self.th0) else fm.lim
            for fb in self.bfaces:
                if _gap(mlim, fb.lim) > CONTACT_TOL:
                    continue
                r = _dist(mf, fb.face)
                if r is None or r[0] > CONTACT_TOL:
                    continue
                mk, bk = (fm.key, fm.idx), (fb.key, fb.idx)
                c = {"moving_face": fm.ref(), "base_face": fb.ref(), "class": None, "area_mm2": None,
                     "witness_mm": _rv(r[2], 6), "distance_mm": _r(r[0], 9)}
                if mk in self.dm_all and bk in self.db_all and self.sep_of_face.get(mk) == self.sep_of_face.get(bk):
                    c["class"] = "interface"
                elif pen_faces is not None and mk in pm and bk in pb:
                    c["class"] = "penetration"
                else:
                    sols, dropped = usable_solutions(mf, fb.face)
                    self.dropped_points += dropped
                    if dm_t is None or db is None:
                        c["class"] = "undeclared"
                    elif not sols:
                        c["class"] = "unclassified"
                        c["why"] = f"no usable extremal solution ({dropped} dropped: a point off its own shape)"
                    else:
                        on = True
                        for p1, p2 in sols:
                            a_, b_ = _seat._point_dist(p1, dm_t), _seat._point_dist(p2, db)
                            if a_ is None or b_ is None or a_ > EPS or b_ > EPS:
                                on = False
                                break
                        c["class"] = "patch_boundary" if on else "undeclared"
                try:
                    op = BRepAlgoAPI_Common(mf, fb.face)
                    a_ = _area(op.Shape()) if op.IsDone() else None
                    c["area_mm2"] = None if a_ is None else _r(a_, 6)
                except Exception:  # noqa: BLE001
                    pass
                n_cls[c["class"]] = n_cls.get(c["class"], 0) + 1
                st["contacts"].append(c)
        st["contact_classes"] = n_cls
        st["note"] = "information only (phase10/SPEC.md 3.2 a): stages (c)-(e) decide"
        self.log(f"start pose: common volume {st['common_volume_mm3']} mm^3; {len(st['contacts'])} touching face "
                 f"pair(s) {n_cls}")

    # ---- (b) cells and face parts (M1) ---------------------------------------------------------------
    def _mchar(self, k):
        s = self.seps[k]
        if s["kind"] == "cylinder":
            return "i" if s["moving_side"] == "inside" else "o"
        return s["moving_side"]

    def _bchar(self, k):
        return {"i": "o", "o": "i", "+": "-", "-": "+"}[self._mchar(k)]

    def _sep(self, k):
        s = self.seps[k]
        return _Sep(self.axis, s["kind"], s["value"])

    def _split(self):
        from .replay import lift_off_clip, lift_off_clip_solid, swing_region
        sp = self.out["split"]
        K = len(self.seps)
        ax = self.axis
        allb = [fr.lim for fr in self.mfaces + self.bfaces]
        box = [min(b[i] for b in allb) for i in range(3)] + [max(b[i + 3] for b in allb) for i in range(3)]
        centre = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
        half = math.dist(box[:3], box[3:]) + 10.0
        self.spec = {"axis": ax.record(),
                     "separators": [{"index": s["index"], "kind": s["kind"],
                                     ("radius_mm" if s["kind"] == "cylinder" else "offset_mm"): float(s["value"]),
                                     "moving_side": s["moving_side"]} for s in self.seps],
                     "centre_mm": [_r(c, 6) for c in centre], "half_size_mm": _r(half, 3)}
        sp["separators"] = self.spec
        chars = ["io" if s["kind"] == "cylinder" else "+-" for s in self.seps]
        all_signs = ["".join(x) for x in itertools.product(*chars)] if K else [""]
        self.regions = {}
        for s in all_signs:
            if not s:
                continue
            try:
                self.regions[s] = swing_region(self.spec, s)
            except Exception as e:  # noqa: BLE001
                self.split_ok = False
                self.kernel("split", f"the cell region {s} could not be built: {type(e).__name__}: {e}")
        if not self.split_ok:
            sp["status"], sp["verified"] = "INCONCLUSIVE", False
            return
        live = [s for s in all_signs if not s or self.regions.get(s) is not None]
        self.cells = {}
        rows = {"moving": [], "base": []}
        methods = set()
        for role, leaves in (("moving", self.M), ("base", self.B)):
            for lf in leaves:
                key = solid_key(lf)
                mem = self.member(key)
                probs = []
                try:
                    vol = _volume(lf.shape)
                    sides = self._sides(lf.shape, _box(lf.shape))
                    cand = [s for s in live if all(s[k] in sides[k] for k in range(K))]
                    tot = 0.0
                    for s in cand:
                        if len(cand) == 1:
                            sh, v = lf.shape, vol
                        else:
                            sh = lift_off_clip_solid(lf.shape, self.regions[s])
                            v = _volume(sh) if sh is not None else 0.0
                        tot += v
                        if not v > 0.0:
                            continue
                        ext, pr, meth = self._verify_sides(sh, s)
                        methods |= meth
                        probs += [f"cell {s}: {p}" for p in pr]
                        cell = {"id": f"{key}#{s}" if s else key, "solid": key, "signs": s, "shape": sh, "volume": v,
                                "leaf": lf, "role": role, "clipped": len(cand) > 1, "member": mem}
                        self.cells[(id(lf), s)] = cell
                        rows[role].append({"id": cell["id"], "solid": key, **({"member": mem} if mem else {}),
                                           "sides": s, "volume_mm3": _r(v, 6), "extents": ext})
                    if abs(tot - vol) > 1e-6 * vol + 1e-6:
                        probs.append(f"cell volumes sum to {tot:.6f}, the solid's is {vol:.6f} mm^3")
                except Exception as e:  # noqa: BLE001
                    probs.append(f"{type(e).__name__}: {e}")
                if probs:
                    self.split_ok = False
                    self.kernel("split", f"splitting {key} at the separators failed verification: {'; '.join(probs)}")
        sp["cells"] = rows
        sp["verification"] = sorted(methods) or ["none needed"]
        self.parts = {}
        nparts, nclip = 0, 0
        for role, frs in (("moving", self.mfaces), ("base", self.bfaces)):
            for fr in frs:
                cells = [c for (lid, s), c in self.cells.items() if lid == id(fr.leaf)]
                try:
                    sides = self._sides(fr.face, fr.lim, fr)
                    cand = [c for c in cells if all(c["signs"][k] in sides[k] for k in range(K))]
                    if not cand:
                        raise RuntimeError("the face lies in no cell of its solid")
                    mem = self.member(fr.key)
                    if len(cand) == 1:
                        p = _SPart(fr, fr.face, cand[0]["signs"], False, role, mem)
                        self.parts.setdefault((id(fr.leaf), cand[0]["signs"]), []).append(p)
                        nparts += 1
                        continue
                    tot, got = _area(fr.face), 0.0
                    for c in cand:
                        sh = lift_off_clip(fr.face, self.regions[c["signs"]])
                        if sh is None:
                            continue
                        a = _area(sh)
                        if not a > 0.0:
                            continue
                        got += a
                        p = _SPart(fr, sh, c["signs"], True, role, mem)
                        p.area = a
                        _, pr, _ = self._verify_sides(sh, c["signs"])
                        if pr:
                            raise RuntimeError(f"part in cell {c['signs']}: {'; '.join(pr)}")
                        self.parts.setdefault((id(fr.leaf), c["signs"]), []).append(p)
                        nparts += 1
                    nclip += 1
                    if abs(got - tot) > 1e-6 * max(1.0, tot):
                        raise RuntimeError(f"face part areas sum to {got:.9f}, the face's is {tot:.9f} mm^2")
                except Exception as e:  # noqa: BLE001
                    self.split_ok = False
                    self.kernel("split", f"clipping {fr.name()} to the cells failed verification: {type(e).__name__}: {e}")
        sp["face_parts"] = {"parts": nparts, "faces_clipped": nclip,
                            "note": "every original face clipped to the cells of its solid (areas sum within 1e-6 "
                                    "relative; each part on its sides within 1e-6); cut faces are never traces"}
        sp["verified"] = self.split_ok
        sp["status"] = "PASS" if self.split_ok else "INCONCLUSIVE"
        self.log(f"split at {K} separator(s): {len(self.cells)} cell(s), {nparts} face part(s) ({nclip} clipped), "
                 f"{'verified' if self.split_ok else 'FAILED'}")

    def _verify_sides(self, sh, signs):
        """M1: (extents per separator, [problems], {methods}) for a cell or part on its sides within 1e-6: inside by the
        analytic-or-box bound (else the labelled extremum, P10-E1 6), outside by the exact min rho, planes by exact
        support."""
        ax = self.axis
        ext, probs, meth = [], [], set()
        for k, s in enumerate(self.seps):
            ch = signs[k]
            v = float(s["value"])
            if s["kind"] == "cylinder":
                if ch == "i":
                    hi, m = rho_max_bound(ax, sh)
                    if hi > v + EPS:
                        exv = rho_max_extremum(ax, sh)
                        if exv is not None:
                            hi, m = min(hi, exv), "extremum"
                    meth.add(f"inside: {m}")
                    ext.append({"separator": k, "max_rho_mm": _r(hi, 9), "method": m})
                    if hi > v + EPS:
                        probs.append(f"max rho {hi:.9f} > r {v:.9f} + {EPS}")
                else:
                    lo = rho_min_exact(ax, sh)
                    meth.add("outside: exact min rho")
                    ext.append({"separator": k, "min_rho_mm": None if lo is None else _r(lo, 9), "method": "exact"})
                    if lo is None or lo < v - EPS:
                        probs.append(f"min rho {lo} < r {v:.9f} - {EPS}")
            else:
                lo, hi = z_support(ax, sh)
                meth.add("plane: exact support")
                ext.append({"separator": k, "z_mm": [_r(lo, 9), _r(hi, 9)], "method": "support"})
                if ch == "+" and lo < v - EPS:
                    probs.append(f"z {lo:.9f} < c {v:.9f} - {EPS}")
                if ch == "-" and hi > v + EPS:
                    probs.append(f"z {hi:.9f} > c {v:.9f} + {EPS}")
        return ext, probs, meth

    def _sides(self, shape, lim, fr=None):
        """Per separator, the allowed cell signs of a shape: 'i' / 'o' / 'io' (cylinders), '+' / '-' / '+-' (planes). A
        face lying on S goes to the side of its material."""
        ax = self.axis
        out = []
        for k, s in enumerate(self.seps):
            v = float(s["value"])
            if s["kind"] == "cylinder":
                hi = rho_max_bound(ax, shape)[0]
                lo = _box_rho_min(ax, lim)
                if lo < v - EPS:
                    ex = rho_min_exact(ax, shape)
                    lo = ex if ex is not None else lo
                if lo >= v - EPS and hi <= v + EPS:
                    if fr is not None and _surface(fr.face) is not None and \
                            _surface(fr.face).GetType() == GeomAbs_Cylinder:
                        out.append("i" if _cyl_info(fr.face)[3] else "o")
                    else:
                        out.append("io")
                elif hi <= v + EPS:
                    out.append("i")
                elif lo >= v - EPS:
                    out.append("o")
                else:
                    out.append("io")
            else:
                zlo, zhi = z_range(ax, lim)
                if zlo - 1e-3 <= v <= zhi + 1e-3:
                    zlo, zhi = z_support(ax, shape)
                if zlo >= v - EPS and zhi <= v + EPS:
                    pl = fr.plane if fr is not None else None
                    if pl is not None and _dot(pl[0], ax.a) < -1 + 1e-6:
                        out.append("+")
                    elif pl is not None and _dot(pl[0], ax.a) > 1 - 1e-6:
                        out.append("-")
                    else:
                        out.append("+-")
                elif zlo >= v - EPS:
                    out.append("+")
                elif zhi <= v + EPS:
                    out.append("-")
                else:
                    out.append("+-")
        return out

    # ---- cell pairs ------------------------------------------------------------------------------
    def _pairs(self):
        K = len(self.seps)
        R = self.floor + self.band + MARGIN
        mcells = [c for c in self.cells.values() if c["role"] == "moving"]
        bcells = [c for c in self.cells.values() if c["role"] == "base"]
        seps, nons = [], []
        for mc in mcells:
            sw = swept_box(self.axis, _box(mc["shape"]), self.lo, self.hi)
            for bc in bcells:
                Ks = [k for k in range(K) if mc["signs"][k] == self._mchar(k) and bc["signs"][k] == self._bchar(k)]
                gap = _gap(sw, _box(bc["shape"]))
                (seps if Ks else nons).append({"mc": mc, "bc": bc, "K": Ks, "box_gap": gap})
        self.log(f"cell pairs: {len(seps)} separated, {len(nons)} non-separated")
        for e in seps:
            if self.out_of_time():
                self._time_out("traces", e)
                continue
            self._separated(e, R)
        for e in nons:
            if self.out_of_time():
                self._time_out("non_separated", e)
                continue
            self._non_separated(e, R)

    def _time_out(self, stage, e):
        pk = [e["mc"]["solid"], e["bc"]["solid"]]
        self.reason("coverage_gap", "INCONCLUSIVE", f"{stage}: time budget spent before {e['mc']['id']} / "
                    f"{e['bc']['id']} was searched", stage=stage, pair=pk, interval_deg=[self.lo, self.hi],
                    code_detail="search_limit")
        self.unproved.append({"interval_deg": [self.lo, self.hi], "pair": pk, "code": "search_limit", "stage": stage})

    # ---- (c) classes (P10-E1 1, 7; P9-E1 3) -----------------------------------------------------------
    def _reach(self, part, k):
        key = ("reach", k)
        if key in part.info:
            return part.info[key]
        s = self.seps[k]
        v = float(s["value"])
        ch = part.signs[k] if part.signs else None
        ax = self.axis
        try:
            if s["kind"] == "cylinder":
                if ch == "i":
                    hi, m = rho_max_bound(ax, part.shape)
                    if hi >= v - EPS and m != "analytic":
                        exv = rho_max_extremum(ax, part.shape)
                        if exv is not None:
                            hi = min(hi, exv)
                    res = hi >= v - EPS
                else:
                    lo = _box_rho_min(ax, part.lim)
                    if lo <= v + EPS:
                        lo = rho_min_exact(ax, part.shape)
                    res = lo is None or lo <= v + EPS
            else:
                lo, hi = z_range(ax, part.lim)
                if lo <= v + EPS + 1e-3 and hi >= v - EPS - 1e-3:
                    lo, hi = z_support(ax, part.shape)
                res = (lo <= v + EPS) if ch == "+" else (hi >= v - EPS)
        except Exception:  # noqa: BLE001 - an undecidable reach counts as reaching (P10-E1 7)
            res = True
        part.info[key] = res
        return res

    def _contained(self, part, k, D, side):
        """True / False / "none" (the exact intersection is empty: the part does not reach S). P10-E1 1."""
        key = ("cont", k)
        if key in part.info:
            return part.info[key]
        sep = self._sep(k)
        ext = _ext_of(sep.kind, part.signs[k])
        pieces, insurf = [], []
        res = None
        for f in _sub_shapes(part.shape, TopAbs_FACE):
            st, data = face_band(sep, f, ext)
            if st is None:
                part.info["why_u"] = data
                res = False
                break
            if st == "insurface":
                insurf.append(f)
            else:
                pieces += data
        part.info[("J", k)] = list(pieces)
        if res is None:
            if not pieces and not insurf:
                res = "none"
            else:
                ok = True
                for f in insurf:
                    try:
                        a = _area(f)
                        op = BRepAlgoAPI_Common(f, D)
                        if not op.IsDone() or _area(op.Shape()) < a - 1e-6 * max(1.0, a):
                            ok = False
                            break
                    except Exception:  # noqa: BLE001
                        ok = False
                        break
                res = ok and contained_in(pieces, D)
        part.info[key] = res
        if insurf:
            part.info[("insurf", k)] = True
        return res

    def _region(self, k, side):
        """(region solid, faces spec) over separator k's declared faces of a side (M3), or None when it cannot be built
        exactly (a non-rectangular cylinder face): the part then stays U (fails closed)."""
        from .replay import swing_radial_region
        key = ("region", k, side)
        if key not in self.cache:
            fs = self.dm[k] if side == "moving" else self.db[k]
            spec_faces = [{"solid": f.key, "face_index": f.idx} for f in fs]
            if not fs or (self.seps[k]["kind"] == "cylinder" and
                          not all(rectangular_domain(self.axis, f.face, self.seps[k]["value"]) for f in fs)):
                self.cache[key] = None
            else:
                self.cache[key] = (swing_radial_region([f.face for f in fs], self.spec, k), spec_faces)
        return self.cache[key]

    def _classify(self, part, Ks, side):
        """[(part, class)] of one face part in a separated pair with separators Ks: D, G, U or H (P9-E1 3 with P10-E1 1
        and 7). A part that meets the closure of a separator's declared faces without being contained is split by the
        region over them (M3); the inside piece is G, the outside piece is classified again."""
        from .replay import slide_prism_part
        key = ("cls", id(part), tuple(Ks))
        if key in self.cache:
            return self.cache[key]
        Dkeys = self.dm_all if side == "moving" else self.db_all
        dfaces = [f for k in Ks for f in (self.dm[k] if side == "moving" else self.db[k])]
        out, todo = [], [(part, set())]
        while todo:
            p, done = todo.pop()
            if (p.key, p.idx) in Dkeys and any((p.key, p.idx) == (f.key, f.idx) for f in dfaces):
                out.append((p, "D"))
                continue
            reach = [k for k in Ks if self._reach(p, k)]
            if not reach:
                out.append((p, "H"))
                continue
            D = _compound([f.face for f in dfaces]) if dfaces else None
            cont = [self._contained(p, k, D, side) if D is not None else False for k in reach]
            if all(c == "none" for c in cont):
                out.append((p, "H"))
                continue
            if D is not None and any(c is True for c in cont):
                out.append((p, "G"))
                continue
            split = None
            for k in reach:
                if k in done:
                    continue
                fs = self.dm[k] if side == "moving" else self.db[k]
                if not fs:
                    continue
                r = _dist(p.shape, _compound([f.face for f in fs]))
                if r is None or r[0] > EPS:
                    continue
                reg = self._region(k, side)
                if reg is None:
                    continue
                try:
                    region, pfaces = reg
                    inside = slide_prism_part(p.shape, region, "in")
                    outside = slide_prism_part(p.shape, region, "out")
                    a = p.area if p.area is not None else _area(p.shape)
                    ai = _area(inside) if inside is not None else 0.0
                    ao = _area(outside) if outside is not None else 0.0
                    if abs(ai + ao - a) > 1e-6 * max(1.0, a):
                        raise RuntimeError(f"region split areas {ai:.9f} + {ao:.9f} differ from {a:.9f} mm^2")
                    split = (k, inside, outside, ai, ao, pfaces)
                    break
                except Exception as e:  # noqa: BLE001
                    self.kernel("traces", f"splitting {p.name()} by the region over separator {k} failed: "
                                f"{type(e).__name__}: {e}; the part is undeclared (fail closed)")
                    break
            if split is None:
                out.append((p, "U"))
                continue
            k, inside, outside, ai, ao, pfaces = split
            for sh, mode, a in ((inside, "in", ai), (outside, "out", ao)):
                if sh is None or not a > 0.0:
                    continue
                q = _SPart(p.src, sh, p.signs, p.clipped, p.role, p.member,
                           regions=p.regions + [{"separator": k, "mode": mode, "faces": pfaces}])
                q.area = a
                if mode == "in":
                    out.append((q, "G"))
                else:
                    todo.append((q, done | {k}))
        self.cache[key] = out
        return out

    def _insurface(self, part, Ks):
        """Does the part lie on a separator of Ks (coaxial |R - r| <= 1e-6, or in the thrust plane)?"""
        for k in Ks:
            if part.info.get(("insurf", k)):
                return True
            sep = self._sep(k)
            fs = _sub_shapes(part.shape, TopAbs_FACE)
            if fs and all(face_band(sep, f, _ext_of(sep.kind, part.signs[k]))[0] == "insurface" for f in fs):
                part.info[("insurf", k)] = True
                return True
        return False

    def _separated(self, e, R):
        mc, bc, Ks = e["mc"], e["bc"], e["K"]
        rec = {"moving_cell": mc["id"], "base_cell": bc["id"], "separator": Ks[0], "separators": list(Ks),
               **({"member": mc["member"]} if mc.get("member") else {}),
               **({"base_member": bc["member"]} if bc.get("member") else {})}
        kinds = [self.seps[k]["kind"] for k in Ks]
        par = [(k, j) for k in Ks for j in Ks if j > k and kinds[Ks.index(k)] == kinds[Ks.index(j)]
               and abs(float(self.seps[k]["value"]) - float(self.seps[j]["value"])) > EPS]
        if par:
            rec["parallel_gap_mm"] = _r(max(abs(float(self.seps[k]["value"]) - float(self.seps[j]["value"]))
                                            for k, j in par) - 2 * EPS, 9)
        rec["claim"] = (f"separated by separator(s) {list(Ks)}: z and rho are the same at every angle (the rotation is "
                        "about the axis), so these cells never interpenetrate and touch only on the separator(s); "
                        "contact location and floors are proved by the trace searches")
        self.out["separated"].append(rec)
        if e["box_gap"] > R:
            rec["searches"] = "pruned: the cells' swept boxes over the stroke are more than the floor apart"
            return
        mparts = self.parts.get((id(mc["leaf"]), mc["signs"]), [])
        bparts = self.parts.get((id(bc["leaf"]), bc["signs"]), [])
        mcl = [x for p in mparts for x in self._classify(p, Ks, "moving")]
        bcl = [x for p in bparts for x in self._classify(p, Ks, "base")]
        cnt = lambda lst: {c: sum(1 for _, x in lst if x == c) for c in "DGUH"}   # noqa: E731
        rec["classes"] = {"moving": cnt(mcl), "base": cnt(bcl)}
        UM = [p for p, c in mcl if c == "U"]
        HM = [p for p, c in mcl if c == "H"]
        allM = [p for p, _ in mcl]
        allB = [p for p, _ in bcl]
        UB = [p for p, c in bcl if c in ("U", "H")]
        DGB = [p for p, c in bcl if c in ("D", "G")]
        dm = _compound([f.face for k in Ks for f in self.dm[k]])
        db = _compound([f.face for k in Ks for f in self.db[k]])
        ctx = {"Ks": Ks, "dm": dm, "db": db, "mc": mc, "bc": bc,
               "mcls": {id(p): c for p, c in mcl}, "bcls": {id(p): c for p, c in bcl}}
        for which, ms, bs, st in (("c1", UM, allB, self.st_floor), ("c2", allM, UB, self.st_floor),
                                  ("c3", HM, DGB, self.st_contact)):
            row = {"separator": Ks[0], "separators": list(Ks), "moving_cell": mc["id"], "base_cell": bc["id"],
                   "search": which, "moving_parts": len(ms), "base_parts": len(bs)}
            if not ms or not bs:
                what = {"c1": "undeclared moving parts", "c2": "undeclared or hovering base parts",
                        "c3": "hovering moving parts against the base's interface faces"}[which]
                row.update(status="PASS", certified_lower_bound_mm=None, closest=None,
                           note=f"no part pair to search ({what}: {len(ms)} moving, {len(bs)} base)")
                self.out["traces"].append(row)
                continue
            self._trace_search(which, ms, bs, st, row, ctx)
            self.out["traces"].append(row)

    # ---- (c) searches and their witnesses (P9-E1 4-6 with rotations) ---------------------------------
    def _trace_search(self, which, ms, bs, st, row, ctx):
        mc, bc = ctx["mc"], ctx["bc"]
        pk = [mc["solid"], bc["solid"]]
        res = self.search((f"{mc['id']} ({len(ms)} parts)", f"{bc['id']} ({len(bs)} parts)"), ms, bs, st)
        cl = self._closest(res.closest, ms, bs)
        row.update(status=res.status, certified_lower_bound_mm=res.certified_lower_bound,
                   pruned_bound_mm=res.pruned_bound, poses=res.evals, seconds=res.seconds,
                   search_stats=res.stats, closest={k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None)
        if res.pruned_bound is not None:
            row["note"] = "every channel proved over the whole stroke without evaluation (P10-E1 2, 3)"
        self.searches.append(("traces", res, row))
        floor = CONTACT_TOL if which == "c3" else self.floor
        if cl is not None and res.evals > 0:
            pair = self._pair_of(cl, pk)
            self.limit_cands.append((cl["_d"] - floor, "hinge_trace", cl, res.certified_lower_bound, pair, which))
            if which in ("c1", "c2"):
                self.non_hinge_closest.append(cl)
        self._absorb_trace(res, which, ms, bs, row, ctx, pk, st)
        self.log(f"traces {which} [{mc['id']} / {bc['id']}]: {res.status}, proven >= {res.certified_lower_bound} mm "
                 f"({res.evals} angles, {res.stats.get('distance_queries')} queries, {res.seconds}s)")

    def _locate(self, p, parts, th=0.0):
        best = None
        q = self.axis.turn_point(p, -th) if th else list(p)
        for part in parts:
            if _point_box_gap(q, part.lim) > 1e-5:
                continue
            d = _seat._point_dist(q, part.shape)
            if d is not None and (best is None or d < best[0]):
                best = (d, part)
        return best[1] if best is not None and best[0] <= 1e-5 else None

    def _closest(self, smp, ms, bs, word="base"):
        if smp is None:
            return None
        out = {"angle_deg": _r(smp.s, 6), "distance_mm": _r(smp.d, 6),
               "moving_xyz_mm": _rv(smp.p_moving, 4) if smp.p_moving else None,
               f"{word}_xyz_mm": _rv(smp.p_obstacle, 4) if smp.p_obstacle else None, "faces": None,
               "_s": smp.s, "_d": smp.d, "_ref": smp.p_obstacle}
        try:
            fm = self._locate(smp.p_moving, ms, smp.s) if smp.p_moving else None
            fo = self._locate(smp.p_obstacle, bs) if smp.p_obstacle else None
            out["faces"] = {"moving": fm.ref() if fm else None, word: fo.ref() if fo else None}
            out["_parts"] = (fm, fo)
        except Exception:  # noqa: BLE001
            pass
        return out

    def _pair_of(self, cl, default):
        fc = (cl or {}).get("faces") or {}
        a = (fc.get("moving") or {}).get("solid")
        b = (fc.get("base") or fc.get("obstacle") or {}).get("solid")
        return [a, b] if a and b else list(default)

    def _classify_sample(self, smp, ms, bs, ctx, which):
        """P9-E1 5 / P10-E1 1 on one sample of c1/c2: ('verified', points) | ('area', area) | ('boundary', None) |
        (None, why)."""
        from .slide import usable_solutions
        th = smp.s
        try:
            msh = self.axis.turn(_compound([p.shape for p in ms]), th)
            sols, dropped = usable_solutions(msh, _compound([p.shape for p in bs]))
        except Exception:  # noqa: BLE001
            sols, dropped = None, 0
        self.dropped_points += dropped
        if not sols:
            return None, ("the extremal solutions could not be measured" if sols is None else
                          f"no usable extremal solution ({dropped} dropped: a point off its own shape)")
        dm_t = self.axis.turn(ctx["dm"], th)
        for p1, p2 in sols:
            a, b = _seat._point_dist(p1, dm_t), _seat._point_dist(p2, ctx["db"])
            if a is None or b is None:
                return None, "a closure distance query failed"
            if a > EPS or b > EPS:
                return "verified", (p1, p2)
        if smp.d <= CONTACT_TOL:
            und = [p for p in (ms if which == "c1" else bs)
                   if (ctx["mcls"] if which == "c1" else ctx["bcls"]).get(id(p)) in ("U", "H")
                   and self._insurface(p, ctx["Ks"])]
            other = [p for p in (bs if which == "c1" else ms) if self._insurface(p, ctx["Ks"])]
            for q in und:
                for o in other:
                    try:
                        a_sh = self.axis.turn(q.shape, th) if which == "c1" else q.shape
                        b_sh = o.shape if which == "c1" else self.axis.turn(o.shape, th)
                        op = BRepAlgoAPI_Common(a_sh, b_sh)
                        if op.IsDone():
                            ar = _area(op.Shape())
                            if ar > AREA_TOL:
                                return "area", ar
                    except Exception:  # noqa: BLE001
                        continue
            hit = self._probe_intersection(th, ms, bs, ctx, which)     # P10-E3 1, after the in-surface area rule
            if hit is not None:
                return "probe", hit
        return "boundary", None

    def _probe_intersection(self, th, ms, bs, ctx, which):
        """A touching sample whose extremal points all lie on the declared closures (a line or area contact, where
        BRepExtrema returns only end points): probe the exact intersection of the undeclared parts with the separator
        (computed for the classification, P10-E1 1) at points more than 1e-6 off the declared closures; a point within
        the 1e-4 mm contact tolerance of the other side is a verified undeclared contact (the witness pair). Never a
        PASS: only adds verified FAILs where a contact off the closures exists."""
        own = ms if which == "c1" else bs
        cls = ctx["mcls"] if which == "c1" else ctx["bcls"]
        D = ctx["dm"] if which == "c1" else ctx["db"]
        other = _compound([p.shape for p in (bs if which == "c1" else ms)])
        if which == "c2":
            other = self.axis.turn(other, th)
        cand = [q for q in own if cls.get(id(q)) == "U"]
        cand.sort(key=lambda q: not self._insurface(q, ctx["Ks"]))     # parts lying on S first (P10-E1 7 message)
        for q in cand:
            for k in ctx["Ks"]:
                for pc in q.info.get(("J", k)) or []:
                    if isinstance(pc, list):
                        pts = [pc]
                    else:
                        pts = []
                        for e in _sub_shapes(pc, TopAbs_EDGE):
                            c = BRepAdaptor_Curve(_as_edge(e))
                            f, l = c.FirstParameter(), c.LastParameter()
                            for i in range(9):
                                v = c.Value(f + (l - f) * i / 8.0)
                                pts.append([v.X(), v.Y(), v.Z()])
                    for x in pts:
                        dc = _seat._point_dist(x, D)
                        if dc is None or dc <= EPS:
                            continue
                        xx = self.axis.turn_point(x, th) if which == "c1" else x
                        r = _dist(_seat._vertex(xx), other)
                        if r is not None and r[0] <= CONTACT_TOL:
                            oth = list(r[2])
                            op_ = (self._locate(oth, bs) if which == "c1" else self._locate(oth, ms, th))
                            side = "moving" if which == "c1" else "base"
                            dfs = [f for k2 in ctx["Ks"] for f in (self.dm[k2] if side == "moving" else self.db[k2])]
                            return {"points": (xx, oth) if which == "c1" else (oth, xx), "side": side,
                                    "parts": (q, op_) if which == "c1" else (op_, q),
                                    "point_mm": _rv(xx, 9), "other_point_mm": _rv(oth, 9), "distance_mm": r[0],
                                    "declared": [{"solid": f.key, "face_index": f.idx} for f in dfs]}
        return None

    def _same_surface_note(self, cl, which, ctx):
        """P10-E1 7: name an undeclared face that lies on a separator (the same cylinder or thrust plane as a declared
        interface face), e.g. the second half of a bore exported as two half-cylinder faces."""
        fm, fo = (cl or {}).get("_parts") or (None, None)
        for part, cls, side in ((fo, ctx["bcls"], "base"), (fm, ctx["mcls"], "moving")):
            if part is None or cls.get(id(part)) not in ("U", "H"):
                continue
            try:
                if self._insurface(part, ctx["Ks"]):
                    return (f"{side} face {part.idx} of {part.key} lies on the separator (the same surface as a declared "
                            "interface face) but is not declared")
            except Exception:  # noqa: BLE001 - a note only
                continue
        return None

    def _run_first(self, v):
        """(first angle of a violation run in traversal order, its start bracket)."""
        if self.sign > 0:
            return v["s_from"], [_r(x, 6) for x in sorted(v["bracket_from"])]
        return v["s_to"], [_r(x, 6) for x in sorted(v.get("bracket_to") or [v["s_to"], v["s_to"]])]

    def _absorb_trace(self, res, which, ms, bs, row, ctx, pk, st):
        floor = CONTACT_TOL if which == "c3" else self.floor
        stage = "traces"
        label = f"{which} {ctx['mc']['id']} / {ctx['bc']['id']}"
        for r in res.reasons:
            code, iv = r["code"], r.get("interval")
            if code == "below_minimum":
                continue
            if code in ("evaluation_failure", "overlap_unknown"):
                code = "kernel_failure"
            extra = {}
            if code == "search_limit":
                code, extra = "coverage_gap", {"code_detail": "search_limit", "drivers": r.get("drivers")}
            self.reason(code, r["status"], f"{stage} {label}: {r['message']}", stage=stage, pair=pk,
                        interval_deg=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, search=which,
                        engine_code=r["code"], next_step=r.get("next_step"),
                        faces=(row.get("closest") or {}).get("faces"), **extra)
            if r["status"] == "INCONCLUSIVE":
                ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [self.lo, self.hi])
                self.unproved.append({"interval_deg": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk,
                                      "code": r["code"] if r["code"] != "search_limit" else "coverage_gap",
                                      "stage": stage, "faces": (row.get("closest") or {}).get("faces")})
        runs = sorted([v for v in res.violations if v.get("kind") != "interference"], key=lambda v: v["s_from"])
        for v in runs:
            smps = [x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12
                    and x.d < st.min_clearance - st.band]
            smps.sort(key=lambda x: self.trav(x.s))
            verdict = None
            if which == "c3":
                verdict = ("verified", smps[0] if smps else v.get("first"), None)
            else:
                touched = [x for x in smps if x.d <= CONTACT_TOL]
                order = smps[:RUN_SAMPLES] + [x for x in touched[:4] if x not in smps[:RUN_SAMPLES]]
                for x in order:
                    kind, info = self._classify_sample(x, ms, bs, ctx, which)
                    if kind in ("verified", "area", "probe"):
                        verdict = (kind, x, info)
                        break
                if verdict is None:
                    verdict = ("boundary", smps[0] if smps else v.get("first"), None)
            kind, smp, info = verdict
            iv = [_r(v["s_from"], 6), _r(v["s_to"], 6)]
            if kind == "boundary":
                self.reason("hinge_boundary_contact", "INCONCLUSIVE",
                            f"{stage} {label}: below the floor over theta {iv[0]:.4f}..{iv[1]:.4f} deg with every "
                            "extremal point on the closures of the declared interface faces: contact along a declared "
                            f"face's boundary that the rule cannot tell from an undeclared one (lowest evaluated "
                            f"{v['min']:.6f} mm)", stage=stage, pair=pk, interval_deg=iv, search=which,
                            faces=(self._closest(smp, ms, bs) or {}).get("faces") if smp else None,
                            next_step="a chamfer or relief on either part at that edge removes the ambiguity")
                self.unproved.append({"interval_deg": iv, "pair": pk, "code": "hinge_boundary_contact",
                                      "stage": stage})
                continue
            d = smp.d
            touching = sorted([x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12
                               and x.d <= CONTACT_TOL], key=lambda x: x.s)
            fkind = ("undeclared_contact" if (which == "c3" or kind in ("area", "probe") or d <= CONTACT_TOL)
                     else "below_minimum")
            cl = self._closest(smp, ms, bs)
            probe = None
            if kind == "probe":             # P10-E3 1: the witness is the probe point pair and both faces
                probe = info
                pm, pb = probe["parts"]
                cl = dict(cl or {}, faces={"moving": pm.ref() if pm else None, "base": pb.ref() if pb else None},
                          _parts=(pm, pb))
            if self.withheld:
                self._unbound(stage, label, pk, iv, fkind, d, cl, which)
                continue
            what = ("contact (within 1e-4 mm) of a hovering moving face with the base's interface faces" if which == "c3"
                    else f"in-surface area contact {info:.6f} mm^2 of an undeclared face part" if kind == "area"
                    else (f"a point of the undeclared {probe['side']} part's exact intersection with the separator, more "
                          f"than 1e-6 off the declared closures, lies {probe['distance_mm']:.2e} mm from the other side "
                          "(P10-E3 1)") if kind == "probe"
                    else "an extremal point off the declared interface faces' closures")
            nxt = None
            same = self._same_surface_note(cl, which, ctx)
            if same:
                what += "; " + same
                nxt = "declare it as a second interface (P10-E1 7: each side resolves to the one face nearest its point)"
            first, sbr = self._run_first(v)
            self.reason(fkind, "FAIL",
                        f"{stage} {label}: {'touching' if fkind == 'undeclared_contact' else 'below the floor'} from "
                        f"theta = {first:.4f} deg (stretch {iv[0]:.4f}..{iv[1]:.4f} deg, start between {sbr[0]:.4f} and "
                        f"{sbr[1]:.4f}), {d:.6f} mm at {smp.s:.4f} deg: {what}", stage=stage,
                        pair=self._pair_of(cl, pk), interval_deg=iv, angle_deg=_r(first, 6), search=which,
                        faces=(cl or {}).get("faces"), next_step=nxt)
            if fkind == "below_minimum" and touching:
                tv = [_r(touching[0].s, 6), _r(touching[-1].s, 6)]
                self.reason("undeclared_contact", "FAIL",
                            f"{stage} {label}: touching (<= {CONTACT_TOL} mm) over theta {tv[0]:.4f}..{tv[1]:.4f} deg",
                            stage=stage, pair=self._pair_of(cl, pk), interval_deg=tv, search=which)
            self.fail_cands.append({"th": first, "kind": fkind, "interval_deg": iv,
                                    "bracket_deg": [_r(v["bracket_from"][0], 6),
                                                    _r((v.get("bracket_to") or [0, v["s_to"]])[1], 6)],
                                    "start_bracket_deg": sbr, "pair": self._pair_of(cl, pk),
                                    "faces": (cl or {}).get("faces"), "distance_mm": _r(d, 6), "stage": stage,
                                    "search": which,
                                    "witness": ({"moving_xyz_mm": _rv(probe["points"][0], 6),
                                                 "base_xyz_mm": _rv(probe["points"][1], 6)} if probe else
                                                {"moving_xyz_mm": _rv(smp.p_moving, 6),
                                                 "base_xyz_mm": _rv(smp.p_obstacle, 6)}),
                                    "_sample": smp, "_parts": (cl or {}).get("_parts"), "_floor": floor,
                                    **({"probe": {k2: probe[k2] for k2 in ("side", "point_mm", "other_point_mm",
                                                                           "declared")}} if probe else {})})

    def _unbound(self, stage, label, pk, iv, fkind, d, cl, which):
        """P9-E1 8 / P10-E1 5: a distance finding against the base while the allowance is withheld."""
        self.reason(self.withheld_code, "INCONCLUSIVE",
                    f"{stage} {label}: {fkind.replace('_', ' ')} over theta {iv[0]:.4f}..{iv[1]:.4f} deg ({d:.6f} mm), "
                    "but the hinge allowance is withheld (see the hinge reasons): this may be the very contact the "
                    "unresolved or unseated declaration covers (unbound)", stage=stage, pair=self._pair_of(cl, pk),
                    interval_deg=iv, unbound=True, finding=fkind, search=which, faces=(cl or {}).get("faces"))
        self.unproved.append({"interval_deg": iv, "pair": pk, "code": self.withheld_code, "stage": stage})

    # ---- (d) non-separated pairs -------------------------------------------------------------------
    def _cell_faces(self, cell):
        key = ("cellfaces", id(cell["shape"]))
        if key not in self.cache:
            self.cache[key] = [_Src(f, {"solid": cell["solid"], "cell": cell["signs"] or None, "cell_face": i})
                               for i, f in enumerate(_sub_shapes(cell["shape"], TopAbs_FACE), 1)]
        return self.cache[key]

    def _non_separated(self, e, R):
        mc, bc = e["mc"], e["bc"]
        pk = [mc["solid"], bc["solid"]]
        label = f"{mc['id']} / {bc['id']}"
        row = {"moving_cell": mc["id"], "base_cell": bc["id"],
               **({"member": mc["member"]} if mc.get("member") else {}),
               **({"base_member": bc["member"]} if bc.get("member") else {})}
        if e["box_gap"] > R:
            row.update(status="PASS", certified_lower_bound_mm=_r(e["box_gap"], 4), pruned_bound_mm=_r(e["box_gap"], 4),
                       poses=0, closest=None, note="proved clear by the swept boxes over the stroke")
            self.out["non_separated"].append(row)
            return
        res = self.search((mc["id"], bc["id"]), self._cell_faces(mc), self._cell_faces(bc), self.st_floor,
                          solids=(mc["shape"], bc["shape"]))
        mparts = self.parts.get((id(mc["leaf"]), mc["signs"]), [])
        bparts = self.parts.get((id(bc["leaf"]), bc["signs"]), [])
        cl = self._closest(res.closest, mparts, bparts) if res.closest is not None else None
        row.update(status=res.status, certified_lower_bound_mm=res.certified_lower_bound if res.pruned_bound is None
                   else res.pruned_bound, pruned_bound_mm=res.pruned_bound, poses=res.evals, seconds=res.seconds,
                   search_stats=res.stats,
                   closest={k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None)
        if res.pruned_bound is not None:
            row["note"] = "every channel proved over the whole stroke without evaluation (P10-E1 2, 3)"
        self.out["non_separated"].append(row)
        self.searches.append(("non_separated", res, row))
        if cl is not None and res.evals > 0:
            self.limit_cands.append((cl["_d"] - self.floor, "floor", cl, res.certified_lower_bound,
                                     self._pair_of(cl, pk), "d", (mc, bc)))
            self.non_hinge_closest.append(cl)
        for r in res.reasons:
            code, iv = r["code"], r.get("interval")
            if code in ("evaluation_failure", "overlap_unknown"):
                code = "kernel_failure"
            if r["status"] == "FAIL":
                continue
            extra = {}
            if code == "search_limit":
                code, extra = "coverage_gap", {"code_detail": "search_limit", "drivers": r.get("drivers")}
            self.reason(code, r["status"], f"non_separated {label}: {r['message']}", stage="non_separated", pair=pk,
                        interval_deg=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, engine_code=r["code"],
                        next_step=r.get("next_step"), faces=row["closest"]["faces"] if row["closest"] else None, **extra)
            ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [self.lo, self.hi])
            self.unproved.append({"interval_deg": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk, "code": code,
                                  "stage": "non_separated", "faces": row["closest"]["faces"] if row["closest"] else None})
        for v in sorted(res.violations, key=lambda v: self.trav(self._run_first(v)[0])):
            first_th, sbr = self._run_first(v)
            smps = sorted([x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12],
                          key=lambda x: self.trav(x.s))
            first = smps[0] if smps else v.get("first")
            kind = "interference" if v.get("kind") == "interference" else "below_minimum"
            iv = [_r(v["s_from"], 6), _r(v["s_to"], 6)]
            vcl = self._closest(first, mparts, bparts) if first is not None else None
            if kind == "below_minimum" and self.withheld:
                self._unbound("non_separated", label, pk, iv, kind, first.d if first else 0.0, vcl, "d")
                continue
            self.reason(kind, "FAIL",
                        f"non_separated {label}: " + (f"interference (common volume up to {v.get('overlap_max', 0):.4f} "
                                                      f"mm^3) over theta {iv[0]:.4f}..{iv[1]:.4f} deg"
                                                      if kind == "interference" else
                                                      f"below the floor {self.floor:g} mm (band {self.band:g}) over "
                                                      f"theta {iv[0]:.4f}..{iv[1]:.4f} deg (first at {first_th:.4f}, "
                                                      f"start between {sbr[0]:.4f} and {sbr[1]:.4f}); lowest "
                                                      f"evaluated {v['min']:.6f} mm"),
                        stage="non_separated", pair=self._pair_of(vcl, pk), interval_deg=iv, angle_deg=_r(first_th, 6),
                        faces=(vcl or {}).get("faces"))
            if kind == "below_minimum" and v["min"] <= CONTACT_TOL:
                tv = [x.s for x in smps if x.d <= CONTACT_TOL]
                if tv:
                    self.reason("undeclared_contact", "FAIL",
                                f"non_separated {label}: touching (<= {CONTACT_TOL} mm) over theta {min(tv):.4f}.."
                                f"{max(tv):.4f} deg", stage="non_separated", pair=self._pair_of(vcl, pk),
                                interval_deg=[_r(min(tv), 6), _r(max(tv), 6)])
            self.fail_cands.append({"th": first_th, "kind": kind, "interval_deg": iv,
                                    "bracket_deg": [_r(v["bracket_from"][0], 6),
                                                    _r((v.get("bracket_to") or [0, v["s_to"]])[1], 6)],
                                    "start_bracket_deg": sbr, "pair": self._pair_of(vcl, pk),
                                    "faces": (vcl or {}).get("faces"), "distance_mm": _r(first.d, 6) if first else None,
                                    "stage": "non_separated",
                                    "common_volume_mm3": _r(v.get("overlap_max"), 6) if kind == "interference" else None,
                                    "witness": ({"moving_xyz_mm": _rv(first.p_moving, 6),
                                                 "base_xyz_mm": _rv(first.p_obstacle, 6)}
                                                if first is not None and first.p_moving else None),
                                    "_sample": first, "_cells": (mc, bc), "_floor": self.floor})
        self.log(f"non_separated [{label}]: {res.status}, proven >= {row['certified_lower_bound_mm']} mm ({res.evals} "
                 f"angles, {res.stats.get('distance_queries')} queries, {res.seconds}s)")

    # ---- (e) other obstacles -----------------------------------------------------------------------
    def _solid_faces(self, lf):
        key = ("solidfaces", id(lf))
        if key not in self.cache:
            self.cache[key] = [_Src(fr.face, fr.ref()) for fr in _seat._faces_of(lf, self.cache)]
        return self.cache[key]

    def _others(self):
        self.other_results = []
        for o in self.obstacles:
            for m in self.M:
                pk = [solid_key(m), solid_key(o)]
                mem = self.member(solid_key(m))
                if self.out_of_time():
                    self.reason("coverage_gap", "INCONCLUSIVE", f"others: time budget spent before {o.path}",
                                stage="others", pair=pk, interval_deg=[self.lo, self.hi], code_detail="search_limit")
                    self.unproved.append({"interval_deg": [self.lo, self.hi], "pair": pk, "code": "search_limit",
                                          "stage": "others"})
                    self.out["others"].append({"obstacle": solid_key(o), "moving": solid_key(m), "status": "INCONCLUSIVE",
                                               "certified_lower_bound_mm": None, "closest": None,
                                               "note": "not searched: time budget"})
                    continue
                sw = swept_box(self.axis, _box(m.shape), self.lo, self.hi)
                g = _gap(sw, _box(o.shape))
                entry = {"obstacle": solid_key(o), "moving": solid_key(m), **({"member": mem} if mem else {})}
                if g > self.floor + self.band + MARGIN:
                    entry.update(status="PASS", certified_lower_bound_mm=_r(g, 4), pruned_bound_mm=_r(g, 4), poses=0,
                                 closest=None, note="proved clear by the swept box of the moving solid over the stroke")
                    self.out["others"].append(entry)
                    self.other_results.append((m, o, None, None, g))
                    continue
                res = self.search((m.path, o.path), self._solid_faces(m), self._solid_faces(o), self.st_floor,
                                  solids=(m.shape, o.shape))
                entry.update(status=res.status, certified_lower_bound_mm=(res.certified_lower_bound
                                                                          if res.pruned_bound is None else
                                                                          res.pruned_bound),
                             closest=None, poses=res.evals, seconds=res.seconds, search_stats=res.stats)
                if res.pruned_bound is not None:
                    entry.update(pruned_bound_mm=res.pruned_bound,
                                 note="every channel proved over the whole stroke without evaluation (P10-E1 2, 3)")
                mfrs, ofrs = _seat._faces_of(m, self.cache), _seat._faces_of(o, self.cache)
                cl = self._closest_faces(res.closest, mfrs, ofrs) if res.closest is not None else None
                entry["closest"] = {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None
                entry["violations"] = [{"interval_deg": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                        "start_bracket_deg": self._run_first(v)[1], "kind": v.get("kind"),
                                        "min_distance_mm": _r(v.get("min"), 6)} for v in res.violations]
                self.out["others"].append(entry)
                self.other_results.append((m, o, res, cl, None))
                self.searches.append(("others", res, entry))
                if cl is not None and res.evals > 0:
                    self.limit_cands.append((cl["_d"] - self.floor, "floor", cl, res.certified_lower_bound, pk, "e"))
                for r in res.reasons:
                    code, iv = r["code"], r.get("interval")
                    if code in ("evaluation_failure", "overlap_unknown"):
                        code = "kernel_failure"
                    if r["status"] == "FAIL":
                        continue
                    extra = {}
                    if code == "search_limit":
                        code, extra = "coverage_gap", {"code_detail": "search_limit", "drivers": r.get("drivers")}
                    self.reason(code, r["status"], f"others {m.path} / {o.path}: {r['message']}", stage="others",
                                pair=pk, interval_deg=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, engine_code=r["code"],
                                next_step=r.get("next_step"), obstacle=solid_key(o), **extra)
                    ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [self.lo, self.hi])
                    self.unproved.append({"interval_deg": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk, "code": code,
                                          "stage": "others"})
                viols = sorted(res.violations, key=lambda v: self.trav(self._run_first(v)[0]))
                if viols:
                    v = viols[0]
                    first_th, sbr = self._run_first(v)
                    smps = sorted([x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12],
                                  key=lambda x: self.trav(x.s))
                    first = smps[0] if smps else v.get("first")
                    kind = "interference" if v.get("kind") == "interference" else "below_minimum"
                    vcl = self._closest_faces(first, mfrs, ofrs) if first is not None else None
                    iv = [_r(v["s_from"], 6), _r(v["s_to"], 6)]
                    self.reason(kind, "FAIL", f"others {m.path} / {o.path}: "
                                + (f"interference (common volume up to {v.get('overlap_max', 0):.4f} mm^3)"
                                   if kind == "interference" else f"below the floor {self.floor:g} mm (lowest evaluated "
                                                                  f"{v['min']:.6f} mm)")
                                + f" over theta {iv[0]:.4f}..{iv[1]:.4f} deg, first at {first_th:.4f} deg",
                                stage="others", pair=pk, interval_deg=iv, angle_deg=_r(first_th, 6),
                                obstacle=solid_key(o), faces=(vcl or {}).get("faces"))
                    self.fail_cands.append({"th": first_th, "kind": kind, "interval_deg": iv,
                                            "bracket_deg": [_r(v["bracket_from"][0], 6),
                                                            _r((v.get("bracket_to") or [0, v["s_to"]])[1], 6)],
                                            "start_bracket_deg": sbr, "pair": pk, "faces": (vcl or {}).get("faces"),
                                            "stage": "others", "distance_mm": _r(first.d, 6) if first else None,
                                            "common_volume_mm3": _r(v.get("overlap_max"), 6) if kind == "interference"
                                            else None,
                                            "witness": ({"moving_xyz_mm": _rv(first.p_moving, 6),
                                                         "obstacle_xyz_mm": _rv(first.p_obstacle, 6)}
                                                        if first is not None and first.p_moving else None),
                                            "_sample": first, "_solids": (m, o), "_floor": self.floor})
                self.log(f"others {m.path} vs {o.path}: {res.status} ({res.evals} angles, "
                         f"{res.stats.get('distance_queries')} queries, {res.seconds}s)")

    def _closest_faces(self, smp, mfrs, ofrs):
        if smp is None:
            return None
        out = {"angle_deg": _r(smp.s, 6), "distance_mm": _r(smp.d, 6),
               "moving_xyz_mm": _rv(smp.p_moving, 4) if smp.p_moving else None,
               "obstacle_xyz_mm": _rv(smp.p_obstacle, 4) if smp.p_obstacle else None, "faces": None,
               "_s": smp.s, "_d": smp.d, "_ref": smp.p_obstacle}

        def loc(p, frs, th):
            best = None
            q = self.axis.turn_point(p, -th) if th else list(p)
            for fr in frs:
                if _point_box_gap(q, fr.lim) > 1e-5:
                    continue
                d = _seat._point_dist(q, fr.face)
                if d is not None and (best is None or d < best[0]):
                    best = (d, fr)
            return best[1] if best is not None and best[0] <= 1e-5 else None
        try:
            fm = loc(smp.p_moving, mfrs, smp.s) if smp.p_moving else None
            fo = loc(smp.p_obstacle, ofrs, 0.0) if smp.p_obstacle else None
            out["faces"] = {"moving": fm.ref() if fm else None, "obstacle": fo.ref() if fo else None}
        except Exception:  # noqa: BLE001
            pass
        return out

    # ---- verdict, records, items, witnesses -------------------------------------------------------
    def _rotation(self, th):
        ax = self.out["hinge"].get("axis") or {}
        return {"point_mm": ax.get("point_mm"), "axis": ax.get("direction"), "angle_deg": _r(th, 9)}

    def _finish(self):
        out = self.out
        out["reasons"] = self.reasons
        fails = [r for r in self.reasons if r["status"] == "FAIL"]
        incs = [r for r in self.reasons if r["status"] == "INCONCLUSIVE"]
        verdict = "FAIL" if fails else "INCONCLUSIVE" if incs else "PASS"
        out["verdict"] = verdict
        for k in ("start", "split"):
            if out[k].get("status") is None:
                out[k]["status"] = "not_run"
        ff = None
        if self.fail_cands:
            c = min(self.fail_cands, key=lambda c: (self.trav(c["th"]), _PRIORITY.get(c["kind"], 9)))
            # bracket_deg: the bracket of the failure angle (the start of the verified stretch in traversal order, to
            # 0.001 deg); the whole stretch is interval_deg, and its outer bracket stretch_bracket_deg
            ff = {"angle_deg": _r(c["th"], 6), "interval_deg": c.get("interval_deg"),
                  "bracket_deg": c.get("start_bracket_deg") or c.get("bracket_deg"),
                  "pair": c.get("pair"), "faces": c.get("faces"), "kind": c["kind"],
                  "common_volume_mm3": c.get("common_volume_mm3"), "distance_mm": c.get("distance_mm"),
                  "witness": c.get("witness"), "stage": c.get("stage")}
            if c.get("start_bracket_deg"):
                ff["stretch_bracket_deg"] = c.get("bracket_deg")
            if c.get("search"):
                ff["search"] = c["search"]
            pair = c.get("pair") or []
            if pair:
                ff["member"] = self.member(pair[0])
                if len(pair) > 1 and self.member(pair[1]) is not None and c.get("stage") != "others":
                    ff["base_member"] = self.member(pair[1])
            ff["pose"] = {"rotations": [dict(self._rotation(c["th"]), solids=[solid_key(lf) for lf in self.M],
                                             pose="swing")]}
            self._ff = c
            plan = self._plan_from_candidate("first_failure", c)
            if plan is not None:
                self.witness_plans.append(plan)
            ff["witness_id"] = c.get("witness_id") or (f"{self.rid}/first_failure" if plan is not None else None)
        out["first_failure"] = ff
        fu = None
        if self.unproved and verdict != "PASS":
            order = {"hinge": 0, "start": 1, "split": 2, "traces": 3, "non_separated": 4, "others": 5}
            u = min(self.unproved, key=lambda u: (self.trav(self.first_of(u["interval_deg"])), order.get(u["stage"], 9)))
            fu = {"interval_deg": sorted(u["interval_deg"]), "pair": u["pair"], "faces": u.get("faces"),
                  "code": u["code"], "stage": u["stage"]}
        out["first_unproved"] = fu
        out["limiting"] = self._limiting()
        out["reverse"] = {"status": verdict,
                          "claim": (REVERSE_CLAIM.format(t0=self.th0, t1=self.th1) if verdict == "PASS" else
                                    "not certified: the reverse traversal (closing) is the same set of poses, so it has the "
                                    f"same status ({verdict})")}
        ax = self.out["hinge"].get("axis") or {}
        nint, nsep = len(self.hd.interfaces), len(self.seps)
        out["claims"] = ([f"swing about the hinge axis (point {ax.get('point_mm')}, direction {ax.get('direction')}) from "
                          f"{self.th0:g} to {self.th1:g} degrees: no interpenetration at any angle; touching the base "
                          "only on the closures of the declared interface faces (within 1e-6 mm, plus 1e-6/sin θ for a "
                          "face at angle θ to the separator, or √(2R·1e-6) for a face tangent to it) "
                          f"({nint} interface{'s' if nint != 1 else ''} on {nsep} separator{'s' if nsep != 1 else ''}), "
                          "and no other moving face within the 1e-4 mm contact tolerance of the base's interface faces; "
                          "every base face other than the declared interface faces and their neighbourhood ≥ floor "
                          f"({self.floor:g} mm) from the moving part, and every other present solid ≥ floor, over the "
                          "whole stroke; the same poses traversed back (closing)"] if verdict == "PASS" else [])
        out["not_claimed"] = list(NOT_CLAIMED)
        out["travel_bounds"] = self.travel
        out["travel_bounds_pruned"] = {           # P10-E1 8: counts of channels proved without evaluation
            "invariant": sum(x.get("channels_pruned_invariant") or 0 for x in self.search_stats),
            "swept_box": sum(x.get("channels_pruned_box") or 0 for x in self.search_stats),
            "interval_swept_box": sum(x.get("channel_intervals_pruned_box") or 0 for x in self.search_stats)}
        out["search_budget"]["searches"] = self.search_stats
        out["coverage"] = {"poses_evaluated": self.evals, "searches": len(self.searches),
                           "band_pieces_upper_extent_unverified": self.cache.get("bands_upper_unverified", 0),
                           "extremal_points_dropped": self.dropped_points,
                           "extremal_points_note": ("extremal solution pairs with a point more than 1e-6 mm off its own "
                                                    "shape are never used to classify a witness (fail closed)"),
                           "method": ("start pose by Boolean; cells by verified Boolean split at the separators (CAD "
                                      "pose); separated cell pairs by D/G/U/H classes and face-part searches (c1-c3); "
                                      "non-separated cell pairs and other obstacles with containment and Boolean; every "
                                      "search is the rotational 1-Lipschitz interval search with channels (P10-E1 3)")}
        items = self._items()
        witnesses = self._witnesses(items)
        out["witnesses"] = [w.get("id") for w in witnesses]
        out["summary"] = self._summary()
        out["seconds"] = round(time.time() - self.t0, 2)
        self.log(f"{verdict} in {out['seconds']}s")
        return out, items, SwingContext(requirement_id=self.rid, result=out, witnesses=witnesses)

    def _limiting(self):
        """P10-E1 8: P9-E3 2 over stage-level pairs with at least one evaluated angle."""
        if not self.limit_cands:
            return None
        self._lim = min(self.limit_cands, key=lambda x: x[0])
        m, crit, c, bound, pair, which = self._lim[:6]
        out = {"pair": pair, "faces": c.get("faces"), "criterion": crit, "search": which,
               "proved_bound_mm": bound, "worst_observed_mm": c["distance_mm"], "at_deg": c["angle_deg"],
               "margin_mm": _r(m, 6),
               "note": "the searched pair with the smallest margin over its own floor (min_clearance_mm; c3: 1e-4)"}
        if pair:
            out["member"] = self.member(pair[0])
            if which != "e" and len(pair) > 1:
                out["base_member"] = self.member(pair[1])
        return out

    def _items(self):
        items = []
        T = self.floor
        pruned = []
        for m, o, res, cl, g in getattr(self, "other_results", []):
            if res is None or res.pruned_bound is not None or res.closest is None:
                pruned.append((m, o, g if res is None else (res.pruned_bound or res.certified_lower_bound)))
                continue
            c = res.closest
            it = {"key": pair_key(m, o), "kind": "pair", "label": f"{m.path.split('/')[-1]} / {o.path.split('/')[-1]}",
                  "parts": [solid_key(m), solid_key(o)], "status": res.status, "value_mm": _r(c.d, 6),
                  "requirement_mm": T, "margin_mm": _r(c.d - T, 6), "margin_proved_mm": None, "margin_kind": "evaluated",
                  "where": {"xyz_mm": _rv(c.p_obstacle, 4) if c.p_obstacle else None,
                            "mover_xyz_mm": _rv(c.p_moving, 4) if c.p_moving else None,
                            "at_deg": _r(c.s, 6)},
                  "correction": None, "stage": "others"}
            if res.status == "FAIL":
                it["margin_kind"] = "at_most"
            elif res.status == "PASS" and res.certified_lower_bound is not None:
                it["margin_proved_mm"] = _r(res.certified_lower_bound - T, 6)
            items.append(it)
        if pruned:
            b = min(x[2] for x in pruned if x[2] is not None) if any(x[2] is not None for x in pruned) else None
            items.append({"key": "swing:others_by_bound", "kind": "pruned_obstacles",
                          "label": f"{len(pruned)} other solid pair(s), proved clear without evaluation", "parts": [],
                          "status": "PASS", "value_mm": None, "requirement_mm": T, "margin_mm": None,
                          "margin_proved_mm": None if b is None else _r(b - T, 6), "margin_kind": "at_least",
                          "where": None, "correction": None, "stage": "others",
                          "solids": [solid_key(o) for _, o, _ in pruned]})
        if self.M and self.B:
            items.append(self._hinge_item())
        return items

    def _hinge_item(self):
        """SPEC 5 / P10-E1 8 (R20): requirement min_clearance_mm; value the smallest evaluated non-interface distance to
        the base (c1, c2, d)."""
        T = self.floor
        m0, b0 = self.M[0], self.B[0]
        stages = [r for r in self.reasons if r.get("stage") in ("hinge", "start", "split", "traces", "non_separated")]
        status = ("FAIL" if any(r["status"] == "FAIL" for r in stages) else
                  "INCONCLUSIVE" if any(r["status"] == "INCONCLUSIVE" for r in stages) else "PASS")
        if self.out["split"].get("status") == "not_run" and status == "PASS":
            status = "INCONCLUSIVE"
        parts = [solid_key(m0), solid_key(b0)]
        base_fail = [c for c in self.fail_cands if c.get("stage") in ("start", "traces", "non_separated")]
        where = None
        if base_fail:
            c = min(base_fail, key=lambda c: (self.trav(c["th"]), _PRIORITY.get(c["kind"], 9)))
            if c.get("pair") and len(c["pair"]) == 2:
                parts = list(c["pair"])
            w = c.get("witness") or {}
            where = {"xyz_mm": w.get("base_xyz_mm"), "mover_xyz_mm": w.get("moving_xyz_mm"), "at_deg": _r(c["th"], 6),
                     "kind": c["kind"]}
        val = min((c["_d"] for c in self.non_hinge_closest), default=None)
        if base_fail and any(c["kind"] in ("hinge_penetration", "undeclared_contact") for c in base_fail):
            val = 0.0
        if where is None and self.non_hinge_closest:
            c = min(self.non_hinge_closest, key=lambda c: c["_d"])
            where = {"xyz_mm": c.get("base_xyz_mm"), "mover_xyz_mm": c.get("moving_xyz_mm"), "at_deg": c["angle_deg"]}
        bounds = [r.get("certified_lower_bound_mm") for st, _, r in self.searches
                  if st in ("traces", "non_separated") and r.get("search") != "c3"]
        bounds = [b for b in bounds if b is not None]
        return {"key": pair_key(m0, b0), "kind": "hinge",
                "label": f"{m0.path.split('/')[-1]} / {b0.path.split('/')[-1]} (hinge {self.hd.id})",
                "parts": parts, "status": status, "value_mm": None if val is None else _r(val, 6), "requirement_mm": T,
                "margin_mm": None if val is None else _r(val - T, 6),
                "margin_proved_mm": _r(min(bounds) - T, 6) if (status == "PASS" and bounds) else None,
                "margin_kind": "at_most" if status == "FAIL" else "evaluated", "where": where, "correction": None,
                "stage": "hinge", "floor_mm": T, "allowance": self.rec.get("allowance"),
                "note": "value: the smallest evaluated non-interface distance of the moving part to the base (c1, c2, d)"}

    def _plan_from_candidate(self, kind, c):
        smp = c.get("_sample")
        if smp is None:
            return None
        stage = c.get("stage")
        if stage == "traces":
            fm, fo = c.get("_parts") or (None, None)
            if fm is None or fo is None:
                return None
            m, o, measure, item = [fm.spec()], [fo.spec()], ["distance"], "hinge"
        elif stage == "non_separated":
            mc, bc = c["_cells"]
            m = [{"solid": mc["solid"], "face_index": None, "cell": mc["signs"] if mc["clipped"] else None}]
            o = [{"solid": bc["solid"], "face_index": None, "cell": bc["signs"] if bc["clipped"] else None}]
            measure, item = ["distance", "common_volume"], "hinge"
        elif stage == "others":
            ml, ol = c["_solids"]
            m = [{"solid": solid_key(ml), "face_index": None, "cell": None}]
            o = [{"solid": solid_key(ol), "face_index": None, "cell": None}]
            measure, item = ["distance", "common_volume"], pair_key(ml, ol)
        else:
            return None
        if c.get("probe"):
            return {"kind": kind, "th": smp.s, "m": m, "o": o, "measure": measure, "claim": "contact",
                    "requirement": c.get("_floor", self.floor), "item": item, "source": f"result.first_failure ({stage})",
                    "ref": c["probe"]["other_point_mm"] if c["probe"]["side"] == "moving" else c["probe"]["point_mm"],
                    "probe": dict(c["probe"])}
        return {"kind": kind, "th": smp.s, "m": m, "o": o, "measure": measure,
                "claim": ("interference" if c["kind"] == "interference" else "contact"
                          if c["kind"] == "undeclared_contact" else "below_floor"),
                "requirement": c.get("_floor", self.floor), "item": item,
                "source": f"result.first_failure ({stage})", "ref": smp.p_obstacle}

    def _witnesses(self, items):
        plans = list(self.witness_plans)
        for it in self.hd.interfaces:
            ff = self.pair_faces.get(it.name)
            if not ff or ff[0] is None or ff[1] is None or self.axis is None:
                continue
            mfr, bfr = ff
            row = next((r for r in self.out["hinge"]["interfaces"] if r["name"] == it.name), {})
            plans.append({"kind": "interface_contact", "suffix": it.name, "th": self.th0,
                          "m": [{"solid": mfr.key, "face_index": mfr.idx, "cell": None}],
                          "o": [{"solid": bfr.key, "face_index": bfr.idx, "cell": None}], "measure": ["distance"],
                          "claim": "contact" if row.get("status") == "seated" and abs(row.get("gap_mm") or 0) <= CONTACT_TOL
                          else "value", "item": "hinge", "source": f"result.hinge.interfaces[{it.name}]",
                          "area": row.get("area_start_mm2")})
        lim = self._lim
        if lim is not None and self.out["verdict"] != "FAIL":
            m_, crit, c, bound, pair, which = lim[:6]
            plan = None
            if which in ("c1", "c2", "c3"):
                fm, fo = c.get("_parts") or (None, None)
                if fm is not None and fo is not None:
                    plan = {"m": [fm.spec()], "o": [fo.spec()], "measure": ["distance"], "item": "hinge"}
            elif which == "d":
                mc, bc = lim[6]
                plan = {"m": [{"solid": mc["solid"], "face_index": None, "cell": mc["signs"] if mc["clipped"] else None}],
                        "o": [{"solid": bc["solid"], "face_index": None, "cell": bc["signs"] if bc["clipped"] else None}],
                        "measure": ["distance", "common_volume"], "item": "hinge"}
            elif which == "e" and pair and len(pair) == 2:
                plan = {"m": [{"solid": pair[0], "face_index": None, "cell": None}],
                        "o": [{"solid": pair[1], "face_index": None, "cell": None}],
                        "measure": ["distance", "common_volume"], "item": pair_key(pair[0], pair[1])}
            if plan is not None:
                plan.update(kind="limiting", th=c["_s"], claim="value",
                            requirement=CONTACT_TOL if which == "c3" else self.floor, source="result.limiting",
                            ref=c.get("_ref"))
                plans.append(plan)
        out, counts = [], {}
        for p in plans:
            k = p["kind"]
            counts[k] = counts.get(k, 0) + 1
            wid = f"{self.rid}/{k}" + (f"_{p['suffix']}" if p.get("suffix") else
                                      (f"_{counts[k]}" if counts[k] > 1 else ""))
            try:
                out.append(self._witness(wid, p))
            except Exception as e:  # noqa: BLE001 - a witness problem never changes a verdict
                out.append({"id": wid, "kind": k, "family": "swing", "rule": self.rid, "error": f"{type(e).__name__}: {e}"})
        return out

    def _inputs(self):
        roles = {i: role for i, (role, _) in enumerate(getattr(self.prj, "inputs", None) or [], 1)}
        from .witnesses import file_sha256
        out = []
        for slot, path, sha in getattr(self.scene, "files", None) or []:
            e = {"slot": slot, "file": _seat._abspath(path), "sha256": sha or file_sha256(path)}
            if roles.get(slot):
                e["role"] = roles[slot]
            out.append(e)
        return out

    def _witness(self, wid, p):
        from .replay import lift_off_claim, lift_off_measure, swing_shape
        th = float(p["th"])
        lookup = {solid_key(lf): lf.shape for lf in self.M + self.B + self.obstacles}
        spec = self.spec if self.spec.get("separators") else {"separators": [], "axis": (self.axis.record() if self.axis
                                                                                         else None)}
        cache = self.cache.setdefault("witness_shapes", {})
        rot = dict(self._rotation(th), solids=sorted({x["solid"] for x in p["m"]}), pose="swing")
        m_shape = swing_shape(p["m"], lambda k: lookup[k], spec, rot if self.axis is not None else None, cache)
        o_shape = swing_shape(p["o"], lambda k: lookup[k], spec, None, cache)
        meas = lift_off_measure(m_shape, o_shape, p["measure"], p.get("ref"))
        exp = {"distance_mm": meas["distance_mm"]}
        if "common_volume" in p["measure"]:
            exp["common_volume_mm3"] = meas["common_volume_mm3"]
        if p.get("requirement") is not None:
            exp["requirement_mm"] = p["requirement"]
            exp["band_mm"] = self.band if p.get("requirement") != CONTACT_TOL else self.band / 2.0
        exp["claim"] = p["claim"]
        exp["holds"] = lift_off_claim(p["claim"], meas, exp)
        if p.get("area") is not None:
            exp["contact_area_mm2"] = p["area"]
        probe = None
        if p.get("probe"):                  # P10-E3 1: the probe point re-measured with the replay functions
            from .replay import swing_closure, swing_probe_measure
            probe = dict(p["probe"])
            closure = swing_closure(probe["declared"], lambda k: lookup[k], rot if probe["side"] == "moving" else None)
            own, other = (m_shape, o_shape) if probe["side"] == "moving" else (o_shape, m_shape)
            exp["probe"] = swing_probe_measure(probe["point_mm"], own, other, closure)
        item = p.get("item")
        return {"id": wid, "kind": p["kind"], "family": "swing", "rule": self.rid,
                **({"probe": probe} if probe else {}),
                "item": pair_key(solid_key(self.M[0]), solid_key(self.B[0])) if item == "hinge" else item,
                "source": p.get("source"), "inputs": self._inputs(),
                "mover": {"solids": sorted({x["solid"] for x in p["m"]}), "parts": p["m"]},
                "obstacle": {"solids": sorted({x["solid"] for x in p["o"]}), "parts": p["o"]},
                "separators": spec,
                "pose": {"frame": FRAME, "angle_deg": th, "rotations": [rot] if self.axis is not None else []},
                "measure": list(p["measure"]), "expected": exp,
                "points": {"mover_xyz_mm": _rv(meas["mover_xyz_mm"], 6), "obstacle_xyz_mm": _rv(meas["obstacle_xyz_mm"], 6)},
                "replay": f"motioncheck replay RESULT.json --witness {wid}"}

    def _summary(self):
        out = self.out
        v = out["verdict"]
        lim = out.get("limiting") or {}

        def lab(k):
            return k.split(":", 1)[-1].split("/")[-1] if isinstance(k, str) else str(k)

        def fref(f):
            return f"f{f.get('face_index')}" if isinstance(f, dict) and f.get("face_index") is not None else "f?"
        if v == "FAIL":
            ff = out["first_failure"] or {}
            pair = ff.get("pair") or ["?", "?"]
            fc = ff.get("faces") if isinstance(ff.get("faces"), dict) else {}
            text = {"below_minimum": "below the floor", "undeclared_contact": "in undeclared contact",
                    "interference": "interferes", "hinge_penetration": "penetrates"}.get(ff.get("kind"), ff.get("kind"))
            other = fc.get("base") or fc.get("obstacle")
            head = (f"{self.opid} FAIL: {lab(pair[0])} {fref(fc.get('moving'))} {text} against {lab(pair[1])} "
                    f"{fref(other)} at {ff.get('angle_deg'):.2f}° ({ff.get('distance_mm'):.3f} mm)"
                    if isinstance(ff.get("angle_deg"), (int, float)) and isinstance(ff.get("distance_mm"), (int, float))
                    else f"{self.opid} FAIL: {lab(pair[0])} {text} against {lab(pair[1])} at {ff.get('angle_deg')}°")
        elif v == "PASS":
            fc = lim.get("faces") or {}
            pair = lim.get("pair") or ["?", "?"]
            head = (f"{self.opid} PASS: swing {self.th0:g} to {self.th1:g}° on hinge {self.hd.id}"
                    + (f"; limiting {lab(pair[0])} {fref(fc.get('moving'))} against {lab(pair[1])} "
                       f"{fref(fc.get('base') or fc.get('obstacle'))} ({lim.get('criterion')}) {lim.get('worst_observed_mm')} "
                       f"mm at {lim.get('at_deg')}°, proven >= {lim.get('proved_bound_mm')} mm" if lim else ""))
        else:
            fu = out["first_unproved"]
            codes = sorted({r["code"] for r in self.reasons if r["status"] == "INCONCLUSIVE"})
            head = (f"{self.opid} INCONCLUSIVE: {', '.join(codes)}"
                    + (f"; first unproved theta {fu['interval_deg']} deg ({fu['code']})" if fu else ""))
        lines = [head]
        if v == "PASS" and out.get("claims"):
            lines.append(out["claims"][0])
        return {"headline": head, "lines": lines}


def run_swing(prj, req, scene, matches, progress, budget=None):
    """phase10/SPEC.md 3 / 5 with P10-E1. Returns (result, items, SwingContext). Geometry and kernel problems become
    INCONCLUSIVE reasons; only a definition problem raises SetupError."""
    sw = _Swing(prj, req, scene, matches, progress, budget)
    out, items, ctx = sw.run()
    out["hinge"] = public_record(out["hinge"])
    return out, items, ctx


__all__ = ["parse_hinges", "parse_swing", "semantic_hinge", "resolve_hinge", "binding_hinge", "pose_axis",
           "posed_shape", "run_swing", "RotSearch", "Axis", "SWING_KEYS", "NOT_CLAIMED"]
